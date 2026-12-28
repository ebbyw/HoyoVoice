"""Run via .venv Python. The live reader is real, devices and voices are simulated."""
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
            patch("voice_lab.qwen.setup_hint", return_value=""):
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
        assert b"Dialogue engine" in client.get("/").data
        response = client.get("/api/state").get_json()
        assert response["dialogue_engine"] == "qwen" and response["can_switch_engine"]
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

        started, release = Event(), Event()

        def warm(*args):
            started.set()
            assert release.wait(3)
            return np.full(8000, .1, dtype="float32")

        with patch.object(live.commands, "put", dispatch), \
                patch("voice_lab.qwen.Qwen._request", side_effect=warm):
            assert switch("bad") == 400
            assert switch("qwen") == 200 and old.closed and started.wait(3)
            assert client.get("/api/state").get_json()["dialogue_engine"] == "loading"
            release.set()
            worker = speech.qwen
            with worker.lock:
                assert worker.ready
            assert client.get("/api/state").get_json()["dialogue_engine"] == "qwen"
            speech.player.playing = True
            assert switch("kokoro") == 409 and speech.qwen is worker
            speech.player.playing = False
            assert switch("kokoro") == 200 and worker.closed and speech.qwen is None
            with patch("voice_lab.qwen.setup_hint", return_value="Run setup."):
                assert switch("qwen") == 409
                state = client.get("/api/state").get_json()
                assert state["dialogue_engine"] == "kokoro" and state["setup_hint"]
                assert not state["qwen_voices"] and state["events"][-2]["actor"] == "Serena"
            with patch.dict(os.environ, HOYOVOICE_BACKEND="replay"):
                assert switch("qwen") == 409
                assert not client.get("/api/state").get_json()["can_switch_engine"]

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
