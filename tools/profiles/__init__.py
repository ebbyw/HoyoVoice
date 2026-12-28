#!/usr/bin/env python3
"""Game layout profiles — registry and auto-detection.

`settings.game` in voices.json picks one by name; "auto" (the default)
starts on the default profile, takes the first game whose chrome it sees,
and after that switches only on a sustained run of another game's.
"""
from .base import Profile, in_region, narration_self_certain, split_camel  # noqa: F401
from .genshin import Genshin
from .hsr import HSR

PROFILES = {p.name: p for p in (HSR, Genshin)}
DEFAULT = HSR.name
# Profiles are stateless (layout constants + pure functions of a frame's
# blocks), so one shared instance each is enough.
_INSTANCES = {name: cls() for name, cls in PROFILES.items()}


def get_profile(name):
    """The profile with this name. Unknown names fall back to DEFAULT — a
    typo in voices.json must not take the app down."""
    return _INSTANCES.get((name or "").lower(), _INSTANCES[DEFAULT])


def profile_choices():
    """[(name, label)] for the dashboard, "auto" first."""
    return [("auto", "Auto-detect")] + [(n, c.label)
                                        for n, c in PROFILES.items()]


class ProfileSelector:
    """Holds the active profile and, in auto mode, switches games when the
    evidence is one-sided for a sustained run of frames.

    Deliberately sticky. Most frames (combat, overworld, menus) carry no
    game-identifying chrome at all, and a single misread must never swap
    the layout mid-conversation — that would drop the line being read.
    """

    # consecutive frames of one game's chrome, with none of the current
    # game's, before switching (~1.5s at 6fps)
    SWITCH_AFTER = 9

    def __init__(self, setting, on_switch=None):
        self.auto = (setting or "auto").lower() == "auto"
        self.profile = get_profile(DEFAULT if self.auto else setting)
        self.on_switch = on_switch
        self._votes = {}
        # Whether the active profile was ever backed by its own game's
        # chrome. The stickiness above defends a profile that has earned
        # its place; the one a session opens on is a bare default, and
        # holding it for SWITCH_AFTER frames reads the other game with the
        # wrong layout meanwhile. Frames are not a clock, either: the loop
        # that feeds them waits on each line's render, so with a slow
        # voice engine nine frames took 36 s and three Genshin lines were
        # spoken with the NPC's role line as their opening words (Star
        # Rail has no role line and reads that row as dialogue). Until a
        # profile is confirmed, the first chrome of either game decides.
        self._confirmed = False

    def observe(self, blocks, *, visual=None):
        """A game-specific visual match outranks a shared word like
        Continue. It still earns one vote and never overrides a pin."""
        if not self.auto:
            return self.profile

        def seen(profile):
            return profile.name == visual if visual else profile.fingerprint(blocks) > 0

        if seen(self.profile):
            self._votes.clear()          # current game confirmed
            self._confirmed = True
            return self.profile
        need = self.SWITCH_AFTER if self._confirmed else 1
        for name, other in _INSTANCES.items():
            if name == self.profile.name:
                continue
            if seen(other):
                self._votes[name] = self._votes.get(name, 0) + 1
                if self._votes[name] >= need:
                    return self.switch(name)
            else:
                self._votes.pop(name, None)
        return self.profile

    def switch(self, name):
        """Change games on that game's own chrome — which confirms it."""
        self.profile = get_profile(name)
        self._votes.clear()
        self._confirmed = True
        if self.on_switch:
            self.on_switch(self.profile)
        return self.profile

    def set_setting(self, setting):
        """Apply a game choice from the dashboard."""
        was_auto = self.auto
        self.auto = (setting or "auto").lower() == "auto"
        self._votes.clear()
        if not self.auto:
            self.profile = get_profile(setting)
        elif not was_auto:
            # back from a pinned game: the profile left behind is the
            # user's pick, not something detected
            self._confirmed = False
        return self.profile
