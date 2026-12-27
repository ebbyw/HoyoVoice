"""Exercise scheduling and VO decisions with a silent player and real gate."""
import sys
import threading
import time
from collections import deque
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import live
from test_cast_playback import conversation, dialogue, run_frames


def test_warm_up_is_private_and_never_queues():
    speech = live.Speech.__new__(live.Speech)
    speech.tts = Mock()
    speech._synth_lock = threading.Lock()
    before = list(live.stats["synth_ms"]), list(live.events)
    with patch.object(live, "observing", {"on": False}):
        with speech._synth_lock:
            speech.warm_up()
        live.observing["on"] = True
        speech.warm_up()
        speech.tts.synth.assert_not_called()
        live.observing["on"] = False
        speech.warm_up()
        speech.tts.synth.assert_called_once()
        speech.tts.synth.side_effect = RuntimeError("temporary failure")
        speech.warm_up()
        assert not speech._synth_lock.locked()
    assert before == (list(live.stats["synth_ms"]), list(live.events))


def test_schedule_uses_only_this_lines_audio():
    now = time.monotonic()
    audio = deque([(now - 3, 0.), (now - .5, .95)])
    with patch.multiple(live, vad_history=audio, voiced_history={},
                        VOICES={"settings": {}}):
        assert live.speculate_synth("Mira", now - .25)
        assert not live.speculate_synth("Mira", now - 1)
        live.VOICES["always_read"] = ["Mira"]
        assert live.speculate_synth("Mira", now - 1)
        live.VOICES["always_read"] = []
        audio.popleft()  # still warming up, the ordinary gate must wait
        assert live.speculate_synth("Mira", now - 1)
        live.voiced_history["Mira"] = [4, 0]
        assert not live.speculate_synth("Mira", now - .25)


def test_precheck_is_only_a_scheduling_hint():
    rows = [(dialogue("The ferry is back."), True, None)] * 3
    with conversation(rows) as speech, patch.object(live, "is_voiced", return_value=True):
        before = live.stats["synth_saved"]
        run_frames()
        speech.synth.assert_not_called()
        speech.play.assert_not_called()
        assert live.stats["synth_saved"] == before + 1
        assert live.voiced_history["Mira"] == [1, 0]
    # An old sample can roll out of the two-second window. The definitive
    # check must still be able to start a render and play the line once.
    with conversation(rows) as speech, patch.object(
            live, "is_voiced", side_effect=[True, False, False]):
        run_frames()
        speech.synth.assert_called_once()
        speech.play.assert_called_once()
        assert live.voiced_history["Mira"] == [0, 1]


def test_game_speech_during_render_prevents_playback():
    rows = [(dialogue("The ferry is back."), True, None)] * 3
    gate_ran = threading.Event()
    with conversation(rows) as speech:
        def render(text, voice, speed, **kwargs):
            assert gate_ran.wait(2)
            live.vad_history.append((time.monotonic(), .95))
            return text, speed, 0

        def after_gate(*args):
            gate_ran.set()
            return 0., 0., 0.

        live.center_burst = after_gate
        speech.synth.side_effect = render
        run_frames()
        speech.synth.assert_called_once()
        speech.play.assert_not_called()
        assert live.voiced_history["Mira"] == [1, 0]
        assert [e["action"] for e in live.events] == ["skipped (voiced)"]


def test_always_read_still_bypasses_voice_checks():
    rows = [(dialogue("The ferry is back."), True, None)] * 3
    with conversation(rows) as speech, patch.object(live, "is_voiced", return_value=True):
        live.VOICES["always_read"] = ["Mira"]
        run_frames()
        speech.play.assert_called_once()
        assert not live.voiced_history


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
