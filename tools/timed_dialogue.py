"""Match game audio to the subtitle visible at capture, independent of playback."""
from collections import deque
from dataclasses import dataclass
import re
import threading
import time

# Eight seconds of the same 32 ms mono chunks Silero receives.
samples = deque(maxlen=250)
_model = None
_busy = threading.Lock()


def transcribe(audio):
    global _model
    if _model is None:
        from faster_whisper import WhisperModel
        _model = WhisperModel("small.en", device="cpu", compute_type="int8",
                              cpu_threads=4, local_files_only=True)
    segments, _ = _model.transcribe(audio, language="en", beam_size=1,
                                    temperature=0, condition_on_previous_text=False)
    return " ".join(s.text for s in segments if s.avg_logprob > -1)


def matches(line, heard):
    def words(text):
        return re.findall(r"[a-z0-9]+", text.lower().replace("’", "").replace("'", ""))
    target, actual = words(line), words(heard)
    # Short calls need the whole utterance. Four opening words let a
    # longer line yield before the game finishes the sentence.
    if len(target) <= 4:
        return bool(target) and target == actual
    return len(actual) >= 4 and actual == target[:len(actual)]


@dataclass
class TimedLine:
    text: str
    start: float
    render: object
    features: tuple
    event: dict
    forced: bool
    kind: str
    fast: bool = False
    observed_at: float | None = None
    predicted: bool = False
    retry: tuple | None = None
    note: str | None = None
    cue: object = None
    continuation: bool = False
    waiting: bool = False
    end: float = float("inf")
    started: bool = False
    matched: bool = False
    checked: float = 0.
    pending: bool = False

    def close(self, end):
        self.end = end
        if self.checked > end:
            # Confirmation of the next line lagged behind the audio.
            self.matched = False
            self.checked = 0.

    def check(self):
        """Return whether to hold playback briefly for an opening transcript."""
        if self.forced or self.matched or _model is False:
            return False
        now = time.monotonic()
        end = min(self.end, self.start + 6.)
        if self.checked >= end or now - self.start > 8.:
            return self.pending and now - self.start < 2.
        chunks = [(t, a, p) for t, a, p in list(samples) if self.start <= t < end]
        if not any(p >= .25 for _, _, p in chunks):
            return False
        # Allow a second of words before decoding. Retry as more arrive,
        # including one final pass when the next subtitle closes this window.
        if (not self.pending and (now >= end or now - max(self.checked, self.start) >= 1.)
                and _busy.acquire(False)):
            self.pending = True
            self.checked = min(now, end)
            threading.Thread(target=self._recognize, args=(chunks,), daemon=True).start()
        return (self.pending or not self.checked) and now - self.start < 2.

    def _recognize(self, chunks):
        global _model
        try:
            import numpy as np
            heard = transcribe(np.concatenate([a for _, a, _ in chunks]))
            if chunks[-1][0] < self.end:
                self.matched = matches(self.text, heard)
            else:  # Another subtitle arrived while the decoder was busy.
                self.checked = 0.
        except Exception as exc:
            print(f"[field VO matching unavailable, reading anyway: {exc}]", flush=True)
            _model = False
        finally:
            self.pending = False
            _busy.release()
