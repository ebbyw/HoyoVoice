"""Run with python tools/test_accessibility.py."""
import json
import unittest

from accessibility import action_allowed, active, normalize, validate


class AccessibilityTests(unittest.TestCase):
    def test_only_literal_true_opts_in(self):
        defaults = normalize(None)
        self.assertFalse(any(defaults.values()))
        for raw in (None, [], "true", {}, {"enabled": 1, "repeat": "true"}):
            self.assertEqual(normalize(raw), defaults)
            self.assertFalse(action_allowed(raw, "repeat"))
        self.assertFalse(active({"enabled": True, "unknown": True}, "unknown"))

    def test_save_requires_all_known_booleans(self):
        valid = normalize({"enabled": True})
        self.assertEqual(validate(valid), valid)
        for raw in (None, [], {}, {"enabled": True}, dict(valid, extra=False),
                    dict(valid, enabled=1), dict(valid, status="false")):
            with self.assertRaises(ValueError):
                validate(raw)

    def test_master_preserves_independent_preferences_across_restart(self):
        for key in ("speaker_names", "longer_choices", "number_choices", "status",
                    "tracked_objectives", "interaction_prompts",
                    "highlighted_items", "item_descriptions"):
            saved = validate(normalize({key: True}))
            loaded = normalize(json.loads(json.dumps(saved)))
            self.assertFalse(active(loaded, key))
            loaded["enabled"] = True
            self.assertEqual({k for k in loaded if active(loaded, k)}, {key, "enabled"})

    def test_screen_reading_does_not_enable_automatic_genshin_announcements(self):
        loaded = normalize({"enabled": True, "read_screen": True, "status": True})
        self.assertTrue(action_allowed(loaded, "read_screen"))
        for key in ("tracked_objectives", "interaction_prompts",
                    "highlighted_items", "item_descriptions"):
            self.assertFalse(loaded[key])
            self.assertFalse(action_allowed(dict(loaded, **{key: True}), key))

    def test_existing_genshin_preferences_leave_inventory_off(self):
        old = {"enabled": True, "interaction_prompts": True, "tracked_objectives": True}
        loaded = normalize(old)
        self.assertFalse(loaded["highlighted_items"])
        self.assertFalse(loaded["item_descriptions"])
        self.assertTrue(active(loaded, "interaction_prompts"))

    def test_upgrading_keeps_screen_reading_off(self):
        old = {"enabled": True, "shortcuts": True, "repeat": True}
        loaded = normalize(old)
        self.assertTrue(action_allowed(loaded, "repeat"))
        self.assertFalse(loaded["read_screen"])
        self.assertFalse(loaded["shortcut_read_screen"])
        loaded["read_screen"] = True
        self.assertTrue(action_allowed(loaded, "read_screen"))
        self.assertFalse(action_allowed(loaded, "read_screen", shortcut=True))

    def test_buttons_and_shortcuts_are_gated_separately(self):
        prefs = dict.fromkeys(normalize(None), True)
        self.assertFalse(action_allowed(prefs, "pause"))
        self.assertFalse(action_allowed(prefs, "status"))
        for action in ("repeat", "stop", "pause", "read_screen"):
            self.assertTrue(action_allowed(prefs, action, shortcut=True))
            for key in ("enabled", "shortcuts", "shortcut_" + action):
                off = dict(prefs, **{key: False})
                self.assertFalse(action_allowed(off, action, shortcut=True))
                self.assertEqual(action_allowed(off, action), key != "enabled" and action != "pause")
            if action != "pause":
                off = dict(prefs, **{action: False})
                self.assertFalse(action_allowed(off, action))
                self.assertFalse(action_allowed(off, action, shortcut=True))


if __name__ == "__main__":
    unittest.main()
