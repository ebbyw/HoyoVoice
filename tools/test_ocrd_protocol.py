"""Pins the OCR daemon request line and the region remap (hv_platform/base.py,
tools/ocrd_win.py).

A request is "<path>" or "<path>\\t<x> <y> <w> <h>" (Vision-normalized,
bottom-left origin). With a region the daemon reads only that part of the
frame and answers with boxes normalized to the WHOLE frame — the caller
never remaps. What is pinned here is that contract on the Python side: the
line builder, the parser's fail-safe (anything malformed reads the whole
frame), the pixel rect's y flip, and the RapidOCR engine building its boxes
in full-frame pixels from a region read — with a stubbed engine, since the
real one only exists on Windows. The Apple Vision daemon's remap was
measured by hand (tools/ocrd.swift). Run directly or under pytest:

    python tools/test_ocrd_protocol.py
"""
import io
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from hv_platform.base import request_line          # noqa: E402
import ocrd_win                                     # noqa: E402

ROI = {"x": (0.0, 1.0), "y": (0.0, 0.66)}


def test_request_line_roundtrips_through_parse():
    line = request_line("/a dir/with spaces/frame.jpg", ROI)
    assert line.endswith("\n") and line.count("\t") == 1
    path, roi = ocrd_win.parse_request(line)
    assert path == "/a dir/with spaces/frame.jpg"
    assert roi is not None and np.allclose(roi, (0.0, 0.0, 1.0, 0.66))
    path, roi = ocrd_win.parse_request(request_line("/plain.jpg"))
    assert (path, roi) == ("/plain.jpg", None)


def test_parse_request_fails_safe_to_whole_frame():
    # malformed, empty, and off-frame regions all read the whole frame;
    # an oversized one is clipped to it
    assert ocrd_win.parse_request("/x.jpg\tjunk\n") == ("/x.jpg", None)
    assert ocrd_win.parse_request("/x.jpg\t0 0 1\n") == ("/x.jpg", None)
    assert ocrd_win.parse_request("/x.jpg\t0 0 0 0.5\n") == ("/x.jpg", None)
    assert ocrd_win.parse_request("/x.jpg\t1.5 0 1 1\n") == ("/x.jpg", None)
    assert ocrd_win.parse_request("/x.jpg\t0.5 0.5 1 1\n") == (
        "/x.jpg", (0.5, 0.5, 0.5, 0.5))
    assert ocrd_win.parse_request("\n") == ("", None)
    # nan and inf parse as floats and would clip to a PARTIAL region —
    # min(1.0, x + nan) is 1.0 — which is not the whole frame
    for bad in ("nan 0 1 1", "0 0 nan 1", "0 0 1 inf", "-inf 0 1 1"):
        assert ocrd_win.parse_request(f"/x.jpg\t{bad}\n") == ("/x.jpg", None)


def test_px_roi_inverts_roi_px():
    # the remap must go through the rect that was CUT, which truncation
    # moved off the requested floats by up to a pixel per edge
    roi = (0.1234, 0.0567, 0.8, 0.66)
    box = ocrd_win.roi_px(roi, 1920, 1080)
    cut = ocrd_win.px_roi(box, 1920, 1080)
    assert ocrd_win.roi_px(cut, 1920, 1080) == box
    assert cut != roi and all(abs(a - b) < 1 / 1080 for a, b in zip(cut, roi))


def test_roi_px_flips_y_and_refuses_degenerate():
    # bottom 66% of a 1920x1080 frame is rows 367..1080 (top-left origin)
    assert ocrd_win.roi_px((0.0, 0.0, 1.0, 0.66), 1920, 1080) == (
        0, 367, 1920, 1080)
    assert ocrd_win.roi_px((0.9, 0.9, 0.001, 0.001), 1920, 1080) is None
    assert ocrd_win.roi_px(None, 1920, 1080) is None


def test_to_full_matches_remap_box():
    from anchors import remap_box
    block = {"text": "t", "confidence": 1.0,
             "x": 0.25, "y": 0.5, "w": 0.1, "h": 0.2}
    roi = (0.1, 0.0, 0.8, 0.66)
    assert ocrd_win.to_full(block, roi) == remap_box(block, roi)
    assert ocrd_win.to_full(block, None) is block


def _frame(tmp):
    img = Image.new("RGB", (1920, 1080), "black")
    path = Path(tmp) / "frame.jpg"
    img.save(path, quality=90)
    return path


def _engine(seen):
    """A RapidEngine whose engine records the array it was handed and
    answers one box at pixel (100, 50)-(300, 80) OF THAT ARRAY."""
    e = ocrd_win.RapidEngine.__new__(ocrd_win.RapidEngine)
    e.Image, e.np = Image, np
    e.gray_ok, e.gray_trials, e._cls_kw = True, 3, {"use_cls": False}
    e.mode, e.empty_run = "cpu", 0

    def ocr(img, **kw):
        seen.append(img.shape)
        return [([[100, 50], [300, 50], [300, 80], [100, 80]], "hi", 0.9)], None
    e.ocr = ocr
    return e


def test_rapid_region_read_reports_full_frame_boxes():
    seen = []
    with tempfile.TemporaryDirectory() as tmp:
        path = _frame(tmp)
        eng = _engine(seen)
        whole = eng.recognize(path)
        part = eng.recognize(path, (0.0, 0.0, 1.0, 0.66))
    # the engine saw the whole frame, then only the region's rows
    assert seen[0][:2] == (1080, 1920)
    assert seen[1][:2] == (1080 - 367, 1920)
    # same engine pixel box, but from the region it sits 367 rows lower
    # in the frame: x unchanged, y (bottom-left) shifted by the offset
    assert abs(whole[0]["x"] - 100 / 1920) < 1e-9
    assert abs(part[0]["x"] - 100 / 1920) < 1e-9
    assert abs(whole[0]["y"] - (1.0 - 80 / 1080)) < 1e-9
    assert abs(part[0]["y"] - (1.0 - (367 + 80) / 1080)) < 1e-9
    assert part[0]["w"] == whole[0]["w"] and part[0]["h"] == whole[0]["h"]


def test_unreadable_frame_is_none_not_empty():
    # a file that is not a complete image is a LOST frame (None → the
    # daemon answers null), never an empty region read ([])
    seen = []
    with tempfile.TemporaryDirectory() as tmp:
        torn = Path(tmp) / "torn.jpg"
        torn.write_bytes(_frame(tmp).read_bytes()[:-64])
        eng = _engine(seen)
        assert eng.recognize(torn) is None
        assert eng.recognize(torn, (0.0, 0.0, 1.0, 0.66)) is None
    assert seen == []                      # the engine never ran


def test_safety_net_region_pass_is_gray_stack():
    # the detector finds nothing on the flattened region → the safety net
    # reruns on the ORIGINAL pixels of the region, as a gray stack (the
    # crop file this replaced was a grayscale PNG); the whole-frame
    # safety net still gets the original bytes
    seen = []
    e = ocrd_win.RapidEngine.__new__(ocrd_win.RapidEngine)
    e.Image, e.np = Image, np
    e.gray_ok, e.gray_trials, e._cls_kw = True, 3, {"use_cls": False}
    e.mode, e.empty_run = "cpu", 0
    calls = {"n": 0}

    def ocr(img, **kw):
        calls["n"] += 1
        seen.append(img)
        return ([], None) if calls["n"] % 2 else (
            [([[0, 0], [10, 0], [10, 10], [0, 10]], "x", 0.9)], None)
    e.ocr = ocr
    with tempfile.TemporaryDirectory() as tmp:
        path = _frame(tmp)
        e.recognize(path, (0.0, 0.0, 1.0, 0.66))
        e.recognize(path)
    flat, raw, flat_whole, raw_whole = seen
    assert raw.shape == (1080 - 367, 1920, 3)
    assert np.array_equal(raw[..., 0], raw[..., 1])
    assert np.array_equal(raw[..., 1], raw[..., 2])
    assert isinstance(raw_whole, bytes)    # whole frame: bytes, as before


def test_windows_flatten_falls_back_whole():
    # the Windows engine's flatten failure hands back the ORIGINAL bytes
    # and says so, so the caller must not remap region-normalized boxes
    # that were in fact read from the whole frame
    saved = ocrd_win._flatten_background
    ocrd_win._flatten_background = lambda *a: (_ for _ in ()).throw(
        RuntimeError("boom"))
    try:
        out = ocrd_win.WindowsEngine._flattened_png(b"\xff\xd8data", (0, 0, 8, 8))
    finally:
        ocrd_win._flatten_background = saved
    assert out == (b"\xff\xd8data", False)
    out = ocrd_win.WindowsEngine._flattened_png(
        _png_bytes(), (0, 0, 8, 8))
    assert out[1] is True and out[0][:8] == b"\x89PNG\r\n\x1a\n"


def _png_bytes():
    buf = io.BytesIO()
    Image.new("L", (32, 32), 0).save(buf, format="PNG")
    return buf.getvalue()


class _FakeProc:
    """A daemon's pipes: what it answers to the probe, and what it saw."""
    def __init__(self, reply):
        self.stdin, self.stdout = io.StringIO(), io.StringIO(reply)


def test_probe_regions_tells_new_daemon_from_old(capsys=None):
    from hv_platform.base import probe_regions

    class D:
        regions = None
    d = D(); d.proc = _FakeProc('[{"protocol": 2}]\n')
    assert probe_regions(d) is True and d.regions is True
    assert d.proc.stdin.getvalue() == "\n"        # the probe is an empty line
    d.proc = _FakeProc("should not be read\n")
    assert probe_regions(d) is True                # cached: no second probe
    assert d.proc.stdin.getvalue() == ""
    old = D(); old.proc = _FakeProc("[]\n")         # a pre-region build
    assert probe_regions(old) is False and old.regions is False
    dead = D(); dead.proc = _FakeProc("")           # no answer: ask again later
    assert probe_regions(dead) is False and dead.regions is None
    for reply in ("5", '[{"protocol":"old"}]'):
        d = D()
        d.proc = _FakeProc(reply)
        assert probe_regions(d) is False


def test_unresponsive_worker():
    from hv_platform import base, darwin, win32

    for backend in (darwin, win32):
        worker = backend.OcrDaemon.__new__(backend.OcrDaemon)
        with subprocess.Popen(
                [sys.executable, "-c", "import time;time.sleep(5)"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8") as child:
            worker.proc = child
            with patch.object(worker, "_spawn") as spawn, \
                    patch.object(base, "OCR_START_SECONDS", 0.1):
                assert worker.recognize("lost.jpg") is None
                assert child.poll() not in (0, None)
                spawn.assert_called_once()
        worker.proc = _FakeProc("[]\nnull\n")
        assert worker.recognize("read.jpg") == []
        assert worker.recognize("torn.jpg") is None
        worker.proc = _FakeProc("partial")
        with patch.object(worker, "kill"), patch.object(worker, "_spawn") as spawn:
            assert worker.recognize("bad.jpg") is None
            spawn.assert_called_once()


def test_windows_engine_error_is_a_lost_frame():
    error = Mock()
    error.recognize.side_effect = RuntimeError("test frame unavailable")
    with patch.object(ocrd_win, "make_engine", return_value=error), \
            patch.object(ocrd_win, "_engine_note", return_value=""), \
            patch.object(sys, "stdin", io.StringIO("frame.jpg\n")), \
            patch.object(ocrd_win, "out") as send:
        ocrd_win.main()
        send.assert_called_once_with(None)


def test_flatten_crops_before_blur():
    # a region's pixels are the crop's own flattening (blur sees the
    # crop's edges), not a slice of the whole frame's — the old PNG-crop
    # path behaved that way and the gate thresholds were measured on it
    img = Image.new("L", (400, 200), 0)
    px = img.load()
    for x in range(400):
        px[x, 99] = 255            # a bright row right at the crop edge
    buf = io.BytesIO(); img.save(buf, format="PNG"); data = buf.getvalue()
    whole = ocrd_win._flatten_background(data)[100:, :]
    crop = ocrd_win._flatten_background(data, (0, 100, 400, 200))
    assert crop.shape == whole.shape == (100, 400)
    assert not np.array_equal(crop, whole)
    sliced = Image.open(io.BytesIO(data)).crop((0, 100, 400, 200))
    buf2 = io.BytesIO(); sliced.save(buf2, format="PNG")
    assert np.array_equal(crop, ocrd_win._flatten_background(buf2.getvalue()))


class _DecoupledOcr:
    """Stub RapidOCR exposing text_det and text_rec separately."""
    def __init__(self, det_seen, rec_seen):
        self.det_seen = det_seen
        self.rec_seen = rec_seen

    def text_det(self, img):
        self.det_seen.append(img.copy())
        return np.array([[[100, 50], [220, 50], [220, 80], [100, 80]]],
                        dtype=np.float32), 0.01

    def text_rec(self, crops):
        self.rec_seen.extend(c.copy() for c in crops)
        return [("Hello world", 0.96) for _ in crops], 0.01

    def __call__(self, img, **kw):
        raise AssertionError("combined call should not run when decoupled")


def test_decoupled_det_flat_rec_clean_and_light_panel():
    det_seen, rec_seen = [], []
    e = ocrd_win.RapidEngine.__new__(ocrd_win.RapidEngine)
    e.Image, e.np = Image, np
    e.gray_ok, e.gray_trials, e._cls_kw = True, 3, {"use_cls": False}
    e.mode, e.empty_run, e._decoupled = "cpu", 0, True
    e.ocr = _DecoupledOcr(det_seen, rec_seen)
    with tempfile.TemporaryDirectory() as tmp:
        # 1. Dark dialogue frame with colored text patch at (100..220, 50..80)
        dark = Image.new("RGB", (640, 360), (20, 20, 20))
        for x in range(110, 210):
            for y in range(55, 75):
                dark.putpixel((x, y), (240, 180, 40))   # gold nameplate
        p_dark = Path(tmp) / "dark.png"
        dark.save(p_dark)
        blocks = e.recognize(p_dark)
        assert len(blocks) == 1 and blocks[0]["text"] == "Hello world"
        # text_det returns float32 ndarrays: every field must be plain JSON
        import json
        assert json.loads(json.dumps(blocks)) == blocks
        # det saw the flattened gray image (background lifted to HP_OFFSET=40)
        assert int(det_seen[0][0, 0, 0]) == ocrd_win.HP_OFFSET
        # rec saw the clean unflattened BGR crop (gold RGB 240,180,40 -> BGR 40,180,240)
        crop = rec_seen[0]
        assert crop.ndim == 3 and crop.shape[2] == 3 and crop.flags["C_CONTIGUOUS"]
        center_px = crop[crop.shape[0] // 2, crop.shape[1] // 2]
        assert int(center_px[2]) > 200 and int(center_px[0]) < 80

        # 2. Light UI panel (dark text on cream/white) -> det gets clean raw
        light = Image.new("RGB", (640, 360), (240, 240, 235))
        for x in range(110, 210):
            for y in range(55, 75):
                light.putpixel((x, y), (30, 30, 30))
        p_light = Path(tmp) / "light.png"
        light.save(p_light)
        blocks2 = e.recognize(p_light)
        assert len(blocks2) == 1
        # det saw unflattened light background (~235-240), NOT flattened 40
        assert int(det_seen[1][0, 0, 0]) >= 230


def test_init_rapid_falls_back_on_unsupported_det_tuning():
    calls = []

    def fake_rapid(**kw):
        calls.append(kw)
        if "det_limit_type" in kw:
            raise TypeError("unexpected keyword argument 'det_limit_type'")
        return "ok"

    out = ocrd_win._init_rapid(fake_rapid, {"det_use_dml": True},
                               {"det_limit_type": "max",
                                "det_limit_side_len": 1280})
    assert out == "ok" and len(calls) == 2 and calls[1] == {"det_use_dml": True}


def test_crop_for_rec_stretches_low_contrast_only():
    # High-contrast crop is returned untouched
    hi = np.full((30, 100, 3), 20, dtype=np.uint8)
    hi[5:25, 10:90] = 240
    pts = [[10, 5], [90, 5], [90, 25], [10, 25]]
    c_hi = ocrd_win._crop_for_rec(hi, pts, np)
    assert c_hi.min() == 20 and c_hi.max() == 240
    # Low-contrast bright-sky crop (220 vs 250) is linearly stretched
    lo = np.full((30, 100, 3), 220, dtype=np.uint8)
    lo[8:22, 20:80] = 250
    c_lo = ocrd_win._crop_for_rec(lo, pts, np)
    assert int(c_lo.min()) == 0 and int(c_lo.max()) == 255


def test_pad_vertical_median_preserves_width_and_uses_border_color():
    crop = np.full((30, 90, 3), (40, 80, 120), dtype=np.uint8)
    crop[6:24, 10:80] = 255
    padded = ocrd_win._pad_vertical_median(crop, np)
    assert padded.flags["C_CONTIGUOUS"]
    assert padded.shape == (30 + 2 * 5, 90, 3)
    assert np.array_equal(padded[0, 0], np.array([40, 80, 120], dtype=np.uint8))
    assert np.array_equal(padded[-1, 0], np.array([40, 80, 120], dtype=np.uint8))
    assert np.array_equal(padded[5:35], crop)


def test_decoupled_retries_narrow_low_conf_word_crops_only():
    rec_calls = []

    class _StubOcr:
        def text_det(self, img):
            # 0: narrow low-conf word (should retry & improve)
            # 1: narrow low-conf single glyph (skip retry: <2 letters)
            # 2: wide low-conf line (skip retry: aspect > 6)
            # 3: narrow high-conf word (skip retry: conf >= 0.80)
            return np.array([
                [[100, 50], [185, 50], [185, 74], [100, 74]],
                [[100, 90], [125, 90], [125, 114], [100, 114]],
                [[100, 130], [400, 130], [400, 154], [100, 154]],
                [[100, 170], [185, 170], [185, 194], [100, 194]],
            ], dtype=np.float32), 0.01

        def text_rec(self, crops):
            rec_calls.append([c.shape for c in crops])
            if len(rec_calls) == 1:
                return [("VoW-", 0.62), ("×", 0.65),
                        ("a long shaky line", 0.70), ("Auto", 0.99)], 0.01
            return [("vow—", 0.90)], 0.01

    e = ocrd_win.RapidEngine.__new__(ocrd_win.RapidEngine)
    e.Image, e.np = Image, np
    e.gray_ok, e.gray_trials, e._cls_kw = True, 3, {"use_cls": False}
    e.mode, e.empty_run, e._decoupled = "cpu", 0, True
    e.ocr = _StubOcr()
    with tempfile.TemporaryDirectory() as tmp:
        img = Image.new("RGB", (640, 360), (30, 30, 30))
        p = Path(tmp) / "f.png"
        img.save(p)
        blocks = e.recognize(p)
    assert len(rec_calls) == 2
    assert len(rec_calls[1]) == 1
    assert rec_calls[1][0][0] > rec_calls[0][0][0]
    by_text = {b["text"]: b["confidence"] for b in blocks}
    assert by_text["vow—"] == 0.90 and "VoW-" not in by_text
    assert by_text["×"] == 0.65 and by_text["Auto"] == 0.99


def test_optional_retry_preserves_first_read_on_error_or_symbol_noise():
    e = ocrd_win.RapidEngine.__new__(ocrd_win.RapidEngine)
    e.np, e._decoupled = np, True
    e.ocr = _DecoupledOcr([], [])
    img = np.zeros((360, 640, 3), dtype=np.uint8)
    for retry in (RuntimeError("decoder failed"), ([("—", .99)], .01)):
        e.ocr.text_rec = Mock(side_effect=[([("vow—", .64)], .01), retry])
        rows = e._run_decoupled(img, img)
        assert e.ocr.text_rec.call_count == 2
        assert e._decoupled and rows[0][1:] == ("vow—", .64)


def test_slow_rapid_is_better_than_no_engine():
    rapid = Mock(mode="cpu")
    with patch.dict(ocrd_win.os.environ, HOYOVOICE_OCR_ENGINE="auto"), \
            patch.object(ocrd_win, "RapidEngine", return_value=rapid), \
            patch.object(ocrd_win, "_benchmark", return_value=ocrd_win.AUTO_MAX_MS + 1), \
            patch.object(ocrd_win, "WindowsEngine", side_effect=ImportError("no winsdk")):
        assert ocrd_win.make_engine() is rapid


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
