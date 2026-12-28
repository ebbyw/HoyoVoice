"""Stabilize Genshin HUD announcements independently of dialogue history."""
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

PROMPT = "interaction_prompts"
OBJECTIVE = "tracked_objectives"
ITEM = "highlighted_items"
DESCRIPTION = "item_descriptions"
FEATURES = (ITEM, DESCRIPTION, PROMPT, OBJECTIVE)


def announcement(feature, text):
    prefix = {PROMPT: "Interaction. ", OBJECTIVE: "Quest. "}.get(feature, "")
    return prefix + text.replace("\n", ". ")


def identity(text):
    return "".join(c for c in text.rsplit("\n", 1)[-1].lower() if c.isalnum())


class Cue:
    def __init__(self):
        self.text = self.key = self.announced = ""
        self.hits = self.misses = 0

    def observe(self, text, prompt):
        # An expanded tracker collapses to its last line. Distance and
        # navigation hints have already been removed by the game profile.
        key = identity(text)
        if not key:
            self.hits = 0
            self.misses += 1
            if self.misses >= 2:
                self.text = self.key = ""
                if prompt:
                    self.announced = ""
            return
        self.misses = 0
        if self.key != key:
            self.hits = 0
            self.text = text
        elif "\n" in text:
            self.text = text
        self.key = key
        self.hits += 1
        if prompt and self.hits >= 2 and key != self.announced:
            self.announced = ""

    @property
    def ready(self):
        return self.hits >= 2 and self.key != self.announced


class ItemCue(Cue):
    def __init__(self, description):
        super().__init__()
        self.description = description
        self.since = 0
        self.matches = 0
        self.departures = 0

    def selection(self, name, body):
        # Key both readings on the name. Adjacent reports can have identical
        # descriptions, and a dropped row must not restart a long reading.
        # Treat one misread title like one missing card. A second different
        # read confirms we left the item, even during a fast scroll.
        if self.announced and identity(name) != self.announced:
            self.departures += 1
            if self.departures >= 2:
                self.announced = ""
        else:
            self.departures = 0
        previous = self.text
        self.observe(name, True)
        if not self.hits:
            self.matches = 0
            return
        if self.hits == 1:
            self.since = time.monotonic()
        self.text = body if self.description else name
        self.matches = self.matches + 1 if self.hits > 1 and self.text == previous else 1

    @property
    def ready(self):
        # In rec_20260809_080614 most items pass in 0.25–0.5 s when
        # scrolling. Leave another beat before committing to a description.
        dwell = .85 if self.description else .5
        return (super().ready and bool(self.text)
                and (not self.description or self.matches >= 2)
                and time.monotonic() - self.since >= dwell)


class HudReader:
    def __init__(self):
        self.cues = {}
        self.remaining = deque()
        self.pending = None
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="hud")

    def configure(self, game, enabled):
        for feature in FEATURES:
            if game == "genshin" and enabled(feature):
                if feature not in self.cues:
                    self.cues[feature] = (ItemCue(feature == DESCRIPTION)
                                          if feature in (ITEM, DESCRIPTION) else Cue())
            else:
                self.cues.pop(feature, None)
        if self.pending and self.pending[0] not in self.cues:
            self.cancel()

    def cancel(self, *, dismiss=False):
        self.remaining.clear()
        if self.pending:
            self.pending[-1].cancel()
            self.pending = None
        if dismiss:
            for cue in self.cues.values():
                if cue.key:
                    cue.announced = cue.key

    def observe(self, profile, blocks):
        detail = None
        if blocks and (ITEM in self.cues or DESCRIPTION in self.cues):
            detail = profile.inventory_detail(blocks)
        for feature, cue in self.cues.items():
            if feature in (ITEM, DESCRIPTION):
                cue.selection(*(detail or ("", "")))
                continue
            detect = (profile.interaction_prompt if feature == PROMPT
                      else profile.tracked_objective)
            cue.observe(detect(blocks) if blocks else "", feature == PROMPT)
        if self.pending:
            feature, key, _, _ = self.pending
            cue = self.cues[feature]
            # After the first chunk, the same item remains announced while
            # its continuation is queued. Before that, recheck the body too.
            continuing = feature == DESCRIPTION and cue.announced == key
            if not continuing and (cue.key != key or not cue.ready):
                self.cancel()

    def invalidated(self, feature, key):
        cue = self.cues.get(feature)
        if feature in (ITEM, DESCRIPTION):
            return not cue or cue.announced != key
        return not cue or (cue.key != key and (feature != OBJECTIVE or bool(cue.key)))

    def poll(self, render, split=None):
        # A prompt can disappear while a slow CPU is still synthesizing it.
        # Only the capture thread, after another full read, can release audio.
        for feature in FEATURES:
            cue = self.cues.get(feature)
            if not cue:
                continue
            continuing = (feature == DESCRIPTION and self.pending
                          and self.pending[0] == feature and cue.announced == self.pending[1])
            if continuing and (cue.key != cue.announced or not cue.hits or not cue.text):
                return
            if not continuing and not cue.ready:
                continue
            if not self.pending or self.pending[0] != feature:
                self.cancel()
                text = announcement(feature, cue.text)
                if feature == DESCRIPTION and split:
                    self.remaining.extend(split(text))
                    text = self.remaining.popleft()
                self.pending = (feature, cue.key, text, self.worker.submit(render, text))
                return
            _, key, text, job = self.pending
            if not job.done():
                return
            self.pending = None
            cue.announced = key
            try:
                audio = job.result()
            except Exception:
                audio = None
            if audio is not None and self.remaining:
                # Render one chunk ahead. A new selection drops the rest
                # without waiting for the whole description to synthesize.
                part = self.remaining.popleft()
                self.pending = (feature, key, part, self.worker.submit(render, part))
            return feature, key, text, audio
