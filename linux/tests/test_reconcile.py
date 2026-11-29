import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from isp_core import Reconciler, config_valid


class PolicyTests(unittest.TestCase):
    def test_global_preserves_user_intent_despite_late_focus_observation(self):
        p = Reconciler("ko")
        p.focus(1, "editor")
        self.assertFalse(p.observe("en"))
        self.assertEqual(p.desired, "ko")
        p.settling = False
        p.focus(2, "terminal")
        self.assertEqual(p.desired, "ko")

    def test_new_focus_cancels_old_selection(self):
        p = Reconciler("ko", rules={"terminal": "en"})
        old = p.focus(1, "editor")
        new = p.focus(2, "terminal")
        self.assertFalse(p.valid(old))
        self.assertTrue(p.valid(new))
        self.assertEqual(p.desired, "en")

    def test_rapid_toggle_keeps_latest_intent(self):
        p = Reconciler("en")
        first = p.choose("ko")
        second = p.choose("en")
        p.observe("ko")
        self.assertFalse(p.valid(first))
        self.assertTrue(p.valid(second))
        self.assertEqual(p.desired, "en")

    def test_per_app_memory(self):
        p = Reconciler("en", "remember")
        p.focus(1, "editor")
        p.choose("ko")
        p.focus(2, "terminal")
        p.choose("en")
        p.focus(1, "editor")
        self.assertEqual(p.desired, "ko")

    def test_same_app_different_window_still_reconciles(self):
        p = Reconciler("ko")
        a = p.focus(1, "editor")
        b = p.focus(2, "editor")
        self.assertNotEqual(a, b)
        self.assertEqual(p.desired, "ko")

    def test_default_source_is_not_a_language_lock(self):
        p = Reconciler("en", rules={"editor": "ko"})
        p.focus(1, "editor")
        p.choose("en")
        p.settling = False
        p.observe("en")
        self.assertEqual(p.desired, "en")
        p.focus(2, "other")
        p.focus(1, "editor")
        self.assertEqual(p.desired, "ko")

    def test_disconnection_is_not_an_english_choice(self):
        p = Reconciler("ko")
        p.observe(None)
        self.assertEqual(p.desired, "ko")

    def test_ignore_rule_does_not_request_selection(self):
        p = Reconciler("ko", rules={"game": "ignore"})
        self.assertIsNone(p.focus(1, "game"))
        self.assertFalse(p.settling)

    def test_invalid_configuration_is_rejected(self):
        with self.assertRaises(ValueError):
            config_valid({"schema_version": 1, "default_mode": "script"})


if __name__ == "__main__":
    unittest.main()
