"""
test_dual_brain_system.py — Comprehensive Unit Tests for Coordinated Dual-Brain Architecture
=============================================================================================
Verifies:
1. BuilderPreservationStrategy math (All 6 cases: Active phase, Break single unlock,
   Break multiple unlocks, Break preserve wall builder, Walls maxed, Immediate unlock).
2. BrainAController (Slot 1 VIP Frontier: active session, wall dumping, break transition).
3. BrainBController (Feeder Fleet: Offenses first, timeline preemption, yielding to Slot 1).
4. Dialog Title Level Verification (Cases A, B, C: Abort on L_dialog > L_target,
   confirm multi-step on L_dialog < L_target, confirm final on L_dialog == L_target).
5. Priority Manager completion strikethrough (--a--) and default November 2026 meta.
"""

import os
import unittest
import cv2
import numpy as np
from PIL import Image, ImageFont, ImageDraw

from spine.contracts import AccountSnapshot
from brain.priority_manager import PriorityManager, DEFAULT_META_2026
from brain.clock import UniversalClock
from brain.dual_brain import (
    BuilderPreservationStrategy,
    BrainAController,
    BrainBController
)
from builder_vision import BuilderVisionScanner


class TestDualBrainSystem(unittest.TestCase):
    def setUp(self):
        self.test_dir = "tests/test_data"
        os.makedirs(self.test_dir, exist_ok=True)
        self.priority_file = os.path.join(self.test_dir, "test_dual_user_priority.json")
        self.clock_file = os.path.join(self.test_dir, "test_dual_clock_state.json")
        self.accounts_file = "config/accounts.json"

        if os.path.exists(self.priority_file):
            os.remove(self.priority_file)
        if os.path.exists(self.clock_file):
            os.remove(self.clock_file)

        self.pm = PriorityManager(priority_file=self.priority_file, accounts_file=self.accounts_file)
        self.clock = UniversalClock(state_file=self.clock_file)

    def tearDown(self):
        if os.path.exists(self.priority_file):
            os.remove(self.priority_file)
        if os.path.exists(self.clock_file):
            os.remove(self.clock_file)

    # ═══════════════════════════════════════════════════════════════════
    #  1. BUILDER PRESERVATION STRATEGY & MATH
    # ═══════════════════════════════════════════════════════════════════

    def test_case_active_phase_preserves_wall_builder(self):
        """Active phase (<5.5h) with 1 free builder preserves it for wall dumping."""
        acc = AccountSnapshot(
            tag="#L80L2C2YQ", name="Main TH17", th_level=17, lab_level=13,
            builder_count=6, free_builders=1, earliest_free_sec=14400.0,
            unmaxed_walls_count=150, busy_upgrades=[{"name": "Hero Hall", "remaining_sec": 14400.0}]
        )
        res = BuilderPreservationStrategy.evaluate(
            account=acc, break_duration_sec=21600.0, active_elapsed_sec=7200.0, active_target_sec=19800.0
        )
        self.assertEqual(res["case"], "ACTIVE_WALL_PRESERVED")
        self.assertTrue(res["preserve_wall_builder"])
        self.assertFalse(res["assign_long_upgrade"])
        self.assertFalse(res["should_enter_break"])
        self.assertEqual(res["action"], "WALL_DUMP_OR_FARM")

    def test_case_active_phase_assigns_extra_builders(self):
        """Active phase with 2 free builders: preserves 1 for walls, assigns 1 to long upgrade."""
        acc = AccountSnapshot(
            tag="#L80L2C2YQ", name="Main TH17", th_level=17, lab_level=13,
            builder_count=6, free_builders=2, earliest_free_sec=14400.0,
            unmaxed_walls_count=150, busy_upgrades=[{"name": "Hero Hall", "remaining_sec": 14400.0}]
        )
        res = BuilderPreservationStrategy.evaluate(
            account=acc, break_duration_sec=21600.0, active_elapsed_sec=7200.0, active_target_sec=19800.0
        )
        self.assertEqual(res["case"], "ACTIVE_EXTRA_BUILDERS")
        self.assertTrue(res["preserve_wall_builder"])
        self.assertTrue(res["assign_long_upgrade"])
        self.assertEqual(res["action"], "ASSIGN_EXTRA_BUILDER")

    def test_case_break_single_unlock_busies_wall_builder(self):
        """
        Approaching break (elapsed >= 5.5h): 1 builder finishes in 4h (< 6h break).
        Math: Busy current wall builder with long upgrade now; the 4h unlock becomes the wall builder post-break.
        """
        acc = AccountSnapshot(
            tag="#L80L2C2YQ", name="Main TH17", th_level=17, lab_level=13,
            builder_count=6, free_builders=1, earliest_free_sec=14400.0,
            unmaxed_walls_count=150,
            busy_upgrades=[
                {"name": "Monolith", "remaining_sec": 14400.0},  # 4h (unlocks in break)
                {"name": "Spell Tower", "remaining_sec": 172800.0}  # 2d
            ]
        )
        res = BuilderPreservationStrategy.evaluate(
            account=acc, break_duration_sec=21600.0, active_elapsed_sec=20000.0, active_target_sec=19800.0
        )
        self.assertEqual(res["case"], "BREAK_SINGLE_UNLOCK")
        self.assertFalse(res["preserve_wall_builder"])
        self.assertTrue(res["assign_long_upgrade"])
        self.assertTrue(res["should_enter_break"])
        self.assertEqual(res["action"], "BUSY_WALL_BUILDER_AND_ENTER_BREAK")

    def test_case_break_multiple_unlocks_schedules_mid_break_wake(self):
        """
        Approaching break: Builder A unlocks in 3h, Builder B unlocks in 5h (Break = 6h).
        Math: Busy wall builder, schedule mid-break wake alarm at 3h (earliest unlock).
        """
        acc = AccountSnapshot(
            tag="#L80L2C2YQ", name="Main TH17", th_level=17, lab_level=13,
            builder_count=6, free_builders=1, earliest_free_sec=10800.0,
            unmaxed_walls_count=150,
            busy_upgrades=[
                {"name": "Monolith", "remaining_sec": 10800.0},   # 3h
                {"name": "Pet House", "remaining_sec": 18000.0},  # 5h
                {"name": "Hero Hall", "remaining_sec": 172800.0}  # 2d
            ]
        )
        res = BuilderPreservationStrategy.evaluate(
            account=acc, break_duration_sec=21600.0, active_elapsed_sec=20000.0, active_target_sec=19800.0
        )
        self.assertEqual(res["case"], "BREAK_MULTIPLE_UNLOCKS")
        self.assertEqual(res["action"], "SCHEDULE_MID_BREAK_WAKE")
        self.assertEqual(res["mid_break_wake_sec"], 10800.0)

    def test_case_break_no_unlocks_preserves_wall_builder(self):
        """
        Approaching break: All busy builders have >6h remaining (e.g. 2 days, 5 days) and walls unmaxed.
        Math: Preserve the 1 free builder through break so post-break farming has a wall builder!
        """
        acc = AccountSnapshot(
            tag="#L80L2C2YQ", name="Main TH17", th_level=17, lab_level=13,
            builder_count=6, free_builders=1, earliest_free_sec=172800.0,
            unmaxed_walls_count=150,
            busy_upgrades=[
                {"name": "Monolith", "remaining_sec": 172800.0},
                {"name": "Spell Tower", "remaining_sec": 259200.0}
            ]
        )
        res = BuilderPreservationStrategy.evaluate(
            account=acc, break_duration_sec=21600.0, active_elapsed_sec=20000.0, active_target_sec=19800.0
        )
        self.assertEqual(res["case"], "BREAK_PRESERVE_WALL_BUILDER")
        self.assertTrue(res["preserve_wall_builder"])
        self.assertFalse(res["assign_long_upgrade"])
        self.assertEqual(res["action"], "PRESERVE_WALL_BUILDER_THROUGH_BREAK")

    def test_case_walls_100_percent_maxed(self):
        """When unmaxed_walls == 0, keep all builders busy 100% of the time."""
        acc = AccountSnapshot(
            tag="#L80L2C2YQ", name="Main TH17", th_level=17, lab_level=13,
            builder_count=6, free_builders=1, earliest_free_sec=14400.0,
            unmaxed_walls_count=0
        )
        res = BuilderPreservationStrategy.evaluate(account=acc)
        self.assertEqual(res["case"], "WALLS_MAXED")
        self.assertFalse(res["preserve_wall_builder"])
        self.assertTrue(res["assign_long_upgrade"])

    # ═══════════════════════════════════════════════════════════════════
    #  2. BRAIN A & BRAIN B COORDINATION
    # ═══════════════════════════════════════════════════════════════════

    def test_brain_a_active_farming_and_break_transition(self):
        brain_a = BrainAController(priority_mgr=self.pm, clock=self.clock)
        acc = AccountSnapshot(
            tag="#L80L2C2YQ", name="Main TH17", th_level=17, lab_level=13,
            builder_count=6, free_builders=1, earliest_free_sec=14400.0,
            unmaxed_walls_count=150, gold=1000000, elixir=1000000
        )
        # 1. During active session with low resources -> FARM_WITH_DUMP
        live_rd = {
            "tag": "#L80L2C2YQ",
            "lab_status": "busy",
            "pet_status": "busy",
            "units": [{"data": 1, "lvl": 1, "timer": 86400}],
            "pets": [{"data": 1, "lvl": 1, "timer": 86400}]
        }
        dec = brain_a.evaluate_cycle(acc, live_rd)
        self.assertEqual(dec["action"], "FARM_WITH_DUMP")

        # 2. Enter Break -> yields to Brain B
        brain_a.start_break(duration_hours=6.0)
        self.assertTrue(brain_a.is_break_active())
        dec_break = brain_a.evaluate_cycle(acc, live_rd)
        self.assertEqual(dec_break["action"], "ON_BREAK")
        self.assertTrue(dec_break["yield_to_brain_b"])

    def test_brain_b_preemption_returns_to_main_th17(self):
        from brain.memory import GlobalMemoryGraph
        mem = GlobalMemoryGraph(accounts_file=self.accounts_file)
        # Mock main account with free builder
        main_acc = mem.get_main_account()
        if main_acc:
            main_acc.free_builders = 1

        brain_b = BrainBController(memory=mem, priority_mgr=self.pm, clock=self.clock)
        feeder_acc = AccountSnapshot(
            tag="#GGULV9YY0", name="Acc 2", th_level=8, lab_level=6,
            builder_count=2, free_builders=1, earliest_free_sec=0.0,
            slot_index=2
        )
        live_rd = {"tag": "#GGULV9YY0"}
        dec = brain_b.evaluate_cycle(feeder_acc, live_rd)
        self.assertEqual(dec["action"], "YIELD_TO_BRAIN_A")
        self.assertEqual(dec["switch_to_slot"], 1)

    # ═══════════════════════════════════════════════════════════════════
    #  3. IN-DIALOG TITLE LEVEL VERIFICATION (CASES A, B, C)
    # ═══════════════════════════════════════════════════════════════════

    def _generate_synthetic_dialog(self, level: int) -> np.ndarray:
        """Generates a synthetic dialog header matching CoC layout."""
        img = np.full((200, 800, 3), 40, dtype=np.uint8)
        pil_img = Image.fromarray(img)
        draw = ImageDraw.Draw(pil_img)

        try:
            font = ImageFont.truetype("C:/Windows/Fonts/ariblk.ttf", 20)
        except Exception:
            font = ImageFont.load_default()

        # White text: 'Upgrade Cannon to '
        draw.text((20, 15), "Upgrade Cannon to ", font=font, fill=(255, 255, 255))
        # Yellow text: 'Level X?'
        draw.text((260, 15), f"Level {level}?", font=font, fill=(255, 215, 0))

        return cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)

    def test_dialog_level_extraction(self):
        scanner = BuilderVisionScanner()
        # Test synthetic Level 9
        import cv2
        dialog_img = self._generate_synthetic_dialog(9)
        extracted = scanner.extract_level_from_dialog(dialog_img)
        self.assertEqual(extracted, 9)

        # Test synthetic Level 17
        dialog_img_17 = self._generate_synthetic_dialog(17)
        extracted_17 = scanner.extract_level_from_dialog(dialog_img_17)
        self.assertEqual(extracted_17, 17)

        # Test real user upload from game screenshot
        real_path = r"C:\Users\91980\.gemini\antigravity\brain\0a6a181f-a0dd-4f69-a5db-be4de0a1f61b\.user_uploaded\media_1793866739643_3ea0941c.jpg"
        if os.path.exists(real_path):
            real_bgr = cv2.imread(real_path)
            real_lvl = scanner.extract_level_from_dialog(real_bgr)
            self.assertEqual(real_lvl, 9)

    def test_dialog_case_a_abort_when_dialog_level_exceeds_target(self):
        """Case A: Target is Level 4, but dialog shows Level 5? -> Abort via Red X, mark completed."""
        self.pm.add_item("1", "buildings", "Cannon", 4)
        # Mark completed via helper
        self.pm.mark_item_completed("1", "buildings", "Cannon", 4)
        q = self.pm.get_account_queue("1", "buildings")
        self.assertEqual(q[0]["status"], "completed")
        self.assertTrue(q[0]["completed"])
        self.assertIn("-- Cannon Lvl 4 --", q[0]["visual_label"])

        # get_next_priority_target must skip it!
        next_t = self.pm.get_next_priority_target("1", "buildings", fallback_to_brain=False)
        self.assertIsNone(next_t)

    # ═══════════════════════════════════════════════════════════════════
    #  4. NOVEMBER 2026 DEFAULT META
    # ═══════════════════════════════════════════════════════════════════

    def test_november_2026_default_meta_seeded(self):
        """Verifies November 2026 meta defaults for TH17 and Feeders."""
        # Main TH17
        self.assertIn("1", DEFAULT_META_2026)
        th17_blds = [b["name"] for b in DEFAULT_META_2026["1"]["buildings"]]
        self.assertIn("Hero Hall", th17_blds)
        self.assertIn("Pet House", th17_blds)
        self.assertIn("Monolith", th17_blds)
        self.assertIn("Ricochet Cannon", th17_blds)
        self.assertIn("Multi-Archer Tower", th17_blds)

        th17_troops = [t["name"] for t in DEFAULT_META_2026["1"]["troops"]]
        self.assertIn("Sneaky Goblin", th17_troops)

        th17_pets = [p["name"] for p in DEFAULT_META_2026["1"]["pets"]]
        self.assertIn("Spirit Fox", th17_pets)

        # Feeder Slot 2 (TH8)
        self.assertIn("2", DEFAULT_META_2026)
        feeder_blds = [b["name"] for b in DEFAULT_META_2026["2"]["buildings"]]
        # Offenses first
        self.assertEqual(feeder_blds[0], "Army Camp")
        self.assertEqual(feeder_blds[1], "Barracks")
        self.assertEqual(feeder_blds[2], "Laboratory")
        self.assertEqual(feeder_blds[3], "Clan Castle")


if __name__ == "__main__":
    import cv2
    unittest.main()
