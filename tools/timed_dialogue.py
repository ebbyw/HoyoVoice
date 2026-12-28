"""Match game audio to the subtitle visible at capture, independent of playback."""
from collections import deque
from dataclasses import dataclass, field
import re
import threading
import time

# Eight seconds of the same 32 ms mono chunks Silero receives.
samples = deque(maxlen=250)
_model = None
_busy = threading.Lock()
_preview_enabled = True


def _load():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel

        class FieldModel(WhisperModel):
            preview = False

            def encode(self, features):
                # faster-whisper normally pads even a single word to 30 s.
                # Only the preliminary read uses three seconds of features.
                if self.preview:
                    features = features[..., :300]
                return super().encode(features)

        _model = FieldModel("small.en", device="cpu", compute_type="int8",
                            cpu_threads=4, local_files_only=True)
    return _model


def warm_up():
    # Loading weights cost 0.45 s on the first field line. Keep capture
    # running and let the first real request report any setup error.
    with _busy:
        try:
            _load()
        except Exception:
            pass


def transcribe(audio):
    model = _load()
    segments, _ = model.transcribe(audio, language="en", beam_size=1,
                                   temperature=0, condition_on_previous_text=False)
    return " ".join(s.text for s in segments if s.avg_logprob > -1)


def words(text):
    return re.findall(r"[a-z0-9]+", text.lower().replace("’", "").replace("'", ""))


def unrelated(line, audio):
    """A partial transcript can release audio, never skip a subtitle."""
    target = words(line)
    # In 736 ms "Do you" came back as "they use". Require a longer
    # word on each side before treating the openings as distinct.
    if len(target) < 2 or max(map(len, target[:2])) < 4:
        return False
    model = _load()
    model.preview = True
    try:
        segments, _ = model.transcribe(audio, language="en", beam_size=1,
                                       temperature=0, condition_on_previous_text=False,
                                       max_new_tokens=12)
        first = next(iter(segments), None)
    finally:
        model.preview = False
    if not first or first.avg_logprob < -.7 or first.no_speech_prob > .1:
        return False
    heard = words(first.text)
    # A clipped word can change as the next syllable arrives. Require
    # two different words and reject shared or partially heard openings.
    return (len(set(heard[:2])) == 2 and max(map(len, heard[:2])) >= 4
            and set(heard).isdisjoint(target)
            and not any(a[:2] == b[:2] or a.startswith(b) or b.startswith(a)
                        for a in heard[:2] for b in target[:2]))


def matches(line, heard):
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
    previewed: bool = False
    released: bool = False

    confirmed: float = field(default_factory=time.monotonic)
    queued: float | None = None
    head: float | None = None
    timing: dict = field(default_factory=dict)

    def ms(self, stamp):
        return round(1000 * (stamp - self.start))

    def release_path(self, allowed):
        # Snapshot before opening the audio device. A worker can finish
        # during that call, long after the decision to allow playback.
        if self.forced:
            return "always"
        if _model is False:
            return "unavailable"
        if self.released:
            return "preview"
        if self.pending:
            return "timeout"
        if self.checked:
            return "full"
        if self.timing.get("speech") and allowed - self.start >= 2:
            return "timeout"
        return "quiet"

    def log_start(self, allowed, played, path):
        # Attribute overlapping waits only once. A predicted take can be
        # ready before confirmation, and the gate runs behind earlier lines.
        ready = self.render.first_audio
        eligible = max(self.queued, ready)
        free = max(eligible, self.head)
        self.timing.update(outcome="played", path=path,
                           ready_ms=self.ms(ready),
                           queue_ms=round(1000 * (free - eligible)),
                           wait_ms=round(1000 * (allowed - free)),
                           output_ms=round(1000 * (played - allowed)),
                           play_ms=self.ms(played))

    def close(self, end):
        self.end = end
        self.released = False
        if self.checked > end:
            # Confirmation of the next line lagged behind the audio.
            self.matched = False
            self.timing.pop("match_ms", None)
            self.checked = 0.

    def check(self, *, allow_preview=True):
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
        if not self.started:
            self.timing["speech"] = True
        # At 20 chunks the idle fixture still yielded a fragment. At 21
        # (672 ms) it gave two distinct words. Keep the full check at 1 s.
        # Leave 150 ms for a preview (about 80 ms on an M1 Max).
        if (allow_preview and _preview_enabled and not self.previewed
                and not self.checked and not self.started and now < end
                and len(chunks) >= 21 and now - self.start < .85
                and _busy.acquire(False)):
            self.previewed = True
            threading.Thread(target=self._preview, args=(chunks,), daemon=True).start()
        # Retry as more words arrive and once when the next subtitle closes this window.
        if (not self.pending and (now >= end or now - max(self.checked, self.start) >= 1.)
                and _busy.acquire(False)):
            self.pending = True
            self.checked = min(now, end)
            threading.Thread(target=self._recognize, args=(chunks,), daemon=True).start()
        return (not (allow_preview and self.released)
                and (self.pending or not self.checked) and now - self.start < 2.)

    def _preview(self, chunks):
        global _preview_enabled
        began = time.monotonic()
        try:
            import numpy as np
            if unrelated(self.text, np.concatenate([a for _, a, _ in chunks])):
                self.released = chunks[-1][0] < self.end
        except Exception as exc:
            # Some runtimes require fixed-length features. The ordinary
            # decoder must still run even if this optimization fails.
            _preview_enabled = False
            print(f"[field VO preview unavailable: {exc}]", flush=True)
        finally:
            self.timing.update(preview_ms=round(1000 * (time.monotonic() - began)),
                               preview="error" if not _preview_enabled else
                               "release" if self.released else "hold")
            _busy.release()

    def _recognize(self, chunks):
        global _model
        began = time.monotonic()
        try:
            import numpy as np
            heard = transcribe(np.concatenate([a for _, a, _ in chunks]))
            if chunks[-1][0] < self.end:
                self.matched = matches(self.text, heard)
                if self.matched:
                    self.timing["match_ms"] = self.ms(time.monotonic())
            else:  # Another subtitle arrived while the decoder was busy.
                self.checked = 0.
        except Exception as exc:
            print(f"[field VO matching unavailable, reading anyway: {exc}]", flush=True)
            _model = False
        finally:
            self.timing.setdefault("full_ms", round(1000 * (time.monotonic() - began)))
            self.timing["checks"] = self.timing.get("checks", 0) + 1
            if _model is False:
                self.timing["error"] = "recognizer"
            self.pending = False
            _busy.release()
