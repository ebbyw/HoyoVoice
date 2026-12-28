"""Run via .venv Python. The live reader is real, devices and voices are simulated."""
import json
import os
from pathlib import Path
import sys
import tempfile
from threading import Event
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    with tempfile.TemporaryDirectory() as folder, patch.dict(
            os.environ, HOYOVOICE_STATE_DIR=folder, HOYOVOICE_DIALOGUE="qwen"), \
            patch("voice_lab.qwen.setup_hint", return_value=""), \
            patch("voice_lab.qwen.start_realtime", return_value=False):
        import live
        from voice_lab.benchmark import scene
        from voice_lab.direction import CUES
        from test_dialogue_stream import make_reader, Engine
        from test_cast_playback import conversation, dialogue, run_frames
        from test_dashboard_privacy import client_for
        from test_webui_log import make_shared

        engine = Engine()
        engine.release.set()
        speech = make_reader(engine)
        assert speech.qwen
        speech.qwen.cached = Mock(return_value=np.full(26000, .2, dtype="float32"))
        scene(speech.qwen, Path(folder))
        assert (Path(folder) / "scene.wav").stat().st_size > 1000
        pair = speech.qwen.cached.call_args_list
        assert [c.args[1] for c in pair] == [
            "Ono_Anna", "Vivian", "Ono_Anna", "Vivian", "Vivian"]
        assert "Still impressed" in pair[3].args[2]
        assert "Slightly concerned" in pair[4].args[2]
        assert not speech.qwen.continuity.recent
        speech.qwen.cached.reset_mock()
        # Test TTS and game dialogue go through the same mapping and cache.
        with patch.object(speech, "play"):
            speech.say("Look out!", "af_heart")
        speech.qwen.cached.assert_called_once_with("Look out!", "Serena", CUES["urgent"])
        speech.qwen.cached.reset_mock()
        stream = live.DialogueRender()
        stream.run(speech, "Look out! The bridge is falling.", "af_heart", 1.1, True)
        clips, done = stream.take()
        assert done and len(clips) == 2 and stream.speed == 1.
        assert stream.actor == "Serena" and not stream.mixed
        assert all(c.args[2] == CUES["urgent"] for c in speech.qwen.cached.call_args_list)
        assert not engine.calls
        # No Qwen for HUD, mixed packs without mappings or cancelled lines.
        speech.synth("Menu", "af_heart")
        speech.synth("My custom voice.", "cu_test", dialogue=True)
        assert len(engine.calls) == 2
        stream.cancelled.set()
        speech.synth("Skip me.", "af_heart", stream=stream, dialogue=True)
        assert speech.qwen.cached.call_count == 2
        with patch.dict(live.VOICES["settings"], qwen_voices={"cu_test": "Vivian"}):
            speech.synth("Remapped.", "cu_test", dialogue=True)
        assert speech.qwen.cached.call_args.args[1] == "Vivian"
        # A voice pinned to Kokoro never reaches the Qwen worker.
        with patch.dict(live.VOICES["settings"], qwen_voices={"af_heart": "kokoro"}):
            before = speech.qwen.cached.call_count, len(engine.calls)
            speech.synth("Pinned.", "af_heart", dialogue=True)
            assert (speech.qwen.cached.call_count, len(engine.calls)) == (
                before[0], before[1] + 1)
            assert live.qwen_actor(speech, "af_heart") is None
        # Nine presets carry 53 stock voices. A fixed shade keeps any two of
        # them apart: Qwen renders the bare preset and the clip is moved.
        from voice_lab.qwen import SHADES
        cast = [live.qwen_cast(v) for v in live.VOICE_CATALOG]
        assert all(actor for actor, _ in cast) and len(set(cast)) == len(cast)
        assert live.qwen_cast("af_heart") == ("Serena", "")
        actor, shade = live.qwen_cast("af_bella")
        assert actor == "Serena" and shade
        assert live.qwen_cast("cu_test") == (None, "")
        t = np.arange(26000) / 24000
        voiced = (.2 * np.sin(2 * np.pi * 200 * t) + .1 * np.sin(2 * np.pi * 400 * t))
        speech.qwen.cached = Mock(return_value=voiced.astype("float32"))

        def pitch(voice):
            audio, speed, _ = speech.synth("A steady line.", voice, dialogue=True)
            assert speed == 1. and speech.qwen.cached.call_args.args[1] == "Serena"
            spectrum = np.abs(np.fft.rfft(audio * np.hanning(len(audio))))
            return np.fft.rfftfreq(len(audio), 1 / 24000)[spectrum.argmax()]

        assert abs(pitch("af_heart") - 200) < 2
        assert abs(pitch("af_bella") / 200 - 2 ** (SHADES[shade][0] / 12)) < .02
        # The label names the shade wherever the preset was named before.
        assert live.qwen_actor(speech, "af_bella") == f"Serena · {shade}"
        stream = live.DialogueRender()
        stream.run(speech, "Look out! The bridge is falling.", "af_bella", 1.1, True)
        stream.take()
        assert stream.actor == f"Serena · {shade}" and not stream.mixed
        with patch.dict(live.VOICES["settings"], qwen_voices={"af_bella": "Ryan deep"}):
            assert live.qwen_cast("af_bella") == ("Ryan", "deep")
            speech.synth("Recast.", "af_bella", dialogue=True)
            assert speech.qwen.cached.call_args.args[1] == "Ryan"
        # Every stock voice ships a voice print. Once the worker has loaded
        # them, a voice speaks as itself: no borrowed preset and no shade.
        from voice_lab.qwen_worker import voice_prints
        prints = voice_prints()
        assert set(prints) == set(live.VOICE_CATALOG)
        assert all(v.shape == (2048,) and np.isfinite(v).all() for v in prints.values())
        assert len({v.tobytes() for v in prints.values()}) == len(prints)
        speech.qwen.voices = frozenset({"af_bella"})
        assert live.qwen_cast("af_bella", speech.qwen) == ("af_bella", "")
        assert live.qwen_cast("af_heart", speech.qwen) == ("Serena", "")
        audio, _, _ = speech.synth("A steady line.", "af_bella", dialogue=True)
        assert speech.qwen.cached.call_args.args[1] == "af_bella"
        spectrum = np.abs(np.fft.rfft(audio * np.hanning(len(audio))))
        assert abs(np.fft.rfftfreq(len(audio), 1 / 24000)[spectrum.argmax()] - 200) < 2
        assert live.qwen_actor(speech, "af_bella") == "af_bella"
        speech.qwen.cached = Mock(return_value=np.full(26000, .2, dtype="float32"))
        shared = make_shared(Path(folder) / "live.log")
        shared.update(speech=speech, commands=live.commands, events=live.events)
        named = client_for(shared).get("/api/state").get_json()["qwen_voices"]
        assert (named["af_bella"], named["af_heart"]) == ("af_bella", "Serena")
        speech.qwen.voices = frozenset()
        client = client_for(shared)
        page = client.get("/").data
        assert b"Dialogue engine" in page and b"Combine sentences" in page
        response = client.get("/api/state").get_json()
        assert response["dialogue_engine"] == "qwen" and response["can_switch_engine"]
        assert response["combine_sentences"] is False
        assert response["qwen_voices"]["af_heart"] == "Serena"
        assert response["qwen_voices"]["af_bella"] == f"Serena · {shade}"
        assert response["qwen_status"].startswith("Qwen3-TTS")
        # The log names the Qwen preset only for mapped voices speaking dialogue.
        assert live.qwen_actor(speech, "af_heart") == "Serena"
        assert live.qwen_actor(speech, "af_heart", False) is None
        assert live.qwen_actor(speech, "cu_test") is None
        live.add_event("test", "spoken", None, "Qwen.", "af_heart",
                       actor=live.qwen_actor(speech, "af_heart"))
        live.add_event("item", "spoken", None, "Kokoro.", "af_heart")
        assert [(e["voice"], e["actor"]) for e in list(live.events)[-2:]] == [
            ("af_heart", "Serena"), ("af_heart", None)]
        report = client.get("/log.txt").get_data(as_text=True)
        assert "Serena (qw)" in report and "af_heart (ko)" in report
        # The Casting picker pins or remaps one Kokoro voice through the reader queue.
        shared["voices"]["settings"] = live.VOICES["settings"]
        assert b"Qwen voice" in client.get("/").data
        assert response["qwen_presets"][0] == "Serena"
        assert response["qwen_auto"]["af_heart"] == "Serena"

        def pick(voice, actor):
            status = client.post("/api/qwen-voice",
                                 json={"voice": voice, "actor": actor}).status_code
            live.handle_commands(speech, [])
            return status, client.get("/api/state").get_json()

        status, state = pick("af_heart", "kokoro")
        assert status == 200 and state["qwen_overrides"] == {"af_heart": "kokoro"}
        assert state["qwen_voices"]["af_heart"] is None
        assert live.qwen_actor(speech, "af_heart") is None
        assert pick("af_heart", "Vivian")[1]["qwen_voices"]["af_heart"] == "Vivian"
        status, state = pick("af_heart", "")
        assert state["qwen_overrides"] == {} and state["qwen_voices"]["af_heart"] == "Serena"
        # An emptied map is still written, or the saved pin would come back.
        saved = json.loads(live.VOICES_PATH.read_text(encoding="utf-8"))
        assert saved["settings"]["qwen_voices"] == {}
        assert pick("af_heart", "Nobody")[0] == 400
        # "Auto" names what the voice gets: its own Qwen copy once the worker
        # has its print, a preset and shade until then. A preset and shade
        # typed into voices.json shows as picked; a misspelled one does not.
        assert state["qwen_auto"]["af_bella"] == f"Serena · {shade}"
        speech.qwen.voices = frozenset({"af_bella"})
        with patch.dict(live.VOICES["settings"],
                        qwen_voices={"af_bella": "Ryan deep", "af_sky": "Ryan nope"}):
            state = client.get("/api/state").get_json()
        assert state["qwen_auto"]["af_bella"] == "af_bella"
        assert state["qwen_voices"]["af_bella"] == "Ryan · deep"
        assert state["qwen_overrides"] == {"af_bella": "Ryan deep"}
        speech.qwen.voices = frozenset()
        assert pick("not_a_voice", "kokoro")[0] == 400
        assert live.VOICES["settings"]["qwen_voices"] == {}
        old = speech.qwen
        old.cached.side_effect = RuntimeError("CUDA out of memory: private details")
        speech.synth("Fallback.", "af_heart", dialogue=True)
        assert live.qwen_actor(speech, "af_heart") is None
        state = client.get("/api/state").get_json()
        assert state["dialogue_engine"] == "fallback" and not state["qwen_voices"]
        assert "GPU memory" in state["qwen_status"] and "private" not in state["qwen_status"]

        # Dispatch through the same reader queue as the live dashboard.
        enqueue = live.commands.put

        def dispatch(cmd):
            enqueue(cmd)
            live.handle_commands(speech, [])

        def switch(name):
            return client.post("/api/dialogue-engine", json={"engine": name}).status_code

        def combine(enabled):
            return client.post("/api/qwen-combine", json={"enabled": enabled}).status_code

        started, release = Event(), Event()

        def warm(*args):
            started.set()
            assert release.wait(3)
            return np.full(8000, .1, dtype="float32")

        with patch.object(live.commands, "put", dispatch), \
                patch("voice_lab.qwen.Qwen._request", side_effect=warm):
            assert switch("bad") == 400
            assert combine("false") == 400 and combine(1) == 400
            assert combine(True) == 409  # worker has failed
            assert switch("qwen") == 200 and old.closed and started.wait(3)
            assert client.get("/api/state").get_json()["dialogue_engine"] == "loading"
            release.set()
            worker = speech.qwen
            with worker.lock:
                assert worker.ready
            assert client.get("/api/state").get_json()["dialogue_engine"] == "qwen"
            with patch.dict(os.environ, HOYOVOICE_BACKEND="replay"):
                assert combine(True) == 409
            assert combine(True) == 200
            assert client.get("/api/state").get_json()["combine_sentences"] is True
            assert speech.qwen is worker
            speech.player.playing = True
            assert switch("kokoro") == 409 and speech.qwen is worker
            speech.player.playing = False
            assert switch("kokoro") == 200 and worker.closed and speech.qwen is None
            assert combine(True) == 409
            with patch("voice_lab.qwen.setup_hint", return_value="Run setup."):
                assert switch("qwen") == 409
                state = client.get("/api/state").get_json()
                assert state["dialogue_engine"] == "kokoro" and state["setup_hint"]
                assert not state["qwen_voices"] and state["events"][-2]["actor"] == "Serena"
            with patch.dict(os.environ, HOYOVOICE_BACKEND="replay"):
                assert switch("qwen") == 409
                assert not client.get("/api/state").get_json()["can_switch_engine"]

        # Test TTS, live playback and saved log labels use the same policy.
        speech = make_reader(engine)
        worker = speech.qwen
        worker.cached = Mock(return_value=np.full(26000, .2, dtype="float32"))
        client = client_for(dict(shared, speech=speech))
        line = "Look out! The bridge is falling."
        with patch.object(live.commands, "put", dispatch), patch.object(speech, "play"):
            for enabled in (False, True, False):
                assert combine(enabled) == 200
                worker.cached.reset_mock()
                assert client.post("/api/say", json={"voice": "af_heart", "text": line}).status_code == 200
                expected = [line] if enabled else ["Look out!", "The bridge is falling."]
                assert [c.args[0] for c in worker.cached.call_args_list] == expected
                assert all(c.args[1:] == ("Serena", CUES["urgent"]) for c in worker.cached.call_args_list)
            assert not worker.continuity.recent
            modes = [e["sentence_mode"] for e in client.get("/api/state").get_json()["events"][-3:]]
            assert modes == ["split", "combined", "split"]
            report = client.get("/log.txt").get_data(as_text=True)
            assert "[combined]" in report and "[split]" in report
            assert combine(True) == 200

        engine.calls.clear()
        worker.cached.reset_mock()
        with patch.dict(live.VOICES["settings"], qwen_voices={"af_heart": "kokoro"}):
            speech.synth(line, "af_heart", dialogue=True)
        speech.synth(line, "af_heart")
        assert len(engine.calls) == 4 and not worker.cached.called
        stream = live.DialogueRender()
        stream.cancelled.set()
        speech.synth(line, "af_heart", stream=stream, dialogue=True)
        assert not worker.cached.called
        long_line = "Wait! " + "The river is rising. " * 11
        stream = live.DialogueRender()
        stream.run(speech, long_line, "af_heart", 1., True)
        assert len(stream.take()[0]) == 12
        worker.cached.reset_mock()
        speech._effects["bell.wav"] = np.ones(250, dtype="float32")
        with patch.dict(live.VOICES["settings"], sound_effects={"bell": "bell.wav"}):
            speech.synth("Wait! *bell* Let's go.", "af_heart", dialogue=True)
            assert [c.args[0] for c in worker.cached.call_args_list] == ["Wait!", "Let's go."]
        worker.cached.side_effect = OSError("lost GPU")
        engine.calls.clear()
        speech.synth(line, "af_heart", dialogue=True)
        assert [c[0] for c in engine.calls] == ["Look out!", "The bridge is falling."]

        # The first sentence briefly stabilizes before OCR sees the rest.
        # Never play or remember the opening twice, even with a VO veto.
        opening = "The harbor is quiet."
        whole = opening + " Where did everyone go?"
        for voiced in (False, True):
            speech = make_reader(engine)
            speech.combine_sentences = True
            speech.qwen.cached = Mock(return_value=np.full(26000, .2, dtype="float32"))
            text = ["The harbor", opening, opening, opening + " Whe", opening + " Where did",
                    opening + " Where did everyone"] + [whole] * 4
            with conversation([(dialogue(t), True, None) for t in text]), \
                    patch.object(live, "Speech", return_value=speech), \
                    patch.object(speech, "warm_qwen"), \
                    patch.object(live, "speculate_synth", return_value=True), \
                    patch.object(live, "is_voiced", return_value=voiced):
                run_frames()
                assert [c.args[0] for c in speech.qwen.cached.call_args_list] == [whole]
                assert len(speech.player.clips) == len(speech.qwen.continuity.recent) == int(not voiced)
                if not voiced:
                    assert live.events[-1]["sentence_mode"] == "combined"
                    assert len(speech.player.clips[0]) == 26000
                    live.repeat_story(speech)
                    assert speech.qwen.cached.call_args.args[0] == whole
                    assert len(speech.qwen.continuity.recent) == 1

        # Replace a short, buffered opening on failure. If already streamed,
        # report that both engines contributed to the line.
        for samples, expected in ((6000, 2), (26000, 1)):
            speech = make_reader(engine)
            engine.calls.clear()
            speech.qwen.cached = Mock(side_effect=[
                np.full(samples, .1, dtype="float32"), OSError("lost GPU")])
            stream = live.DialogueRender()
            stream.run(speech, "Look out! The bridge is falling.", "af_heart", 1., True)
            clips, done = stream.take()
            assert done and clips and not stream.error
            assert len(engine.calls) == expected
            if samples == 26000:
                assert stream.actor == "Serena" and stream.mixed
            else:
                assert live.qwen_actor(speech, "af_heart") is None

        for voiced in (False, True):
            speech = make_reader(engine)
            speech.qwen.cached = Mock(return_value=np.full(26000, .1, dtype="float32"))
            rows = [(dialogue("What happened?"), True, None)] * 3
            with conversation(rows), patch.object(live, "Speech", return_value=speech), \
                    patch.object(speech, "warm_qwen"), \
                    patch.object(live, "is_voiced", return_value=voiced):
                run_frames()
                assert len(speech.player.clips) == (0 if voiced else 1)
                assert len(speech.qwen.continuity.recent) == (0 if voiced else 1)
                if not voiced:
                    assert speech.qwen.cached.call_args.args[1] == "Serena"

        # Same preset, different characters. The speculative render that
        # loses the VO check must not consume the first speaker's cue.
        speech = make_reader(engine)
        speech.qwen.cached = Mock(return_value=np.full(26000, .1, dtype="float32"))
        turns = [("Mira", "Wow, the lanterns are beautiful!"),
                 ("Mira", "I can't see the bridge."),
                 ("Nell", "The boats are here."),
                 ("Mira", "It took me all day…"),
                 ("Mira", "The gate is open.")]

        def frames():
            for index, (name, text) in enumerate(turns):
                gate.return_value = index == 1
                yield from [(dialogue(text, name), True, None)] * 3

        with conversation(frames()), patch.object(live, "Speech", return_value=speech), \
                patch.object(speech, "warm_qwen"), \
                patch.object(live, "speculate_synth", return_value=True), \
                patch.object(live, "is_voiced") as gate:
            run_frames()
            assert len(speech.player.clips) == 4
            notes = {c.args[0]: c.args[2] for c in speech.qwen.cached.call_args_list}
            assert "impressed" not in notes[turns[2][1]]
            assert "Still impressed" in notes[turns[3][1]]
            assert "impressed" not in notes[turns[4][1]]
            history = list(speech.qwen.continuity.recent)
            assert len(history) == 3
            live.repeat_story(speech)
            assert list(speech.qwen.continuity.recent) == history
            live.set_observing(speech, False)
            assert not speech.qwen.continuity.recent

        # The player's reply belongs to the scene. One or two options take
        # the Qwen voice of the player's saved voice, in the read and in
        # Repeat. A voice kept on Kokoro still reads its own replies.
        reply = ["Any sign of the missing cart?", "Maybe it rolled away."]
        take = " … ".join(reply)  # one take, the ellipsis is the beat between them
        for pinned in (False, True):
            speech = make_reader(engine)
            speech.qwen.cached = Mock(return_value=np.full(26000, .1, dtype="float32"))
            engine.calls.clear()

            def frames():
                for index in range(8):
                    if index == 4:  # the line under the reply has finished
                        speech.player.playing = False
                    yield dialogue("What happened?", choices=True), True, None

            with conversation(frames()), patch.object(live, "Speech", return_value=speech), \
                    patch.object(speech, "warm_qwen"), \
                    patch.object(live, "is_voiced", return_value=False), \
                    patch.dict(live.VOICES["settings"],
                               qwen_voices={"af_heart": "kokoro"} if pinned else {}):
                run_frames()
                assert [e["action"] for e in live.events] == ["spoken", "choice (read)"]
                assert len(speech.player.clips) == 2
                said = [c.args[0] for c in speech.qwen.cached.call_args_list]
                if pinned:
                    assert not said and [c[0] for c in engine.calls][1:] == [take]
                    assert live.events[-1]["actor"] is None
                    continue
                assert said == ["What happened?", take] and not engine.calls
                assert live.events[-1]["actor"] == "Serena"
                speech.qwen.closed = False  # main() closed the worker on exit
                live.repeat_story(speech)
                assert speech.qwen.cached.call_args.args[:2] == (take, "Serena")
                assert speech.qwen.cached.call_count == 3 and not engine.calls
                assert live.events[-1]["actor"] == "Serena"

        # Full-screen narration, lore cards and loading tips are the scene's
        # narrator. Each takes the Qwen voice of the narrator's saved voice,
        # in the read, the log and Repeat. A narrator kept on Kokoro still
        # reads them on Kokoro.
        from test_hsr_choice_speaker import PROMPT, block
        told = "The harbor fell silent as the last ferry left the pier."
        beast = "A gigantic beast that surfaced on the day the last ferry left."
        lamps = "Sailors say the lamps along the pier never go out in a storm."
        cards = {
            "narration": ([block(told, .30, .50, w=.40, h=.03), PROMPT[-1]], told),
            "lore card": ([block("The Harbor Colossus", .40, .60, w=.20, h=.035),
                           block(beast, .25, .50, w=.50, h=.03)],
                          "The Harbor Colossus. " + beast),
            "loading screen": ([block("OSPROD_D0000000_A0000000_L0000000 UID:000000000",
                                      .02, .015, w=.30, h=.02),
                                block("The Harbor Lights", .42, .25, w=.16, h=.03),
                                block(lamps, .28, .18, w=.44, h=.03)],
                               "The Harbor Lights " + lamps),
        }
        for kind, (card, told) in cards.items():
            for pinned in (False, True):
                speech = make_reader(engine)
                speech.combine_sentences = True  # one take, so the count is exact
                speech.qwen.cached = Mock(return_value=np.full(26000, .1, dtype="float32"))
                engine.calls.clear()
                with conversation([(card, True, None)] * 5), \
                        patch.object(live, "Speech", return_value=speech), \
                        patch.object(speech, "warm_qwen"), \
                        patch.object(live, "is_voiced", return_value=False), \
                        patch.dict(live.VOICES["settings"],
                                   qwen_voices={"bm_george": "kokoro"} if pinned else {}):
                    run_frames()
                    assert [e["action"] for e in live.events] == [kind], (kind, live.events)
                    assert len(speech.player.clips) == 1
                    if pinned:
                        assert not speech.qwen.cached.called
                        assert engine.calls and all(c[1] == "bm_george" for c in engine.calls)
                        assert live.events[-1]["actor"] is None
                        continue
                    actor = live.qwen_cast("bm_george")[0]
                    assert actor and not engine.calls, kind
                    assert [c.args[:2] for c in speech.qwen.cached.call_args_list] == [
                        (told, actor)], kind
                    assert live.events[-1]["actor"] == live.qwen_actor(speech, "bm_george")
                    speech.qwen.closed = False  # main() closed the worker on exit
                    live.repeat_story(speech)
                    assert speech.qwen.cached.call_count == 2 and not engine.calls
                    assert live.events[-1]["actor"] == live.qwen_actor(speech, "bm_george")

        # A floating host bubble is its speaker talking, so it takes that
        # voice's Qwen voice. It is not a dialogue-box line: Repeat says it
        # as the first read did, without the speaker's name in front.
        bubble = "Welcome back to the harbor office, traveler."
        frame = [block(bubble, .40, .78, w=.30, h=.03),
                 block("Continue", .70, .66, w=.05, h=.02)]
        speech = make_reader(engine)
        speech.qwen.cached = Mock(return_value=np.full(26000, .1, dtype="float32"))
        engine.calls.clear()
        with conversation([(frame, True, None)] * 5, speaker_names=True), \
                patch.object(live, "Speech", return_value=speech), \
                patch.object(speech, "warm_qwen"), \
                patch.object(live, "is_voiced", return_value=False), \
                patch.dict(live.VOICES["settings"], overlay_speaker="Mira"):
            run_frames()
            assert [(e["action"], e["speaker"]) for e in live.events] == [
                ("overlay", "Mira")], live.events
            assert not engine.calls
            assert [c.args[:2] for c in speech.qwen.cached.call_args_list] == [
                (bubble, "Serena")]
            assert live.events[-1]["actor"] == "Serena"
            speech.qwen.closed = False  # main() closed the worker on exit
            live.repeat_story(speech)
            assert [c.args[:2] for c in speech.qwen.cached.call_args_list] == [
                (bubble, "Serena")] * 2 and not engine.calls
            assert live.events[-1]["actor"] == "Serena"

        # The reader queue: each chat message in its sender's Qwen voice,
        # and a page in the narrator's. The simulated player never finishes
        # a clip, so every frame ends the one that is sounding.
        import time
        from test_cast_playback import reader as capture
        from test_genshin_readable import GENSHIN, article
        from test_hsr_messages import SHOT_2

        def panel(blocks, count=60):
            for _ in range(count):
                speech.player.playing = False
                time.sleep(.005)  # a chunk renders on its own thread
                yield blocks, True, None

        sent = ["Ebby, are who here is over I heard it two necessary?", "Your, been is I old."]
        speech = make_reader(engine)
        speech.qwen.cached = Mock(return_value=np.full(26000, .1, dtype="float32"))
        engine.calls.clear()
        with capture("hsr", panel(SHOT_2)), patch.object(live, "Speech", return_value=speech), \
                patch.object(speech, "warm_qwen"):
            live.VOICES["characters"] = {"Rin Tohsaka": {"voice": "af_heart", "speed": 1.},
                                         "Ebby": {"voice": "af_sarah", "speed": 1.}}
            run_frames()
            assert [(e["action"], e["actor"]) for e in live.events] == [
                ("chat", "Serena"), ("chat", "Vivian")], live.events
            assert [c.args[:2] for c in speech.qwen.cached.call_args_list] == [
                (sent[0], "Serena"), (sent[1], "Vivian")] and not engine.calls
            speech.qwen.closed = False  # main() closed the worker on exit
            live.repeat_story(speech)
            assert speech.qwen.cached.call_args.args[:2] == (sent[1], "Vivian")
            assert speech.qwen.cached.call_count == 3 and not engine.calls

        # A page is cut smaller for Qwen, so each chunk renders inside the
        # one before it. Repeat plays a whole item at once: with Realtime
        # off a page would be silent for half its length, so it stays on
        # Kokoro, while a short item repeats in Qwen (above).
        page = " ".join(GENSHIN.classify_quickread(article()))
        chunks = live.reader_chunks(page, live.QWEN_CHUNK)
        assert len(page) > live.QWEN_COMBINE_LIMIT
        assert len(chunks) > len(live.reader_chunks(page)) > 1
        speech = make_reader(engine)
        speech.qwen.cached = Mock(return_value=np.full(26000, .1, dtype="float32"))
        engine.calls.clear()
        with capture("genshin", panel(article())), \
                patch.object(live, "Speech", return_value=speech), \
                patch.object(speech, "warm_qwen"):
            run_frames()
            narrator = live.qwen_actor(speech, "bm_george")
            assert [(e["action"], e["actor"]) for e in live.events] == [
                ("readable", narrator)], live.events
            assert len(speech.player.clips) == len(chunks) and not engine.calls
            assert {c.args[1] for c in speech.qwen.cached.call_args_list} == {
                live.qwen_cast("bm_george")[0]}
            speech.qwen.closed = False  # main() closed the worker on exit
            rendered = speech.qwen.cached.call_count
            live.repeat_story(speech)
            assert engine.calls and speech.qwen.cached.call_count == rendered
            assert live.events[-1]["actor"] is None

        # Three or more options are a menu, read with no option turned on.
        # Qwen renders a take whole, so
        # the list is one take per option and plays as each is ready: the
        # first word waits for one option, never for the whole list.
        assert live.choice_take(reply) and live.choice_take(reply[:1])
        assert not live.choice_take(reply + ["Leave."])
        menu = ["Leave it for now.", *reply]  # top to bottom on screen
        for numbered in (False, True):
            with patch.object(live, "accessibility_on", lambda key: numbered):
                parts = live.choice_parts(menu)
                assert len(parts) == 3 and parts[-1].endswith(menu[-1])
                assert parts[0].startswith("3 choices. Option 1, " if numbered else menu[0])
                assert " … ".join(parts) == live.choice_synthesis_text(menu)

        def wait_for(count):
            deadline = time.monotonic() + 2
            while speech.qwen.cached.call_count < count and time.monotonic() < deadline:
                time.sleep(.005)
            return speech.qwen.cached.call_count

        for pinned in (False, True):
            speech = make_reader(engine)
            speech.qwen.cached = Mock(return_value=np.full(26000, .1, dtype="float32"))
            engine.calls.clear()
            prompt = dialogue("What happened?", choices=True) + [
                block(menu[0], .711, .485, w=.12, h=.029)]

            def frames():
                for index in range(40):
                    if index == 4:  # the line under the list has finished
                        speech.player.playing = False
                    time.sleep(.005)  # the options render on their own thread
                    yield prompt, True, None

            with conversation(frames()), \
                    patch.object(live, "Speech", return_value=speech), \
                    patch.object(speech, "warm_qwen"), \
                    patch.object(live, "is_voiced", return_value=False), \
                    patch.dict(live.VOICES["settings"],
                               qwen_voices={"af_heart": "kokoro"} if pinned else {}):
                run_frames()
                assert [e["action"] for e in live.events] == ["spoken", "choice (read)"]
                assert live.events[-1]["text"] == " … ".join(menu)
                said = [c.args[0] for c in speech.qwen.cached.call_args_list]
                if pinned:
                    assert not said and engine.calls[-1][0].endswith(menu[-1])
                    assert live.events[-1]["actor"] is None
                    continue
                assert said == ["What happened?", *menu] and not engine.calls, said
                assert live.events[-1]["actor"] == "Serena"
                # Only the first option has played. The player takes the
                # rest in order as they arrive.
                assert len(speech.player.clips) == 2
                speech.qwen.closed = False  # main() closed the worker on exit
                speech.qwen.cached.reset_mock()
                with patch.object(speech, "play") as play:
                    live.repeat_story(speech)
                    assert wait_for(3) == 3 and not engine.calls
                    assert [c.args[0] for c in speech.qwen.cached.call_args_list] == menu
                    assert play.call_args.kwargs["features"] == ("repeat",)
                assert live.events[-1]["actor"] == "Serena"

        speech = make_reader(engine)
        speech.qwen.cached = Mock(side_effect=OSError("simulated GPU failure"))
        audio, _, _ = speech.synth("Let's go.", "am_onyx", dialogue=True)
        assert len(audio) and engine.calls[-1][1] == "am_onyx" and speech.qwen.failed
        speech.synth("Again.", "am_onyx", dialogue=True)
        assert speech.qwen.cached.call_count == 1
        with patch.dict(os.environ, HOYOVOICE_DIALOGUE="kokoro"):
            assert make_reader(engine).qwen is None
        with patch.dict(os.environ, HOYOVOICE_BACKEND="replay"):
            assert make_reader(engine).qwen is None
    print("ok    Qwen dialogue, casting, cancellation, VO gate, fallback and engine switching")


if __name__ == "__main__":
    main()
