"""Compare the two resident engines without capture, network or a sound device."""
import argparse
import json
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

import numpy as np
from hv_platform import get_backend
from . import HOME, ROOT
from .direction import CUES, QWEN
from .engines import save_audio
from .qwen import PACE, SHADES, Continuity, Qwen, actor_for, shaded

sys.path.append(str(ROOT / "tools"))  # the reader's voice design moves a shade

# Each list is a line already divided at sentence boundaries.
EXAMPLES = [
    ("af_heart", "urgent", ["Get down!", "There's another one on the roof!"]),
    ("af_sarah", "suspicious", ["I knew it was you."]),
    ("am_michael", "relieved", ["You came back... I thought I'd never see you again."]),
    ("am_onyx", "neutral", ["The harbor is quiet tonight.", "We should leave before sunrise."]),
    ("af_heart", "tender", ["I saved a seat for you.", "It's good to have you home."]),
]


def measure(synth, sentences):
    then = perf_counter()
    clips = []
    for sentence in sentences:
        samples = synth(sentence)
        if samples is None or not len(samples):
            raise RuntimeError("No audio. Check the engine error above.")
        if not clips:
            first = perf_counter() - then
        else:
            clips.append(np.zeros(1920, np.float32))
        clips.append(samples)
    elapsed = perf_counter() - then
    # Mirrors the live reader's one-second opening buffer threshold.
    ready = first if len(clips[0]) >= 24000 else elapsed
    return np.concatenate(clips), round(ready * 1000), round(elapsed * 1000)


def benchmark(qwen, folder):
    print("Warming up both engines. Model load and warmup are excluded.")
    kokoro = get_backend().create_tts()
    kokoro.synth("Ready.", "af_heart", 1.)
    if qwen.synth("Ready.", "Serena", CUES["neutral"]) is None:
        raise RuntimeError("Qwen warmup failed. Check the CUDA driver and run setup again.")
    rows = []
    for idx, (voice, cue, sentences) in enumerate(EXAMPLES, 1):
        for name, synth in [
                ("Kokoro", lambda s: kokoro.synth(s, voice, 1.)),
                ("Qwen", lambda s: qwen.synth(s, actor_for(voice), CUES[cue]))]:
            qwen.cached.cache_clear()
            audio, ready, total = measure(synth, sentences)
            file = f"{idx:02}-{name}.wav"
            save_audio(folder / file, audio, 24000)
            secs = len(audio) / 24000
            print(f"{file:14} playable {ready:5} ms | full {total:5} ms | "
                  f"{secs:.2f}s audio | RTF {total / (1000 * secs):.2f}")
            rows.append(dict(engine=name, file=file, ready_ms=ready, total_ms=total,
                             audio_s=round(secs, 3)))
    for engine in ("Kokoro", "Qwen"):
        group = [row for row in rows if row["engine"] == engine]
        print(f"{engine} median: {median(r['ready_ms'] for r in group)} ms playable, "
              f"{median(r['total_ms'] for r in group)} ms complete")
    (folder / "timings.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(f"Listen to the paired WAVs in {folder}")


def scene(qwen, folder):
    """A short scripted exchange with the same cue window as live reads."""
    context = Continuity()
    lines = [
        ("Mira", "af_sky", "Did you see the mural upstairs?"),
        ("Iris", "af_sarah", "Wow, the detail is incredible!"),
        ("Mira", "af_sky", "I painted it myself!"),
        ("Iris", "af_sarah", "That would have taken me all summer…"),
        ("Iris", "af_sarah", "I can't find the artist's signature."),
    ]
    clips = []
    for index, (name, voice, text) in enumerate(lines):
        actor = actor_for(voice)
        # Use scene time so a slow model load cannot age out the cue.
        now = index * 5
        # These samples use explicit cues. Keep the standalone lab
        # independent of the reader's sentiment analyzer.
        note, cue = context.plan(name, actor, text, sentiment=0., now=now)
        print(f"{name} ({actor}) — {note}", flush=True)
        audio = qwen.synth(text, actor, note)
        if audio is None:
            raise RuntimeError("No Qwen audio. Check the worker error above.")
        if clips:
            clips.append(np.zeros(12000, np.float32))
        clips.append(audio)
        context.played(name, cue, now)
    path = folder / "scene.wav"
    save_audio(path, np.concatenate(clips), 24000)
    print(f"Listen to {path}")


def shades(qwen, folder):
    """One WAV per preset: a single take, repeated in every shade."""
    print("Each file plays, in order: " + ", ".join(name or "plain" for name in SHADES))
    for actor in QWEN:
        take = qwen.synth("The harbor is quiet tonight.", actor,
                          PACE.get(actor, CUES["neutral"]))
        if take is None:
            raise RuntimeError("No Qwen audio. Check the worker error above.")
        clips = []
        for name in SHADES:
            if clips:
                clips.append(np.zeros(12000, np.float32))
            clips.append(shaded(take, name))
        save_audio(folder / f"{actor}.wav", np.concatenate(clips), 24000)
    print(f"Listen to the {len(QWEN)} WAVs in {folder}")


def audition(qwen, file, folder):
    # Optional, private batch audition. Never import a user's lines into git.
    for idx, row in enumerate(json.loads(file.read_text(encoding="utf-8")), 1):
        if row["actor"] not in QWEN or not 0 < len(row["line"]) <= 240:
            raise ValueError(f"Check the voice and line in entry {idx}.")
        audio = qwen.synth(row["line"], row["actor"], row["note"])
        if audio is None:
            raise RuntimeError("No Qwen audio.")
        save_audio(folder / f"take-{idx:02}.wav", audio, 24000)


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--batch", type=Path, help="optional JSON array with actor, line, note")
    mode.add_argument("--scene", action="store_true", help="render a short two-person exchange")
    mode.add_argument("--shades", action="store_true", help="render every shade of each preset")
    args = parser.parse_args()
    folder = HOME / ("batch" if args.batch else "shades" if args.shades else "benchmark")
    folder.mkdir(exist_ok=True, parents=True)
    qwen = Qwen()
    try:
        if args.batch:
            audition(qwen, args.batch, folder)
        elif args.scene:
            scene(qwen, folder)
        elif args.shades:
            shades(qwen, folder)
        else:
            benchmark(qwen, folder)
    finally:
        qwen.close()


if __name__ == "__main__":
    main()
