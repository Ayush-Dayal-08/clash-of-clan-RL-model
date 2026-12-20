"""
Comprehensive integration tests for MainBrain:
Verifies:
1. Verification Sandwich: Pre-RD -> Deliberate -> Motor Action -> Post-RD.
2. UniversalClock integration: real-time dates, breaks, upgrade timers, and potion boost math.
3. Telegram Mouth integration: auto-pings and wait_for_reply.
4. Error Recovery: invoking 'error game exite and reload.json' on RD read errors.
5. Strict 13 motor abilities existence and mapping validation.
"""

import os
import json
import time
import shutil
import unittest
from unittest.mock import MagicMock, patch

from main_brain import (
    VillageBrainOrchestrator,
    ABILITY_ERROR_RELOAD,
    ABILITY_FARM_WITH_DUMP,
    ABILITY_FARM_NO_DUMP,
    ABILITY_WALL_DUMP_ONLY,
    ABILITY_READ_RAW_DATA,
    ABILITY_UPGRADE_BUILDINGS,
    ABILITY_UPGRADE_PETS,
    ABILITY_UPGRADE_TROOPS,
    ABILITY_SWITCH_ACCOUNT
)
from spine.contracts import Command, CommandType, Event, EventType

TEST_CONFIG_DIR = os.path.join("tests", "test_data", "brain_test_env")
TEST_ACCOUNTS = os.path.join(TEST_CONFIG_DIR, "accounts.json")
TEST_EVENTS = os.path.join(TEST_CONFIG_DIR, "events.json")

class TestBrainEyesClockMouth(unittest.TestCase):
    def setUp(self):
        os.makedirs(TEST_CONFIG_DIR, exist_ok=True)
        # Create minimal test accounts.json
        accounts_data = {
            "#L80L2C2YQ": {
                "tag": "#L80L2C2YQ",
                "name": "Main TH17",
                "th_level": 17,
                "slot_index": 1,
                "gold": 5000000,
                "elixir": 5000000,
                "builder_count": 6,
                "free_builders": 1,
                "unmaxed_walls_count": 50
            },
            "#GGULV9YY0": {
                "tag": "#GGULV9YY0",
                "name": "Acc 2 (TH8)",
                "th_level": 8,
                "slot_index": 2,
                "gold": 2000000,
                "elixir": 2000000,
                "builder_count": 5,
                "free_builders": 2,
                "unmaxed_walls_count": 100
            }
        }
        with open(TEST_ACCOUNTS, "w", encoding="utf-8") as f:
            json.dump(accounts_data, f)

        with open(TEST_EVENTS, "w", encoding="utf-8") as f:
            json.dump({}, f)

        test_clock_state = os.path.join(TEST_CONFIG_DIR, "clock.json")
        test_clock_log = os.path.join(TEST_CONFIG_DIR, "runs.jsonl")
        test_priority = os.path.join(TEST_CONFIG_DIR, "user_priority.json")

        self.orchestrator = VillageBrainOrchestrator(
            accounts_file=TEST_ACCOUNTS,
            events_file=TEST_EVENTS,
            live_mode=False,
            clock_state_file=test_clock_state,
            clock_runs_log=test_clock_log,
            priority_file=test_priority
        )

    def tearDown(self):
        if os.path.exists(TEST_CONFIG_DIR):
            shutil.rmtree(TEST_CONFIG_DIR, ignore_errors=True)

    def test_all_13_abilities_exist_on_disk(self):
        """Strict contract: All 13 verified motor abilities MUST exist in sequences/abilities/."""
        all_13 = [
            ABILITY_ERROR_RELOAD,
            ABILITY_FARM_WITH_DUMP,
            ABILITY_FARM_NO_DUMP,
            ABILITY_WALL_DUMP_ONLY,
            ABILITY_READ_RAW_DATA,
            ABILITY_UPGRADE_BUILDINGS,
            ABILITY_UPGRADE_PETS,
            ABILITY_UPGRADE_TROOPS,
            ABILITY_SWITCH_ACCOUNT[1],
            ABILITY_SWITCH_ACCOUNT[2],
            ABILITY_SWITCH_ACCOUNT[3],
            ABILITY_SWITCH_ACCOUNT[4],
            ABILITY_SWITCH_ACCOUNT[5],
        ]
        self.assertEqual(len(all_13), 13)
        for rel_path in all_13:
            full_path = os.path.join("sequences", rel_path)
            self.assertTrue(
                os.path.isfile(full_path),
                f"Required motor ability file does not exist: {full_path}"
            )

    def test_sandwich_verification_flow(self):
        """Verifies Pre-RD -> Deliberate -> Motor execution -> Post-RD cycle."""
        plan = self.orchestrator.run_cycle_step()
        self.assertIn("clock_real_time", plan)
        self.assertIn("action_type", plan)
        self.assertIn("chosen_ability", plan)
        self.assertTrue(plan["chosen_ability"].endswith(".json"))

        # Verify rolling log contains this cycle run
        recent_runs = self.orchestrator.clock.get_recent_runs(limit=1)
        self.assertEqual(len(recent_runs), 1)
        self.assertEqual(recent_runs[0]["cycle"], plan["cycle"])
        self.assertTrue(recent_runs[0]["pre_rd_present"])
        self.assertTrue(recent_runs[0]["post_rd_present"])

    def test_universal_clock_break_and_potion_boost_math(self):
        """Test scheduling breaks and applying potion boost math through brain."""
        # Schedule 6-hour break
        brk = self.orchestrator.clock.schedule_break(hours=6.0, slot=2, reason="Player sleep window")
        self.assertIn("target_iso", brk)
        self.assertEqual(brk["duration_sec"], 21600.0)

        # Register a 2-day upgrade
        upg = self.orchestrator.clock.register_upgrade_timer(
            slot=2,
            category="building",
            unit_name="Barracks",
            duration_sec=172800.0,
            builder_idx=1,
            target_level=10
        )
        old_target = upg["target_epoch"]

        # Apply 10x Builder Potion for 1 hr (saves 9h = 32400s)
        boosted = self.orchestrator.clock.apply_potion_boost(
            potion_type="builder",
            multiplier=10.0,
            boost_duration_hours=1.0,
            slot=2
        )
        self.assertEqual(len(boosted), 1)
        new_target = boosted[0]["target_epoch"]
        self.assertAlmostEqual(old_target - new_target, 32400.0, delta=2.0)

    def test_the_eyes_error_recovery_reload(self):
        """Test that if the Eyes fail to read village raw data, error game exit and reload is triggered."""
        self.orchestrator.live_mode = True
        dispatched_sequences = []

        def mock_executor(cmd: Command) -> Event:
            seq = cmd.payload.get("sequence_name", "")
            dispatched_sequences.append(seq)
            if ABILITY_READ_RAW_DATA in seq:
                # First attempt fails, second succeeds after reload
                if len([s for s in dispatched_sequences if ABILITY_READ_RAW_DATA in s]) == 1:
                    return Event(EventType.COMMAND_FAILED, cmd.cmd_id, success=False, error="Clipboard empty")
                else:
                    return Event(EventType.VILLAGE_DATA_READY, cmd.cmd_id, success=True, payload={"village_data": {"tag": "#L80L2C2YQ", "name": "Main TH17", "th_level": 17, "free_builders": 1}})
            elif ABILITY_ERROR_RELOAD in seq:
                return Event(EventType.COMMAND_SUCCESS, cmd.cmd_id, success=True)
            return Event(EventType.COMMAND_SUCCESS, cmd.cmd_id, success=True)

        self.orchestrator.bus.register_executor(CommandType.EXTRACT_VILLAGE_DATA, mock_executor)
        self.orchestrator.bus.register_executor(CommandType.EXECUTE_SEQUENCE, mock_executor)

        data = self.orchestrator.see_village_rd(retries=2)
        self.assertIsNotNone(data)
        self.assertEqual(data.get("tag"), "#L80L2C2YQ")
        # Verify that error game exite and reload was triggered in recovery!
        self.assertIn(ABILITY_ERROR_RELOAD, dispatched_sequences)

    def test_the_mouth_ping_and_ask(self):
        """Test Telegram mouth integration with auto-ping and wait_for_reply."""
        mock_bot = MagicMock()
        mock_bot.ping.return_value = True
        mock_bot.wait_for_reply.return_value = "confirmed"
        self.orchestrator.telegram_mouth = mock_bot

        # Test ping
        res_ping = self.orchestrator.mouth_ping("Status OK")
        self.assertTrue(res_ping)
        mock_bot.ping.assert_called_with("Status OK")

        # Test ask
        reply = self.orchestrator.mouth_ask("Should I reload?", options=["yes", "no"], timeout_sec=5.0)
        self.assertEqual(reply, "confirmed")
        mock_bot.wait_for_reply.assert_called_with("Should I reload?", options=["yes", "no"], timeout_sec=5.0)

if __name__ == "__main__":
    unittest.main()
