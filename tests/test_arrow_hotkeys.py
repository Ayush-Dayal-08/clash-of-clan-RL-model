"""
test_arrow_hotkeys.py — Unit Tests for Arrow Keys in Hotkey Actions
====================================================================
Validates:
1. Parsing of all arrow key aliases ('up', 'arrowup', 'up arrow', 'arrow up', '↑', etc.)
2. Canonical formatting of arrow keys as 'Up', 'Down', 'Left', 'Right'
3. Passing KEYEVENTF_EXTENDEDKEY (0x0001) and proper hardware scan codes for arrow keys
4. Execution of arrow hotkey actions in the AutoClicker engine
"""

import unittest
from unittest.mock import MagicMock, patch, call
from input_sender import (
    parse_hotkey_string,
    format_hotkey_string,
    send_custom_hotkey,
    VK_MAP,
    VK_NAME_MAP,
    EXTENDED_VKS
)
from autoclicker import AutoClickerApp, ClickAction


class TestArrowHotkeys(unittest.TestCase):

    def test_vk_map_and_vk_name_map_contain_arrows(self):
        """Verifies arrow virtual keycodes (0x25, 0x26, 0x27, 0x28) are properly defined in maps."""
        self.assertEqual(VK_MAP["up"], 0x26)
        self.assertEqual(VK_MAP["down"], 0x28)
        self.assertEqual(VK_MAP["left"], 0x25)
        self.assertEqual(VK_MAP["right"], 0x27)

        self.assertEqual(VK_NAME_MAP[0x26], "Up")
        self.assertEqual(VK_NAME_MAP[0x28], "Down")
        self.assertEqual(VK_NAME_MAP[0x25], "Left")
        self.assertEqual(VK_NAME_MAP[0x27], "Right")

        self.assertIn(0x26, EXTENDED_VKS)
        self.assertIn(0x28, EXTENDED_VKS)
        self.assertIn(0x25, EXTENDED_VKS)
        self.assertIn(0x27, EXTENDED_VKS)

    def test_parse_arrow_variations(self):
        """Verifies all common variations of arrow names parse into the correct virtual keycodes."""
        cases = [
            # Up
            ("up", [], [0x26]),
            ("arrowup", [], [0x26]),
            ("arrow up", [], [0x26]),
            ("up arrow", [], [0x26]),
            ("uparrow", [], [0x26]),
            ("up_arrow", [], [0x26]),
            ("arrow-up", [], [0x26]),
            ("ArrowUp", [], [0x26]),
            ("↑", [], [0x26]),

            # Down
            ("down", [], [0x28]),
            ("arrowdown", [], [0x28]),
            ("arrow down", [], [0x28]),
            ("down arrow", [], [0x28]),
            ("downarrow", [], [0x28]),
            ("down_arrow", [], [0x28]),
            ("arrow-down", [], [0x28]),
            ("ArrowDown", [], [0x28]),
            ("↓", [], [0x28]),
            ("arrow", [], [0x28]),
            ("arrows", [], [0x28]),

            # Left
            ("left", [], [0x25]),
            ("arrowleft", [], [0x25]),
            ("arrow left", [], [0x25]),
            ("left arrow", [], [0x25]),
            ("leftarrow", [], [0x25]),
            ("left_arrow", [], [0x25]),
            ("arrow-left", [], [0x25]),
            ("ArrowLeft", [], [0x25]),
            ("←", [], [0x25]),

            # Right
            ("right", [], [0x27]),
            ("arrowright", [], [0x27]),
            ("arrow right", [], [0x27]),
            ("right arrow", [], [0x27]),
            ("rightarrow", [], [0x27]),
            ("right_arrow", [], [0x27]),
            ("arrow-right", [], [0x27]),
            ("ArrowRight", [], [0x27]),
            ("→", [], [0x27]),

            # Combinations with modifiers
            ("ctrl + up", [0x11], [0x26]),
            ("ctrl+up arrow", [0x11], [0x26]),
            ("shift + arrowdown", [0x10], [0x28]),
            ("alt + left", [0x12], [0x25]),
            ("ctrl + shift + right", [0x11, 0x10], [0x27]),
        ]

        for raw_str, exp_mods, exp_keys in cases:
            mods, keys = parse_hotkey_string(raw_str)
            self.assertEqual(mods, exp_mods, f"Failed mods on '{raw_str}': expected {exp_mods}, got {mods}")
            self.assertEqual(keys, exp_keys, f"Failed keys on '{raw_str}': expected {exp_keys}, got {keys}")

    def test_format_arrow_hotkey_string(self):
        """Verifies canonical display formatting for arrow keys."""
        self.assertEqual(format_hotkey_string("up"), "Up")
        self.assertEqual(format_hotkey_string("arrowup"), "Up")
        self.assertEqual(format_hotkey_string("up arrow"), "Up")
        self.assertEqual(format_hotkey_string("ctrl+up"), "Ctrl + Up")
        self.assertEqual(format_hotkey_string("shift+down arrow"), "Shift + Down")
        self.assertEqual(format_hotkey_string("ctrl+shift+arrowleft"), "Ctrl + Shift + Left")
        self.assertEqual(format_hotkey_string("alt+right"), "Alt + Right")

    @patch("input_sender.user32")
    def test_send_custom_hotkey_passes_extended_flag_for_arrows(self, mock_user32):
        """Verifies that keybd_event receives KEYEVENTF_EXTENDEDKEY (0x0001) for arrow keys."""
        mock_user32.MapVirtualKeyW.side_effect = lambda vk, typ: 0x48 if vk == 0x26 else 0x1D
        
        ok = send_custom_hotkey("ctrl+up")
        self.assertTrue(ok)

        # VK_CONTROL = 0x11 (non-extended), VK_UP = 0x26 (extended = 0x0001)
        # Expected calls for Up arrow:
        # keybd_event(0x26, 0x48, 0x0001, 0) -> KeyDown with EXTENDEDKEY
        # keybd_event(0x26, 0x48, 0x0001 | 0x0002, 0) -> KeyUp with EXTENDEDKEY | KEYUP (0x0003)
        calls = mock_user32.keybd_event.call_args_list

        up_down_called = any(c == call(0x26, 0x48, 1, 0) for c in calls)
        up_up_called = any(c == call(0x26, 0x48, 3, 0) for c in calls)

        self.assertTrue(up_down_called, "Arrow key must be sent with KEYEVENTF_EXTENDEDKEY (0x0001)")
        self.assertTrue(up_up_called, "Arrow key release must be sent with KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP (0x0003)")

    def test_perform_hotkey_action_arrow_execution(self):
        """Verifies AutoClickerApp._perform_hotkey_action executes arrow hotkey and routes properly."""
        app = AutoClickerApp.__new__(AutoClickerApp)
        app.logs = []
        app._log = lambda msg: app.logs.append(msg)
        app.village_mode = "common"
        app.stop_event = MagicMock()
        app.stop_event.is_set.return_value = False
        app.pause_event = MagicMock()
        app.pause_event.is_set.return_value = True

        action = ClickAction(
            click_type="hotkey",
            hotkey_keys="arrowup",
            hotkey_verification="none",
            delay_to_next=0.01,
            description="Scroll Canvas Up"
        )

        with patch("autoclicker.send_custom_hotkey", return_value=True) as mock_send:
            outcome, next_target = app._perform_hotkey_action(action, 0)
            self.assertEqual(outcome, "next")
            self.assertEqual(next_target, 1)
            mock_send.assert_called_with("arrowup", repeat=1, delay_between=0.08)
            self.assertTrue(any("Triggering 'Up'" in log for log in app.logs))


if __name__ == "__main__":
    unittest.main()
