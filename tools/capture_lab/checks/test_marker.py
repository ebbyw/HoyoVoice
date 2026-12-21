"""Exercise the same in-memory protocol as the Windows lab with real OCR."""
import io
from pathlib import Path
import subprocess
import sys

import cv2
import numpy as np

worker = Path(__file__).resolve().parents[1] / "marker.py"


def request(words):
    frame = np.full((320, 720, 3), 245, dtype=np.uint8)
    for index, word in enumerate(words):
        cv2.putText(frame, word, (28, 65 + index * 88), cv2.FONT_HERSHEY_SIMPLEX,
                    1.5, (0, 0, 0), 3, cv2.LINE_AA)
    ok, jpeg = cv2.imencode(".jpg", frame)
    assert ok
    return jpeg.size.to_bytes(4, "little") + jpeg.tobytes()


if __name__ == "__main__":
    payload = b"".join(request(words) for words in (
        ["LANTERN", "Start this window"], ["ORCHID"], ["LANTERN", "ORCHID"],
        ["Other text"], [], ["LANTERN"]))
    run = subprocess.run([sys.executable, "-I", str(worker)], input=payload,
                         stdout=subprocess.PIPE, timeout=60, check=True)
    assert run.stdout.splitlines() == [
        b"ready", b"match", b"foreign", b"foreign", b"unknown", b"unknown", b"match"
    ], run.stdout
    sys.path.insert(0, str(worker.parent))
    from marker import serve
    for invalid in (b"x", bytes(4), b"\xff" * 4, b"\x04\0\0\0a"):
        try:
            serve(io.BytesIO(invalid), lambda _: None, None)
        except (EOFError, ValueError):
            continue
        raise AssertionError("Accepted invalid frame")
    print("6 JPEG cases and 4 malformed requests passed")
