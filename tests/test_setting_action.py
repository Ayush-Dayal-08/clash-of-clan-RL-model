import os
import unittest
from unittest.mock import patch, MagicMock
import cv2
import numpy as np

from setting_finder import (
    ocr_get_word_boxes,
    find_text_box_in_image,
    find_template_in_image,
    find_and_locate_setting_box,
    calculate_click_point
)
from autoclicker import (
    ClickAction,
    AutoClickerApp,
    SUCCESS_NEXT,
    SUCCESS_JUMP,
    FAIL_SKIP,
    FAIL_JUMP
)


class TestSettingAction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pill_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "templates", "setting_pill.png")
        cls.icon_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "templates", "setting_icon.png")
        if os.path.exists(cls.pill_path):
            cls.pill_img = cv2.imread(cls.pill_path)
        else:
            cls.pill_img = None

    def test_ocr_and_text_matching_on_pill_template(self):
        """Verifies OCR and text matching locates tokens on the user-provided pill image."""
        if self.pill_img is None:
            self.skipTest("templates/setting_pill.png not found")

        # Test single token match
        res_720 = find_text_box_in_image(self.pill_img, "720P")
        self.assertIsNotNone(res_720, "Should find '720P' in pill image")
        self.assertGreater(res_720["w"], 0)
        self.assertGreater(res_720["h"], 0)

        # Test multi-token match: "Smart Ratio"
        res_sr = find_text_box_in_image(self.pill_img, "Smart Ratio")
        self.assertIsNotNone(res_sr, "Should find 'Smart Ratio' in pill image")
        self.assertGreater(res_sr["w"], 0)

        # Test "5s" token match
        res_5s = find_text_box_in_image(self.pill_img, "5s")
        self.assertIsNotNone(res_5s, "Should find '5s' in pill image")
        self.assertGreater(res_5s["w"], 0)

    def test_template_matching_on_setting_icon(self):
        """Verifies template matching finds the 3 sliders setting icon inside the pill image."""
        if self.pill_img is None or not os.path.exists(self.icon_path):
            self.skipTest("Template image(s) missing")

        res_icon = find_template_in_image(self.pill_img, self.icon_path, threshold=0.7)
        self.assertIsNotNone(res_icon, "Should locate sliders setting icon inside pill image")
        self.assertGreaterEqual(res_icon["confidence"], 0.7)
        # In the pill image, the icon is on the right side (x > 150)
        self.assertGreater(res_icon["x"], 140)

    def test_calculate_click_point(self):
        """Verifies click point calculation for center, icon, right, left."""
        box = (100, 200, 300, 240)  # w=200, h=40
        cx, cy = calculate_click_point(box, "center")
        self.assertEqual((cx, cy), (200, 220))

        # Icon mode clicks inside the rightmost ~18% (e.g. sliders icon)
        ix, iy = calculate_click_point(box, "icon")
        self.assertGreater(ix, 260)
        self.assertEqual(iy, 220)

        rx, ry = calculate_click_point(box, "right")
        self.assertGreater(rx, 260)

        lx, ly = calculate_click_point(box, "left")
        self.assertLess(lx, 140)

    @patch("setting_finder.capture_screen_rect")
    def test_find_and_locate_setting_box_end_to_end(self, mock_capture):
        """Places the user pill image onto a mock screen canvas and verifies end-to-end locating & click calculation."""
        if self.pill_img is None:
            self.skipTest("templates/setting_pill.png not found")

        # Create canvas 1000x800
        canvas = np.zeros((800, 1000, 3), dtype=np.uint8)
        # Paste pill at (300, 400)
        ph, pw = self.pill_img.shape[:2]
        canvas[400:400+ph, 300:300+pw] = self.pill_img

        mock_capture.return_value = canvas

        # Locate by OCR text "Smart Ratio", click target "icon"
        res = find_and_locate_setting_box("Smart Ratio", strategy="ocr", click_target="icon")
        self.assertTrue(res["found"])
        self.assertIn("ocr", res["strategy_used"])
        # Should click near the right edge of the pill (300 + pw)
        self.assertGreater(res["click_x"], 430)
        self.assertAlmostEqual(res["click_y"], 400 + ph//2, delta=10)

        # Locate by Template "setting", click target "center"
        res_t = find_and_locate_setting_box("setting", strategy="template", click_target="center")
        self.assertTrue(res_t["found"])
        self.assertEqual(res_t["strategy_used"], "template_match")
        self.assertGreater(res_t["click_x"], 300)
        self.assertAlmostEqual(res_t["click_y"], 400 + ph//2, delta=10)

    def test_click_action_serialization(self):
        """Verifies ClickAction stores and serializes setting fields properly."""
        action = ClickAction(
            click_type="setting",
            setting_query="720P | Smart Ratio | 5s",
            setting_strategy="auto",
            setting_click_target="icon",
            box_x1=50,
            box_y1=100,
            box_x2=450,
            box_y2=200,
            description="Open Video Resolution Settings"
        )
        d = action.to_dict()
        self.assertEqual(d["click_type"], "setting")
        self.assertEqual(d["setting_query"], "720P | Smart Ratio | 5s")
        self.assertEqual(d["setting_strategy"], "auto")
        self.assertEqual(d["setting_click_target"], "icon")
        self.assertEqual(d["box_x1"], 50)
        self.assertEqual(d["box_y2"], 200)

        # Deserialize back
        restored = ClickAction.from_dict(d)
        self.assertEqual(restored.click_type, "setting")
        self.assertEqual(restored.setting_query, "720P | Smart Ratio | 5s")
        self.assertEqual(restored.setting_strategy, "auto")
        self.assertEqual(restored.setting_click_target, "icon")
        self.assertEqual(restored.box_x1, 50)
        self.assertEqual(restored.box_y2, 200)

    @patch("setting_finder.find_and_locate_setting_box")
    @patch("autoclicker.send_click")
    def test_perform_click_setting_success_routing(self, mock_send_click, mock_find_setting):
        """Verifies _perform_click dispatches click and routes to on_success when element is found."""
        mock_find_setting.return_value = {
            "found": True,
            "box": (100, 200, 300, 240),
            "click_x": 280,
            "click_y": 220,
            "strategy_used": "template",
            "confidence": 0.95,
        }

        app = MagicMock(spec=AutoClickerApp)
        app.human_mode = False
        app.stop_event = MagicMock(is_set=lambda: False)
        app.pause_event = MagicMock(is_set=lambda: True)
        app.emergency_restart_requested = False
        app.movement_speed = 1.0
        app.overshoot_chance = 0.0
        app._log = MagicMock()

        action = ClickAction(
            click_type="setting",
            setting_query="setting",
            setting_strategy="auto",
            setting_click_target="icon",
            delay_to_next=0.01,
            on_success=SUCCESS_JUMP,
            jump_target=5
        )

        outcome, target = AutoClickerApp._perform_click(app, action, action_index=0)
        # Should click target coordinates
        mock_send_click.assert_called_with(280, 220, button="left")
        # Should follow success jump
        self.assertEqual(outcome, "jump")
        self.assertEqual(target, 4)  # 1-based index 5 translates to 0-based 4

    @patch("setting_finder.find_and_locate_setting_box")
    def test_perform_click_setting_failure_routing(self, mock_find_setting):
        """Verifies _perform_click routes to on_failure when element is not found."""
        mock_find_setting.return_value = {
            "found": False,
            "error": "Element not visible",
        }

        app = MagicMock(spec=AutoClickerApp)
        app.human_mode = False
        app.stop_event = MagicMock(is_set=lambda: False)
        app.pause_event = MagicMock(is_set=lambda: True)
        app.emergency_restart_requested = False
        app._log = MagicMock()

        action = ClickAction(
            click_type="setting",
            setting_query="non_existent_box",
            setting_strategy="ocr",
            delay_to_next=0.01,
            wait_timeout=0.0,
            on_failure=FAIL_SKIP
        )

        outcome, target = AutoClickerApp._perform_click(app, action, action_index=1)
        self.assertEqual(outcome, "next")
        self.assertEqual(target, 2)


if __name__ == "__main__":
    unittest.main()
