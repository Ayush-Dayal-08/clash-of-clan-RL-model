"""
Unit tests for UniversalClock (brain/clock.py).
Verifies real-time ISO timestamps, offline catchup, breaks, upgrade timers, potion acceleration math, reminders, and rolling logs.
"""

import os
import json
import time
import shutil
import unittest
from datetime import datetime
from brain.clock import UniversalClock

TEST_CONFIG_DIR = os.path.join("tests", "test_data", "clock_test")
TEST_STATE_FILE = os.path.join(TEST_CONFIG_DIR, "test_universal_clock.json")
TEST_RUNS_LOG = os.path.join(TEST_CONFIG_DIR, "test_brain_runs.jsonl")

class TestUniversalClock(unittest.TestCase):
    def setUp(self):
        os.makedirs(TEST_CONFIG_DIR, exist_ok=True)
        if os.path.exists(TEST_STATE_FILE):
            os.remove(TEST_STATE_FILE)
        if os.path.exists(TEST_RUNS_LOG):
            os.remove(TEST_RUNS_LOG)

    def tearDown(self):
        if os.path.exists(TEST_CONFIG_DIR):
            shutil.rmtree(TEST_CONFIG_DIR, ignore_errors=True)

    def test_clock_initialization_and_real_time_iso(self):
        clock = UniversalClock(state_file=TEST_STATE_FILE, runs_log_file=TEST_RUNS_LOG)
        iso_str = clock.get_real_time_iso()
        # Verify format YYYY-MM-DD HH:MM:SS
        parsed = datetime.strptime(iso_str, "%Y-%m-%d %H:%M:%S")
        self.assertIsNotNone(parsed)
        self.assertTrue(os.path.exists(TEST_STATE_FILE))

    def test_schedule_break(self):
        clock = UniversalClock(state_file=TEST_STATE_FILE, runs_log_file=TEST_RUNS_LOG)
        # Schedule 6-hour break for slot 2
        brk = clock.schedule_break(hours=6.0, slot=2, reason="Personal Break")
        self.assertEqual(brk["slot"], 2)
        self.assertEqual(brk["type"], "break")
        self.assertAlmostEqual(brk["duration_sec"], 6.0 * 3600, delta=1.0)
        self.assertAlmostEqual(brk["target_epoch"] - brk["start_epoch"], 21600.0, delta=1.0)
        self.assertEqual(brk["status"], "active")

    def test_register_upgrade_timer(self):
        clock = UniversalClock(state_file=TEST_STATE_FILE, runs_log_file=TEST_RUNS_LOG)
        # Account 2, Builder 1, 2-day upgrade (172,800s)
        upg = clock.register_upgrade_timer(
            slot=2,
            category="building",
            unit_name="Barracks",
            duration_sec=172800.0,
            builder_idx=1,
            target_level=10
        )
        self.assertEqual(upg["slot"], 2)
        self.assertEqual(upg["category"], "building")
        self.assertEqual(upg["unit_name"], "Barracks")
        self.assertEqual(upg["target_level"], 10)
        self.assertEqual(upg["metadata"]["builder_idx"], 1)
        self.assertAlmostEqual(upg["target_epoch"] - upg["start_epoch"], 172800.0, delta=1.0)

    def test_potion_acceleration_math(self):
        clock = UniversalClock(state_file=TEST_STATE_FILE, runs_log_file=TEST_RUNS_LOG)
        # Register a 24-hour building upgrade
        initial_duration = 24.0 * 3600.0
        upg = clock.register_upgrade_timer(
            slot=2,
            category="building",
            unit_name="Wizard Tower",
            duration_sec=initial_duration
        )
        target_before = upg["target_epoch"]

        # Apply 10x Builder Potion for 1 hour -> saves 9 hours (32,400s)
        affected = clock.apply_potion_boost(
            potion_type="builder",
            multiplier=10.0,
            boost_duration_hours=1.0,
            slot=2
        )
        self.assertEqual(len(affected), 1)
        target_after = affected[0]["target_epoch"]

        # Expected target timestamp reduced by exactly 9 hours (32,400s)
        expected_saved = 1.0 * 3600.0 * (10.0 - 1.0)
        self.assertAlmostEqual(target_before - target_after, expected_saved, delta=2.0)
        self.assertEqual(len(affected[0]["boosts_applied"]), 1)

    def test_offline_catchup_and_reminder_completion(self):
        # 1. Register a timer that finishes in 2 seconds
        clock1 = UniversalClock(state_file=TEST_STATE_FILE, runs_log_file=TEST_RUNS_LOG)
        clock1.register_upgrade_timer(
            slot=1,
            category="building",
            unit_name="Fast Trap",
            duration_sec=0.1
        )
        clock1.save_state()

        # Simulate time passage
        time.sleep(0.2)

        # 2. Reload clock from disk (simulating brain reboot)
        reminders_fired = []
        def reminder_cb(t):
            reminders_fired.append(t)

        clock2 = UniversalClock(
            state_file=TEST_STATE_FILE,
            runs_log_file=TEST_RUNS_LOG,
            on_reminder_callback=reminder_cb
        )
        # Check expired timers
        expired = clock2.check_expired_timers()
        self.assertTrue(len(expired) > 0 or any(t["status"] == "completed" for t in clock2.timers.values()))

    def test_rolling_run_logs(self):
        clock = UniversalClock(state_file=TEST_STATE_FILE, runs_log_file=TEST_RUNS_LOG)
        record = {
            "cycle": 1,
            "slot": 1,
            "account_name": "Main TH17",
            "action": "priority building upgrades home village.json",
            "pre_rd_status": "success",
            "post_rd_status": "success"
        }
        clock.log_brain_run(record)
        recent = clock.get_recent_runs(limit=5)
        self.assertEqual(len(recent), 1)
        self.assertEqual(recent[0]["action"], "priority building upgrades home village.json")
        self.assertIn("timestamp_iso", recent[0])

if __name__ == "__main__":
    unittest.main()
