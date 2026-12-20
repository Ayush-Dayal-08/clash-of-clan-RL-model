"""
test_rd_grounded_brain.py — Unit Tests for RD-Grounded Brain and Priority Synchronization:
1. Automatic account tag detection from live RD (Screen Truth).
2. Zero-Builder Safety: Building upgrade is strictly blocked when free_builders == 0.
3. PriorityManager.sync_with_rd:
   - Removes completed items that reached target_level.
   - Removes items actively being upgraded to target_level by a busy builder/lab/pet.
   - Handles multi-step level ups (e.g. 2 levels up: 8 -> 10, marks in_progress when 8 -> 9 is active).
4. Automatic transition to feeder account when active account has 0 builders free.
"""

import os
import json
import unittest
from unittest.mock import MagicMock, patch

from main_brain import (
    VillageBrainOrchestrator,
    ABILITY_UPGRADE_BUILDINGS,
    ABILITY_SWITCH_ACCOUNT
)
from brain.priority_manager import PriorityManager

class TestRDGroundedBrain(unittest.TestCase):

    def setUp(self):
        self.test_priority_file = "config/test_rd_user_priority.json"
        self.pm = PriorityManager(priority_file=self.test_priority_file)

    def tearDown(self):
        if os.path.exists(self.test_priority_file):
            try:
                os.remove(self.test_priority_file)
            except Exception:
                pass

    def test_automatic_tag_detection_sets_current_account(self):
        """Brain must automatically identify active account from live RD tag."""
        orchestrator = VillageBrainOrchestrator(live_mode=False, priority_file=self.test_priority_file)

        # Mock see_village_rd to return Main TH17 data with tag #L80L2C2YQ
        mock_rd = {
            "tag": "#L80L2C2YQ",
            "name": "Main TH17",
            "th_level": 17,
            "buildings": [
                {"data": 1000001, "lvl": 17},
                {"data": 1000015, "lvl": 5, "timer": 1000}
            ],
            "free_builders": 0,
            "unmaxed_walls_count": 325
        }

        with patch.object(orchestrator, "see_village_rd", return_value=mock_rd):
            plan = orchestrator.run_cycle_step()

        self.assertEqual(orchestrator.current_account.tag, "#L80L2C2YQ")
        self.assertEqual(orchestrator.current_account.slot_index, 1)
        self.assertEqual(plan["active_account"]["tag"], "#L80L2C2YQ")

    def test_zero_builders_strictly_blocks_building_upgrade(self):
        """When active account has 0 free builders, building upgrade MUST NEVER be dispatched."""
        orchestrator = VillageBrainOrchestrator(live_mode=False, priority_file=self.test_priority_file)

        # Main TH17 with 0 free builders
        mock_rd = {
            "tag": "#L80L2C2YQ",
            "name": "Main TH17",
            "th_level": 17,
            "buildings": [{"data": 1000001, "lvl": 17}],
            "builder_count": 6,
            "free_builders": 0,
            "unmaxed_walls_count": 0
        }

        # User queued priority building for Slot 1
        orchestrator.priority_mgr.add_item("1", "buildings", "Monolith", 3)

        with patch.object(orchestrator, "see_village_rd", return_value=mock_rd):
            plan = orchestrator.run_cycle_step()

        # Must NOT dispatch priority building upgrades
        self.assertNotEqual(plan.get("chosen_ability"), ABILITY_UPGRADE_BUILDINGS)
        self.assertNotEqual(plan.get("action_type"), "PRIORITY_BUILDING_UPGRADE")

    def test_sync_with_rd_removes_completed_item(self):
        """PriorityManager.sync_with_rd marks completed item with strikethrough (--a--) and skips it."""
        # Add Barracks Lvl 8 to Slot 2
        self.pm.add_item("2", "buildings", "Barracks", 8)

        # Mock RD showing Barracks is already level 8 (dataId 1000006)
        mock_rd = {
            "tag": "#GGULV9YY0",
            "buildings": [
                {"data": 1000006, "lvl": 8, "timer": 0}
            ]
        }

        changes = self.pm.sync_with_rd(2, mock_rd)
        self.assertTrue(any("has reached target" in c and "Barracks" in c for c in changes))

        # Item must be retained with status='completed', completed=True, and visual_label with '--'
        q = self.pm.get_account_queue("2", "buildings")
        self.assertEqual(len(q), 1)
        self.assertEqual(q[0]["status"], "completed")
        self.assertTrue(q[0].get("completed"))
        self.assertIn("--", q[0].get("visual_label", ""))

        # And get_next_priority_target strictly skips it!
        nxt = self.pm.get_next_priority_target("2", "buildings", fallback_to_brain=False)
        self.assertIsNone(nxt)

    def test_sync_with_rd_removes_item_actively_upgrading_to_target(self):
        """PriorityManager.sync_with_rd marks actively upgraded target as completed with strikethrough."""
        # Add Air Defense Lvl 15 to Slot 1
        self.pm.add_item("1", "buildings", "Air Defense", 15)

        # Mock RD showing Air Defense (dataId 1000012) current lvl 14, actively upgrading (timer > 0) to 15
        mock_rd = {
            "tag": "#L80L2C2YQ",
            "buildings": [
                {"data": 1000012, "lvl": 14, "timer": 78000}
            ]
        }

        changes = self.pm.sync_with_rd(1, mock_rd)
        self.assertTrue(any("actively upgrading to target" in c and "Air Defense" in c for c in changes))

        # Item must be retained as completed since target level is actively being built
        q = self.pm.get_account_queue("1", "buildings")
        self.assertEqual(len(q), 1)
        self.assertEqual(q[0]["status"], "completed")
        self.assertTrue(q[0].get("completed"))
        self.assertIn("--", q[0].get("visual_label", ""))

    def test_sync_with_rd_multi_level_up_in_progress(self):
        """Two-time level up: when 1 level up is in progress, mark in_progress and retain remaining target."""
        # User wants Barracks Level 10 on Slot 2 (current is 8, so needs 8->9, 9->10)
        self.pm.add_item("2", "buildings", "Barracks", 10)

        # Mock RD showing Barracks (1000006) currently upgrading from 8 to 9 (timer > 0)
        mock_rd = {
            "tag": "#GGULV9YY0",
            "buildings": [
                {"data": 1000006, "lvl": 8, "timer": 15000}
            ]
        }

        changes = self.pm.sync_with_rd(2, mock_rd)
        self.assertTrue(any("in progress" in c and "Barracks" in c for c in changes))

        # Item retained with status='in_progress' and upgrading_to=9
        q = self.pm.get_account_queue("2", "buildings")
        self.assertEqual(len(q), 1)
        self.assertEqual(q[0]["status"], "in_progress")
        self.assertEqual(q[0]["upgrading_to"], 9)

        # get_next_priority_target skips it because builder is currently busy on it!
        nxt = self.pm.get_next_priority_target("2", "buildings", account_th=8, fallback_to_brain=False, raw_data=mock_rd)
        self.assertIsNone(nxt)

    def test_free_builder_on_feeder_triggers_transition_when_main_is_full(self):
        """When Main TH17 has 0 builders free and Slot 2 has free builders + priority, transition to Slot 2."""
        orchestrator = VillageBrainOrchestrator(live_mode=False, priority_file=self.test_priority_file)

        # Main TH17 has 0 builders free and full storages (ready to yield)
        mock_main_rd = {
            "tag": "#L80L2C2YQ",
            "name": "Main TH17",
            "th_level": 17,
            "buildings": [{"data": 1000001, "lvl": 17}],
            "builder_count": 6,
            "free_builders": 0,
            "unmaxed_walls_count": 0,
            "gold": 22000000,
            "elixir": 22000000,
            "lab_status": "busy",
            "units": [{"data": 4000000, "lvl": 10, "timer": 50000}],
            "pet_status": "busy",
            "pets": [{"data": 73000000, "lvl": 1, "timer": 50000}]
        }

        # Update Slot 2 in memory to have 1 free builder
        slot2_acc = orchestrator.memory.get_account_by_slot(2)
        if slot2_acc:
            slot2_acc.free_builders = 1

        orchestrator.priority_mgr.add_item("2", "buildings", "Barracks", 10)

        with patch.object(orchestrator, "see_village_rd", return_value=mock_main_rd):
            plan = orchestrator.run_cycle_step()

        self.assertEqual(plan.get("action_type"), "ACCOUNT_SWITCH")
        self.assertEqual(plan.get("switched_to_slot"), 2)

    def test_two_step_level_up_reduces_step_by_step_until_complete(self):
        """
        Verify multi-step upgrade reduction (e.g. 2 levels up from Lvl 8 -> 10):
        1. Stage 0: Lvl 8 idle -> Target 10 (2 levels remaining, status: pending).
        2. Stage 1: Upgrade to 9 begins -> 1 level remaining, status: in_progress. Duplicate upgrade skipped.
        3. Stage 2: Upgrade to 9 finishes -> Lvl 9 idle, 1 level remaining, status: pending. Ready for next upgrade.
        4. Stage 3: Upgrade to 10 begins -> Target level reached! Removed from priority queue.
        """
        self.pm.add_item("2", "buildings", "Barracks", 10)

        # Stage 0: Lvl 8 idle
        rd_stage0 = {
            "buildings": [{"data": 1000006, "lvl": 8, "timer": 0}]  # Barracks Lvl 8
        }
        self.pm.sync_with_rd(2, rd_stage0)
        q = self.pm.get_account_queue("2", "buildings")
        self.assertEqual(len(q), 1)
        self.assertEqual(q[0]["status"], "pending")
        self.assertEqual(q[0]["levels_remaining"], 2)

        # Stage 1: 8 -> 9 is upgrading
        rd_stage1 = {
            "buildings": [{"data": 1000006, "lvl": 8, "timer": 86400}]  # Upgrading to 9
        }
        self.pm.sync_with_rd(2, rd_stage1)
        q = self.pm.get_account_queue("2", "buildings")
        self.assertEqual(len(q), 1)
        self.assertEqual(q[0]["status"], "in_progress")
        self.assertEqual(q[0]["upgrading_to"], 9)
        self.assertEqual(q[0]["levels_remaining"], 1)

        # Stage 2: Upgrade to 9 finished, now Lvl 9 idle
        rd_stage2 = {
            "buildings": [{"data": 1000006, "lvl": 9, "timer": 0}]
        }
        self.pm.sync_with_rd(2, rd_stage2)
        q = self.pm.get_account_queue("2", "buildings")
        self.assertEqual(len(q), 1)
        self.assertEqual(q[0]["status"], "pending")
        self.assertEqual(q[0]["current_level"], 9)
        self.assertEqual(q[0]["levels_remaining"], 1)

        # Stage 3: 9 -> 10 is upgrading
        rd_stage3 = {
            "buildings": [{"data": 1000006, "lvl": 9, "timer": 86400}]  # Upgrading to 10 (target level)
        }
        changes = self.pm.sync_with_rd(2, rd_stage3)
        q = self.pm.get_account_queue("2", "buildings")
        # Final level up in progress -> Goal met, marked completed (--a--)
        self.assertEqual(len(q), 1)
        self.assertEqual(q[0]["status"], "completed")
        self.assertTrue(q[0].get("completed"))
        self.assertTrue(any("Marked Completed" in c for c in changes))

    def test_exact_user_scenario_zero_builders_with_unmaxed_walls_transitions_to_feeder(self):
        """
        Exact user scenario:
        - Main TH17 on screen: 0/6 free builders, 325 unmaxed walls, all buildings/lab/pets busy.
        - Must NOT raise AttributeError: 'AccountSnapshot' object has no attribute 'gold'.
        - Must detect that Main TH17 cannot dump walls without a free builder.
        - Must autonomously trigger cognitive transition to Slot 2 (which has free builders).
        """
        orchestrator = VillageBrainOrchestrator(live_mode=False, priority_file=self.test_priority_file)

        mock_main_th17 = {
            "tag": "#L80L2C2YQ",
            "name": "Main TH17",
            "th_level": 17,
            "buildings": [
                {"data": 1000001, "lvl": 17},
                {"data": 1000004, "lvl": 15, "timer": 68519},  # Air Defense busy
                {"data": 1000015, "lvl": 6, "timer": 184170},   # Builder's Hut busy
                {"data": 1000072, "lvl": 3, "timer": 202308},   # Multi-Archer Tower busy
            ],
            "heroes": [
                {"data": 28000001, "lvl": 58, "timer": 33774},  # Archer Queen busy
                {"data": 28000002, "lvl": 45, "timer": 42745},  # Grand Warden busy
                {"data": 28000003, "lvl": 31, "timer": 70982},  # Royal Champion busy
            ],
            "builder_count": 6,
            "free_builders": 0,
            "unmaxed_walls_count": 325,
            "gold": 22000000,
            "elixir": 22000000,
            "lab_status": "busy",
            "units": [{"data": 4000000, "lvl": 10, "timer": 50000}],
            "pet_status": "busy",
            "pets": [{"data": 73000000, "lvl": 1, "timer": 50000}]
        }

        # Setup Slot 2 in memory as having a free builder and pending upgrade
        slot2_acc = orchestrator.memory.get_account_by_slot(2)
        if slot2_acc:
            slot2_acc.free_builders = 1

        orchestrator.priority_mgr.add_item("2", "buildings", "Barracks", 10)

        with patch.object(orchestrator, "see_village_rd", return_value=mock_main_th17):
            plan = orchestrator.run_cycle_step()

        self.assertNotIn("error", plan)
        self.assertEqual(plan.get("action_type"), "ACCOUNT_SWITCH")
        self.assertEqual(plan.get("switched_to_slot"), 2)

    def test_main_th17_zero_builders_farms_to_full_storages_before_yielding(self):
        """When Main TH17 has 0 builders free and storages are NOT full, it MUST farm until full before yielding."""
        orchestrator = VillageBrainOrchestrator(live_mode=False, priority_file=self.test_priority_file)

        mock_main_low_resources = {
            "tag": "#L80L2C2YQ",
            "name": "Main TH17",
            "th_level": 17,
            "buildings": [{"data": 1000001, "lvl": 17}],
            "builder_count": 6,
            "free_builders": 0,
            "unmaxed_walls_count": 325,
            "gold": 5000000,   # Well below 22M capacity (< 95%)
            "elixir": 4000000,
            "lab_status": "busy",
            "units": [{"data": 4000000, "lvl": 10, "timer": 50000}],
            "pet_status": "busy",
            "pets": [{"data": 73000000, "lvl": 1, "timer": 50000}]
        }

        # Slot 2 has a free builder and pending upgrade
        slot2_acc = orchestrator.memory.get_account_by_slot(2)
        if slot2_acc:
            slot2_acc.free_builders = 1
        orchestrator.priority_mgr.add_item("2", "buildings", "Barracks", 10)

        with patch.object(orchestrator, "see_village_rd", return_value=mock_main_low_resources):
            plan = orchestrator.run_cycle_step()

        # Must NOT yield to Slot 2 yet — must farm to full first!
        self.assertEqual(plan.get("action_type"), "FARM_NO_DUMP")
        self.assertIn("home village farming without dumping fix full capacity resources.json", plan.get("chosen_ability", ""))

if __name__ == '__main__':
    unittest.main()
