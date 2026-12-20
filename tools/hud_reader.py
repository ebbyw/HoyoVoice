"""Stabilize Genshin HUD announcements independently of dialogue history."""
from concurrent.futures import ThreadPoolExecutor

PROMPT = "interaction_prompts"
OBJECTIVE = "tracked_objectives"


class Cue:
    def __init__(self):
        self.text = self.key = self.announced = ""
        self.hits = self.misses = 0

    def observe(self, text, prompt):
        # An expanded tracker collapses to its last line. Distance and
        # navigation hints have already been removed by the game profile.
        key = "".join(c for c in text.rsplit("\n", 1)[-1].lower() if c.isalnum())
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

    @property
    def ready(self):
        return self.hits >= 2 and self.key != self.announced


class HudReader:
    def __init__(self):
        self.cues = {}
        self.pending = None
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="hud")

    def configure(self, game, enabled):
        for feature in (PROMPT, OBJECTIVE):
            if game == "genshin" and enabled(feature):
                if feature not in self.cues:
                    self.cues[feature] = Cue()
            else:
                self.cues.pop(feature, None)
        if self.pending and self.pending[0] not in self.cues:
            self.cancel()

    def cancel(self, *, dismiss=False):
        if self.pending:
            self.pending[-1].cancel()
            self.pending = None
        if dismiss:
            for cue in self.cues.values():
                if cue.key:
                    cue.announced = cue.key

    def observe(self, profile, blocks):
        for feature, cue in self.cues.items():
            detect = (profile.interaction_prompt if feature == PROMPT
                      else profile.tracked_objective)
            cue.observe(detect(blocks) if blocks else "", feature == PROMPT)
        if self.pending:
            feature, key, _, _ = self.pending
            cue = self.cues[feature]
            if cue.key != key or not cue.ready:
                self.cancel()

    def invalidated(self, feature, key):
        cue = self.cues.get(feature)
        return not cue or cue.key != key and (feature == PROMPT or bool(cue.key))

    def poll(self, render):
        # A prompt can disappear while a slow CPU is still synthesizing it.
        # Only the capture thread, after another full read, can release audio.
        for feature in (PROMPT, OBJECTIVE):
            cue = self.cues.get(feature)
            if not cue or not cue.ready:
                continue
            if not self.pending or self.pending[0] != feature:
                self.cancel()
                prefix = "Interaction. " if feature == PROMPT else "Quest. "
                text = prefix + cue.text.replace("\n", ". ")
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
            return feature, key, text, audio
