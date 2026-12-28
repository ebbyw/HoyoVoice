"""One private, cancellable Realtime take. Only the reader can release it."""
from dataclasses import dataclass
import threading
import time

from dialogue_render import DialogueRender


def literal(text):
    # Ignore line wrapping only. In particular, keep digits and punctuation.
    return " ".join(text.split())


@dataclass(frozen=True)
class Take:
    worker: object
    voice: str
    actor: str
    text: str
    note: str


class Prediction:
    def __init__(self):
        self.enabled = True
        self.map_status = "Waiting for dialogue"
        self.prepared = self.used = self.discarded = 0
        self.last_ms = self.last_mode = None
        self.visible = False
        self.take = self.expected = self.name = None
        self.observation = self.observed_at = None
        self.thread = self.render = self.rejected = None
        self.last_seen = self.first_full = None
        self.matches = 0

    def status(self):
        return dict(enabled=self.enabled, prepared=self.prepared, used=self.used,
                    discarded=self.discarded, last_ms=self.last_ms, last_mode=self.last_mode,
                    map=self.map_status)

    def reset(self, *, keep_timing=False):
        if not keep_timing:
            self.observation = self.observed_at = None
        self.rejected = None
        self.visible = False
        render, self.render = self.render, None
        if render is not None:
            render.cancelled.set()
            self.discarded += 1
        self.take = self.expected = self.name = None
        self.first_full = self.last_seen = None
        self.matches = 0

    def reject(self):
        expected = self.expected or self.rejected
        self.reset(keep_timing=True)
        self.rejected = expected
        self.last_seen = time.monotonic()

    def expire(self):
        if self.last_seen is not None and time.monotonic() - self.last_seen > 1.5:
            self.reset()

    def time_read(self, name, text):
        # Keep identical timing boundaries with prediction on or off.
        key = name, literal(text)
        if key != self.observation:
            self.observation, self.observed_at = key, time.monotonic()
        return self.observed_at

    def observe(self, name, text, tm, prepare, *, visible=False):
        """Return True only on consecutive observations of the whole line."""
        now = time.monotonic()
        observed = literal(text)
        # Two observations must qualify under the same rules. In particular,
        # a story frame cannot confirm a combat-only take after the HUD fades.
        if self.render is not None and self.visible != visible:
            self.reset(keep_timing=True)
        if self.render is not None and (
                name != self.name or not self.expected.startswith(observed)):
            # A fuzzy snap must not put a rejected ending back into the box.
            if name == self.name:
                self.reject()
            else:
                self.reset(keep_timing=True)
        if self.render is None:
            # Combat can prepare just the visible words, even without a
            # map. It still needs the same confirmation and VO checks.
            expected = observed if visible else tm.unique_completion(observed)
            if not expected or not literal(expected).startswith(observed):
                return False
            if self.thread and self.thread.is_alive():
                return False  # never queue guesses behind a cancelled take
            take = prepare(expected)
            if take is None:
                return False
            self.name, self.expected, self.take = name, literal(expected), take
            self.visible = visible
            self.render = DialogueRender()
            self.thread = threading.Thread(target=self.render.prepare,
                                           args=(take,), daemon=True)
            self.thread.start()
            self.prepared += 1
        self.last_seen = now
        if observed != self.expected:
            self.first_full = None
            self.matches = 0
            return False
        if not self.matches:
            self.first_full = now
        self.matches += 1
        return self.matches >= 2

    def conflicts(self, text):
        """Keep actual OCR on a near miss, even when a map is out of date."""
        return bool(self.rejected or (self.expected and literal(text) != self.expected))

    def claim(self, name, text, take):
        if (self.render is None or self.matches < 2 or name != self.name
                or literal(text) != self.expected or take != self.take):
            self.reset()
            return None, None
        render, started = self.render, self.first_full
        self.render = None  # cancellation and playback now belong to the VO gate
        self.reset()
        return render, started

    def played(self, started, played, predicted):
        if predicted:
            self.used += 1
        self.last_mode = "Predicted" if predicted else "Standard"
        self.last_ms = round((played - started) * 1000)
        print(f"[prediction] {self.last_mode} full text to playback {self.last_ms} ms", flush=True)
