"""Full-frame reads bypass cached OCR without creating another image."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from screen_capture import recognize_screen


class ScreenCaptureTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.frame = Path(folder.name) / "live_frame.jpg"
        self.frame.write_bytes(b"frame")
        self.ocr = Mock()

    def test_static_frame_is_recognized_again_without_a_crop(self):
        blocks = [{"text": "Inventory"}]
        self.ocr.recognize.side_effect = [blocks, []]
        self.assertIs(recognize_screen(self.ocr, self.frame), blocks)
        self.assertEqual(recognize_screen(self.ocr, self.frame), [])
        self.assertEqual(self.ocr.recognize.call_count, 2)
        for args in self.ocr.recognize.call_args_list:
            self.assertEqual(args.args, (self.frame, None))
        self.assertEqual(list(self.frame.parent.iterdir()), [self.frame])
        self.assertEqual(self.frame.read_bytes(), b"frame")

    def test_missing_empty_or_stale_frame_skips_ocr(self):
        with patch("screen_capture.time.time", return_value=self.frame.stat().st_mtime + 11):
            with self.assertRaisesRegex(RuntimeError, "Capture lost"):
                recognize_screen(self.ocr, self.frame)
        self.frame.write_bytes(b"")
        with self.assertRaisesRegex(RuntimeError, "Capture lost"):
            recognize_screen(self.ocr, self.frame)
        with self.assertRaisesRegex(RuntimeError, "No capture frame"):
            recognize_screen(self.ocr, self.frame.with_name("missing.jpg"))
        self.ocr.recognize.assert_not_called()

    def test_daemon_failure_is_distinct_from_no_text_and_private(self):
        self.ocr.recognize.side_effect = [None, OSError("private OCR data")]
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "^Screen recognition failed. Try again.$"):
                recognize_screen(self.ocr, self.frame)


if __name__ == "__main__":
    unittest.main()
