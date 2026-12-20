import json
import threading
import time
import unittest
from unittest.mock import patch, MagicMock

import gesture_recorder as gr
from autoclicker import (
    ClickAction,
    AutoClickerApp,
    SUCCESS_NEXT,
    SUCCESS_JUMP,
    FAIL_SKIP,
    FAIL_JUMP,
)


class TestRecordAction(unittest.TestCase):
    def test_click_action_record_json_roundtrip(self):
        """Verifies ClickAction serializes and deserializes recorded events cleanly via JSON."""
        sample_events = [
            {"t": 0.0, "e": "move", "x": 300, "y": 400},
            {"t": 0.05, "e": "ldown", "x": 300, "y": 400, "touch": True},
            {"t": 0.12, "e": "move", "x": 450, "y": 420, "touch": True},
            {"t": 0.20, "e": "lup", "x": 450, "y": 420, "touch": True},
            {"t": 0.30, "e": "wheel", "x": 450, "y": 420, "d": -120},
            {"t": 0.35, "e": "kdown", "vk": 0x28, "ext": True},
            {"t": 0.45, "e": "kup", "vk": 0x28, "ext": True},
        ]
        action = ClickAction(
            click_type="record",
            x=300,
            y=400,
            recorded_events=sample_events,
            record_speed=1.5,
            record_include_keyboard=True,
            record_include_hover=False,
            repeat=2,
            description="Custom Swipe & Scroll"
        )

        # Full JSON dump & reload
        raw_json = json.dumps(action.to_dict())
        loaded_dict = json.loads(raw_json)
        restored = ClickAction.from_dict(loaded_dict)

        self.assertEqual(restored.click_type, "record")
        self.assertEqual(restored.record_speed, 1.5)
        self.assertTrue(restored.record_include_keyboard)
        self.assertFalse(restored.record_include_hover)
        self.assertEqual(restored.repeat, 2)
        self.assertEqual(len(restored.recorded_events), len(sample_events))
        self.assertEqual(restored.recorded_events[1]["x"], 300)
        self.assertEqual(restored.recorded_events[4]["d"], -120)

    def test_clean_recorded_events_normalization_and_unclosed_safety(self):
        """Verifies timestamps normalize to 0.0, trailing hover trims, and unclosed buttons/keys auto-release."""
        raw = [
            {"t": 1.25, "e": "ldown", "x": 100, "y": 200},
            {"t": 1.35, "e": "move", "x": 150, "y": 210},
            {"t": 1.45, "e": "kdown", "vk": 0x11},
            # Trailing hover after last real action (should be trimmed, then ldown & kdown auto-closed)
            {"t": 2.00, "e": "move", "x": 500, "y": 500},
        ]
        cleaned = gr.clean_recorded_events(raw)
        self.assertEqual(cleaned[0]["t"], 0.0)
        self.assertEqual(cleaned[1]["t"], 0.1)
        # Trailing hover at t=2.00 trimmed, then auto-added lup and kup
        types = [ev["e"] for ev in cleaned]
        self.assertIn("lup", types)
        self.assertIn("kup", types)
        self.assertNotIn((500, 500), [(ev.get("x"), ev.get("y")) for ev in cleaned])

    def test_clean_recorded_events_preserves_move_only(self):
        """Verifies move-only recordings are NOT wiped out by trailing hover trimming."""
        raw = [
            {"t": 0.5, "e": "move", "x": 100, "y": 100},
            {"t": 0.6, "e": "move", "x": 200, "y": 150},
            {"t": 0.7, "e": "move", "x": 300, "y": 200},
        ]
        cleaned = gr.clean_recorded_events(raw)
        self.assertEqual(len(cleaned), 3)
        self.assertEqual(cleaned[0]["t"], 0.0)
        self.assertAlmostEqual(cleaned[2]["t"], 0.2, places=3)

    def test_summarize_recorded_events(self):
        """Verifies summary counts clicks, drags, scrolls, keys, and duration accurately."""
        events = [
            {"t": 0.0, "e": "ldown", "x": 100, "y": 100},
            {"t": 0.05, "e": "move", "x": 150, "y": 100},
            {"t": 0.10, "e": "move", "x": 200, "y": 100},
            {"t": 0.15, "e": "lup", "x": 200, "y": 100},
            {"t": 0.25, "e": "wheel", "x": 200, "y": 100, "d": -120},
            {"t": 0.30, "e": "kdown", "vk": 0x28},
            {"t": 0.40, "e": "kup", "vk": 0x28},
        ]
        stats = gr.summarize_recorded_events(events)
        self.assertEqual(stats["count"], 7)
        self.assertEqual(stats["clicks"], 1)
        self.assertEqual(stats["drags"], 1)
        self.assertEqual(stats["scrolls"], 1)
        self.assertEqual(stats["keys"], 1)
        self.assertEqual(stats["first_pos"], (100, 100))
        self.assertAlmostEqual(stats["duration"], 0.40, places=2)

    def test_shift_recorded_events_window_alignment(self):
        """Verifies mouse/touch events scale & shift with window rect while keyboard events stay intact."""
        events = [
            {"t": 0.0, "e": "ldown", "x": 200, "y": 150},
            {"t": 0.1, "e": "kdown", "vk": 0x41},
            {"t": 0.2, "e": "lup", "x": 300, "y": 250},
        ]
        shifted = gr.shift_recorded_events(
            events,
            base_x=100, base_y=50,
            curr_x=150, curr_y=100,
            scale_x=1.0, scale_y=1.0
        )
        self.assertEqual((shifted[0]["x"], shifted[0]["y"]), (250, 200))
        self.assertEqual(shifted[1], {"t": 0.1, "e": "kdown", "vk": 0x41})
        self.assertEqual((shifted[2]["x"], shifted[2]["y"]), (350, 300))

    @patch("gesture_recorder.set_cursor_pos")
    @patch("gesture_recorder.user32")
    def test_replay_recorded_events_exact_dispatch(self, mock_user32, mock_set_pos):
        """Verifies replay dispatches exact coordinates, clicks, scrolls, and keystrokes."""
        events = [
            {"t": 0.0, "e": "move", "x": 100, "y": 100},
            {"t": 0.01, "e": "ldown", "x": 100, "y": 100},
            {"t": 0.02, "e": "move", "x": 200, "y": 150},
            {"t": 0.03, "e": "lup", "x": 200, "y": 150},
            {"t": 0.04, "e": "wheel", "x": 200, "y": 150, "d": -120},
            {"t": 0.05, "e": "kdown", "vk": 0x28, "ext": True},
            {"t": 0.06, "e": "kup", "vk": 0x28, "ext": True},
        ]
        res = gr.replay_recorded_events(events, speed=5.0, repeat=1)
        self.assertTrue(res["success"])
        self.assertFalse(res["stopped"])
        self.assertEqual(res["events_replayed"], 7)
        self.assertEqual(res["repeats_completed"], 1)
        self.assertEqual(mock_set_pos.call_count, 5)
        self.assertEqual(mock_user32.mouse_event.call_count, 3)  # ldown, lup, wheel
        self.assertEqual(mock_user32.keybd_event.call_count, 2)  # kdown, kup

    @patch("gesture_recorder.set_cursor_pos")
    @patch("gesture_recorder.user32")
    def test_replay_releases_held_inputs_on_stop(self, mock_user32, mock_set_pos):
        """Verifies aborting mid-replay via stop_event releases any held mouse button & key cleanly."""
        stop_ev = threading.Event()
        events = [
            {"t": 0.0, "e": "ldown", "x": 100, "y": 100},
            {"t": 0.01, "e": "kdown", "vk": 0x11},
            {"t": 2.0, "e": "lup", "x": 200, "y": 200},
        ]

        def trigger_stop():
            time.sleep(0.08)
            stop_ev.set()

        t = threading.Thread(target=trigger_stop, daemon=True)
        t.start()

        res = gr.replay_recorded_events(events, speed=1.0, stop_event=stop_ev)
        t.join(timeout=1.0)

        self.assertTrue(res["stopped"])
        self.assertFalse(res["success"])
        # Confirm both LEFTUP and KEYUP were emitted in finally cleanup!
        mouse_flags = [call.args[0] for call in mock_user32.mouse_event.call_args_list]
        kbd_flags = [call.args[2] for call in mock_user32.keybd_event.call_args_list]
        self.assertIn(gr.MOUSEEVENTF_LEFTUP, mouse_flags)
        self.assertTrue(any(f & gr.KEYEVENTF_KEYUP for f in kbd_flags))

    def test_gesture_recorder_hook_lifecycle(self):
        """Verifies GestureRecorder installs and removes Win32 hooks cleanly without crashing."""
        rec = gr.GestureRecorder(record_keyboard=True, record_hover_moves=True)
        self.assertTrue(rec.start())
        self.assertTrue(rec.is_recording)
        time.sleep(0.1)
        events = rec.stop()
        self.assertFalse(rec.is_recording)
        self.assertIsInstance(events, list)

    @patch("gesture_recorder.replay_recorded_events")
    def test_autoclicker_perform_click_record_success(self, mock_replay):
        """Verifies _perform_click replays recorded events and routes to on_success jump."""
        mock_replay.return_value = {
            "success": True,
            "stopped": False,
            "events_replayed": 5,
            "repeats_completed": 1
        }
        app = MagicMock(spec=AutoClickerApp)
        app.human_mode = False
        app.village_mode = "common"
        app.stop_event = MagicMock(is_set=lambda: False)
        app.pause_event = MagicMock(is_set=lambda: True)
        app.emergency_restart_requested = False
        app._log = MagicMock()

        sample_events = [
            {"t": 0.0, "e": "ldown", "x": 300, "y": 300},
            {"t": 0.1, "e": "lup", "x": 300, "y": 300},
        ]
        action = ClickAction(
            click_type="record",
            recorded_events=sample_events,
            record_speed=1.25,
            repeat=2,
            delay_to_next=0.01,
            on_success=SUCCESS_JUMP,
            jump_target=4
        )

        outcome, target = AutoClickerApp._perform_click(app, action, action_index=0)
        mock_replay.assert_called_once_with(
            events=sample_events,
            speed=1.25,
            repeat=2,
            stop_event=app.stop_event,
            pause_event=app.pause_event,
            logger_fn=app._log
        )
        self.assertEqual(outcome, "jump")
        self.assertEqual(target, 3)  # Step 4 -> 0-based index 3

    def test_autoclicker_perform_click_record_empty_routes_failure(self):
        """Verifies empty recording routes cleanly to on_failure jump without crashing."""
        app = MagicMock(spec=AutoClickerApp)
        app.human_mode = False
        app.village_mode = "common"
        app.stop_event = MagicMock(is_set=lambda: False)
        app.pause_event = MagicMock(is_set=lambda: True)
        app.emergency_restart_requested = False
        app._log = MagicMock()

        action = ClickAction(
            click_type="record",
            recorded_events=[],
            on_failure=FAIL_JUMP,
            fail_jump_target=5
        )
        outcome, target = AutoClickerApp._perform_click(app, action, action_index=0)
        self.assertEqual(outcome, "jump")
        self.assertEqual(target, 4)


if __name__ == "__main__":
    unittest.main()
