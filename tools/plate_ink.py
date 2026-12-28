#!/usr/bin/env python3
"""Is a nameplate DRAWN where the profile says one would be?

A layout with no story chrome leaves the unknown-speaker gate nothing to
trust but the nameplate, and the text engine is the wrong witness for it
twice over. It cannot say a plate exists when it fails to read one —
Genshin's `???` over a bright door came back as nothing at all on Windows
and as "121" from Apple Vision, even from a 4x crop of the plate alone —
and when it does read one, a menu label in the same band reads just as
well. The pixels answer the question the text can't: the game draws a
speaker's name in one colour that nothing else on the line uses.

The profile owns the geometry and the colour (`world_plate_slot`,
`PLATE_INK`, `PLATE_INK_FLOOR`); this module only counts. It answers
False for anything it cannot judge — a missing or half-written frame —
because its one caller reads True as "speak this".
"""
import io
from pathlib import Path

import numpy as np
from PIL import Image


def ink_fraction(img, region, ink):
    """Share of `region`'s pixels that are plate-coloured, 0.0-1.0.

    `region` is a profile region ({"x": (x0, x1), "y": (y0, y1)},
    normalized, y measured up from the bottom, like every block).
    `ink` is the colour rule: a floor on red and green, a ceiling on
    blue, and a red-over-blue gap that is what separates gold from the
    white of dialogue text and the grey of stone."""
    W, H = img.size
    (x0, x1), (y0, y1) = region["x"], region["y"]
    box = (max(0, int(x0 * W)), max(0, int((1.0 - y1) * H)),
           min(W, int(x1 * W)), min(H, int((1.0 - y0) * H)))
    if box[2] <= box[0] or box[3] <= box[1]:
        return 0.0
    px = np.asarray(img.crop(box).convert("RGB"), dtype=np.int16)
    r, g, b = px[..., 0], px[..., 1], px[..., 2]
    hit = ((r >= ink["r_min"]) & (g >= ink["g_min"]) & (b <= ink["b_max"])
           & (r - b >= ink["rb_gap"]) & (r >= g))
    return float(hit.mean())


def plate_drawn(frame, region, ink, floor):
    """True if the frame at `frame` has at least `floor` of `region` in
    plate ink. Full-resolution decode on purpose: a draft decode halves
    the frame, and three question marks at half scale are a dozen pixels
    of chroma-smeared gold — measured at 480p they clear the floor by a
    hair, at 1080p by a factor of several."""
    if region is None or not ink:
        return False
    try:
        data = frame if isinstance(frame, bytes) else Path(frame).read_bytes()
        # a frame caught mid-rewrite decodes to grey below the tear, and
        # the slot is in the bottom quarter of the screen
        if not (data[:2] == b"\xff\xd8" and data[-2:] == b"\xff\xd9"):
            return False
        return ink_fraction(Image.open(io.BytesIO(data)), region,
                            ink) >= floor
    except Exception:
        return False
