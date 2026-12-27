"""One in-memory JPEG per request. Never return arbitrary OCR text."""
import sys


def classify(blocks):
    text = "".join(line[1] for line in blocks or []).upper().replace(" ", "")
    if "ORCHID" in text:
        return "foreign"
    markers = [word for word in ("LANTERN", "BEACON") if word in text]
    if len(markers) > 1:
        return "mixed"
    return markers[0] if markers else "unknown"


def serve(source, reply, recognize):
    reply("ready")
    while header := source.read(4):
        size = int.from_bytes(header, "little")
        if len(header) != 4 or not 0 < size <= 16 * 1024 * 1024:
            raise ValueError("invalid frame size")
        jpeg = source.read(size)
        if len(jpeg) != size:
            raise EOFError("incomplete frame")
        blocks, _ = recognize(jpeg)
        reply(classify(blocks))


if __name__ == "__main__":
    from rapidocr_onnxruntime import RapidOCR

    serve(sys.stdin.buffer, lambda status: print(status, flush=True), RapidOCR())
