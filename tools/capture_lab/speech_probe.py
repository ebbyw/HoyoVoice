"""Play one fixed test phrase through the Windows reader without starting capture."""
from pathlib import Path
import sys
import time


def main():
    if sys.platform != "win32":
        raise SystemExit("This playback check needs Windows.")
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from hv_platform import win32

    samples = win32.create_tts().synth(
        "This is HoyoVoice speaking outside the capture window. "
        "The lantern is silent. You should hear this sentence clearly, "
        "but the reader should receive silence.", "af_heart", 1.0)
    if samples is None:
        raise SystemExit("Kokoro produced no speech. The test is inconclusive.")
    player = win32.create_player()
    input("Ready. During the silent measurement press Enter to play on the default output. ")
    try:
        player.play(None, audio=samples, samplerate=24000)
        while player.playing:
            time.sleep(0.05)
    finally:
        player.stop()
    print("Playback ended. Only count this trial if the phrase was audible during measurement.")


if __name__ == "__main__":
    main()
