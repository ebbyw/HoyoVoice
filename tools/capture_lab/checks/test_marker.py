"""Exercise the same in-memory protocol as the Windows lab with real OCR."""
import io
from pathlib import Path
import subprocess
import sys

worker = Path(__file__).resolve().parents[1] / "marker.py"


def request(words):
    # The macOS reader uses Vision. Only this lab's JPEG test needs OpenCV.
    import cv2
    import numpy as np

    frame = np.full((320, 720, 3), 245, dtype=np.uint8)
    for index, word in enumerate(words):
        cv2.putText(frame, word, (28, 65 + index * 88), cv2.FONT_HERSHEY_SIMPLEX,
                    1.5, (0, 0, 0), 3, cv2.LINE_AA)
    ok, jpeg = cv2.imencode(".jpg", frame)
    assert ok
    return jpeg.size.to_bytes(4, "little") + jpeg.tobytes()


if __name__ == "__main__":
    cases = [
        (["LANTERN", "Frame 1"], b"LANTERN"),
        (["LANTERN", "Frame 1"], b"LANTERN"),
        (["BEACON", "Frame 2"], b"BEACON"),
        (["LANTERN", "Frame 3"], b"LANTERN"),
        (["BEACON", "Frame 4"], b"BEACON"),
        (["ORCHID"], b"foreign"),
        (["LANTERN", "ORCHID"], b"foreign"),
        (["BEACON", "ORCHID"], b"foreign"),
        (["LANTERN", "BEACON"], b"mixed"),
        (["Other text"], b"unknown"),
        ([], b"unknown"),
        (["LANTERN"], b"LANTERN"),
    ]
    payload = b"".join(request(words) for words, _ in cases)
    run = subprocess.run([sys.executable, "-I", str(worker)], input=payload,
                         stdout=subprocess.PIPE, timeout=60, check=True)
    expected = [b"ready"] + [reply for _, reply in cases]
    assert run.stdout.splitlines() == expected, run.stdout
    sys.path.insert(0, str(worker.parent))
    from marker import serve
    for invalid in (b"x", bytes(4), b"\xff" * 4, b"\x04\0\0\0a"):
        try:
            serve(io.BytesIO(invalid), lambda _: None, None)
        except (EOFError, ValueError):
            continue
        raise AssertionError("Accepted invalid frame")
    print(f"{len(cases)} JPEG cases and 4 malformed requests passed")
