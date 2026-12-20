"""HUD reads must still be visible after OCR stabilization and synthesis."""
import unittest
from unittest.mock import Mock

from hud_reader import HudReader, OBJECTIVE, PROMPT


class HudTests(unittest.TestCase):
    def setUp(self):
        self.reader = HudReader()
        self.addCleanup(self.reader.worker.shutdown)
        self.reader.configure("genshin", lambda _: True)
        self.profile = Mock()
        self.profile.inventory_detail.return_value = None
        self.render = Mock(return_value=[1])

    def frame(self, action="", goal=""):
        self.profile.tracked_objective.return_value = goal
        self.profile.interaction_prompt.return_value = action
        self.reader.observe(self.profile, [1])

    def spoken(self):
        self.assertIsNone(self.reader.poll(self.render))
        self.reader.pending[-1].result(timeout=3)
        return self.reader.poll(self.render)

    def test_collapse_and_distance(self):
        self.frame(goal="Lake\nCross the bridge")
        self.assertIsNone(self.reader.poll(self.render))
        self.render.assert_not_called()
        self.frame(goal="Cross the bridge")
        self.assertEqual(self.spoken()[2], "Quest. Lake. Cross the bridge")
        for goal in ["", "", "Cross the bridge", "Cross the bridge!"]:
            self.frame(goal=goal)
            self.assertIsNone(self.reader.poll(self.render))
        for n in (1, 2):
            for _ in range(2):
                self.frame(goal=f"Gather wood ({n}/3)")
            self.assertEqual(self.spoken()[0], OBJECTIVE)

    def test_prompt_reentry_and_priority(self):
        for _ in range(2):
            self.frame("Open", "Find a key")
        self.assertEqual(self.spoken()[0], PROMPT)
        self.assertEqual(self.spoken()[0], OBJECTIVE)
        self.frame()
        self.assertFalse(self.reader.invalidated(PROMPT, "open"))
        self.frame("Open")
        self.frame("Open")
        self.assertIsNone(self.reader.poll(self.render))
        self.frame()
        self.frame()
        self.assertTrue(self.reader.invalidated(PROMPT, "open"))
        self.frame("Open")
        self.frame("Open")
        self.assertEqual(self.spoken()[2], "Interaction. Open")

    def test_return_after_replacement_before_it_speaks(self):
        self.frame("Open")
        self.frame("Open")
        self.assertEqual(self.spoken()[2], "Interaction. Open")
        self.frame("Inspect")
        self.frame("Inspect")
        self.frame("Open")
        self.frame("Open")
        self.assertEqual(self.spoken()[2], "Interaction. Open")

    def test_stale_result_and_stop(self):
        self.frame("Talk")
        self.frame("Talk")
        self.reader.poll(self.render)
        self.reader.pending[-1].result(timeout=3)
        self.frame()
        self.assertIsNone(self.reader.poll(self.render))
        self.frame("Look")
        self.frame("Look")
        self.reader.poll(self.render)
        self.reader.cancel(dismiss=True)
        self.frame("Look")
        self.assertIsNone(self.reader.poll(self.render))

    def test_disable_and_game_switch(self):
        self.frame("Open", "Find a key")
        self.frame("Open", "Find a key")
        self.reader.poll(self.render)
        self.reader.configure("genshin", lambda key: key == OBJECTIVE)
        self.assertIsNone(self.reader.pending)
        self.assertEqual(self.spoken()[0], OBJECTIVE)
        self.reader.configure("hsr", lambda _: True)
        self.assertFalse(self.reader.cues)
        self.assertIsNone(self.reader.poll(self.render))


if __name__ == "__main__":
    unittest.main()
