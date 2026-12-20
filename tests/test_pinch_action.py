import unittest
from unittest.mock import patch, MagicMock

import pinch_engine
from autoclicker import (
    ClickAction,
    AutoClickerApp,
    SUCCESS_NEXT,
    SUCCESS_JUMP,
    FAIL_SKIP
)


class TestPinchAction(unittest.TestCase):
    def test_click_action_serialization(self):
        """Verifies ClickAction properly saves, serializes, and deserializes pinch and two-finger fields."""
        action = ClickAction(
            click_type="pinch",
            x=600,
            y=400,
            pinch_direction="zoom_in",
            pinch_method="bluestacks_keys",
            pinch_span=400,
            pinch_duration=0.5,
            pinch_x1=400,
            pinch_y1=400,
            pinch_x2=800,
            pinch_y2=400,
            repeat=2,
            description="Two Finger Zoom In"
        )
        d = action.to_dict()
        self.assertEqual(d["click_type"], "pinch")
        self.assertEqual(d["pinch_direction"], "zoom_in")
        self.assertEqual(d["pinch_method"], "bluestacks_keys")
        self.assertEqual(d["pinch_span"], 400)
        self.assertEqual(d["pinch_duration"], 0.5)
        self.assertEqual(d["pinch_x1"], 400)
        self.assertEqual(d["pinch_y1"], 400)
        self.assertEqual(d["pinch_x2"], 800)
        self.assertEqual(d["pinch_y2"], 400)
        self.assertEqual(d["repeat"], 2)

        restored = ClickAction.from_dict(d)
        self.assertEqual(restored.click_type, "pinch")
        self.assertEqual(restored.pinch_direction, "zoom_in")
        self.assertEqual(restored.pinch_method, "bluestacks_keys")
        self.assertEqual(restored.pinch_span, 400)
        self.assertEqual(restored.pinch_duration, 0.5)
        self.assertEqual(restored.pinch_x1, 400)
        self.assertEqual(restored.pinch_y1, 400)
        self.assertEqual(restored.pinch_x2, 800)
        self.assertEqual(restored.pinch_y2, 400)
        self.assertEqual(restored.repeat, 2)

    @patch("pinch_engine.inject_two_finger_pinch")
    @patch("pinch_engine.send_ctrl_wheel_zoom")
    @patch("pinch_engine.send_bluestacks_arrow_zoom")
    def test_pinch_engine_auto_hybrid_zoom_out(self, mock_arrow, mock_wheel, mock_touch):
        """Verifies perform_pinch_zoom executes BlueStacks arrow keys and wheel with ZERO mouse dragging."""
        mock_touch.return_value = True
        mock_wheel.return_value = True
        mock_arrow.return_value = True

        res = pinch_engine.perform_pinch_zoom(
            direction="zoom_out",
            method="auto",
            cx=500,
            cy=400,
            span=300,
            duration_sec=0.3,
            repeat=2
        )
        self.assertTrue(res["success"])
        self.assertEqual(res["direction"], "zoom_out")
        self.assertEqual(res["center"], (500, 400))
        self.assertEqual(res["f1"], (350, 400))
        self.assertEqual(res["f2"], (650, 400))
        self.assertFalse(res["mouse_dragged"])  # ZERO DRAGGING
        self.assertEqual(mock_touch.call_count, 2)
        self.assertEqual(mock_wheel.call_count, 2)
        self.assertEqual(mock_arrow.call_count, 2)

    @patch("pinch_engine.inject_two_finger_pinch")
    @patch("pinch_engine.send_ctrl_wheel_zoom")
    @patch("pinch_engine.send_bluestacks_arrow_zoom")
    def test_pinch_engine_auto_hybrid_zoom_in(self, mock_arrow, mock_wheel, mock_touch):
        """Verifies perform_pinch_zoom executes outward motion (spread) for zoom in with ZERO mouse dragging."""
        mock_touch.return_value = True
        mock_wheel.return_value = True
        mock_arrow.return_value = True

        res = pinch_engine.perform_pinch_zoom(
            direction="zoom_in",
            method="auto",
            cx=640,
            cy=360,
            span=250,
            duration_sec=0.4,
            repeat=1
        )
        self.assertTrue(res["success"])
        self.assertEqual(res["direction"], "zoom_in")
        self.assertFalse(res["mouse_dragged"])
        mock_touch.assert_called_once_with(
            cx=640,
            cy=360,
            direction="zoom_in",
            span=250,
            duration_sec=0.4,
            f1=(515, 360),
            f2=(765, 360)
        )
        mock_wheel.assert_called_once()
        mock_arrow.assert_called_once()

    @patch("pinch_engine.send_bluestacks_arrow_zoom")
    def test_pinch_engine_explicit_two_finger_positions(self, mock_arrow):
        """Verifies explicit Finger 1 and Finger 2 coordinates are resolved and clamped inward without dragging."""
        mock_arrow.return_value = True

        res = pinch_engine.perform_pinch_zoom(
            direction="zoom_out",
            method="bluestacks_keys",
            f1=(300, 500),
            f2=(700, 500),
            duration_sec=0.3
        )
        self.assertTrue(res["success"])
        self.assertEqual(res["f1"], (300, 500))
        self.assertEqual(res["f2"], (700, 500))
        self.assertEqual(res["center"], (500, 500))
        self.assertEqual(res["span"], 400)
        self.assertFalse(res["mouse_dragged"])
        mock_arrow.assert_called_once_with(
            direction="zoom_out",
            duration_sec=0.3,
            repeat=3,
            delay_between=0.03,
            logger_fn=unittest.mock.ANY
        )

    @patch("pinch_engine.send_bluestacks_arrow_zoom")
    @patch("pinch_engine.send_ctrl_wheel_zoom")
    def test_pinch_engine_describe_box(self, mock_wheel, mock_arrow):
        """Verifies a describe box (bx1, by1, bx2, by2) places fingers on left and right borders without dragging."""
        mock_arrow.return_value = True
        mock_wheel.return_value = True

        res = pinch_engine.perform_pinch_zoom(
            direction="zoom_out",
            box=(100, 200, 500, 300)
        )
        self.assertTrue(res["success"])
        self.assertEqual(res["center"], (300, 250))
        self.assertEqual(res["f1"], (115, 250))
        self.assertEqual(res["f2"], (485, 250))
        self.assertFalse(res["mouse_dragged"])

    @patch("pinch_engine.inject_two_finger_pinch")
    @patch("pinch_engine.send_bluestacks_arrow_zoom")
    @patch("pinch_engine.send_ctrl_wheel_zoom")
    def test_pinch_engine_touch_fallback_on_unsupported_rdp(self, mock_wheel, mock_arrow, mock_touch):
        """Verifies when physical touch injection fails (RDP/non-touch display), it automatically falls back to BlueStacks multi-touch keys and wheel with ZERO dragging."""
        mock_touch.return_value = False  # Simulates RDP rejection of InjectTouchInput
        mock_arrow.return_value = True
        mock_wheel.return_value = True

        res = pinch_engine.perform_pinch_zoom(
            direction="zoom_out",
            method="touch",
            cx=500,
            cy=500,
            span=300
        )
        self.assertTrue(res["success"])
        self.assertFalse(res["touch_supported"])
        self.assertFalse(res["mouse_dragged"])  # NEVER DRAGS
        mock_arrow.assert_called_once()
        mock_wheel.assert_called_once()

    @patch("pinch_engine.send_hotkey_zoom")
    def test_pinch_engine_hotkey_mode(self, mock_hotkey):
        """Verifies hotkey mode invokes send_hotkey_zoom with proper direction."""
        res = pinch_engine.perform_pinch_zoom(
            direction="zoom_out",
            method="hotkey",
            repeat=1
        )
        self.assertTrue(res["success"])
        self.assertEqual(res["method_used"], "hotkey")
        self.assertFalse(res["mouse_dragged"])
        mock_hotkey.assert_called_once_with(
            direction="zoom_out",
            repeat=2,
            delay_between=0.05
        )

    @patch("pinch_engine.perform_pinch_zoom")
    def test_autoclicker_perform_click_pinch_success(self, mock_perform):
        """Verifies _perform_click dispatches pinch gesture with explicit fingers and routes to on_success."""
        mock_perform.return_value = {
            "success": True,
            "direction": "zoom_out",
            "method_used": "auto",
            "f1": (350, 500),
            "f2": (650, 500),
            "center": (500, 500),
            "mouse_dragged": False
        }

        app = MagicMock(spec=AutoClickerApp)
        app.human_mode = False
        app.stop_event = MagicMock(is_set=lambda: False)
        app.pause_event = MagicMock(is_set=lambda: True)
        app.emergency_restart_requested = False
        app._log = MagicMock()

        action = ClickAction(
            click_type="pinch",
            x=500,
            y=500,
            pinch_direction="zoom_out",
            pinch_method="auto",
            pinch_span=300,
            pinch_x1=350,
            pinch_y1=500,
            pinch_x2=650,
            pinch_y2=500,
            delay_to_next=0.01,
            on_success=SUCCESS_JUMP,
            jump_target=3
        )

        outcome, target = AutoClickerApp._perform_click(app, action, action_index=0)
        mock_perform.assert_called_once_with(
            direction="zoom_out",
            method="auto",
            f1=(350, 500),
            f2=(650, 500),
            box=None,
            cx=500,
            cy=500,
            span=300,
            duration_sec=0.35,
            repeat=1,
            logger_fn=app._log
        )
        self.assertEqual(outcome, "jump")
        self.assertEqual(target, 2)  # Step 3 translates to 0-based index 2


if __name__ == "__main__":
    unittest.main()
