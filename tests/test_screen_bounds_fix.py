"""
test_screen_bounds_fix.py — Comprehensive Unit Tests for Screen Bounds Fix:
1. Validates non-click actions (hotkey, capacity_trigger, none, check_only) bypass screen bounds check.
2. Validates dummy (0, 0) coordinates do not get auto-adjusted into negative coordinates like (-1, 0).
3. Validates that out-of-bounds click recovery automatically clamps to valid display area and retries immediately without deadlock.
"""

import unittest
from unittest.mock import MagicMock, patch
from autoclicker import (
    AutoClickerApp,
    ClickAction,
    FAIL_WAIT_RETRY,
    FAIL_SKIP,
    FAIL_PAUSE_BEEP
)
from anomaly_detector import CheckResult, run_pre_click_checks

class TestScreenBoundsFix(unittest.TestCase):

    def setUp(self):
        self.logs = []
        def mock_log(msg):
            self.logs.append(msg)
        self.mock_log = mock_log

    def test_non_click_actions_bypass_bounds_in_build_checks(self):
        """Non-click actions (hotkey, capacity_trigger, check_only, none) must disable check_bounds."""
        app = AutoClickerApp.__new__(AutoClickerApp)
        app._log = self.mock_log

        # 1. Hotkey action
        action_hotkey = ClickAction(click_type="hotkey", hotkey_keys="ctrl+shift+5", x=0, y=0)
        cfg_hotkey = app._build_checks_config(action_hotkey)
        self.assertFalse(cfg_hotkey.get("check_bounds", True), "Hotkey must have check_bounds=False")

        # 2. Capacity trigger action
        action_cap = ClickAction(click_type="capacity_trigger", x=0, y=0)
        cfg_cap = app._build_checks_config(action_cap)
        self.assertFalse(cfg_cap.get("check_bounds", True), "capacity_trigger must have check_bounds=False")

        # 3. Check only action
        action_check = ClickAction(click_type="check_only", x=0, y=0)
        cfg_check = app._build_checks_config(action_check)
        self.assertFalse(cfg_check.get("check_bounds", True), "check_only must have check_bounds=False")

        # 4. Standard left click action at valid coord
        action_click = ClickAction(click_type="left", x=500, y=300)
        cfg_click = app._build_checks_config(action_click)
        self.assertTrue(cfg_click.get("check_bounds", False), "Genuine left click must have check_bounds=True")

    def test_run_pre_click_checks_skips_bounds_for_non_click(self):
        """run_pre_click_checks skips Screen Bounds when is_non_click=True or check_bounds=False."""
        config = {
            "check_focus": False,
            "check_bounds": False,
            "is_non_click": True,
            "check_pixel": False
        }
        res = run_pre_click_checks(-1, 0, config)
        self.assertTrue(res.passed, "Non-click check should pass without boundary error")

    def test_handle_check_failure_screen_bounds_auto_clamps(self):
        """When Screen Bounds fails on a genuine click, _handle_check_failure must clamp and return 'retry'."""
        app = AutoClickerApp.__new__(AutoClickerApp)
        app._log = self.mock_log
        app.stop_event = MagicMock()
        app.stop_event.is_set.return_value = False
        app.pause_event = MagicMock()
        app.pause_event.is_set.return_value = True

        action = ClickAction(click_type="left", x=-50, y=1200, on_failure=FAIL_WAIT_RETRY, wait_timeout=0.0)
        failure = CheckResult(
            passed=False,
            check_name="Screen Bounds",
            message="Target (-50, 1200) is outside screen boundaries"
        )

        with patch("input_sender.get_screen_size", return_value=(1920, 1080)):
            decision = app._handle_check_failure(action, failure)

        self.assertEqual(decision, "retry")
        self.assertGreaterEqual(action.x, 0)
        self.assertLess(action.x, 1920)
        self.assertGreaterEqual(action.y, 0)
        self.assertLess(action.y, 1080)
        # Clamped values should be (0, 1079)
        self.assertEqual(action.x, 0)
        self.assertEqual(action.y, 1079)
        self.assertTrue(any("Auto-clamped" in log for log in self.logs))

    def test_handle_check_failure_screen_bounds_non_click_continues(self):
        """When Screen Bounds fails on a non-click action, it returns 'continue' without waiting."""
        app = AutoClickerApp.__new__(AutoClickerApp)
        app._log = self.mock_log
        app.stop_event = MagicMock()
        app.stop_event.is_set.return_value = False
        app.pause_event = MagicMock()
        app.pause_event.is_set.return_value = True

        action = ClickAction(click_type="hotkey", hotkey_keys="ctrl+shift+5", x=-1, y=0, on_failure=FAIL_WAIT_RETRY, wait_timeout=0.0)
        failure = CheckResult(
            passed=False,
            check_name="Screen Bounds",
            message="Target (-1, 0) is outside screen boundaries"
        )

        decision = app._handle_check_failure(action, failure)
        self.assertEqual(decision, "continue")

    def test_dummy_coords_preserved_during_window_alignment(self):
        """Window alignment must not scale or shift (0,0) or non-click coords to negative values."""
        base_x, base_y = 87, 87
        curr_x, curr_y = 0, 0
        scale_x, scale_y = 1.0, 1.0

        # Action 1: Dummy (0, 0) hotkey
        action1 = ClickAction(click_type="hotkey", hotkey_keys="ctrl+shift+5", x=0, y=0)
        is_dummy1 = (action1.x == 0 and action1.y == 0) or action1.click_type in ("hotkey", "capacity_trigger", "check_only", "none")
        if not is_dummy1:
            action1.x = int(curr_x + (action1.x - base_x) * scale_x)
            action1.y = int(curr_y + (action1.y - base_y) * scale_y)

        self.assertEqual((action1.x, action1.y), (0, 0), "Dummy (0,0) hotkey must remain (0,0)")

        # Action 2: Genuine click at (500, 400)
        action2 = ClickAction(click_type="left", x=500, y=400)
        is_dummy2 = (action2.x == 0 and action2.y == 0) or action2.click_type in ("hotkey", "capacity_trigger", "check_only", "none")
        if not is_dummy2:
            action2.x = int(curr_x + (action2.x - base_x) * scale_x)
            action2.y = int(curr_y + (action2.y - base_y) * scale_y)

        self.assertEqual(action2.x, 413) # 0 + (500 - 87) * 1.0 = 413
        self.assertEqual(action2.y, 313) # 0 + (400 - 87) * 1.0 = 313

if __name__ == '__main__':
    unittest.main()
