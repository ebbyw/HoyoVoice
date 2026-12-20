"""Exercise the on-demand reader without a camera, OCR daemon or audio device."""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock

from screen_reader import ScreenReader, chunks


def boxes(*lines):
    return [dict(text=line, x=.2, y=.9-.08*i, w=.45, h=.03)
            for i, line in enumerate(lines)]


class Player:
    t_play = None
    playing = screen_playing = False

    def __init__(self):
        self.clips = []

    def play(self, audio, qr, features):
        assert qr and features == ("read_screen",)
        self.clips.append(audio)
        self.playing = self.screen_playing = True

    def stop(self):
        self.playing = self.screen_playing = False

    def screen_audio(self, text):
        return text


class ScreenTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.frame = Path(tmp.name) / "frame.jpg"
        self.frame.write_bytes(b"image")
        self.reader = ScreenReader()
        self.addCleanup(self.reader.worker.shutdown)
        self.player = Player()
        self.ocr = Mock()

    def tick(self):
        self.reader.advance(self.player, self.ocr, self.frame)

    def request(self, *text):
        self.reader.request(self.player)
        self.ocr.recognize.return_value = boxes(*text)
        self.tick()

    def render(self):
        self.tick()
        if self.reader.job:
            self.reader.job.result(timeout=3)
            self.tick()

    def test_one_frame_until_replaced(self):
        self.request("Inventory", "Book", "Owned 2")
        self.render()
        self.assertEqual(self.player.clips, ["Inventory."])
        self.render()
        self.assertEqual(len(self.player.clips), 1)
        self.player.stop()
        self.tick()
        self.assertEqual(self.player.clips[-1], "Book. Owned 2.")
        self.ocr.recognize.assert_called_once_with(self.frame, None)
        self.request("Map")
        self.assertFalse(self.player.playing)
        self.render()
        self.player.stop()
        self.tick()
        self.assertFalse(self.reader.active)
        self.assertEqual(self.player.clips[-1], "Map.")

    def test_newer_audition_wins_before_first_chunk(self):
        self.request("Waiting")
        self.player.playing = True
        self.player.t_play = 5.
        self.tick()
        self.assertFalse(self.reader.active)
        self.assertTrue(self.player.playing)
        self.assertFalse(self.player.clips)
        self.request("Intentional replacement")
        self.render()
        self.assertEqual(self.player.clips, ["Intentional replacement."])

    def test_replace_during_synthesis(self):
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def slow(text):
            started.set()
            release.wait(3)
            return text

        self.player.screen_audio = slow
        self.request("Old screen")
        self.tick()
        self.assertTrue(started.wait(3))
        self.request("New screen")
        release.set()
        self.render()
        self.assertEqual(self.player.clips, ["New screen."])
        self.reader.cancel(self.player)
        self.assertFalse(self.player.playing)
        self.assertFalse(self.reader.active)

    def test_empty_and_failure(self):
        self.request()
        self.assertEqual(self.reader.status, "No text found.")
        self.assertFalse(self.reader.active)
        self.player.screen_audio = Mock(side_effect=RuntimeError("Private data"))
        self.request("Private data")
        self.tick()
        if self.reader.job:
            with self.assertRaises(RuntimeError):
                self.reader.job.result(timeout=3)
            self.tick()
        self.assertFalse(self.reader.active)
        self.assertNotIn("Private", self.reader.status)
        self.assertFalse(self.player.clips)

    def test_long_block(self):
        self.assertGreater(len(list(chunks("label " * 100))), 1)


if __name__ == "__main__":
    unittest.main()
