"""Locate the Cryo Dragon's moving Genshin dialogue box, before cropping OCR."""
import io

import numpy as np
from PIL import Image


def _rims(gray):
    """Pairs of thin, bright horizontal strokes with flared ends.

    At half scale in rec_20261227_214705 the straight parts run about
    145 px across at y=402 and 459. Small breaks in each stroke move with
    the particles. Look for the shared span, not a continuous white line
    or a particular position. Leave height for a wrapped line.
    """
    h, w = gray.shape
    step = max(1, round(w / 240))
    dy = max(2, round(.008 * h))
    sample = gray[:, ::step]
    mid = sample[dy:-dy]
    # A stroke stands out on BOTH sides. Sky and a bright panel can
    # each fill a row, but neither produces a narrow peak.
    # A 480p dashboard shot reduces the stroke to a single blurred
    # pixel at draft scale. The live thresholds missed 31/37 frames
    # at 480p. At 170/6 all 37 survived four JPEG quality settings.
    level, contrast = (170, 6.) if h < 300 else (185, 18.)
    peaks = ((mid >= level)
             & (mid >= np.maximum(sample[:-2 * dy], sample[2 * dy:]) + contrast))
    span = round(.05 * sample.shape[1])
    ys = np.flatnonzero(peaks.sum(axis=1) >= span)
    if len(ys) < 2:
        return
    # Eliminate scattered highlights before pairing rows. On a noisy
    # frame almost every row can have enough bright pixels in total.
    counts = np.cumsum(peaks[ys], axis=1, dtype=np.int16)
    ys = ys[np.any(counts[:, span:] - counts[:, :-span] >= .7 * span, axis=1)]
    for i, top in enumerate(ys):
        for bottom in ys[i + 1:]:
            if bottom - top > .19 * h:
                break
            if bottom - top < .08 * h:
                continue
            # The interrupted lines overlap for 125+ px. Permit shorter
            # calls and bridge gaps of up to 1.6% of the frame width.
            xs = np.flatnonzero(peaks[top] & peaks[bottom])
            if len(xs) < span:
                continue
            for run in np.split(xs, np.flatnonzero(np.diff(xs) * step > .016 * w) + 1):
                x0, x1 = run[0] * step, (run[-1] + 1) * step
                if x1 - x0 < .06 * w or len(run) * step < .7 * (x1 - x0):
                    continue
                # The tips flare out above and below the straight part.
                # Plain rectangular borders (including blue ones) don't.
                # Each corner had at least 58 bright pixels at 960x540.
                # Keep a third of that to allow for thinner strokes.
                y0, y1 = top + dy, bottom + dy
                wing = round(.08 * w)
                if all(np.count_nonzero(gray[a:b, c:d] >= 195) >= .000035 * w * h
                       for a, b in ((max(0, y0 - 4 * dy), y0 - dy),
                                    (y1 + dy, y1 + 4 * dy))
                       for c, d in ((max(0, x0 - wing), x0), (x1, x1 + wing))):
                    yield x0 / w, x1 / w, y0 / h, y1 / h


def find_box(gray, jpeg):
    """Return the inner box in OCR coordinates, or None. Only decode
    colour after the cheap check on the change gate's existing image."""
    if not isinstance(gray, np.ndarray) or gray.ndim != 2 or min(gray.shape) < 32:
        return None
    image = None
    for left, right, top, bottom in _rims(gray):
        if image is None:
            try:
                if not (jpeg.startswith(b"\xff\xd8") and jpeg.endswith(b"\xff\xd9")):
                    return None
                image = Image.open(io.BytesIO(jpeg))
                image.draft("RGB", (image.width // 4, image.height // 4))
                image.load()
            except (OSError, ValueError):
                return None
        w, h = image.size
        crop = image.crop((int(left * w), int(top * h), int(right * w), int(bottom * h)))
        r, g, b = np.asarray(crop.convert("RGB"), dtype=np.int16).T
        blue = (b >= 155) & (b - r >= 55) & (b - g >= 25) & (g > r)
        # The blue field occupies 90–92% of the interior in the 37
        # sampled frames. Allow room for more rows of white lettering.
        if blue.mean() >= .6:
            return {"x": (left, right), "y": (1 - bottom, 1 - top)}
    return None


def text_region(box):
    """Include the ends of the lettering but cut away the glowing rims.

    On 148 full frames Vision mistook the last exclamation mark for a
    period 21 times. Inside the rims it got all 148 right. The broken
    strokes can end early, so keep a little over two gaps on each side.
    """
    (left, right), (low, high) = box["x"], box["y"]
    return {"x": (max(0., left - .035), min(1., right + .035)),
            "y": (low + .009, high - .009)}
