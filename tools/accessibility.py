"""Opt-in reader preferences stored under settings.accessibility."""

KEYS = (
    "enabled", "speaker_names", "longer_choices", "number_choices",
    "repeat", "stop", "shortcuts", "shortcut_pause", "shortcut_repeat",
    "shortcut_stop", "status", "read_screen", "shortcut_read_screen",
    "tracked_objectives", "interaction_prompts", "highlighted_items", "item_descriptions",
)


def normalize(raw):
    """Read older or hand-edited files without treating e.g. "false" as on."""
    if not isinstance(raw, dict):
        raw = {}
    return {key: raw.get(key) is True for key in KEYS}


def validate(raw):
    """Reject incomplete dashboard saves so stale pages can't erase new settings."""
    if not isinstance(raw, dict) or raw.keys() != set(KEYS):
        raise ValueError("Accessibility settings have changed. Reload the page and try again.")
    if any(not isinstance(value, bool) for value in raw.values()):
        raise ValueError("Each accessibility setting must be true or false.")
    return raw.copy()


def active(raw, key):
    return (isinstance(raw, dict) and raw.get("enabled") is True
            and key in KEYS and raw.get(key) is True)


def action_allowed(raw, action, shortcut=False):
    """Recheck the current settings when a queued dashboard command runs."""
    if action not in ("pause", "repeat", "stop", "read_screen") or not isinstance(shortcut, bool):
        return False
    if shortcut and not (active(raw, "shortcuts") and active(raw, "shortcut_" + action)):
        return False
    return shortcut if action == "pause" else active(raw, action)
