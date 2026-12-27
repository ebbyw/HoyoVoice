"""One explicit, full-frame read on the capture loop's OCR daemon."""
import time
from pathlib import Path


def recognize_screen(ocr, frame: Path):
    # Capture atomically replaces this JPEG. The daemon can open it directly,
    # even when the automatic reader has cached a smaller region.
    try:
        info = frame.stat()
    except OSError:
        raise RuntimeError("No capture frame available. Check video input.") from None
    if not info.st_size or time.time() - info.st_mtime > 10:
        # Same ten-second stall threshold as poll_frame and the dashboard.
        raise RuntimeError("Capture lost. Check video input.")
    try:
        blocks = ocr.recognize(frame, None)
    except Exception:
        # Never echo daemon errors (paths or recognized text) to the dashboard.
        blocks = None
    if blocks is None:
        raise RuntimeError("Screen recognition failed. Try again.")
    return blocks  # An empty list is a successful read with no visible text.
