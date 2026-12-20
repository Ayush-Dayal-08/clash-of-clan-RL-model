"""
test_common_work_mode.py — Unit Tests for Common / Daily Life Automation Mode
Validates:
1. Mode switching to 'common' (and aliases 'daily', 'desktop', 'work').
2. Bypassing BlueStacks focus enforcement and screen bounds checks in common mode.
3. Disabling CoC-specific features (cloud waiting, loot reading, wall dumping, window alignment).
4. Full persistence of 'common' village mode in sequence files.
"""

import unittest
import json
import os
import tempfile
import threading
from unittest.mock import MagicMock, patch
from autoclicker import (
    AutoClickerApp,
    ClickAction,
)
from anomaly_detector import run_pre_click_checks


class TestCommonWorkMode(unittest.TestCase):

    def setUp(self):
        self.logs = []
        def mock_log(msg):
            self.logs.append(msg)
        self.mock_log = mock_log

    def test_set_village_mode_common(self):
        """Validates that set_village_mode accepts 'common' and daily aliases and updates UI state."""
        app = AutoClickerApp.__new__(AutoClickerApp)
        app._log = self.mock_log
        app.village_mode = "home"
        app.village_mode_var = MagicMock()
        app.btn_mode_home = MagicMock()
        app.btn_mode_builder = MagicMock()
        app.btn_mode_common = MagicMock()
        app.dark_box = MagicMock()
        app.sess_box = MagicMock()
        app.loot_tracker = MagicMock()
        app.floating_hud = MagicMock()
        app.wall_dumper = MagicMock()
        app.telegram_bot = MagicMock()
        app.telegram_bot.config = {}

        # 1. Switch to 'common'
        app.set_village_mode("common")
        self.assertEqual(app.village_mode, "common")
        app.village_mode_var.set.assert_called_with("common")
        app.btn_mode_common.config.assert_called_with(bg="#1976d2", fg="#ffffff", activebackground="#1565c0", activeforeground="#ffffff")
        app.dark_box.pack_forget.assert_called()
        self.assertTrue(any("Common Work" in log for log in self.logs))

        # 2. Switch using alias 'daily'
        app.set_village_mode("daily")
        self.assertEqual(app.village_mode, "common")

        # 3. Switch using alias 'desktop'
        app.set_village_mode("desktop")
        self.assertEqual(app.village_mode, "common")

    def test_build_checks_config_disables_focus_and_bounds_in_common_mode(self):
        """In common mode, pre-click checks must disable check_focus and check_bounds for all operations."""
        app = AutoClickerApp.__new__(AutoClickerApp)
        app._log = self.mock_log
        app.village_mode = "common"

        # Standard left click on arbitrary screen coordinate
        action_click = ClickAction(click_type="left", x=1200, y=800, check_focus=True, check_bounds=True)
        cfg = app._build_checks_config(action_click)

        self.assertFalse(cfg["check_focus"], "Common mode must disable check_focus")
        self.assertFalse(cfg["check_bounds"], "Common mode must disable check_bounds")

    def test_run_pre_click_checks_bypasses_bluestacks_focus_when_disabled(self):
        """When check_focus is False, run_pre_click_checks must succeed even if BlueStacks is NOT focused."""
        checks_config = {
            "check_focus": False,
            "check_bounds": False,
            "check_pixel": False,
        }
        with patch("anomaly_detector.check_bluestacks_focus", return_value=False) as mock_focus:
            result = run_pre_click_checks(500, 300, checks_config)
            mock_focus.assert_not_called()
            self.assertTrue(result.passed, "Check must pass without requiring BlueStacks focus")

    def test_run_standalone_sequence_common_mode_skips_focus_and_scaling(self):
        """Standalone execution of a common mode sequence must NOT focus BlueStacks or modify coordinates."""
        app = AutoClickerApp.__new__(AutoClickerApp)
        app._log = self.mock_log
        app.stop_event = threading.Event()
        app.pause_event = threading.Event()
        app.pause_event.set()
        app.is_running = False
        app.click_actions = []
        app.baseline_window_rect = None
        app.set_village_mode = MagicMock()

        # Mock sequence file
        seq_data = {
            "village_mode": "common",
            "baseline_window_rect": {"x": 100, "y": 100, "w": 1000, "h": 600},
            "actions": [
                {
                    "x": 250, "y": 350, "click_type": "left", "delay_to_next": 0.01,
                    "repeat": 1, "description": "Desktop Click"
                }
            ]
        }

        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(seq_data, f)
            temp_path = f.name

        try:
            with patch("anomaly_detector.focus_bluestacks_window") as mock_focus:
                with patch("anomaly_detector.get_bluestacks_rect", return_value=(300, 300, 1200, 800)):
                    with patch.object(app, "_perform_click", return_value=("next", 1)) as mock_click:
                        success = app.run_standalone_sequence(temp_path)
                        self.assertTrue(success)
                        # Ensure focus_bluestacks_window was NEVER called
                        mock_focus.assert_not_called()
                        # Ensure click action preserved exact recorded coordinates (250, 350) without scaling
                        self.assertEqual(mock_click.call_count, 1)
                        executed_action = mock_click.call_args[0][0]
                        self.assertEqual(executed_action.x, 250)
                        self.assertEqual(executed_action.y, 350)
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

    def test_wait_and_update_loot_immediate_exit_in_common_mode(self):
        """In common mode, _wait_and_update_loot must exit immediately without cloud polling."""
        app = AutoClickerApp.__new__(AutoClickerApp)
        app._log = self.mock_log
        app.village_mode = "common"
        app.stop_event = threading.Event()

        # Should immediately return False with zero wait
        res = app._wait_and_update_loot(iteration=1, max_wait_sec=12.0)
        self.assertFalse(res)
        self.assertEqual(len(self.logs), 0, "No cloud waiting logs should be emitted in common mode")

    def test_auto_wall_dump_disabled_in_common_mode(self):
        """_check_and_run_auto_wall_dump must immediately return False in common mode."""
        app = AutoClickerApp.__new__(AutoClickerApp)
        app._log = self.mock_log
        app.village_mode = "common"
        app.auto_wall_dump_var = MagicMock()
        app.auto_wall_dump_var.get.return_value = True

        res = app._check_and_run_auto_wall_dump()
        self.assertFalse(res)

    def test_save_and_load_sequence_common_mode(self):
        """Saving in common mode sets baseline_window_rect to None and restores village_mode='common' on load."""
        app = AutoClickerApp.__new__(AutoClickerApp)
        app._log = self.mock_log
        app.village_mode = "common"
        app.baseline_window_rect = None
        app.click_actions = [ClickAction(click_type="left", x=100, y=200, description="Test Action")]
        app.loop_mode_var = MagicMock()
        app.loop_mode_var.get.return_value = "infinite"
        app.loop_count_var = MagicMock()
        app.loop_count_var.get.return_value = "5"
        app.duration_var = MagicMock()
        app.duration_var.get.return_value = "30"
        app.human_mode_var = MagicMock()
        app.human_mode_var.get.return_value = False
        app.speed_var = MagicMock()
        app.speed_var.get.return_value = "1.0"
        app.overshoot_var = MagicMock()
        app.overshoot_var.get.return_value = "0"
        app.countdown_var = MagicMock()
        app.countdown_var.get.return_value = "0"
        app.beep_var = MagicMock()
        app.beep_var.get.return_value = False
        app.emergency_watchdog_var = MagicMock()
        app.emergency_watchdog_var.get.return_value = False
        app.watchdog_timeout_var = MagicMock()
        app.watchdog_timeout_var.get.return_value = "5"
        app.auto_track_loot_var = MagicMock()
        app.auto_track_loot_var.get.return_value = False
        app.auto_wall_dump_var = MagicMock()
        app.auto_wall_dump_var.get.return_value = False

        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            temp_path = f.name

        try:
            with patch("autoclicker.filedialog.asksaveasfilename", return_value=temp_path):
                app._save_sequence()

            # Read back saved file
            with open(temp_path, "r", encoding="utf-8") as f:
                saved = json.load(f)

            self.assertEqual(saved.get("village_mode"), "common")
            self.assertIsNone(saved.get("baseline_window_rect"), "Common mode should not store BlueStacks baseline rect")

            # Now test loading it back into a new app
            loader_app = AutoClickerApp.__new__(AutoClickerApp)
            loader_app._log = self.mock_log
            loader_app.village_mode = "home"
            loader_app.set_village_mode = MagicMock()
            loader_app.loop_mode_var = MagicMock()
            loader_app.loop_count_var = MagicMock()
            loader_app.duration_var = MagicMock()
            loader_app.human_mode_var = MagicMock()
            loader_app.speed_var = MagicMock()
            loader_app.overshoot_var = MagicMock()
            loader_app.countdown_var = MagicMock()
            loader_app.beep_var = MagicMock()
            loader_app.emergency_watchdog_var = MagicMock()
            loader_app.watchdog_timeout_var = MagicMock()
            loader_app._read_settings = MagicMock()
            loader_app._refresh_tree = MagicMock()
            loader_app.root = None

            ok = loader_app.load_sequence_file(temp_path)
            self.assertTrue(ok)
            loader_app.set_village_mode.assert_called_with("common")

        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

    def test_extract_numerical_code_various_formats(self):
        """Verifies regex extraction of numerical codes from varied SMS, OTP, and verification texts."""
        from code_reader import extract_numerical_code

        cases = [
            ("code: 123456", "123456"),
            ("code:123456", "123456"),
            ("Code: 987654", "987654"),
            ("Your verification code is: 482910. Do not share.", "482910"),
            ("OTP: 839 201", "839201"),
            ("code: 12-34-56", "123456"),
            ("Your login passcode is 001928", "001928"),
            ("code:000123", "000123"),
            ("Supercell ID verification code: 593812", "593812"),
            ("Please enter code 4492 to verify your account", "4492"),
            ("No digits here at all", None),
            ("", None),
        ]
        for text, expected in cases:
            extracted = extract_numerical_code(text)
            self.assertEqual(extracted, expected, f"Failed on input '{text}': expected {expected}, got {extracted}")

    def test_read_code_from_box_with_mocked_ocr(self):
        """Validates read_code_from_box capturing crop, extracting code, and setting clipboard."""
        import numpy as np
        from code_reader import read_code_from_box

        dummy_img = np.zeros((50, 200, 3), dtype=np.uint8)
        with patch("code_reader.capture_screen_rect", return_value=dummy_img):
            with patch("code_reader.ocr_image_text", return_value="Security code: 829401"):
                with patch("code_reader.set_clipboard_text", return_value=True) as mock_clip:
                    res = read_code_from_box((50, 50, 250, 100))
                    self.assertTrue(res["success"])
                    self.assertEqual(res["code"], "829401")
                    self.assertTrue(res["copied"])
                    mock_clip.assert_called_with("829401")

    def test_perform_click_read_code_success(self):
        """Validates execution of 'read_code' action type copying code and routing to next op."""
        app = AutoClickerApp.__new__(AutoClickerApp)
        app._log = self.mock_log
        app.stop_event = threading.Event()
        app.pause_event = threading.Event()
        app.pause_event.set()
        app.village_mode = "common"
        app._highlight_step = MagicMock()

        action = ClickAction(
            click_type="read_code",
            box_x1=100, box_y1=100, box_x2=300, box_y2=200,
            delay_to_next=0.01,
            description="Copy Verification Code"
        )

        mock_result = {
            "success": True,
            "code": "748291",
            "raw_text": "code: 748291",
            "copied": True,
            "error": None
        }

        with patch("code_reader.read_code_from_box", return_value=mock_result):
            outcome, next_target = app._perform_click(action, 0)
            self.assertEqual(outcome, "next")
            self.assertEqual(next_target, 1)
            self.assertTrue(any("Extracted numerical code '748291' and copied to clipboard" in log for log in self.logs))

    def test_perform_click_read_code_failure_routing(self):
        """Validates that 'read_code' failures trigger on_failure routing appropriately."""
        app = AutoClickerApp.__new__(AutoClickerApp)
        app._log = self.mock_log
        app.stop_event = threading.Event()
        app.pause_event = threading.Event()
        app.pause_event.set()
        app.village_mode = "common"
        app._highlight_step = MagicMock()

        action = ClickAction(
            click_type="read_code",
            box_x1=100, box_y1=100, box_x2=300, box_y2=200,
            on_failure="skip",
            delay_to_next=0.01,
            description="Copy Verification Code"
        )

        mock_result = {
            "success": False,
            "code": None,
            "raw_text": "Welcome to the portal",
            "copied": False,
            "error": "No numerical code found"
        }

        with patch("code_reader.read_code_from_box", return_value=mock_result):
            outcome, next_target = app._perform_click(action, 0)
            self.assertEqual(outcome, "next")
            self.assertEqual(next_target, 1)
            self.assertTrue(any("No numerical code found" in log for log in self.logs))

    def test_build_checks_config_read_code_is_non_click(self):
        """Validates that 'read_code' is categorized as a non-click action bypassing bounds checks."""
        app = AutoClickerApp.__new__(AutoClickerApp)
        app._log = self.mock_log
        app.village_mode = "home"  # Even in home village, read_code shouldn't enforce click bounds

        action = ClickAction(click_type="read_code", x=0, y=0, check_bounds=True)
        cfg = app._build_checks_config(action)
        self.assertTrue(cfg["is_non_click"])
        self.assertFalse(cfg["check_bounds"])


if __name__ == "__main__":
    unittest.main()
