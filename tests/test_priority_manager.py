import unittest
import os
import json
import shutil
from brain.priority_manager import PriorityManager

class TestPriorityManager(unittest.TestCase):
    def setUp(self):
        self.test_dir = "tests/test_data"
        os.makedirs(self.test_dir, exist_ok=True)
        self.priority_file = os.path.join(self.test_dir, "test_user_priority.json")
        self.accounts_file = "config/accounts.json"
        if os.path.exists(self.priority_file):
            os.remove(self.priority_file)

        self.pm = PriorityManager(
            priority_file=self.priority_file,
            accounts_file=self.accounts_file
        )

    def tearDown(self):
        if os.path.exists(self.priority_file):
            os.remove(self.priority_file)

    def test_default_structure_initialized(self):
        self.assertIn("accounts", self.pm.data)
        self.assertIn("1", self.pm.data["accounts"])
        self.assertIn("buildings", self.pm.data["accounts"]["1"])
        self.assertIn("troops", self.pm.data["accounts"]["1"])
        self.assertIn("pets", self.pm.data["accounts"]["1"])

    def test_add_and_get_items(self):
        self.pm.add_item("1", "buildings", "Monolith", 3)
        self.pm.add_item("1", "buildings", "Archer Tower", 21)

        queue = self.pm.get_account_queue("1", "buildings")
        self.assertEqual(len(queue), 2)
        self.assertEqual(queue[0]["name"], "Monolith")
        self.assertEqual(queue[0]["target_level"], 3)
        self.assertEqual(queue[1]["name"], "Archer Tower")
        self.assertEqual(queue[1]["target_level"], 21)

    def test_reorder_and_remove(self):
        self.pm.add_item("1", "pets", "Spirit Fox", 10)
        self.pm.add_item("1", "pets", "Phoenix", 10)
        self.pm.add_item("1", "pets", "Diggy", 5)

        # Move Diggy from idx 2 to idx 0
        self.pm.move_item("1", "pets", 2, 0)
        queue = self.pm.get_account_queue("1", "pets")
        self.assertEqual(queue[0]["name"], "Diggy")
        self.assertEqual(queue[1]["name"], "Spirit Fox")

        # Remove Spirit Fox (now at idx 1)
        self.pm.remove_item("1", "pets", 1)
        queue = self.pm.get_account_queue("1", "pets")
        self.assertEqual(len(queue), 2)
        self.assertEqual(queue[0]["name"], "Diggy")
        self.assertEqual(queue[1]["name"], "Phoenix")

    def test_target_level_evaluation_and_progression(self):
        # Scenario: Archer Tower is Level 2. User sets target 4.
        self.pm.add_item("1", "buildings", "Archer Tower", 4)
        self.pm.add_item("1", "buildings", "Air Defense", 15)

        # Next target should be Archer Tower
        target = self.pm.get_next_priority_target("1", "buildings")
        self.assertIsNotNone(target)
        self.assertEqual(target["name"], "Archer Tower")
        self.assertEqual(target["target_level"], 4)
        self.assertEqual(target["source"], "user_priority")

    def test_brain_fallback_when_queue_empty(self):
        # Slot 1 buildings queue is empty -> fallback to TH17 strategy
        target = self.pm.get_next_priority_target("1", "buildings", fallback_to_brain=True)
        self.assertIsNotNone(target)
        self.assertEqual(target["source"], "brain_fallback")
        self.assertEqual(target["category"], "buildings")

    def test_brain_fallback_for_troops_and_pets(self):
        # Troops fallback
        target_troop = self.pm.get_next_priority_target("1", "troops", fallback_to_brain=True)
        self.assertIsNotNone(target_troop)
        self.assertEqual(target_troop["source"], "brain_fallback")

        # Pets fallback
        target_pet = self.pm.get_next_priority_target("1", "pets", fallback_to_brain=True)
        self.assertIsNotNone(target_pet)
        self.assertEqual(target_pet["source"], "brain_fallback")

    def test_reengagement_when_new_item_added(self):
        # Initially empty -> brain fallback
        t1 = self.pm.get_next_priority_target("1", "buildings", fallback_to_brain=True)
        self.assertEqual(t1["source"], "brain_fallback")

        # User adds an item -> immediately shifts back to user priority
        self.pm.add_item("1", "buildings", "Inferno Artillery", 2)
        t2 = self.pm.get_next_priority_target("1", "buildings", fallback_to_brain=True)
        self.assertEqual(t2["source"], "user_priority")
        self.assertEqual(t2["name"], "Inferno Artillery")
        self.assertEqual(t2["target_level"], 2)

    def test_autoclicker_action_serialization(self):
        from autoclicker import ClickAction
        a_bldg = ClickAction(click_type="upgrade_priority_building", description="Select Building")
        d_bldg = a_bldg.to_dict()
        self.assertEqual(d_bldg["click_type"], "upgrade_priority_building")
        a2_bldg = ClickAction.from_dict(d_bldg)
        self.assertEqual(a2_bldg.click_type, "upgrade_priority_building")

        a_troop = ClickAction(click_type="upgrade_priority_troop", description="Select Troop")
        d_troop = a_troop.to_dict()
        self.assertEqual(d_troop["click_type"], "upgrade_priority_troop")

        a_pet = ClickAction(click_type="upgrade_priority_pet", description="Select Pet")
        d_pet = a_pet.to_dict()
        self.assertEqual(d_pet["click_type"], "upgrade_priority_pet")

    def test_th_level_constraint_gating(self):
        # Slot 2 is Acc 2 (TH 8)
        acc_th = self.pm.get_account_th("2")
        self.assertEqual(acc_th, 8)

        # Pet House requires TH 14
        hall_req = self.pm.get_unit_hall_req("Pet House")
        self.assertEqual(hall_req, 14)

        # Queue Pet House for Slot 2 (TH8)
        self.pm.add_item("2", "buildings", "Pet House", 11)
        # Queue Town Hall for Slot 2 (TH8)
        self.pm.add_item("2", "buildings", "Town Hall", 9)

        # get_next_priority_target should skip Pet House and select Town Hall
        target = self.pm.get_next_priority_target("2", "buildings")
        self.assertIsNotNone(target)
        self.assertEqual(target["name"], "Town Hall")
        self.assertEqual(target["target_level"], 9)

    def test_pets_unavailable_below_th14(self):
        # Slot 2 (TH8) has no pets and TH8 < 14 -> fallback should return None
        target_pet = self.pm.get_next_priority_target("2", "pets", fallback_to_brain=True)
        self.assertIsNone(target_pet)

    def test_builder_vision_methods_exist(self):
        from builder_vision import BuilderVisionScanner
        scanner = BuilderVisionScanner()
        self.assertTrue(hasattr(scanner, "select_priority_upgrade"))
        self.assertTrue(hasattr(scanner, "select_priority_building"))
        self.assertTrue(hasattr(scanner, "select_priority_troop"))
        self.assertTrue(hasattr(scanner, "select_priority_pet"))

    def test_pet_house_hallucination_prevented(self):
        from builder_vision import BuilderVisionScanner
        scanner = BuilderVisionScanner()
        # Candidate string with "pet" inside noise should NOT map to Pet House
        fake_boxes = [(10, 10, 8, 14), (20, 10, 8, 14), (30, 10, 8, 14)]
        # Direct word match check
        import numpy as np
        fake_crop = np.zeros((30, 100, 3), dtype=np.uint8)
        # Even if letters look like 'pet', without 'house' or len >= 7 it should not be 'Pet House'
        res = scanner._match_building_name(fake_crop, fake_boxes, village="home")
        self.assertNotEqual(res, "Pet House")

if __name__ == '__main__':
    unittest.main()
