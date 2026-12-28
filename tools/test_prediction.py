"""Run the reader against synthetic OCR boxes. No game data or GPU required."""
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from test_realtime import BLOCK, reader
from test_dialogue_stream import Engine, make_reader
from test_cast_playback import conversation, dialogue, run_frames
from test_dashboard_privacy import client_for
from test_webui_log import make_shared
from textmap import TextMap
import live

OPENING = "The lighthouse is still dark."
LINE = OPENING + " Meet me at pier seven."
ALT = OPENING + " Meet me at pier six."


class PredictionTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, HOYOVOICE_BACKEND="")
        env.start()
        self.addCleanup(env.stop)

    def test_second_observation_rechecks_pixels_outside_old_boxes(self):
        gate, ocr = Mock(), Mock()
        gate.unchanged.side_effect = lambda *args, force: not force
        ocr.recognize.return_value = dialogue(ALT)
        with (patch.object(live, "gate", gate),
              patch.object(live, "latest_ocr", {"text_blocks": [], "blocks": dialogue(LINE)}),
              patch.dict(live.anchor_state, enabled=False, crop_run=0)):
            blocks, fresh, _ = live.read_frame(ocr, confirm_prediction=True)
            self.assertTrue(fresh)
            self.assertEqual(blocks, dialogue(ALT))

    def test_only_unique_whole_lines_including_cached_maps(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "lines.txt"
            path.write_text(LINE + "\n" + ALT, encoding="utf-8")
            for tm in (TextMap.load(path), TextMap.load(path)):
                self.assertIsNone(tm.unique_completion(OPENING))
                self.assertEqual(tm.unique_completion(LINE[:-2]), LINE)
                self.assertIsNone(tm.unique_completion("The lighthouse"))
            self.assertEqual(TextMap([LINE]).unique_completion(OPENING), LINE)
            self.assertIsNone(TextMap([OPENING, LINE]).unique_completion(OPENING))

    def scene(self, final=LINE, *, first=OPENING, name="Mira", lines=(LINE,),
              enabled=True, voiced=False, count=4, fail=False, pause=2):
        speech = reader()
        speech.qwen.ready = True
        speech.prediction.enabled = enabled
        tm = TextMap(lines)

        def frames():
            # Blank frame starts the background map load.
            yield [], True, None
            for _ in range(pause):
                yield dialogue(first), True, None
            self.assertFalse(speech.player.clips)
            self.assertFalse(speech.qwen.continuity.recent)
            for _ in range(count):
                yield dialogue(final, name), True, None

        def generate(text, actor, note, *, stream):
            if fail and speech.qwen.synth.call_count == 1:
                return None
            audio = BLOCK * speech.qwen.synth.call_count
            if stream:
                stream.publish_pcm(audio, actor)
            return audio

        speech.qwen.synth = Mock(side_effect=generate)
        with conversation(frames()), patch.object(live, "Speech", return_value=speech), \
                patch.object(live.TextMap, "load", return_value=tm), \
                patch.object(speech, "warm_qwen"), patch.object(live, "speculate_synth", return_value=True), \
                patch.object(live, "is_voiced", return_value=voiced):
            live.VOICES["settings"]["textmap"] = {"hsr": "fixture"}
            run_frames()
            if speech.prediction.used:
                self.assertTrue(any(c.kwargs.get("confirm_prediction")
                                    for c in live.read_frame.call_args_list))
            self.assertNotIn(OPENING, [e.get("text") for e in live.events])
        return speech

    def test_match_reuses_one_take_after_two_full_observations(self):
        speech = self.scene(pause=4, count=2)
        self.assertEqual(speech.prediction.used, 1)
        self.assertEqual(speech.qwen.synth.call_count, 1)
        self.assertEqual(speech.qwen.synth.call_args.args[0], LINE)
        self.assertEqual(len(speech.player.clips), 1)
        self.assertEqual(len(speech.qwen.continuity.recent), 1)

    def test_no_play_after_one_glimpse(self):
        speech = self.scene(count=1)
        self.assertEqual(speech.prediction.discarded, 1)
        self.assertFalse(speech.player.clips)

    def test_wrong_ending_discards_even_if_snap_would_restore_it(self):
        expected = OPENING + " Wait for the message at gate 17."
        actual = expected.replace("17", "18")
        with patch.object(TextMap, "snap", return_value=expected):
            speech = self.scene(actual, lines=[expected])
        calls = speech.qwen.synth.call_args_list
        self.assertEqual([c.args[0] for c in calls], [expected, actual])
        self.assertTrue(calls[0].kwargs["stream"].cancelled.is_set())
        self.assertEqual(len(speech.player.clips), 1)
        self.assertAlmostEqual(float(speech.player.clips[0].max()), float(2 * BLOCK.max()), places=3)
        self.assertEqual(len(speech.qwen.continuity.recent), 1)

    def test_speaker_change_invalidates_same_actor(self):
        speech = self.scene(name="Nell")
        self.assertEqual(speech.prediction.discarded, 1)
        self.assertEqual(speech.qwen.synth.call_count, 2)
        self.assertEqual(speech.qwen.continuity.recent[0][0], "Nell")

    def test_voiced_gate_and_disabled(self):
        speech = self.scene(voiced=True)
        self.assertEqual(speech.prediction.discarded, 1)
        self.assertFalse(speech.player.clips)
        self.assertFalse(speech.qwen.continuity.recent)
        speech = self.scene(enabled=False, count=2)
        self.assertEqual(speech.prediction.prepared, 0)
        self.assertFalse(speech.player.clips)

    def test_empty_prediction_retries_confirmed_read(self):
        speech = self.scene(fail=True)
        self.assertEqual(speech.qwen.synth.call_count, 2)
        self.assertEqual(len(speech.player.clips), 1)
        self.assertEqual(speech.prediction.used, 0)

    def test_disabled_and_missing_map_use_normal_timing(self):
        for speech in (self.scene(enabled=False), self.scene(lines=())):
            self.assertEqual(speech.prediction.prepared, 0)
            self.assertEqual(speech.prediction.last_mode, "Standard")
            self.assertIsNotNone(speech.prediction.last_ms)
            self.assertEqual(speech.qwen.synth.call_count, 1)

    def test_stop_cancels_worker_and_forgets_text(self):
        speech = reader()
        entered = threading.Event()

        def generate(text, actor, note, *, stream):
            entered.set()
            stream.cancelled.wait(2)
            stream.publish_pcm(BLOCK, actor)

        speech.qwen.synth = Mock(side_effect=generate)
        take = live.Take(speech.qwen, "af_heart", "Serena", LINE, "Natural.")
        prediction = speech.prediction
        prediction.observe("Mira", OPENING, TextMap([LINE]), lambda _: take)
        self.assertTrue(entered.wait(1))
        render = prediction.render
        speech.stop()
        prediction.thread.join(1)
        self.assertFalse(prediction.thread.is_alive())
        self.assertTrue(render.cancelled.is_set())
        self.assertFalse(render.take()[0])
        self.assertIsNone(prediction.take)
        self.assertNotIn(OPENING, str(prediction.status()))

    def test_changed_direction_or_voice_cannot_claim_audio(self):
        speech = reader()
        speech.qwen.synth = Mock(return_value=BLOCK)
        pred = speech.prediction
        take = live.Take(speech.qwen, "af_heart", "Serena", LINE, "Natural.")
        for other in (live.Take(speech.qwen, "af_heart", "Serena", LINE, "Urgent."),
                      live.Take(speech.qwen, "af_sky", "Vivian", LINE, "Natural.")):
            for _ in range(2):
                pred.observe("Mira", LINE, TextMap([LINE]), lambda _: take)
            pred.thread.join(1)
            self.assertEqual(pred.claim("Mira", LINE, other), (None, None))
        self.assertEqual(pred.discarded, 2)

    def test_windows_launch_selects_verified_worker_or_regular_qwen(self):
        with tempfile.TemporaryDirectory() as tmp, patch("sys.platform", "win32"), \
                patch("voice_lab.qwen.HOME", Path(tmp)), \
                patch("voice_lab.qwen.setup_hint", return_value=""), \
                patch.dict(os.environ, HOYOVOICE_DIALOGUE=""):
            worker = Path(tmp) / "rtx/realtime/Scripts/python.exe"
            worker.parent.mkdir(parents=True)
            worker.touch()
            self.assertFalse(make_reader(Engine()).qwen.realtime)
            (worker.parent.parent / "verified").touch()
            speech = make_reader(Engine())
            self.assertTrue(speech.qwen.realtime and speech.prediction.enabled)
            os.environ["HOYOVOICE_DIALOGUE"] = "qwen"
            self.assertTrue(make_reader(Engine()).qwen.realtime)
            os.environ["HOYOVOICE_DIALOGUE"] = "kokoro"
            self.assertIsNone(make_reader(Engine()).qwen)

    def test_dashboard_control(self):
        speech = reader()
        with tempfile.TemporaryDirectory() as folder:
            shared = make_shared(Path(folder) / "live.log")
            shared.update(speech=speech, commands=live.commands)
            client = client_for(shared)
            enqueue = live.commands.put

            def execute(cmd):
                enqueue(cmd)
                live.handle_commands(speech, [])

            def toggle(value):
                return client.post("/api/qwen-predict", json={"enabled": value}).status_code

            with patch.object(live.commands, "put", execute):
                self.assertIn(b"Predict dialogue", client.get("/").data)
                self.assertEqual(toggle("false"), 400)
                self.assertEqual(toggle(False), 200)
                self.assertFalse(client.get("/api/state").get_json()["prediction"]["enabled"])
                self.assertEqual(toggle(True), 200)
                speech.switch_dialogue("kokoro")
                self.assertEqual(toggle(True), 409)


if __name__ == "__main__":
    unittest.main(argv=["test_prediction"])
