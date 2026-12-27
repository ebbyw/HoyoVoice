"""Run via .venv Python. The live reader is real, devices and voices are simulated."""
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    with tempfile.TemporaryDirectory() as folder, patch.dict(
            os.environ, HOYOVOICE_STATE_DIR=folder, HOYOVOICE_DIALOGUE="qwen"):
        import live
        from voice_lab.benchmark import scene
        from voice_lab.direction import CUES
        from test_dialogue_stream import make_speech, Engine
        from test_cast_playback import conversation, dialogue, run_frames
        from test_dashboard_privacy import client_for
        from test_webui_log import make_shared

        engine = Engine()
        engine.release.set()
        speech = make_speech(engine)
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
        shared = make_shared(Path(folder) / "live.log")
        shared["qwen"] = speech.qwen
        client = client_for(shared)
        response = client.get("/api/state").get_json()
        assert response["qwen_voices"]["af_heart"] == "Serena"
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
        speech.qwen.failed = True
        assert live.qwen_actor(speech, "af_heart") is None
        assert not client.get("/api/state").get_json()["qwen_voices"]
        speech.qwen.close()

        for voiced in (False, True):
            speech = make_speech(engine)
            speech.qwen.cached = Mock(return_value=np.full(26000, .1, dtype="float32"))
            rows = [(dialogue("What happened?"), True, None)] * 3
            with conversation(rows), patch.object(live, "Speech", return_value=speech), \
                    patch.object(live, "is_voiced", return_value=voiced):
                run_frames()
                assert len(speech.player.clips) == (0 if voiced else 1)
                assert len(speech.qwen.continuity.recent) == (0 if voiced else 1)
                if not voiced:
                    assert speech.qwen.cached.call_args.args[1] == "Serena"

        # Same preset, different characters. The speculative render that
        # loses the VO check must not consume the first speaker's cue.
        speech = make_speech(engine)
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

        speech = make_speech(engine)
        speech.qwen.cached = Mock(side_effect=OSError("simulated GPU failure"))
        audio, _, _ = speech.synth("Let's go.", "am_onyx", dialogue=True)
        assert len(audio) and engine.calls[-1][1] == "am_onyx" and speech.qwen.failed
        speech.synth("Again.", "am_onyx", dialogue=True)
        assert speech.qwen.cached.call_count == 1
        with patch.dict(os.environ, HOYOVOICE_DIALOGUE=""):
            assert make_speech(engine).qwen is None
        with patch.dict(os.environ, HOYOVOICE_BACKEND="replay"):
            assert make_speech(engine).qwen is None
    print("ok    Qwen dialogue, casting, cancellation, VO gate, fallback and opt-in")


if __name__ == "__main__":
    main()
