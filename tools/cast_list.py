"""Portable casting. Never move device settings or installed pack paths."""
import json


def export_cast(voices):
    return {"format": "hoyovoice-cast-v1",
            "defaults": voices["defaults"].copy(),
            "characters": {name: {k: row[k] for k in ("voice", "speed", "auto")
                                  if k in row}
                           for name, row in voices["characters"].copy().items()},
            "always_voiced": voices.get("always_voiced", [])[:],
            "always_read": voices.get("always_read", [])[:]}


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate key in cast file.")
    return obj


def parse_cast(raw):
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("Choose a valid UTF-8 JSON cast export.") from None
    if (not isinstance(data, dict) or data.pop("format", None) != "hoyovoice-cast-v1"
            or set(data) != {"defaults", "characters", "always_voiced", "always_read"}):
        raise ValueError("Choose a HoyoVoice cast export.")

    def valid_name(name):
        return isinstance(name, str) and name.strip() and name.isprintable()

    defaults, chars = data["defaults"], data["characters"]
    if (not isinstance(defaults, dict) or set(defaults) != {"narrator", "female", "male"}
            or not all(valid_name(v) for v in defaults.values())):
        raise ValueError("Invalid default voices.")
    if not isinstance(chars, dict):
        raise ValueError("Invalid character list.")
    for name, row in chars.items():
        if (not valid_name(name) or not isinstance(row, dict)
                or row.keys() - {"voice", "speed", "auto"}
                or not valid_name(row.get("voice"))
                or not isinstance(row.get("auto", False), bool)):
            raise ValueError("Invalid character or voice assignment.")
        speed = row.get("speed", 1)
        if type(speed) not in (int, float) or not 0.5 <= speed <= 2:
            raise ValueError(f"Speed for {name} must be between 0.5 and 2.")
    muted, forced = data["always_voiced"], data["always_read"]
    for names in (muted, forced):
        if (not isinstance(names, list) or not all(map(valid_name, names))
                or len(set(names)) != len(names)):
            raise ValueError("Invalid or duplicate name in muted or always list.")
    if set(muted).intersection(forced):
        raise ValueError("A character cannot be both muted and always read.")
    return data


def combine_cast(current, incoming, mode, catalog):
    # A pack removal may be ahead of us in the command queue.
    used = set(incoming["defaults"].values())
    used.update(c["voice"] for c in incoming["characters"].values())
    missing = used.difference(catalog)
    if missing:
        raise ValueError("Install missing voices first: " + ", ".join(sorted(missing)))
    if mode == "replace":
        return incoming
    # An imported assignment with neither box ticked clears both local flags.
    names = set(incoming["characters"]).union(incoming["always_voiced"],
                                              incoming["always_read"])
    merged = dict(incoming)
    merged["characters"] = {**current["characters"], **incoming["characters"]}
    for key in ("always_voiced", "always_read"):
        merged[key] = [n for n in current.get(key, []) if n not in names] + incoming[key]
    return merged
