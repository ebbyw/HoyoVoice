"""Portable casting. Never move device settings or installed pack paths."""
import hashlib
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


def parse_request(raw):
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("Choose a valid UTF-8 JSON cast export.") from None
    review = None
    if isinstance(data, dict) and set(data) == {"cast", "review"}:
        data, review = data["cast"], data["review"]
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
    return data, review


class Conflicts(Exception):
    pass


def _entries(cast):
    entries = {name: {"speed": 1, "auto": False, **row}
               for name, row in cast["characters"].items()}
    for entry in entries.values():
        entry["speed"] = float(entry["speed"])
    for key in ("always_voiced", "always_read"):
        for name in cast.get(key, []):
            entries.setdefault(name, {})["flag"] = key
    return entries


def combine_cast(current, incoming, mode, catalog, review):
    local, imported = _entries(current), _entries(incoming)
    conflicts = []
    for slot, voice in sorted(incoming["defaults"].items()):
        previous = current["defaults"].get(slot)
        if previous and previous != voice:
            conflicts.append(["default", slot, {"voice": previous}, {"voice": voice}])
    for name in sorted(imported):
        row = imported[name]
        if name in local and row != local[name]:
            conflicts.append(["character", name, local[name], row])

    # A speaker can be auto-cast or edited while the dialog is open. Never
    # apply positional choices to a different set of rows.
    token = hashlib.sha256(json.dumps([mode, conflicts], sort_keys=True).encode()).hexdigest()
    choices = review.get("choices") if isinstance(review, dict) else None
    if (conflicts or review is not None) and (
            not isinstance(choices, list) or review.get("token") != token
            or len(choices) != len(conflicts)
            or any(c not in ("local", "file") for c in choices)):
        raise Conflicts(conflicts, token)

    keep = set()
    for (kind, name, _, _), choice in zip(conflicts, choices or []):
        if choice == "local":
            if kind == "default":
                incoming["defaults"][name] = current["defaults"][name]
            else:
                keep.add(name)

    # A pack removal may be ahead of us in the command queue. Only check
    # voices that will actually be imported.
    used = set(incoming["defaults"].values())
    used.update(c["voice"] for n, c in incoming["characters"].items() if n not in keep)
    missing = used.difference(catalog)
    if missing:
        raise ValueError("Install missing voices first: " + ", ".join(sorted(missing)))
    if mode == "merge":
        keep.update(local.keys() - imported.keys())
    merged = {"defaults": incoming["defaults"]}
    merged["characters"] = {n: c for n, c in current["characters"].items() if n in keep}
    merged["characters"].update((n, c) for n, c in incoming["characters"].items()
                                if n not in keep)
    for key in ("always_voiced", "always_read"):
        merged[key] = ([n for n in current.get(key, []) if n in keep]
                       + [n for n in incoming[key] if n not in keep])
    return merged
