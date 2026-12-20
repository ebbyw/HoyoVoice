"""Exercise selection changes while a name or description is being rendered."""
import unittest
from unittest.mock import Mock, patch

from hud_reader import DESCRIPTION, ITEM, HudReader


class InventoryPlayback(unittest.TestCase):
    def setUp(self):
        self.reader = HudReader()
        self.addCleanup(self.reader.worker.shutdown)
        self.profile = Mock()
        self.render = Mock(return_value=[1])
        self.enable(ITEM, DESCRIPTION)
        clock = patch("hud_reader.time.monotonic", return_value=0.)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def enable(self, *features):
        self.reader.configure("genshin", features.__contains__)

    def frame(self, at, name="", text=""):
        self.clock.return_value = at
        self.profile.inventory_detail.return_value = (name, text) if name else None
        self.reader.observe(self.profile, [1])

    def poll(self):
        return self.reader.poll(self.render, lambda text: text.split("|"))

    def finish(self):
        self.reader.pending[-1].result(timeout=3)
        return self.poll()

    def test_names_only_and_rapid_scrolling(self):
        self.enable(ITEM)
        for i, item in enumerate(("Map", "Map", "Key", "Key", "Horn")):
            self.frame(i / 4, item, "Details")
            self.assertIsNone(self.poll())
        self.render.assert_not_called()
        self.frame(1.6, "Horn")
        self.assertIsNone(self.poll())
        self.frame(1.8, "Horn")
        self.assertEqual(self.finish()[2], "Horn")
        self.frame(4, "Horn", "Details")
        self.assertIsNone(self.poll())
        self.render.assert_called_once_with("Horn")

    def test_description_only_and_adjacent_items(self):
        self.enable(DESCRIPTION)
        self.frame(0, "Note I", "Read this.")
        self.frame(.6, "Note I", "Read this.")
        self.assertIsNone(self.poll())
        self.render.assert_not_called()
        self.frame(1, "Note I", "Read this.")
        self.poll()
        self.assertEqual(self.finish()[2], "Read this.")
        self.frame(2, "Note II", "Read this.")
        self.frame(3, "Note II", "Read this.")
        self.poll()
        self.assertEqual(self.finish()[2], "Read this.")
        self.frame(4, "Note II", "Read this")
        self.frame(5, "Note II", "Read this")
        self.assertIsNone(self.poll())
        self.assertEqual(self.render.call_count, 2)

    def test_name_first_then_chunks_and_exit(self):
        for t in (0, 1):
            self.frame(t, "Lens", "First.|Second.|Last.")
        self.poll()
        self.assertEqual(self.finish()[2], "Lens")
        self.poll()
        self.assertEqual(self.finish()[2], "First.")
        self.assertEqual(self.finish()[2], "Second.")
        self.frame(2)
        self.assertIsNone(self.poll())
        self.frame(3)
        self.assertTrue(self.reader.invalidated(DESCRIPTION, "lens"))
        self.assertIsNone(self.reader.pending)

    def test_cancel_stale_and_disable_mid_read(self):
        self.enable(DESCRIPTION)
        for t in (0, 1):
            self.frame(t, "Lens", "Old.|Stale.")
        self.poll()
        self.frame(2, "Book", "New.|More.")
        self.assertIsNone(self.reader.pending)
        self.frame(3, "Book", "New.|More.")
        self.poll()
        self.assertEqual(self.finish()[2], "New.")
        self.enable(ITEM)
        self.assertTrue(self.reader.invalidated(DESCRIPTION, "book"))
        self.assertIsNone(self.reader.pending)
        self.assertFalse(self.reader.remaining)

    def test_title_jitter_keeps_the_next_chunk(self):
        self.enable(DESCRIPTION)
        for t in (0, 1):
            self.frame(t, "Lens", "First.|Second.")
        self.poll()
        self.assertEqual(self.finish()[2], "First.")
        self.frame(2, "Lcns", "First.|Second.")
        self.assertFalse(self.reader.invalidated(DESCRIPTION, "lens"))
        self.assertIsNone(self.poll())
        self.frame(3, "Lens", "First.|Second.")
        self.assertEqual(self.finish()[2], "Second.")
        self.frame(4, "Book", "New.")
        self.frame(5, "Book", "New.")
        self.assertTrue(self.reader.invalidated(DESCRIPTION, "lens"))

    def test_incomplete_or_changing_description(self):
        self.enable(DESCRIPTION)
        for t, text in enumerate(("", "", "Short", "Complete", "Complete")):
            self.frame(t, "Book", text)
            self.assertIsNone(self.poll())
        self.frame(5, "Book", "Changed")
        self.assertIsNone(self.reader.pending)
        self.assertIsNone(self.poll())
        self.frame(6, "Book", "Changed")
        self.poll()
        self.assertEqual(self.finish()[2], "Changed")


if __name__ == "__main__":
    unittest.main()
