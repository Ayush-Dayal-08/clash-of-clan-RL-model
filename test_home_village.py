"""
test_home_village.py — Automated Test Suite for Home Village Vision & Decision Engine
=====================================================================================
Verifies:
1. RaidLootScanner: Left-side raid loot OCR (Gold, Elixir, Dark Elixir) on real screenshots
2. BaseLayoutScanner: Battlefield computer vision (outer collectors, radial distance, Edrag clustering)
3. BaseDecisionEngine: 50 / 25 / 25 Unified scoring engine and pass/fail logic
4. HomeVillageStorageReader: Top-right 3-resource storage OCR (Gold, Elixir, Dark Elixir)
5. ClickAction Integration: Serialization, deserialization, and new action types
"""

import os
import unittest
import cv2
import numpy as np

from home_village import (
    RaidLootScanner,
    BaseLayoutScanner,
    BaseDecisionEngine,
    HomeVillageStorageReader
)
from autoclicker import ClickAction

# Paths to user's real screenshots in artifacts directory
ARTIFACT_DIR = r"C:\Users\91980\.gemini\antigravity\brain\0a6a181f-a0dd-4f69-a5db-be4de0a1f61b\.user_uploaded"
PATH_FULL_SCREEN = os.path.join(ARTIFACT_DIR, "media_1792389222349_6ad3ef5e.jpg")
PATH_LOOT_CROP = os.path.join(ARTIFACT_DIR, "media_1792389234048_9cf2465a.png")


class TestHomeVillageVision(unittest.TestCase):
    """Test suite for Home Village computer vision components."""

    @classmethod
    def setUpClass(cls):
        cls.img_full = cv2.imread(PATH_FULL_SCREEN)
        cls.img_crop = cv2.imread(PATH_LOOT_CROP)
        assert cls.img_full is not None, f"Full screenshot not found at {PATH_FULL_SCREEN}"
        assert cls.img_crop is not None, f"Loot crop not found at {PATH_LOOT_CROP}"

    def test_01_raid_loot_ocr_on_user_crop(self):
        """Verifies left-side Available Loot OCR on user's high-res crop."""
        scanner = RaidLootScanner()
        res = scanner.scan_image(self.img_crop)

        self.assertTrue(res["success"], f"Scan failed: {res.get('error')}")
        self.assertEqual(res["gold"], 292281, f"Expected Gold 292,281, got {res['gold']}")
        self.assertEqual(res["elixir"], 313982, f"Expected Elixir 313,982, got {res['elixir']}")
        self.assertEqual(res["dark_elixir"], 4798, f"Expected DE 4,798, got {res['dark_elixir']}")
        self.assertEqual(res["total_loot"], 292281 + 313982 + 4798)

    def test_02_raid_loot_ocr_on_full_screen(self):
        """Verifies left-side Available Loot OCR on full window screenshot."""
        scanner = RaidLootScanner()
        res = scanner.scan_image(self.img_full)

        self.assertTrue(res["success"], f"Scan failed: {res.get('error')}")
        self.assertEqual(res["gold"], 292281)
        self.assertEqual(res["elixir"], 313982)
        self.assertEqual(res["dark_elixir"], 4798)

    def test_03_base_layout_scanner(self):
        """Verifies base layout vision detects collectors and calculates outer ratio and clustering."""
        scanner = BaseLayoutScanner()
        res = scanner.scan_base(self.img_full)

        self.assertTrue(res["success"])
        self.assertGreater(res["total_collector_count"], 0)
        self.assertLessEqual(res["total_collector_count"], 17, "Total collectors cannot exceed physical max (17)")
        self.assertGreaterEqual(res["outer_collector_count"], 0)
        self.assertLessEqual(res["outer_collector_count"], res["total_collector_count"])
        self.assertGreaterEqual(res["outer_ratio"], 0.0)
        self.assertLessEqual(res["outer_ratio"], 1.0)
        self.assertGreater(res["chain_value"], 0.0)
        self.assertGreater(res["layout_score"], 0.0)

    def test_04_storage_reader(self):
        """Verifies top-right storage HUD reader extracts Gold, Elixir, and Dark Elixir."""
        reader = HomeVillageStorageReader()
        res = reader.scan_image(self.img_full)

        self.assertTrue(res["success"])
        self.assertEqual(res["gold"], 365421, f"Expected storage Gold 365,421, got {res['gold']}")
        self.assertEqual(res["elixir"], 1562881, f"Expected storage Elixir 1,562,881, got {res['elixir']}")
        self.assertEqual(res["dark_elixir"], 28070, f"Expected storage DE 28,070, got {res['dark_elixir']}")

    def test_05_decision_engine_attack_pass(self):
        """Verifies 50/25/25 scoring engine yields PASS (>= 60) on rich base."""
        engine = BaseDecisionEngine(
            target_gold=300000,
            target_elixir=300000,
            target_dark_elixir=4000,
            min_pass_score=60.0
        )
        res = engine.evaluate_screenshot(self.img_full, fast_fail=False)

        self.assertTrue(res["passed"], f"Expected pass, got {res['total_score']}")
        self.assertGreaterEqual(res["total_score"], 60.0)
        self.assertEqual(res["score_loot"], 49.5)
        self.assertIn("ATTACK", res["summary"])

    def test_06_decision_engine_skip_fail(self):
        """Verifies 50/25/25 scoring engine yields FAIL/NEXT (< 60) when targets are high."""
        engine = BaseDecisionEngine(
            target_gold=1200000,
            target_elixir=1200000,
            target_dark_elixir=12000,
            min_pass_score=60.0
        )
        res = engine.evaluate_screenshot(self.img_full, fast_fail=False)

        self.assertFalse(res["passed"], f"Expected fail, got {res['total_score']}")
        self.assertLess(res["total_score"], 60.0)
        self.assertIn("NEXT", res["summary"])

    def test_07_click_action_serialization(self):
        """Verifies ClickAction saves and loads Home Village raid fields properly."""
        action = ClickAction(
            click_type="raid_decision",
            description="Scout Base Decision",
            delay_to_next=2.5,
            raid_min_gold=500000,
            raid_min_elixir=450000,
            raid_min_dark_elixir=5000,
            raid_min_score=65.0,
            on_success="next",
            on_failure="jump",
            fail_jump_target=4
        )

        d = action.to_dict()
        self.assertEqual(d["click_type"], "raid_decision")
        self.assertEqual(d["raid_min_gold"], 500000)
        self.assertEqual(d["raid_min_elixir"], 450000)
        self.assertEqual(d["raid_min_dark_elixir"], 5000)
        self.assertEqual(d["raid_min_score"], 65.0)

        restored = ClickAction.from_dict(d)
        self.assertEqual(restored.click_type, "raid_decision")
        self.assertEqual(restored.raid_min_gold, 500000)
        self.assertEqual(restored.raid_min_score, 65.0)
        self.assertEqual(restored.fail_jump_target, 4)

    def test_08_home_storage_action_serialization(self):
        """Verifies ClickAction saves and loads Home Village own storage fields properly."""
        action = ClickAction(
            click_type="read_home_storage",
            description="Check Own Gold & Elixir Storages",
            delay_to_next=1.2,
            storage_limit_gold=8000000,
            storage_limit_elixir=7500000,
            storage_limit_dark_elixir=150000,
            storage_rule="Trigger IF Any Storage >= Limit",
            on_success="jump",
            jump_target=8,
            on_failure="next"
        )

        d = action.to_dict()
        self.assertEqual(d["click_type"], "read_home_storage")
        self.assertEqual(d["storage_limit_gold"], 8000000)
        self.assertEqual(d["storage_limit_elixir"], 7500000)
        self.assertEqual(d["storage_limit_dark_elixir"], 150000)
        self.assertEqual(d["storage_rule"], "Trigger IF Any Storage >= Limit")

        restored = ClickAction.from_dict(d)
        self.assertEqual(restored.click_type, "read_home_storage")
        self.assertEqual(restored.storage_limit_gold, 8000000)
        self.assertEqual(restored.storage_limit_elixir, 7500000)
        self.assertEqual(restored.storage_limit_dark_elixir, 150000)
        self.assertEqual(restored.storage_rule, "Trigger IF Any Storage >= Limit")
        self.assertEqual(restored.jump_target, 8)

    def test_09_user_screenshot_1_precision(self):
        """Verifies 100% precision on user screenshot 1 (736,433 / 672,677 / 4,131)."""
        path = os.path.join(ARTIFACT_DIR, "media_1792413309608_3b124820.png")
        img = cv2.imread(path)
        if img is not None:
            scanner = RaidLootScanner()
            res = scanner.scan_image(img)
            self.assertTrue(res["success"])
            self.assertEqual(res["gold"], 736433)
            self.assertEqual(res["elixir"], 672677)
            self.assertEqual(res["dark_elixir"], 4131)

    def test_10_user_screenshot_2_pebble_rejection(self):
        """Verifies pebble noise rejection on user screenshot 2 (467,688 / 447,539 / 5,160)."""
        path = os.path.join(ARTIFACT_DIR, "media_1792419743924_2f060b0f.png")
        img = cv2.imread(path)
        if img is not None:
            scanner = RaidLootScanner()
            res = scanner.scan_image(img)
            self.assertTrue(res["success"])
            self.assertEqual(res["gold"], 467688)
            self.assertEqual(res["elixir"], 447539)
            self.assertEqual(res["dark_elixir"], 5160)

    def test_11_dual_system_moro_kid(self):
        """Verifies Dual 75/25 Hybrid system on MORO Kid outer collector base."""
        path = os.path.join(ARTIFACT_DIR, "media_1792421860719_e87a218f.jpg")
        img = cv2.imread(path)
        if img is not None:
            scanner = BaseLayoutScanner()
            res = scanner.scan_base(img)
            self.assertTrue(res["success"])
            self.assertGreaterEqual(res["outer_collector_count"], 8)
            self.assertEqual(res["total_collector_count"], 14)
            self.assertGreaterEqual(res["outer_ratio"], 0.60)
            self.assertGreaterEqual(res["border_density"], 70)


    def test_12_stage2_priority_not_triggered_on_home_village(self):
        """Verifies that in Home Village sequences, 'return home' is NOT hijacked by Stage 2 logic."""
        import json
        hv11_path = os.path.join(os.path.dirname(__file__), "sequences", "hv11.json")
        if os.path.exists(hv11_path):
            with open(hv11_path, "r") as f:
                data = json.load(f)
            actions = [ClickAction.from_dict(d) for d in data.get("actions", [])]
            # Verify no step contains "stage 2"
            has_bb_stage2 = any("stage 2" in (a.description or "").lower() or "stage2" in (a.description or "").lower() for a in actions)
            self.assertFalse(has_bb_stage2, "Home village sequence should not contain stage 2 steps")

            # Check step 42 (return home) and step 43 (click cancel)
            self.assertGreaterEqual(len(actions), 43)
            step42 = actions[41]
            step43 = actions[42]
            self.assertEqual(step42.description.lower(), "return home")
            self.assertEqual(step43.description.lower(), "click cancel")
            self.assertFalse("stage 2" in step43.description.lower())

    def test_13_capacity_trigger_three_resources_any(self):
        """Verifies capacity_trigger triggers if ANY of Gold, Elixir, or Dark Elixir reaches limit."""
        from unittest.mock import MagicMock
        import threading
        from autoclicker import AutoClickerApp, CAP_RES_ANY3, SUCCESS_JUMP, FAIL_SKIP

        app = MagicMock()
        app.village_mode = "home"
        app.stop_event = threading.Event()
        app.pause_event = threading.Event()
        app.pause_event.set()
        app.emergency_restart_requested = False
        app._log = MagicMock()

        # Capacity trigger: Gold 6M, Elixir 5M, Dark 50k
        action = ClickAction(
            click_type="capacity_trigger",
            description="Loot Capacity Watcher",
            capacity_resource=CAP_RES_ANY3,
            capacity_gold_limit=6000000,
            capacity_elixir_limit=5000000,
            capacity_dark_elixir_limit=50000,
            on_success=SUCCESS_JUMP,
            jump_target=10,
            on_failure=FAIL_SKIP
        )

        # Case 1: Gold and Elixir below limit, but Dark Elixir is full (55,000 >= 50,000)
        app.loot_tracker = MagicMock(current_gold=2000000, current_elixir=1500000, current_dark=55000)
        outcome = AutoClickerApp._perform_click(app, action, action_index=0)
        self.assertEqual(outcome, ("jump", 9), "Should trigger jump when Dark Elixir exceeds limit")

        # Case 2: All three below limit
        app.loot_tracker = MagicMock(current_gold=2000000, current_elixir=1500000, current_dark=30000)
        outcome = AutoClickerApp._perform_click(app, action, action_index=0)
        self.assertEqual(outcome, ("next", 1), "Should skip to next when all resources are below limit")

    def test_14_capacity_trigger_three_resources_all(self):
        """Verifies capacity_trigger triggers only when ALL 3 resources exceed their limit."""
        from unittest.mock import MagicMock
        import threading
        from autoclicker import AutoClickerApp, CAP_RES_ALL3, SUCCESS_JUMP, FAIL_SKIP

        app = MagicMock()
        app.village_mode = "home"
        app.stop_event = threading.Event()
        app.pause_event = threading.Event()
        app.pause_event.set()
        app.emergency_restart_requested = False
        app._log = MagicMock()

        action = ClickAction(
            click_type="capacity_trigger",
            description="All 3 Capacity Watcher",
            capacity_resource=CAP_RES_ALL3,
            capacity_gold_limit=6000000,
            capacity_elixir_limit=5000000,
            capacity_dark_elixir_limit=50000,
            on_success=SUCCESS_JUMP,
            jump_target=12,
            on_failure=FAIL_SKIP
        )

        # Only 2 out of 3 met
        app.loot_tracker = MagicMock(current_gold=7000000, current_elixir=6000000, current_dark=20000)
        outcome = AutoClickerApp._perform_click(app, action, action_index=0)
        self.assertEqual(outcome, ("next", 1), "Should NOT trigger when dark elixir is below limit")

        # All 3 met
        app.loot_tracker = MagicMock(current_gold=7000000, current_elixir=6000000, current_dark=60000)
        outcome = AutoClickerApp._perform_click(app, action, action_index=0)
        self.assertEqual(outcome, ("jump", 11), "Should trigger when all three reach limit")

    def test_15_capacity_trigger_dark_elixir_only(self):
        """Verifies capacity_trigger for Dark Elixir Only."""
        from unittest.mock import MagicMock
        import threading
        from autoclicker import AutoClickerApp, CAP_RES_DARK, SUCCESS_JUMP, FAIL_SKIP

        app = MagicMock()
        app.village_mode = "home"
        app.stop_event = threading.Event()
        app.pause_event = threading.Event()
        app.pause_event.set()
        app.emergency_restart_requested = False
        app._log = MagicMock()

        action = ClickAction(
            click_type="capacity_trigger",
            description="Dark Elixir Only",
            capacity_resource=CAP_RES_DARK,
            capacity_dark_elixir_limit=80000,
            on_success=SUCCESS_JUMP,
            jump_target=15,
            on_failure=FAIL_SKIP
        )

        app.loot_tracker = MagicMock(current_gold=100000, current_elixir=100000, current_dark=85000)
        outcome = AutoClickerApp._perform_click(app, action, action_index=0)
        self.assertEqual(outcome, ("jump", 14))

    def test_16_resource_tracker_home_village_metrics(self):
        """Verifies LootSessionTracker tracks Dark Elixir and yields 3-resource metrics."""
        from resource_tracker import LootSessionTracker
        tracker = LootSessionTracker()
        tracker.village_mode = "home"
        tracker.start_session(initial_gold=500000, initial_elixir=400000, initial_dark=10000)

        tracker.update_resources(gold=650000, elixir=520000, dark_elixir=14500, increment_run=True)
        m = tracker.get_metrics()

        self.assertEqual(m["village_mode"], "home")
        self.assertEqual(m["gold_gained"], 150000)
        self.assertEqual(m["elixir_gained"], 120000)
        self.assertEqual(m["dark_gained"], 4500)
        self.assertEqual(m["current_dark"], 14500)
        self.assertEqual(m["runs_completed"], 1)

    def test_17_sequence_mode_persistence(self):
        """Verifies sequence dictionary preserves village_mode."""
        import tempfile, json
        data = {
            "village_mode": "home",
            "actions": [
                ClickAction(
                    click_type="capacity_trigger",
                    capacity_resource="any_three",
                    capacity_gold_limit=8000000,
                    capacity_elixir_limit=7000000,
                    capacity_dark_elixir_limit=60000
                ).to_dict()
            ]
        }
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as tf:
            json.dump(data, tf)
            tpath = tf.name

        with open(tpath, "r") as f:
            loaded = json.load(f)
        self.assertEqual(loaded["village_mode"], "home")
        restored_action = ClickAction.from_dict(loaded["actions"][0])
        self.assertEqual(restored_action.capacity_resource, "any_three")
        self.assertEqual(restored_action.capacity_dark_elixir_limit, 60000)
        os.remove(tpath)

    def test_18_storage_reader_crop_and_alias_keys(self):
        """Verifies storage reader returns 'crop', 'raw_gold', 'raw_elixir', 'raw_dark' aliases."""
        reader = HomeVillageStorageReader()
        res = reader.scan_image(self.img_full)
        self.assertTrue(res["success"])
        self.assertIn("crop", res)
        self.assertIsNotNone(res["crop"])
        self.assertIn("raw_gold", res)
        self.assertIn("raw_elixir", res)
        self.assertIn("raw_dark", res)
        self.assertEqual(res["raw_gold"], str(res["gold"]))
        self.assertEqual(res["raw_elixir"], str(res["elixir"]))
        self.assertEqual(res["raw_dark"], str(res["dark_elixir"]))

    def test_19_storage_reader_pre_cropped_roi_double_crop_prevention(self):
        """Verifies that passing an already-cropped top-right ROI does not double-crop."""
        reader = HomeVillageStorageReader()
        H, W = self.img_full.shape[:2]
        pre_crop = self.img_full[0:int(H * 0.35), int(W * 0.70):W]
        res = reader.scan_image(pre_crop, is_roi=True)
        self.assertTrue(res["success"], f"Expected scan success on pre-cropped ROI, got {res}")
        self.assertEqual(res["gold"], 365421)
        self.assertEqual(res["elixir"], 1562881)
        self.assertEqual(res["dark_elixir"], 28070)

    def test_20_gold_storage_icon_highlight_rejection(self):
        """Verifies that gold coin icon highlights are rejected and 6 414 026 is not read as 64M."""
        user_ss = os.path.join(ARTIFACT_DIR, "media_1792992314318_27a8c7db.png")
        if not os.path.exists(user_ss):
            self.skipTest("User screenshot not found on disk")
        img = cv2.imread(user_ss)
        # Extract game HUD on the right (x >= 620, top 260px)
        hud_crop = img[:260, 620:]
        reader = HomeVillageStorageReader()
        res = reader.scan_image(hud_crop, is_roi=True)
        self.assertTrue(res["success"])
        self.assertEqual(res["gold"], 6414026)
        self.assertEqual(res["elixir"], 6398112)
        self.assertEqual(res["dark_elixir"], 242980)


if __name__ == "__main__":
    unittest.main()


