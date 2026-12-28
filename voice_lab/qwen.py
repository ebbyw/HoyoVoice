"""Optional dialogue renderer. The capture process never imports torch or MLX."""
import base64
from collections import deque
from functools import lru_cache
import json
import os
import re
import subprocess
import sys
from threading import Lock, Timer
from time import perf_counter

import numpy as np

from . import HOME, ROOT
from .direction import CAST, CUES, QWEN, context_cue
from .qwen_worker import MODEL_FILES, PREFIX, WEIGHTS


def worker_python(realtime=False):
    if realtime and sys.platform == "win32":
        return HOME / "rtx/realtime/Scripts/python.exe"
    return HOME / ("venv/bin/python" if sys.platform == "darwin" else "rtx/venv/Scripts/python.exe")


def setup_hint():
    """Check this checkout only. Never download or start a worker from an HTTP poll."""
    if sys.platform == "darwin":
        if not worker_python().is_file():
            return "Run SetupVoiceLab.command in this HoyoVoice folder."
    elif not worker_python().is_file() or any(not (WEIGHTS / name).is_file() for name in MODEL_FILES):
        return r"Run .\Qwen.cmd setup in this HoyoVoice folder, then try again."
    return ""


def realtime_hint():
    if sys.platform == "win32" and (not worker_python(True).is_file()
                                     or not (HOME / "rtx/realtime/verified").is_file()):
        return r"Run .\Qwen.cmd realtime once in this HoyoVoice folder."
    return setup_hint()


def start_with_qwen():
    """Normal Windows starts use the installed worker in this checkout."""
    if os.environ.get("HOYOVOICE_BACKEND") == "replay":
        return False
    override = os.environ.get("HOYOVOICE_DIALOGUE", "").strip().lower()
    if sys.platform == "win32":
        # setx from another checkout is insufficient without local weights.
        return override in ("", "qwen") and not setup_hint()
    return override == "qwen"


def failure_hint(exc):
    # Keep paths, transcripts and raw exception details out of the status banner.
    message = str(exc).lower()
    if "out of memory" in message or "outofmemory" in message:
        return "GPU memory is full. Close GPU-heavy apps and retry."
    if "cuda" in message or "nvidia" in message:
        return "Check the NVIDIA driver and CUDA installation, then retry."
    if "metal" in message:
        return "Check access to the Mac GPU, then retry."
    if "timed out" in message:
        return "The speech worker stopped or timed out. Check live.log and retry."
    return setup_hint() or "Check live.log for the worker error, then retry."


PACE = {
    "Vivian": "Bright, clear and conversational, with a light, brisk pace.",
    "Ono_Anna": "Bright, high and playful, with a light, quick conversational pace.",
}

# Stock voice IDs stay in voices.json. Reuse the four audition pairs.
PAIRS = {c["kokoro"]: c["qwen"] for c in CAST.values()}
PAIRS.update(af_bella="Serena", af_sky="Ono_Anna", af_nova="Sohee",
             bm_george="Uncle_Fu", am_fenrir="Dylan", am_eric="Eric")


def actor_for(voice, overrides=None):
    choice = overrides.get(voice) if isinstance(overrides, dict) else None
    if choice in QWEN:
        return choice
    if isinstance(choice, str) and choice.casefold() == "kokoro":
        return None  # this voice keeps Kokoro for dialogue too
    if voice in PAIRS:
        return PAIRS[voice]
    if len(voice) < 4 or voice[2] != "_" or voice[1] not in "fm":
        return None  # unknown/custom Kokoro pack without an explicit mapping
    pool = ("Serena", "Vivian", "Sohee", "Ono_Anna") if voice[1] == "f" else (
        "Ryan", "Aiden", "Dylan", "Eric", "Uncle_Fu")
    return pool[sum(voice.encode("utf-8")) % len(pool)]


def delivery(text, sentiment):
    warning = context_cue({"line": text, "context": ""})
    if warning:
        return CUES[warning[0]]
    if "!" in text:
        if sentiment < -.3:
            return CUES["angry"]
        if sentiment > .3:
            return CUES["joyful"]
        return "Animated and surprised, with a quick lift of the voice."
    if "?" in text:
        return "Curious and conversational, genuinely asking a question."
    if "…" in text or "..." in text:
        return "Hesitant and thoughtful, with a brief pause."
    if sentiment > .5:
        return CUES["tender"]
    return CUES["neutral"]


class Continuity:
    """Capture-thread only. A speculative render can read, never commit, a cue."""

    def __init__(self):
        self.recent = deque(maxlen=3)

    def clear(self):
        self.recent.clear()

    def played(self, name, cue, now):
        # A neutral turn consumes an inherited cue, even if another actor
        # spoke in between. Never retain dialogue text in this window.
        self.recent.append((name, cue, now))

    def plan(self, name, actor, text, sentiment, now):
        previous = next((cue for who, cue, when in reversed(self.recent)
                         if who == name and 0 <= now - when <= 30), None)
        base = PACE.get(actor, "Clear and conversational, at a steady natural pace.")
        words = text.casefold().replace("’", "'")
        cue = None
        if re.search(r"\b(?:look out|watch out|run|duck|take cover|get down)[!！]", words):
            return CUES["urgent"], None
        if re.search(r"\b(?:i (?:can't|cannot) (?:see|find|hear|figure|tell|focus)"
                     r"|worried|struggling|in trouble)\b", words):
            cue, note = "concerned", "Slightly concerned."
        elif re.search(r"\b(?:wow|amazing|incredible|impressive)\b", words):
            cue, note = "impressed", "Surprised and delighted."
        elif actor == "Ono_Anna" and "?" in text and sentiment >= 0:
            proud = re.search(r"\b(?:i|we)(?:'ve)? (?:found|won|did|made|finished)\b.*!", words)
            note = "Proud and eager." if proud else "Curious."
        elif "!" in text or "?" in text:
            note = delivery(text, sentiment)
        elif previous == "impressed":
            note = "Still impressed, with a small smile."
        elif previous == "concerned":
            note = "Still slightly concerned."
        elif sentiment > .5:
            note = CUES["tender"]
        else:
            # An ellipsis alone is common at the end of game subtitles.
            # It should not slow the whole line down.
            note = ""
        return (base + " " + note).strip(), cue


class Qwen:
    """One request at a time, bounded RAM cache, no port or persistent dialogue log."""

    def __init__(self, realtime=False):
        self.realtime = realtime
        self.proc = None
        self.continuity = Continuity()
        self.lock = Lock()
        self.status = "Qwen3-TTS · preparing"
        self.ready = False
        self.failed = False
        self.closed = False
        self.cached = lru_cache(maxsize=32)(self._request)

    def _start(self):
        py = worker_python(self.realtime)
        if not py.is_file():
            raise RuntimeError("Missing Qwen environment. Run setup first.")
        env = dict(os.environ, PYTHONUTF8="1", HF_HOME=str(HOME / "huggingface"),
                   HF_HUB_OFFLINE="1", TOKENIZERS_PARALLELISM="false")
        self.proc = subprocess.Popen(
            [str(py), "-u", "-m", "voice_lab.qwen_worker"] +
            (["--realtime"] if self.realtime else []), cwd=ROOT, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def _request(self, text, speaker, note, stream=None):
        cold = self.proc is None
        if cold:
            self._start()
        if self.closed:
            raise RuntimeError("Qwen worker closed.")
        proc = self.proc
        # A failed driver or a runaway generation must not hang the reader.
        blocks = []
        started = perf_counter()
        deadline = Timer((240 if cold else 120) if self.realtime else (120 if cold else 30),
                         proc.kill)
        deadline.daemon = True
        deadline.start()
        try:
            proc.stdin.write((json.dumps([text, speaker, note]) + "\n").encode("ascii"))
            proc.stdin.flush()
            for line in proc.stdout:
                if line.startswith(PREFIX.encode("ascii")):
                    data = line[len(PREFIX):].strip()
                    if data.startswith(b"ERROR "):
                        raise RuntimeError(data.decode("utf-8", "replace"))
                    if self.realtime:
                        if data == b"END":
                            if stream and stream.cancelled.is_set():
                                return None
                            if not blocks:
                                raise ValueError("Empty Realtime response")
                            return np.concatenate(blocks)
                        if not data.startswith(b"PCM "):
                            raise ValueError("Unexpected Realtime reply")
                        data = data[4:]
                    audio = np.frombuffer(base64.b64decode(data, validate=True), dtype="<f4")
                    if not audio.size or not np.isfinite(audio).all():
                        raise ValueError("Invalid Qwen audio")
                    if not self.realtime:
                        return audio
                    cancelled = stream and stream.cancelled.is_set()
                    proc.stdin.write(b"-\n" if cancelled else b"+\n")
                    proc.stdin.flush()
                    if not cancelled:
                        if not blocks:
                            self.first_ms = round(1000 * (perf_counter() - started))
                        blocks.append(audio)
                        if stream:
                            stream.publish_pcm(audio, speaker)
            raise RuntimeError("Qwen worker stopped or timed out. See the log.")
        finally:
            deadline.cancel()

    def synth(self, text, speaker, note, *, stream=None):
        with self.lock:
            if self.failed or self.closed:
                return None
            start = perf_counter()
            try:
                if self.realtime:
                    if stream and stream.cancelled.is_set():
                        return None
                    audio = self._request(text, speaker, note, stream)
                    if audio is None:
                        return None
                else:
                    audio = self.cached(text, speaker, note)
                ms = round(1000 * (perf_counter() - start))
                self.status = f"Qwen3-TTS · {speaker} · {ms} ms for {len(audio) / 24000:.1f}s"
                if self.realtime:
                    self.status += f" · Realtime · first block {self.first_ms} ms"
                self.ready = True
                print(f"[{self.status}]", flush=True)
                return audio
            except Exception as exc:
                if self.closed:
                    return None
                self.status = "Qwen3-TTS unavailable · using Kokoro. " + failure_hint(exc)
                print(f"[{self.status}] {exc}", flush=True)
                self.failed = True
                self._stop()
                return None

    def close(self):
        self.closed = True
        # EOF lets an idle Python worker release its native resources.
        # A busy worker may be in the middle of a GPU call.
        if self.lock.acquire(blocking=False):
            try:
                proc = self.proc
                if proc is not None and proc.poll() is None:
                    try:
                        proc.stdin.close()
                        proc.wait(timeout=1)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                self._stop()
            finally:
                self.lock.release()
        else:
            proc = self.proc
            if proc is not None and proc.poll() is None:
                proc.kill()
            with self.lock:
                self._stop()

    def _stop(self):
        proc, self.proc = self.proc, None
        if proc is not None:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            proc.stdin.close()
            proc.stdout.close()
        self.cached.cache_clear()
