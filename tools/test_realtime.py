"""Hardware-free Realtime regression tests. Run with the reader's Python."""
import base64
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import live
from realtime_output import RealtimeOutput
from test_cast_playback import conversation, dialogue, run_frames
from test_dashboard_privacy import client_for
from test_dialogue_stream import Engine, make_speech
from test_hsr_choice_speaker import block
from test_webui_log import make_shared
from voice_lab import qwen_worker, setup_rtx
from voice_lab.qwen import Qwen, realtime_hint

LINE = "The harbor is quiet. Where did everyone go? Wait, I see them!"
BLOCK = np.full(11520, .12, dtype="<f4")
PCM = b"HV_AUDIO PCM " + base64.b64encode(BLOCK) + b"\n"
END = b"HV_AUDIO END\n"


def reader():
    engine = Engine()
    engine.release.set()
    speech = make_speech(engine)
    speech.qwen = Qwen(realtime=True)
    return speech


class RealtimeTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, HOYOVOICE_BACKEND="")
        env.start()
        self.addCleanup(env.stop)

    def test_dashboard_switch_and_restore(self):
        speech = reader()
        speech.qwen = Qwen()
        speech.combine_sentences = True
        with tempfile.TemporaryDirectory() as tmp:
            shared = make_shared(Path(tmp) / "live.log")
            shared.update(speech=speech, commands=live.commands)
            client = client_for(shared)
            self.assertIn(b"Qwen Realtime", client.get("/").data)
            enqueue = live.commands.put

            def execute(cmd):
                enqueue(cmd)
                live.handle_commands(speech, [])

            def toggle(value):
                return client.post("/api/qwen-realtime", json={"enabled": value}).status_code

            with patch.object(live.commands, "put", execute), patch.object(speech, "warm_qwen"), \
                    patch("voice_lab.qwen.setup_hint", return_value=""), \
                    patch("voice_lab.qwen.realtime_hint", return_value="") as hint:
                self.assertEqual(toggle(1), 400)
                self.assertEqual(toggle("false"), 400)
                before = speech.qwen
                hint.return_value = "Setup required."
                self.assertEqual(toggle(True), 409)
                self.assertIs(before, speech.qwen)
                hint.return_value = ""
                with patch.dict(os.environ, HOYOVOICE_BACKEND="replay"):
                    self.assertEqual(toggle(True), 409)
                self.assertEqual(toggle(True), 200)
                self.assertTrue(before.closed)
                self.assertTrue(client.get("/api/state").get_json()["qwen_realtime"])
                self.assertEqual(client.post("/api/qwen-combine", json={"enabled": False}).status_code, 409)
                speech.player.playing = True
                self.assertEqual(toggle(False), 409)
                speech.player.playing = False
                self.assertEqual(toggle(False), 200)
                self.assertFalse(speech.qwen.realtime)
                self.assertTrue(speech.combine_sentences)
                speech.switch_dialogue("kokoro")
                self.assertEqual(toggle(True), 409)

    def test_whole_box_and_bounds(self):
        speech = reader()
        line = ("The lights by the river are fading.\n" * 7 + "Did you see that?")
        self.assertGreater(len(line), 200)
        speech.qwen.synth = Mock(return_value=BLOCK)
        with patch.dict(live.VOICES, settings={}):
            speech.synth(line, "af_heart", dialogue=True)
            self.assertEqual(speech.qwen.synth.call_count, 1)
            self.assertEqual(speech.qwen.synth.call_args.args[0], line.replace("\n", " "))
            huge = ("An unusually long sentence " * 25 + "ends here. ") * 2
            takes = list(live.realtime_takes(huge.strip()))
            self.assertEqual(" ".join(takes), huge.strip())
            self.assertTrue(all(len(t) <= live.QWEN_TAKE_LIMIT for t in takes))
            with patch.dict(live.VOICES["settings"], qwen_voices={"af_heart": "kokoro"}):
                speech.synth(LINE, "af_heart", dialogue=True)
                self.assertEqual(speech.qwen.synth.call_count, 1)
                self.assertEqual(len(speech.tts.calls), 3)

    def test_long_replay_keeps_the_ending_and_note(self):
        speech = reader()
        speech.qwen.synth = Mock(return_value=BLOCK)
        text = "The boats are still out on the water. " * 6 + "Wait, I see them!"
        with conversation([]), patch.object(speech, "play") as play:
            event = live.add_event("spoken", "spoken", "Mira", text, "af_heart",
                                   can_replay=True, actor="Serena", realtime=True)
            live.commands.put(("replay", event))
            live.handle_commands(speech, [])
            self.assertEqual(speech.qwen.synth.call_args.args[0], text)
            story = live.remember_story("Mira", text, dialogue=True)
            story.note = "Slightly concerned."
            live.repeat_story(speech)
            self.assertEqual(speech.qwen.synth.call_args.args, (text, "Serena", story.note))
            self.assertEqual(play.call_args.kwargs["features"], ("repeat",))
            self.assertFalse(speech.qwen.continuity.recent)

    def test_period_pauses_and_two_visual_rows(self):
        first, second, third = LINE.split(". ")[0] + ".", "Where did everyone go?", "Wait, I see them!"
        partial = [first] * 3 + [first + " Where", first + " Where did"] + [first + " " + second] * 3
        whole = dialogue(first + " " + second)
        whole.insert(2, block(third, .276, .137, w=.35, h=.029))
        for voiced in (False, True):
            speech = reader()
            frames = [(dialogue(t), True, None) for t in partial] + [(whole, True, None)] * 5

            def generate(text, actor, note, *, stream):
                stream.publish_pcm(BLOCK, actor)
                stream.publish_pcm(BLOCK, actor)
                return np.concatenate([BLOCK, BLOCK])

            speech.qwen.synth = Mock(side_effect=generate)
            with conversation(frames), patch.object(live, "Speech", return_value=speech), \
                    patch.object(speech, "warm_qwen"), patch.object(live, "speculate_synth", return_value=True), \
                    patch.object(live, "is_voiced", return_value=voiced):
                run_frames()
                self.assertEqual([call.args[0] for call in speech.qwen.synth.call_args_list], [LINE])
                self.assertEqual(len(speech.player.clips), int(not voiced))
                self.assertEqual(len(speech.qwen.continuity.recent), int(not voiced))
                if not voiced:
                    self.assertEqual(live.events[-1]["sentence_mode"], "realtime")
                    self.assertEqual(len(speech.player.clips[0]), len(BLOCK) * 2)

    def test_choice_reply_keeps_the_realtime_voice(self):
        speech = reader()
        speech.qwen.synth = Mock(return_value=BLOCK)
        prompt = (dialogue("What happened?", choices=True), True, None)

        def frames():
            yield from [prompt] * 6
            speech.player.playing = False  # the line under the reply has finished
            yield from [prompt] * 4

        with conversation(frames()), patch.object(live, "Speech", return_value=speech), \
                patch.object(speech, "warm_qwen"), patch.object(live, "is_voiced", return_value=False):
            run_frames()
            self.assertEqual([call.args[:2] for call in speech.qwen.synth.call_args_list], [
                ("What happened?", "Serena"),
                ("Any sign of the missing cart? … Maybe it rolled away.", "Serena")])
            self.assertEqual([e["action"] for e in live.events], ["spoken", "choice (read)"])
            self.assertEqual(live.events[-1]["actor"], "Serena")
            self.assertEqual(len(speech.player.clips), 2)

    def test_narrator_cards_keep_the_realtime_voice(self):
        from test_hsr_choice_speaker import PROMPT
        told = "The harbor fell silent as the last ferry left the pier. Nobody waved."
        beast = "A gigantic beast that surfaced on the day the last ferry left."
        bubble = "Welcome back to the harbor office, traveler."
        cards = {
            "narration": ([block(told, .30, .50, w=.40, h=.03), PROMPT[-1]], told, "bm_george"),
            "lore card": ([block("The Harbor Colossus", .40, .60, w=.20, h=.035),
                           block(beast, .25, .50, w=.50, h=.03)],
                          "The Harbor Colossus. " + beast, "bm_george"),
            # A host's bubble speaks in the voice of settings.overlay_speaker.
            "overlay": ([block(bubble, .40, .78, w=.30, h=.03),
                         block("Continue", .70, .66, w=.05, h=.02)], bubble, "af_heart"),
        }

        def generate(text, actor, note, *, stream):
            stream.publish_pcm(BLOCK, actor)
            return BLOCK

        for kind, (card, text, voice) in cards.items():
            speech = reader()
            speech.qwen.synth = Mock(side_effect=generate)
            with conversation([(card, True, None)] * 5), patch.object(live, "Speech", return_value=speech), \
                    patch.object(speech, "warm_qwen"), patch.object(live, "is_voiced", return_value=False), \
                    patch.dict(live.VOICES["settings"], overlay_speaker="Mira"):
                run_frames()
                actor = live.qwen_cast(voice, speech.qwen)[0]
                self.assertEqual([call.args[:2] for call in speech.qwen.synth.call_args_list],
                                 [(text, actor)], kind)
                self.assertEqual([e["action"] for e in live.events], [kind])
                self.assertEqual(live.events[-1]["actor"], actor)
                self.assertEqual(live.events[-1]["sentence_mode"], "realtime")
                self.assertEqual(len(speech.player.clips), 1)

    def test_chats_and_pages_keep_the_realtime_voice(self):
        import time
        from test_cast_playback import reader as capture
        from test_hsr_messages import SHOT_2
        speech = reader()
        speech.qwen.synth = Mock(return_value=BLOCK)

        def panel():
            for _ in range(60):
                speech.player.playing = False  # the simulated clip never ends
                time.sleep(.005)  # a chunk renders on its own thread
                yield SHOT_2, True, None

        with capture("hsr", panel()), patch.object(live, "Speech", return_value=speech), \
                patch.object(speech, "warm_qwen"):
            live.VOICES["characters"] = {"Rin Tohsaka": {"voice": "af_heart", "speed": 1.},
                                         "Ebby": {"voice": "af_sarah", "speed": 1.}}
            run_frames()
            self.assertEqual([call.args[:2] for call in speech.qwen.synth.call_args_list], [
                ("Ebby, are who here is over I heard it two necessary?", "Serena"),
                ("Your, been is I old.", "Vivian")])
            self.assertEqual([(e["action"], e["actor"]) for e in live.events],
                             [("chat", "Serena"), ("chat", "Vivian")])
            self.assertFalse(speech.tts.calls)
        # Repeat plays a whole page. Realtime releases it as it arrives,
        # so a page too long for regular Qwen still repeats in its voice.
        speech = reader()
        speech.qwen.synth = Mock(return_value=BLOCK)
        page = ("The lighthouse keeper signed the report. " * 8).strip()
        self.assertGreater(len(page), live.QWEN_COMBINE_LIMIT)
        with conversation([]), patch.object(speech, "play"):
            live.remember_story(None, page, acted=True, reader=True)
            live.repeat_story(speech)
            self.assertEqual(speech.qwen.synth.call_args.args[0], page)
            self.assertFalse(speech.tts.calls)
            self.assertTrue(live.events[-1]["actor"])

    def test_long_choice_list_is_one_take_per_option(self):
        import time
        speech = reader()
        speech.qwen.synth = Mock(return_value=BLOCK)
        menu = ["Leave it for now.", "Any sign of the missing cart?", "Maybe it rolled away."]
        with conversation([]), patch.object(speech, "play") as play:
            live.VOICES["characters"]["Trailblazer"] = {"voice": "af_heart", "speed": 1.}
            live.remember_story("Trailblazer", " … ".join(menu), options=menu, acted=True)
            live.repeat_story(speech)
            deadline = time.monotonic() + 2
            while speech.qwen.synth.call_count < 3 and time.monotonic() < deadline:
                time.sleep(.005)
            self.assertEqual([call.args[:2] for call in speech.qwen.synth.call_args_list],
                             [(option, "Serena") for option in menu])
            self.assertEqual(play.call_args.kwargs["features"], ("repeat",))
            self.assertFalse(speech.tts.calls)
            self.assertEqual(live.events[-1]["actor"], "Serena")

    def test_genshin_wrapped_rows_and_new_nameplate(self):
        from test_genshin_chrome import CHROME, block as box
        from test_cast_playback import reader as capture
        from collections import deque
        import time

        rows = [box("The harbor is quiet.", .50, .167, w=.28, h=.029),
                box("Where did everyone go? Wait, I see them!", .50, .132, w=.45, h=.029)]
        frames = []
        for name, lines in [("Mira", rows), ("Nell", [box("Over here!", .5, .167, w=.22, h=.029)])]:
            plate = box(name, .50, .229, w=.06, h=.027)
            frames.extend([([plate] + lines + CHROME, True, None)] * 5)
        speech = reader()
        speech.qwen.synth = Mock(return_value=BLOCK)
        with capture("genshin", frames), patch.object(speech, "warm_qwen"), \
                patch.multiple(live, Speech=Mock(return_value=speech), VAD_WAIT=0,
                               vad_history=deque([(time.monotonic() - 10, .0)]),
                               is_voiced=lambda *a, **kw: False, center_burst=lambda *a: (0., 0., 0.)):
            live.VOICES["characters"] = {"Mira": {"voice": "af_heart"}, "Nell": {"voice": "af_sarah"}}
            run_frames()
            calls = [(c.args[0], c.args[1]) for c in speech.qwen.synth.call_args_list]
            self.assertEqual(calls, [(LINE, "Serena"), ("Over here!", "Vivian")])

    def test_lost_nameplate_during_settling_and_extension(self):
        speech = reader()
        speech.qwen.synth = Mock(return_value=BLOCK)
        first = "The harbor is quiet."
        both = first + " Where did everyone go?"

        def frames():
            yield from [(dialogue(first), True, None)] * 2
            yield from [(dialogue(both)[1:], True, None)] * 5
            speech.player.playing = False
            yield from [(dialogue(LINE)[1:], True, None)] * 5

        with conversation(frames()), patch.object(live, "Speech", return_value=speech), \
                patch.object(speech, "warm_qwen"), patch.object(live, "is_voiced", return_value=False):
            run_frames()
            calls = [(c.args[0], c.args[1]) for c in speech.qwen.synth.call_args_list]
            self.assertEqual(calls, [(both, "Serena"), ("Wait, I see them!", "Serena")])
            self.assertEqual(len(speech.qwen.continuity.recent), 1)

    def test_short_late_sentence(self):
        first = "We should head down to the harbor."
        line = first + " Wait!"
        speech = reader()
        speech.qwen.synth = Mock(return_value=BLOCK)

        def frames():
            yield from [(dialogue(first), True, None)] * 5
            speech.player.playing = False
            yield from [(dialogue(line), True, None)] * 5

        with conversation(frames()), patch.object(live, "Speech", return_value=speech), \
                patch.object(speech, "warm_qwen"), patch.object(live, "is_voiced", return_value=False):
            run_frames()
            self.assertEqual([c.args[0] for c in speech.qwen.synth.call_args_list], [first, "Wait!"])
            self.assertEqual(len(speech.qwen.continuity.recent), 1)
        old = ("Mira", live.normalize_text(first))
        played = {"speaker": "Mira", "last_spoken_norm": old[1]}
        for speaker, text in [("Nell", line), ("Mira", first + " Waiting"), ("Mira", first + " l.")]:
            self.assertFalse(live.short_followup(text, (speaker, live.normalize_text(text)), old, played))

    def test_protocol_cancellation_and_reuse(self):
        qwen = Qwen(realtime=True)
        self.addCleanup(qwen.close)
        qwen.proc = Mock(stdin=io.BytesIO(), stdout=io.BytesIO(PCM + PCM + END + PCM + END))
        render = live.DialogueRender()
        render.publish_pcm = lambda *args: render.cancelled.set()
        self.assertIsNone(qwen.synth(LINE, "Serena", "Warm.", stream=render))
        self.assertFalse(qwen.failed)
        self.assertTrue(qwen.proc.stdin.getvalue().endswith(b"+\n-\n"))
        np.testing.assert_array_equal(qwen.synth("Again?", "Serena", ""), BLOCK)

    def test_windows_streaming_signature_and_worker(self):
        model = Mock()
        generate = model.from_pretrained.return_value.generate_custom_voice_streaming
        generate.return_value = [(BLOCK, 24000, {}), (BLOCK, 24000, {})]
        output = io.StringIO()
        request = json.dumps([LINE, "Vivian", "Bright."]) + "\n+\n+\n"
        with patch("sys.platform", "win32"), patch.object(qwen_worker, "cuda_device", return_value="bf16"), \
                patch.dict(sys.modules, faster_qwen3_tts=SimpleNamespace(FasterQwen3TTS=model)), \
                patch("sys.stdin", io.StringIO(request)), patch("sys.stdout", output):
            qwen_worker.serve(realtime=True)
        generate.assert_called_once_with(text=LINE, speaker="Vivian", language="English",
                                         instruct="Bright.", max_new_tokens=len(LINE)*3, chunk_size=8)
        self.assertEqual(model.from_pretrained.call_args.args[0], str(qwen_worker.WEIGHTS))
        self.assertTrue(model.from_pretrained.call_args.kwargs["local_files_only"])
        self.assertEqual(output.getvalue().count("HV_AUDIO PCM "), 2)
        self.assertTrue(output.getvalue().endswith("HV_AUDIO END\n"))

    def test_realtime_worker_loads_the_voice_prints(self):
        # The streaming library wraps the model the prints are placed in.
        model = Mock()
        model.from_pretrained.return_value.generate_custom_voice_streaming.return_value = []
        output = io.StringIO()
        with patch("sys.platform", "win32"), patch.object(qwen_worker, "cuda_device", return_value="bf16"), \
                patch.dict(sys.modules, faster_qwen3_tts=SimpleNamespace(FasterQwen3TTS=model)), \
                patch.object(qwen_worker, "extra_voices", return_value=["af_bella"]) as extra, \
                patch("sys.stdin", io.StringIO("")), patch("sys.stdout", output):
            qwen_worker.serve(realtime=True)
        extra.assert_called_once_with(qwen_worker._torch_voices,
                                      model.from_pretrained.return_value.model)
        self.assertEqual(output.getvalue(), 'HV_VOICES ["af_bella"]\n')
        engines = SimpleNamespace(MacEngines=Mock())
        with patch("sys.platform", "darwin"), patch.dict(sys.modules, {"voice_lab.engines": engines}), \
                patch.object(qwen_worker, "extra_voices", return_value=["af_bella"]) as extra:
            self.assertEqual(qwen_worker.load_realtime()[1], ["af_bella"])
        extra.assert_called_once_with(qwen_worker._mlx_voices,
                                      engines.MacEngines.return_value.load.return_value)

    def test_realtime_presets_are_plain(self):
        # Blocks play as they arrive, so a shade cannot be applied to them.
        speech = reader()
        with patch.dict(live.VOICES, settings={}), tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(live.qwen_cast("af_bella", Qwen())[0], "Serena")
            self.assertTrue(live.qwen_cast("af_bella", Qwen())[1])
            self.assertEqual(live.qwen_cast("af_bella", speech.qwen), ("Serena", ""))
            self.assertEqual(live.qwen_actor(speech, "af_bella"), "Serena")
            shared = make_shared(Path(tmp) / "live.log")
            shared.update(speech=speech, commands=live.commands)
            state = client_for(shared).get("/api/state").get_json()
            self.assertEqual(state["qwen_voices"]["af_bella"], "Serena")
            self.assertEqual(state["qwen_auto"]["af_bella"], "Serena")
            speech.qwen.voices = frozenset({"af_bella"})
            self.assertEqual(live.qwen_cast("af_bella", speech.qwen), ("af_bella", ""))

    def test_setup_needs_verified_worker(self):
        with tempfile.TemporaryDirectory() as tmp, patch("sys.platform", "win32"), \
                patch("voice_lab.qwen.HOME", Path(tmp)), patch.object(setup_rtx, "HOME", Path(tmp)), \
                patch("voice_lab.qwen.setup_hint", return_value=""), \
                patch.object(setup_rtx.subprocess, "run") as run:
            exe = Path(tmp) / "rtx/realtime/Scripts/python.exe"
            exe.parent.mkdir(parents=True)
            exe.touch()
            self.assertIn("Qwen.cmd realtime", realtime_hint())
            setup_rtx.setup(realtime=True)
            self.assertTrue(all(c.args[0][0] == exe for c in run.call_args_list))
            self.assertEqual(run.call_args.args[0][-1], "voice_lab.check_realtime")
            self.assertFalse(realtime_hint())
            run.side_effect = RuntimeError("installation failed")
            with self.assertRaises(RuntimeError):
                setup_rtx.setup(realtime=True)
            self.assertTrue(realtime_hint())

    def test_fallback_only_before_any_audio(self):
        for prefix in (b"", PCM):
            speech = reader()
            speech.qwen.proc = Mock(stdin=io.BytesIO(), stdout=io.BytesIO(prefix + b"HV_AUDIO ERROR broken\n"))
            render = live.DialogueRender()
            render.run(speech, LINE, "af_heart", 1., True)
            clips, done = render.take()
            self.assertTrue(done and clips and speech.qwen.failed)
            self.assertEqual(len(speech.tts.calls), 0 if prefix else 3)
            if prefix:
                self.assertEqual(render.actor, "Serena")
                np.testing.assert_array_equal(clips[0], BLOCK)

    def test_clip_fallback_keeps_block_edges_and_skips_sentence_gap(self):
        speech = reader()
        render = live.DialogueRender()
        block = BLOCK.copy()
        block[:2000] = 0
        block[-3000:] = 0
        render.publish_pcm(block, "Serena")
        render.finish()
        with (patch("realtime_output.RealtimeOutput", side_effect=OSError("unavailable")),
              patch.object(speech.sf, "write"), patch.object(live.time, "monotonic") as clock):
            clock.return_value = 1.
            speech.play(block, stream=render)
            speech.player.playing = False
            clock.return_value += len(block) / 24000
            speech.advance_dialogue()
        self.assertEqual(len(speech.player.clips), 2)
        for clip in speech.player.clips:
            np.testing.assert_array_equal(clip, block)

    def test_disconnected_output_does_not_break_stop(self):
        speech = reader()
        device = Mock()
        output = device.OutputStream.return_value
        output.abort.side_effect = output.close.side_effect = OSError("unplugged")
        with patch.dict(sys.modules, sounddevice=device):
            speech._pcm = RealtimeOutput(speech.player, BLOCK, False)
        speech._stream = live.DialogueRender()
        speech.stop()
        output.close.assert_called_once()
        self.assertIsNone(speech._pcm)
        self.assertFalse(speech.playing)

    def test_failed_manual_render_is_not_spoken(self):
        speech = reader()
        with conversation([]), patch.object(speech, "synth", side_effect=ValueError("empty")):
            story = live.remember_story("Mira", LINE, dialogue=True)
            with self.assertRaisesRegex(RuntimeError, "Could not repeat"):
                live.repeat_story(speech)
            self.assertFalse(story.repeated)
            live.commands.put(("say", LINE, "af_heart"))
            live.handle_commands(speech, [])
            self.assertFalse(live.events)
            self.assertFalse(speech.player.clips)

    def test_device_callback_has_no_join_gap(self):
        player = Mock()
        player._output_index.return_value = 7
        player._ladder.side_effect = lambda a, rate: [("auto", lambda: (a, rate), "settings")]
        device = Mock(CallbackStop=StopIteration)
        with patch.dict(sys.modules, sounddevice=device):
            pcm = RealtimeOutput(player, BLOCK, True)
        self.assertEqual(device.OutputStream.call_args.kwargs["device"], 7)
        self.assertEqual(device.OutputStream.call_args.kwargs["extra_settings"], "settings")
        render = Mock()
        render.take.return_value = ([-BLOCK, BLOCK[:100]], True)
        pcm.feed(render)
        size = len(BLOCK)
        out = np.empty((size * 2 + 100, 1), dtype="float32")
        with self.assertRaises(StopIteration):
            pcm._fill(out, len(out), None, SimpleNamespace(output_underflow=False))
        np.testing.assert_array_equal(out[:, 0], np.concatenate([BLOCK, -BLOCK, BLOCK[:100]]))
        np.testing.assert_array_equal(pcm.recorded[0], out[:, 0])
        pcm.finished.set()
        self.assertTrue(pcm.feed(render))
        self.assertEqual(pcm.starved, 0)
        pcm.close()
        device.OutputStream.return_value.abort.assert_not_called()

    def test_realtime_output_initializes_com_on_windows(self):
        from contextlib import contextmanager
        calls = []

        @contextmanager
        def fake_com():
            calls.append("enter")
            try:
                yield
            finally:
                calls.append("exit")

        player = Mock()
        player._output_index.return_value = 7
        player._ladder.side_effect = lambda a, rate: [("auto", lambda: (a, rate), "settings")]
        device = Mock(CallbackStop=StopIteration)
        with patch("sys.platform", "win32"), \
                patch("hv_platform.win32.com_scope", fake_com), \
                patch.dict(sys.modules, sounddevice=device):
            pcm = RealtimeOutput(player, BLOCK, False)
            self.assertEqual(calls, ["enter", "exit"])
            pcm.close()
            self.assertEqual(calls, ["enter", "exit", "enter", "exit"])


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]])
