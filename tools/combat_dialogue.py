"""Optional Genshin combat timing. No capture thread or second OCR model."""
from collections import deque
from statistics import median
import time

from dialogue_prediction import literal

REFRESH_AFTER = 3


class CombatDialogue:
    def __init__(self):
        self.enabled = False
        self.scanning = False
        self.bottom_ms = deque(maxlen=30)
        self.full_ms = deque(maxlen=30)
        self.accelerated = self.voiced = self.fleeting = 0
        self.reset()

    def reset(self):
        self.scanning = False
        self.pending = None
        self.since = None
        self.seen = 0

    def status(self):
        return dict(enabled=self.enabled, scanning=self.scanning,
                    bottom_ms=round(median(self.bottom_ms)) if self.bottom_ms else None,
                    full_ms=round(median(self.full_ms)) if self.full_ms else None,
                    accelerated=self.accelerated, voiced=self.voiced, fleeting=self.fleeting)

    def observe(self, name, text, *, sampled=None):
        """Only consecutive matching complete observations can shorten the wait."""
        key = name, literal(text)
        now = time.monotonic() if sampled is None else sampled
        if self.pending != key or now - self.since > 1.5:
            self.miss()
            self.pending, self.since = key, now
        self.seen += 1
        return self.since if self.seen >= 2 else None

    def miss(self):
        if self.seen == 1:
            self.fleeting += 1
        self.pending = self.since = None
        self.seen = 0

    def result(self, voiced):
        self.voiced += int(voiced)
        self.accelerated += int(not voiced)
        self.miss()
