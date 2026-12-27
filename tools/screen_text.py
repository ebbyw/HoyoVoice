"""Reading order for a single, user-requested English OCR snapshot."""
import re
from statistics import median


# Both OCR engines can lose the I or the entire UID label. Also check the
# joined row since one identifier can arrive as several shorter boxes.
_UID = re.compile(r"\bu\s*[il1]?\s*d(?![a-z])\s*[:：#-]?\s*[\d ]*|(?<!\d)\d(?:[ -]?\d){8,}(?!\d)", re.I)


def _rows(blocks):
    # Coordinates start in the lower left. Compare centers against the
    # first box on each row so small offsets cannot chain into the next.
    def center(b):
        return b["y"] + b["h"] / 2

    rows = []
    for b in sorted(blocks, key=lambda b: (-center(b), b["x"], -b["w"])):
        if not rows or center(rows[-1][0]) - center(b) > b["h"] / 2:
            rows.append([])
        rows[-1].append(b)

    for row in rows:
        # Prefer the complete row to a partial second observation of it.
        kept = []
        for b in sorted(row, key=lambda b: -b["w"]):
            if not any(min(b["x"] + b["w"], c["x"] + c["w"])
                       - max(b["x"], c["x"]) > b["w"] * .6 for c in kept):
                kept.append(b)
        yield sorted(kept, key=lambda b: b["x"])


def _line(row):
    # Adjacent account digits may be split. Distant currency counters can
    # also total nine digits, so never match an ID across a wide gap.
    pieces = []
    end = None
    for b in row:
        if end is None or b["x"] - end > b["h"]:
            pieces.append([])
        pieces[-1].append(b["text"])
        end = b["x"] + b["w"]
    return " ".join(_UID.sub(" ", " ".join(part)).strip() for part in pieces).strip()


def _columns(rows, min_gap):
    boxes = sorted((b for row in rows for b in row), key=lambda b: b["x"])
    right = boxes[0]["x"] + boxes[0]["w"]
    gaps = []
    for b in boxes[1:]:
        if b["x"] - right >= min_gap:
            gaps.append((b["x"] - right, b["x"]))
        right = max(right, b["x"] + b["w"])
    for _, split in sorted(gaps, reverse=True):
        left = [[b for b in row if b["x"] < split] for row in rows]
        right = [[b for b in row if b["x"] >= split] for row in rows]
        # A heading and footer alone don't form a panel. On an inventory
        # page these can be the only text opposite the item description.
        if all(sum(map(bool, side)) >= 2 and (len(rows) <= 3 or any(side[1:-1]))
               for side in (left, right)):
            return list(filter(None, left)), list(filter(None, right))


def _panels(rows, min_gap):
    # A spanning heading or footer may bridge the gap between two panels.
    # Prefer a continuous gutter, then try excluding those outer rows.
    for top, bottom in ((0, 0), (1, 0), (0, 1), (1, 1)):
        body = rows[top:len(rows) - bottom]
        if len(body) < 2:
            continue
        columns = _columns(body, min_gap)
        if columns:
            if top:
                yield _line(rows[0])
            for column in columns:
                yield from _panels(column, min_gap)
            if bottom:
                yield _line(rows[-1])
            return
    yield "\n".join(_line(row) for row in rows)


def ordered_text(blocks):
    """Return English rows in panel order without modifying the OCR cache."""
    visible = []
    for b in blocks or ():
        if any(c.isalnum() for c in b["text"]) and b["w"] > 0 and b["h"] > 0:
            visible.append(b)
    if not visible:
        return ""
    # Two normalized text heights across a landscape image leave several
    # glyphs of whitespace, unlike the space between OCR word fragments.
    gap = 2 * median(b["h"] for b in visible)
    rows = [row for row in _rows(visible) if _line(row)]
    return "\n\n".join(_panels(rows, gap)).strip()
