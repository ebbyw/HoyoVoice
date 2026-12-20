"""Exercise real chat and choice consumption with a silent, headless reader."""
import itertools
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import live
from test_hsr_choice_speaker import CUTSCENE
from test_hsr_messages import SHOT_2


def test_muted_reads():
    with tempfile.TemporaryDirectory() as d:
        state = Path(d)
        config = {"always_voiced": ["Rin Tohsaka", "Ebby", "Trailblazer"],
                  "characters": {"The Herta": {"voice": "af_nova", "speed": 1.1}},
                  "defaults": {"narrator": "bm_george"},
                  "settings": {"late_yield": False, "anchors": False}}
        speech = Mock(playing=False, qr_playing=False, _play_lock=threading.RLock())
        speech.try_synth.return_value = (None, 1, 0)
        ticks = itertools.count(1)
        frame = SimpleNamespace(parent=state, stat=lambda: SimpleNamespace(
            st_mtime=next(ticks)))
        config["settings"]["accessibility"] = {"enabled": True, "number_choices": True}
        # One OCR miss must not repeat the prompt. Two full misses release
        # the same choice when the player returns to it.
        frames = ([SHOT_2] * 5 + [CUTSCENE] * 5 + [[], []] + [CUTSCENE] * 3
                  + [[], []] + [CUTSCENE] * 3)
        with patch.multiple(live, STATE=state, VOICES=config, FRAME=frame,
                            WAV=state / "tts_out" / "live.wav", events=[],
                            SPOKEN_CACHE=state / "recent.json", backend=Mock(),
                            game=live.ProfileSelector("hsr"), observing={"on": True},
                            audio_thread=lambda: None, start_webui=Mock(return_value=0),
                            CHOICE_EMPTY_GRACE=0, CHOICE_LEAD_IN=0,
                            save_shot=Mock(return_value=False),
                            Speech=Mock(return_value=speech),
                            read_frame=Mock(side_effect=[(x, i != 11, None)
                                                       for i, x in enumerate(frames)])), \
                patch("signal.signal"):
            assert live.pick_voice("The Herta") == ("af_nova", 1.1)
            assert live.pick_voice("The Harbor Office") == ("bm_george", 1.0)
            assert live.pick_voice(None) == ("bm_george", 1.0)
            try:
                live.main()
            except StopIteration:  # exhausted the fixed frame sequence
                pass
            muted = [e["speaker"] for e in live.events if e["action"] == "muted char"]
            assert muted == config["always_voiced"] + ["Trailblazer"], muted
            speech.try_synth.assert_not_called()
            speech.play.assert_not_called()
            assert (state / "captures" / "custom_words.txt").is_file()
            assert live.start_webui.call_args.args[0]["log_path"] == str(state / "live.log")


if __name__ == "__main__":
    test_muted_reads()
    print("ok    automatic chat, choices, and explicit casting")
