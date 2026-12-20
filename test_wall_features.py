import unittest
from unittest.mock import MagicMock, patch
import threading
import time
import numpy as np

# Test ClickAction routing and WallDumperEngine logic
from autoclicker import ClickAction, AutoClickerApp, SUCCESS_JUMP, SUCCESS_NEXT, FAIL_JUMP, FAIL_SKIP
from wall_dumper import WallDumperEngine

class TestCustomWallActions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = AutoClickerApp()
        cls.app.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.app.root.destroy()
        except Exception:
            pass

    def setUp(self):
        self.stop_event = threading.Event()
        self.engine = WallDumperEngine(logger=lambda msg: None, stop_event=self.stop_event)

    def test_find_cheapest_gold_direct_selection(self):
        # Mock visible walls returned from Builder Menu:
        # Top: Level 9, Mid: Level 7 (400k), Bottom: Level 6 (240k)
        mock_walls = [
            {"rank": 1, "detected_level": 9, "click_x": 900, "click_y": 300, "has_elixir": True},
            {"rank": 2, "detected_level": 7, "click_x": 900, "click_y": 400, "has_elixir": True},
            {"rank": 3, "detected_level": 6, "click_x": 900, "click_y": 500, "has_elixir": False},
        ]
        with patch.object(self.engine, "_get_rect", return_value={"x": 0, "y": 0, "w": 1280, "h": 720}), \
             patch.object(self.engine, "scroll_to_walls", return_value=True) as mock_scroll, \
             patch.object(self.engine, "_find_all_visible_walls", return_value=mock_walls), \
             patch("wall_dumper.send_click") as mock_click:

            # Gold search in sequence mode (auto_open=False, scroll=True)
            res = self.engine.find_cheapest_wall_gold(select=True, auto_open=False, scroll=True)
            self.assertIsNotNone(res)
            # Must scroll the list to reveal lower tiers
            mock_scroll.assert_called_once()
            # Must pick bottom row (Rank 3, Level 6, 240k)
            self.assertEqual(res["rank"], 3)
            self.assertEqual(res["detected_level"], 6)
            mock_click.assert_called_once_with(900, 500)

    def test_find_cheapest_elixir_skips_240k(self):
        # Mock visible walls:
        # Top: Level 9, Mid: Level 7 (400k), Bottom: Level 6 (240k)
        mock_walls = [
            {"rank": 1, "detected_level": 9, "click_x": 900, "click_y": 300, "has_elixir": True},
            {"rank": 2, "detected_level": 7, "click_x": 900, "click_y": 400, "has_elixir": True},
            {"rank": 3, "detected_level": 6, "click_x": 900, "click_y": 500, "has_elixir": False},
        ]
        with patch.object(self.engine, "_get_rect", return_value={"x": 0, "y": 0, "w": 1280, "h": 720}), \
             patch.object(self.engine, "scroll_to_walls", return_value=True) as mock_scroll, \
             patch.object(self.engine, "_find_all_visible_walls", return_value=mock_walls), \
             patch("wall_dumper.send_click") as mock_click:

            # Elixir search in sequence mode (auto_open=False, scroll=True)
            res = self.engine.find_cheapest_wall_elixir(min_cost=400000, select=True, auto_open=False, scroll=True)
            self.assertIsNotNone(res)
            # Must scroll the list to reveal lower tiers
            mock_scroll.assert_called_once()
            # MUST pick Level 7 (Rank 2, 400k), NEVER Level 6 (240k)!
            self.assertEqual(res["rank"], 2)
            self.assertEqual(res["detected_level"], 7)
            mock_click.assert_called_once_with(900, 400)

    def test_find_cheapest_gold_and_elixir_ascending_sort(self):
        # Mock Ascending sorted list (Cost Min):
        # Top (Rank 1): Level 6 (240k, Gold only)
        # Mid (Rank 2): Level 7 (400k, Elixir eligible)
        # Bottom (Rank 3): Level 8 (600k, Elixir eligible)
        mock_walls_asc = [
            {"rank": 1, "detected_level": 6, "click_x": 900, "click_y": 300, "has_elixir": False},
            {"rank": 2, "detected_level": 7, "click_x": 900, "click_y": 400, "has_elixir": True},
            {"rank": 3, "detected_level": 8, "click_x": 900, "click_y": 500, "has_elixir": True},
        ]
        with patch.object(self.engine, "_get_rect", return_value={"x": 0, "y": 0, "w": 1280, "h": 720}), \
             patch.object(self.engine, "scroll_to_walls", return_value=True), \
             patch.object(self.engine, "_find_all_visible_walls", return_value=mock_walls_asc), \
             patch("wall_dumper.send_click") as mock_click:

            # Gold search in Ascending order must pick Level 6 (Rank 1, top row)
            res_gold = self.engine.find_cheapest_wall_gold(select=True, auto_open=False, scroll=True)
            self.assertIsNotNone(res_gold)
            self.assertEqual(res_gold["rank"], 1)
            self.assertEqual(res_gold["detected_level"], 6)
            mock_click.assert_called_with(900, 300)

            # Elixir search in Ascending order must pick Level 7 (Rank 2), skipping Level 6
            res_elixir = self.engine.find_cheapest_wall_elixir(min_cost=400000, select=True, auto_open=False, scroll=True)
            self.assertIsNotNone(res_elixir)
            self.assertEqual(res_elixir["rank"], 2)
            self.assertEqual(res_elixir["detected_level"], 7)
            mock_click.assert_called_with(900, 400)

    def test_find_cheapest_elixir_single_wall_tier(self):
        # When only 1 wall tier exists on base (e.g. all walls are Level 8)
        mock_single_wall = [
            {"rank": 1, "detected_level": 8, "click_x": 900, "click_y": 350, "has_elixir": True}
        ]
        with patch.object(self.engine, "_get_rect", return_value={"x": 0, "y": 0, "w": 1280, "h": 720}), \
             patch.object(self.engine, "scroll_to_walls", return_value=True), \
             patch.object(self.engine, "_find_all_visible_walls", return_value=mock_single_wall), \
             patch("wall_dumper.send_click") as mock_click:

            res = self.engine.find_cheapest_wall_elixir(min_cost=400000, select=True, auto_open=False, scroll=True)
            self.assertIsNotNone(res, "Single Elixir-eligible wall tier must not be rejected as None!")
            self.assertEqual(res["rank"], 1)
            self.assertEqual(res["detected_level"], 8)
            mock_click.assert_called_once_with(900, 350)

    def test_capacity_trigger_branching(self):
        # Mock app instance
        app = MagicMock(spec=AutoClickerApp)
        app.stop_event = threading.Event()
        app.pause_event = threading.Event()
        app.pause_event.set()
        app.emergency_restart_requested = False
        app.loot_tracker = MagicMock()
        app._log = MagicMock()

        # Action: IF capacity hit -> JUMP to step 10 (wall dump). ELSE -> JUMP to step 5 (normal farm)
        action = ClickAction(
            click_type="capacity_trigger",
            description="Capacity Watcher",
            delay_to_next=0.01,
            on_success=SUCCESS_JUMP,
            jump_target=10,
            on_failure=FAIL_JUMP,
            fail_jump_target=5
        )

        # Case 1: Limit HIT (Gold = 6,500,000, Gold Limit = 6,000,000)
        app.loot_tracker.current_gold = 6500000
        app.loot_tracker.current_elixir = 2000000
        app.wall_dump_gold_var = MagicMock(get=lambda: "6000000")
        app.wall_dump_elixir_var = MagicMock(get=lambda: "5000000")

        outcome = AutoClickerApp._perform_click(app, action, action_index=0)
        # Should jump to step 10 (index 9)
        self.assertEqual(outcome, ("jump", 9))

        # Case 2: Limit NOT hit (Gold = 3,000,000, Elixir = 2,000,000)
        app.loot_tracker.current_gold = 3000000
        app.loot_tracker.current_elixir = 2000000
        outcome = AutoClickerApp._perform_click(app, action, action_index=0)
        # Should jump to step 5 (index 4)
        self.assertEqual(outcome, ("jump", 4))

        # Case 3: Action targeted for Elixir specifically: "Elixir Limit Trigger"
        action_elixir = ClickAction(
            click_type="capacity_trigger",
            description="Elixir Limit Watcher",
            delay_to_next=0.01,
            on_success=SUCCESS_NEXT,
            on_failure=FAIL_SKIP
        )
        # Gold is high (7M), but Elixir is low (1M) -> should NOT trigger because it's an Elixir watch!
        app.loot_tracker.current_gold = 7000000
        app.loot_tracker.current_elixir = 1000000
        outcome = AutoClickerApp._perform_click(app, action_elixir, action_index=0)
        self.assertEqual(outcome, ("next", 1))

    def test_wall_search_failure_routing(self):
        app = MagicMock(spec=AutoClickerApp)
        app.stop_event = threading.Event()
        app.pause_event = threading.Event()
        app.pause_event.set()
        app.emergency_restart_requested = False
        app._log = MagicMock()
        # Mock wall finder returning None (no walls visible)
        app.find_cheapest_wall_gold = MagicMock(return_value=None)
        app.find_cheapest_wall_elixir = MagicMock(return_value=None)

        action_gold = ClickAction(
            click_type="find_wall_gold",
            description="Find Gold Wall",
            on_failure=FAIL_JUMP,
            fail_jump_target=8
        )
        outcome = AutoClickerApp._perform_click(app, action_gold, action_index=2)
        # Should jump to step 8 (index 7)
        self.assertEqual(outcome, ("jump", 7))

        action_elixir = ClickAction(
            click_type="find_wall_elixir",
            description="Find Elixir Wall",
            on_failure=FAIL_SKIP
        )
        outcome = AutoClickerApp._perform_click(app, action_elixir, action_index=2)
        # Should skip to next step (index 3)
        self.assertEqual(outcome, ("next", 3))

    def test_record_info_action_serialization(self):
        action = ClickAction(
            click_type="record_info",
            description="Record Dialog Cards",
            box_x1=150,
            box_y1=200,
            box_x2=650,
            box_y2=750,
            max_scrolls=40,
            on_success=SUCCESS_JUMP,
            jump_target=6,
            on_failure=FAIL_JUMP,
            fail_jump_target=12
        )
        d = action.to_dict()
        self.assertEqual(d["box_x1"], 150)
        self.assertEqual(d["box_y1"], 200)
        self.assertEqual(d["box_x2"], 650)
        self.assertEqual(d["box_y2"], 750)
        self.assertEqual(d["max_scrolls"], 40)
        self.assertEqual(d["click_type"], "record_info")

        restored = ClickAction.from_dict(d)
        self.assertEqual(restored.box_x1, 150)
        self.assertEqual(restored.box_y1, 200)
        self.assertEqual(restored.box_x2, 650)
        self.assertEqual(restored.box_y2, 750)
        self.assertEqual(restored.max_scrolls, 40)
        self.assertEqual(restored.click_type, "record_info")

    def test_record_info_action_execution_flow(self):
        app = MagicMock(spec=AutoClickerApp)
        app.stop_event = threading.Event()
        app.pause_event = threading.Event()
        app.pause_event.set()
        app.emergency_restart_requested = False
        app._log = MagicMock()

        mock_cards = [
            {"name": "Multi-Archer Tower", "subtitle": "Lvl 15", "cost": 17000000, "resource": "Gold", "time": "8d"},
            {"name": "Wizard Tower", "subtitle": "Lvl 14", "cost": 12000000, "resource": "Gold", "time": "7d"}
        ]
        app.record_info = MagicMock(return_value=mock_cards)

        action_succ = ClickAction(
            click_type="record_info",
            description="Record Info Box",
            box_x1=100, box_y1=120, box_x2=500, box_y2=600,
            max_scrolls=30,
            delay_to_next=0.01,
            on_success=SUCCESS_JUMP,
            jump_target=5
        )

        outcome_succ = AutoClickerApp._perform_click(app, action_succ, action_index=1)
        app.record_info.assert_called_once_with(box=(100, 120, 500, 600), max_scrolls=30, village=None)
        # Should jump to step 5 (index 4)
        self.assertEqual(outcome_succ, ("jump", 4))

        # Test failure flow when no cards recorded
        app.record_info = MagicMock(return_value=[])
        action_fail = ClickAction(
            click_type="record_info",
            description="Record Empty Box",
            box_x1=100, box_y1=120, box_x2=500, box_y2=600,
            max_scrolls=40,
            on_failure=FAIL_JUMP,
            fail_jump_target=9
        )
        outcome_fail = AutoClickerApp._perform_click(app, action_fail, action_index=1)
        # Should jump to step 9 (index 8)
        self.assertEqual(outcome_fail, ("jump", 8))

    def test_record_info_cards_scanner_small_scrolling(self):
        from builder_vision import BuilderVisionScanner
        scanner = BuilderVisionScanner()

        fake_crop = np.zeros((300, 400, 3), dtype=np.uint8)
        card_a = {"name": "Cannon", "subtitle": "Lvl 12", "cost": 4000000, "resource": "Gold", "time": "5d"}
        card_b = {"name": "Archer Tower", "subtitle": "Lvl 13", "cost": 6000000, "resource": "Gold", "time": "6d"}

        with patch("builder_vision.capture_screen_rect", return_value=fake_crop), \
             patch.object(scanner, "parse_box_items", side_effect=[[card_a], [card_b], [], [], []]), \
             patch("wall_dumper.WallDumperEngine._menu_scroll_drag") as mock_drag:

            cards = scanner.record_info_cards(box=(100, 150, 500, 450), max_scrolls=5)
            self.assertEqual(len(cards), 2)
            self.assertEqual(cards[0]["name"], "Cannon")
            self.assertEqual(cards[1]["name"], "Archer Tower")
            self.assertTrue(mock_drag.called)
            drag_kwargs = mock_drag.call_args[1]
            self.assertEqual(drag_kwargs.get("duration_sec"), 0.45)

    def test_builder_status_action_execution_flow(self):
        app = MagicMock(spec=AutoClickerApp)
        app.stop_event = threading.Event()
        app.pause_event = threading.Event()
        app.pause_event.set()
        app.emergency_restart_requested = False
        app._log = MagicMock()

        mock_rows = [
            {"building": "Builder's Hut", "time_remaining": "9h 40m", "has_apprentice": False},
            {"building": "Gold Storage", "time_remaining": "11h 5m", "has_apprentice": False},
            {"building": "Wizard Tower", "time_remaining": "2d 9h", "has_apprentice": True}
        ]
        app.get_builder_status = MagicMock(return_value=mock_rows)

        action_succ = ClickAction(
            click_type="builder_status",
            description="Read Builder Rows",
            box_x1=50, box_y1=100, box_x2=450, box_y2=350,
            delay_to_next=0.01,
            on_success=SUCCESS_JUMP,
            jump_target=7
        )

        outcome_succ = AutoClickerApp._perform_click(app, action_succ, action_index=2)
        app.get_builder_status.assert_called_once_with(box=(50, 100, 450, 350), village=None)
        # Should jump to step 7 (index 6)
        self.assertEqual(outcome_succ, ("jump", 6))

        # Test failure flow when no builders active
        app.get_builder_status = MagicMock(return_value=[])
        action_fail = ClickAction(
            click_type="builder_status",
            description="Read Empty Box",
            box_x1=50, box_y1=100, box_x2=450, box_y2=350,
            on_failure=FAIL_JUMP,
            fail_jump_target=11
        )
        outcome_fail = AutoClickerApp._perform_click(app, action_fail, action_index=2)
        # Should jump to step 11 (index 10)
        self.assertEqual(outcome_fail, ("jump", 10))

    def test_builder_status_on_user_uploaded_screenshot(self):
        user_img_path = r"C:\Users\91980\.gemini\antigravity\brain\0a6a181f-a0dd-4f69-a5db-be4de0a1f61b\.user_uploaded\media_1792858399119_70bb7fa7.png"
        import os, cv2
        if not os.path.exists(user_img_path):
            self.skipTest("User uploaded screenshot media_1792858399119_70bb7fa7.png not on disk")

        img = cv2.imread(user_img_path)
        from builder_vision import BuilderVisionScanner
        scanner = BuilderVisionScanner()

        with patch("builder_vision.capture_screen_rect", return_value=img):
            rows = scanner.get_builder_status(box=(0, 0, img.shape[1], img.shape[0]))

        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[0]["building"], "Builder's Hut")
        self.assertEqual(rows[0]["time_remaining"], "9h 40m")
        self.assertFalse(rows[0]["has_apprentice"])

        self.assertEqual(rows[1]["building"], "Gold Storage")
        self.assertEqual(rows[1]["time_remaining"], "11h 5m")
        self.assertFalse(rows[1]["has_apprentice"])

        self.assertEqual(rows[2]["building"], "Wizard Tower")
        self.assertEqual(rows[2]["time_remaining"], "1d 13h")
        self.assertFalse(rows[2]["has_apprentice"])

        self.assertEqual(rows[3]["building"], "Wizard Tower")
        self.assertEqual(rows[3]["time_remaining"], "2d 9h")
        self.assertTrue(rows[3]["has_apprentice"])

        self.assertEqual(rows[4]["building"], "Wizard Tower")
        self.assertEqual(rows[4]["time_remaining"], "5d")
        self.assertFalse(rows[4]["has_apprentice"])

    def test_village_mode_detection_accuracy(self):
        import cv2
        from builder_vision import BuilderVisionScanner
        scanner = BuilderVisionScanner()
        scanner._get_window_rect = lambda: {"x": 0, "y": 0, "w": 800, "h": 600}

        # Simulated Home Village screen (dominant green grass, HSV hue ~ 50)
        hsv_home = np.zeros((600, 800, 3), dtype=np.uint8)
        hsv_home[:, :, 0] = 50   # Green hue
        hsv_home[:, :, 1] = 120  # Saturation
        hsv_home[:, :, 2] = 150  # Value
        bgr_home = cv2.cvtColor(hsv_home, cv2.COLOR_HSV2BGR)
        self.assertEqual(scanner.detect_current_village(bgr_home), "home")

        # Simulated Builder Base screen (dominant night slate/blue, HSV hue ~ 110)
        hsv_bb = np.zeros((600, 800, 3), dtype=np.uint8)
        hsv_bb[:, :, 0] = 110  # Night blue hue
        hsv_bb[:, :, 1] = 100  # Saturation
        hsv_bb[:, :, 2] = 60   # Value
        bgr_bb = cv2.cvtColor(hsv_bb, cv2.COLOR_HSV2BGR)
        self.assertEqual(scanner.detect_current_village(bgr_bb), "builder")

    def test_builder_base_optimizations(self):
        from builder_vision import BuilderVisionScanner, BUILDER_BASE_BUILDINGS
        scanner = BuilderVisionScanner()

        # 1. Building name matching with village="builder"
        # Matches Crusher, Mega Tesla, Roaster from cues
        fake_crop = np.zeros((25, 100, 3), dtype=np.uint8)
        name_bb = scanner._match_building_name(fake_crop, boxes=[], village="builder")
        self.assertEqual(name_bb, "Building Upgrade")

        # Geometric fallback in Builder Base
        fake_boxes_short = [(0, 0, 10, 15), (12, 0, 10, 15), (24, 0, 10, 15)]
        name_short = scanner._match_building_name(fake_crop, boxes=fake_boxes_short, village="builder")
        self.assertIn(name_short, ("Crusher", "Cannon", "Roaster", "Builder Base Building"))

        # 2. Builder Base never has Apprentice Builder active
        row_fake = np.zeros((30, 200, 3), dtype=np.uint8)
        # Even if yellow noise exists in center, BB must force has_apprentice = False
        row_fake[:, 90:130] = (0, 215, 255)  # Bright yellow
        parsed = scanner.parse_builder_row(row_fake, village="builder")
        self.assertFalse(parsed["has_apprentice"])
        self.assertEqual(parsed["village"], "builder")

        # 3. Builder Base resources are Builder Gold and Builder Elixir
        cost_fake = np.zeros((30, 100, 3), dtype=np.uint8)
        # Purple elixir in BB -> Builder Elixir
        cost_fake[:, 70:] = (200, 50, 200)
        _, res_elixir = scanner._extract_card_cost(cost_fake, village="builder")
        self.assertEqual(res_elixir, "Builder Elixir")

        # Yellow gold in BB -> Builder Gold
        cost_fake_gold = np.zeros((30, 100, 3), dtype=np.uint8)
        cost_fake_gold[:, 70:] = (30, 220, 240)
        _, res_gold = scanner._extract_card_cost(cost_fake_gold, village="builder")
        self.assertEqual(res_gold, "Builder Gold")

    def test_home_village_optimizations(self):
        from builder_vision import BuilderVisionScanner
        scanner = BuilderVisionScanner()

        # 1. Home Village resources are Gold, Elixir, Dark Elixir
        cost_fake = np.zeros((30, 100, 3), dtype=np.uint8)
        cost_fake[:, 70:] = (200, 50, 200)
        _, res_elixir = scanner._extract_card_cost(cost_fake, village="home")
        self.assertEqual(res_elixir, "Elixir")

        cost_fake_gold = np.zeros((30, 100, 3), dtype=np.uint8)
        cost_fake_gold[:, 70:] = (30, 220, 240)
        _, res_gold = scanner._extract_card_cost(cost_fake_gold, village="home")
        self.assertEqual(res_gold, "Gold")

    def test_action_village_mode_serialization(self):
        act_bb = ClickAction(
            click_type="record_info",
            description="BB Cards Record",
            village_mode="builder",
            max_scrolls=25
        )
        d_bb = act_bb.to_dict()
        self.assertEqual(d_bb["village_mode"], "builder")
        restored_bb = ClickAction.from_dict(d_bb)
        self.assertEqual(restored_bb.village_mode, "builder")
        self.assertEqual(restored_bb.max_scrolls, 25)

        act_hv = ClickAction(
            click_type="builder_status",
            description="HV Builder Watcher",
            village_mode="home"
        )
        d_hv = act_hv.to_dict()
        self.assertEqual(d_hv["village_mode"], "home")
        restored_hv = ClickAction.from_dict(d_hv)
        self.assertEqual(restored_hv.village_mode, "home")

    def test_pause_sequence_behavior(self):
        app = MagicMock(spec=AutoClickerApp)
        app.beep_enabled = True
        app.stop_event = threading.Event()
        app.pause_event = threading.Event()
        app._log = MagicMock()
        app._set_paused = MagicMock()

        # Simulate user resuming after 50ms
        def _simulate_resume():
            time.sleep(0.05)
            app.pause_event.set()

        threading.Thread(target=_simulate_resume, daemon=True).start()

        with patch("autoclicker.beep_async") as mock_beep:
            outcome = AutoClickerApp._pause_sequence(app, reason="Test Alert")
            self.assertEqual(outcome, "continue")
            mock_beep.assert_called_once()
            app._set_paused.assert_called_once_with(True)

    def test_capacity_trigger_pause_beep_and_beep_only(self):
        from autoclicker import FAIL_PAUSE_BEEP, FAIL_BEEP_ONLY

        app = MagicMock(spec=AutoClickerApp)
        app.beep_enabled = True
        app.stop_event = threading.Event()
        app.pause_event = threading.Event()
        app.pause_event.set()
        app.emergency_restart_requested = False
        app.loot_tracker = MagicMock(current_gold=100000, current_elixir=200000)
        app._log = MagicMock()
        app._pause_sequence = MagicMock(return_value="continue")

        # Action with FAIL_PAUSE_BEEP
        action_pause = ClickAction(
            click_type="capacity_trigger",
            description="Capacity Watcher",
            capacity_resource="both",
            capacity_gold_limit=6000000,
            capacity_elixir_limit=5000000,
            on_failure=FAIL_PAUSE_BEEP
        )

        outcome = AutoClickerApp._perform_click(app, action_pause, action_index=0)
        self.assertEqual(outcome, ("next", 1))
        app._pause_sequence.assert_called_once()
        # Verify needed loot was logged
        log_msgs = [call.args[0] for call in app._log.call_args_list]
        self.assertTrue(any("Need +5,900,000 Gold" in m and "Need +4,800,000 Elixir" in m for m in log_msgs))

        # Action with FAIL_BEEP_ONLY
        action_beep = ClickAction(
            click_type="capacity_trigger",
            description="Capacity Watcher Beep",
            capacity_resource="both",
            capacity_gold_limit=6000000,
            capacity_elixir_limit=5000000,
            on_failure=FAIL_BEEP_ONLY
        )

        with patch("autoclicker.beep_async") as mock_beep:
            outcome_beep = AutoClickerApp._perform_click(app, action_beep, action_index=1)
            self.assertEqual(outcome_beep, ("next", 2))
            mock_beep.assert_called_once()

    def test_capacity_trigger_and_mode(self):
        from autoclicker import CAP_RES_AND, SUCCESS_JUMP, FAIL_SKIP

        app = MagicMock(spec=AutoClickerApp)
        app.stop_event = threading.Event()
        app.pause_event = threading.Event()
        app.pause_event.set()
        app.emergency_restart_requested = False
        app._log = MagicMock()

        # Requires BOTH: Gold >= 6M AND Elixir >= 5M
        action_and = ClickAction(
            click_type="capacity_trigger",
            description="Both Watcher",
            capacity_resource=CAP_RES_AND,
            capacity_gold_limit=6000000,
            capacity_elixir_limit=5000000,
            delay_to_next=0.01,
            on_success=SUCCESS_JUMP,
            jump_target=9,
            on_failure=FAIL_SKIP
        )

        # Case 1: Gold reached (7M), but Elixir is low (2M) -> Should NOT trigger in AND mode
        app.loot_tracker = MagicMock(current_gold=7000000, current_elixir=2000000)
        outcome = AutoClickerApp._perform_click(app, action_and, action_index=0)
        self.assertEqual(outcome, ("next", 1))

        # Case 2: Both reached (Gold 7M, Elixir 6M) -> Should trigger in AND mode
        app.loot_tracker = MagicMock(current_gold=7000000, current_elixir=6000000)
        outcome = AutoClickerApp._perform_click(app, action_and, action_index=0)
        self.assertEqual(outcome, ("jump", 8))

    def test_stop_button_in_test_mode(self):
        app = MagicMock(spec=AutoClickerApp)
        app.is_running = True
        app.stop_event = threading.Event()
        app.pause_event = threading.Event()
        app.wall_dumper = MagicMock()
        app._log = MagicMock()
        app._set_stopped = MagicMock()
        app.clicker_thread = MagicMock()
        app.clicker_thread.is_alive = MagicMock(return_value=False)

        # Trigger stop
        AutoClickerApp._stop_clicker(app)
        self.assertTrue(app.stop_event.is_set())
        app.wall_dumper.request_stop.assert_called_once()
        app._set_stopped.assert_called_once()

    def test_hotkey_parsing_and_formatting(self):
        from input_sender import parse_hotkey_string, format_hotkey_string

        # Test shorthand 'crt + SHT + 5'
        mods, keys = parse_hotkey_string("crt + SHT + 5")
        self.assertIn(0x11, mods)  # Ctrl
        self.assertIn(0x10, mods)  # Shift
        self.assertIn(0x35, keys)  # '5'
        self.assertEqual(format_hotkey_string("crt + SHT + 5"), "Ctrl + Shift + 5")

        # Test single key 'esc'
        mods, keys = parse_hotkey_string("esc")
        self.assertEqual(mods, [])
        self.assertEqual(keys, [0x1B])
        self.assertEqual(format_hotkey_string("esc"), "Esc")

        # Test 'ctrl + minus'
        mods, keys = parse_hotkey_string("ctrl+minus")
        self.assertEqual(mods, [0x11])
        self.assertEqual(keys, [0xBD])
        self.assertEqual(format_hotkey_string("ctrl+minus"), "Ctrl + Minus")

    def test_hotkey_action_serialization(self):
        from autoclicker import ClickAction, HOTKEY_VERIFY_FOCUS

        action = ClickAction(
            click_type="hotkey",
            description="Open Recent Apps",
            hotkey_keys="crt + sht + 5",
            hotkey_verification=HOTKEY_VERIFY_FOCUS,
            delay_to_next=1.5
        )
        data = action.to_dict()
        self.assertEqual(data["click_type"], "hotkey")
        self.assertEqual(data["hotkey_keys"], "crt + sht + 5")
        self.assertEqual(data["hotkey_verification"], HOTKEY_VERIFY_FOCUS)

        restored = ClickAction.from_dict(data)
        self.assertEqual(restored.click_type, "hotkey")
        self.assertEqual(restored.hotkey_keys, "crt + sht + 5")
        self.assertEqual(restored.hotkey_verification, HOTKEY_VERIFY_FOCUS)

    def test_hotkey_action_execution_success_and_failure(self):
        from autoclicker import AutoClickerApp, ClickAction, SUCCESS_JUMP, FAIL_JUMP, FAIL_SKIP, HOTKEY_VERIFY_FOCUS

        app = MagicMock(spec=AutoClickerApp)
        app.stop_event = threading.Event()
        app.pause_event = threading.Event()
        app.pause_event.set()
        app.emergency_restart_requested = False
        app._log = MagicMock()
        app._perform_hotkey_action = lambda act, idx: AutoClickerApp._perform_hotkey_action(app, act, idx)
        app._handle_hotkey_failure = lambda act, idx, r="": AutoClickerApp._handle_hotkey_failure(app, act, idx, r)

        # Action jumping to step 4 on success
        action_succ = ClickAction(
            click_type="hotkey",
            description="Recent Apps Key",
            hotkey_keys="ctrl+shift+5",
            delay_to_next=0.01,
            on_success=SUCCESS_JUMP,
            jump_target=4
        )

        with patch("autoclicker.send_custom_hotkey", return_value=True) as mock_send, \
             patch("autoclicker.check_bluestacks_focus", return_value=True):
            outcome = AutoClickerApp._perform_click(app, action_succ, action_index=0)
            mock_send.assert_called_once_with("ctrl+shift+5", repeat=1, delay_between=0.08)
            self.assertEqual(outcome, ("jump", 3))

        # Action jumping to step 9 on failure when focus verification fails
        action_fail = ClickAction(
            click_type="hotkey",
            description="Focus Protected Key",
            hotkey_keys="ctrl+shift+5",
            hotkey_verification=HOTKEY_VERIFY_FOCUS,
            on_failure=FAIL_JUMP,
            fail_jump_target=9
        )
        with patch("autoclicker.send_custom_hotkey", return_value=True), \
             patch("autoclicker.check_bluestacks_focus", return_value=False), \
             patch("autoclicker.focus_bluestacks_window", return_value=False):
            outcome = AutoClickerApp._perform_click(app, action_fail, action_index=0)
            self.assertEqual(outcome, ("jump", 8))

    def test_open_action_dialog_hotkey_save(self):
        import tkinter as tk
        app = self.app
        try:
            saved_actions = []
            action = ClickAction(
                click_type="hotkey",
                description="Test Hotkey",
                hotkey_keys="ctrl+shift+2"
            )
            app._open_action_dialog(action=action, save_callback=lambda a: saved_actions.append(a))
            # Locate the toplevel dialog
            top_levels = [w for w in app.root.winfo_children() if "toplevel" in str(type(w)).lower()]
            self.assertEqual(len(top_levels), 1)
            dlg = top_levels[0]

            # Find Save button
            save_btns = [sub for w in dlg.winfo_children() if hasattr(w, "winfo_children")
                         for sub in w.winfo_children() if isinstance(sub, tk.Button) and "Save" in sub.cget("text")]
            self.assertTrue(len(save_btns) > 0, "Save Operation button must be present in the dialog")

            # Trigger save
            save_btns[0].invoke()
            self.assertEqual(len(saved_actions), 1)
            self.assertEqual(saved_actions[0].click_type, "hotkey")
            self.assertEqual(saved_actions[0].hotkey_keys, "ctrl+shift+2")
        finally:
            app.click_actions.clear()
            app.clipboard_actions.clear()
            app._refresh_tree()

    def test_multi_selection_move_up_and_down(self):
        app = self.app
        try:
            # Create 5 actions: A, B, C, D, E
            app.click_actions = [
                ClickAction(description=f"Action_{ch}") for ch in ["A", "B", "C", "D", "E"]
            ]
            app._refresh_tree()
            children = app.tree.get_children()
            self.assertEqual(len(children), 5)

            # Select B and C (indices 1 and 2)
            app.tree.selection_set([children[1], children[2]])

            # Move Down: B and C move down together past D
            app._move_down()
            # Order should now be: A, D, B, C, E
            desc_order = [a.description for a in app.click_actions]
            self.assertEqual(desc_order, ["Action_A", "Action_D", "Action_B", "Action_C", "Action_E"])
            # Selection should automatically follow to indices 2 and 3
            current_sel = [app.tree.index(i) for i in app.tree.selection()]
            self.assertEqual(current_sel, [2, 3])

            # Move Down again: B and C move past E
            app._move_down()
            # Order should now be: A, D, E, B, C
            desc_order = [a.description for a in app.click_actions]
            self.assertEqual(desc_order, ["Action_A", "Action_D", "Action_E", "Action_B", "Action_C"])
            current_sel = [app.tree.index(i) for i in app.tree.selection()]
            self.assertEqual(current_sel, [3, 4])

            # Boundary: bottom boundary reached (C is at index 4), cannot move down further
            app._move_down()
            desc_order = [a.description for a in app.click_actions]
            self.assertEqual(desc_order, ["Action_A", "Action_D", "Action_E", "Action_B", "Action_C"])

            # Move Up: B and C move up together past E
            app._move_up()
            desc_order = [a.description for a in app.click_actions]
            self.assertEqual(desc_order, ["Action_A", "Action_D", "Action_B", "Action_C", "Action_E"])
            current_sel = [app.tree.index(i) for i in app.tree.selection()]
            self.assertEqual(current_sel, [2, 3])

            # Boundary: select Action_A (at index 0)
            children = app.tree.get_children()
            app.tree.selection_set([children[0], children[1]])
            # Top boundary reached (Action_A at index 0), cannot move up
            app._move_up()
            desc_order = [a.description for a in app.click_actions]
            self.assertEqual(desc_order, ["Action_A", "Action_D", "Action_B", "Action_C", "Action_E"])
        finally:
            app.click_actions.clear()
            app.clipboard_actions.clear()
            app._refresh_tree()

    def test_multi_selection_copy_and_paste(self):
        app = self.app
        try:
            app.click_actions = [
                ClickAction(description="Op_1"),
                ClickAction(description="Op_2"),
                ClickAction(description="Op_3")
            ]
            app._refresh_tree()
            children = app.tree.get_children()

            # Select Op_2 and Op_3
            app.tree.selection_set([children[1], children[2]])
            app._copy_selected()
            self.assertEqual(len(app.clipboard_actions), 2)
            self.assertEqual(app.clipboard_actions[0].description, "Op_2")
            self.assertEqual(app.clipboard_actions[1].description, "Op_3")

            # Paste after Op_3
            app._paste_actions()
            self.assertEqual(len(app.click_actions), 5)
            self.assertEqual(
                [a.description for a in app.click_actions],
                ["Op_1", "Op_2", "Op_3", "Op_2", "Op_3"]
            )
            # Pasted rows should be automatically selected
            pasted_sel = [app.tree.index(i) for i in app.tree.selection()]
            self.assertEqual(pasted_sel, [3, 4])

            # Deep copy validation: modifying pasted object must not affect clipboard
            app.click_actions[3].description = "Modified_Op"
            self.assertEqual(app.clipboard_actions[0].description, "Op_2")
        finally:
            app.click_actions.clear()
            app.clipboard_actions.clear()
            app._refresh_tree()

    def test_multi_selection_duplicate_and_remove(self):
        app = self.app
        try:
            app.click_actions = [
                ClickAction(description="Step_A"),
                ClickAction(description="Step_B"),
                ClickAction(description="Step_C"),
                ClickAction(description="Step_D")
            ]
            app._refresh_tree()
            children = app.tree.get_children()

            # Select Step_B and Step_C
            app.tree.selection_set([children[1], children[2]])
            app._duplicate_selected()

            # Order: Step_A, Step_B, Step_C, Step_B (copy), Step_C (copy), Step_D
            self.assertEqual(len(app.click_actions), 6)
            self.assertEqual(
                [a.description for a in app.click_actions],
                ["Step_A", "Step_B", "Step_C", "Step_B (copy)", "Step_C (copy)", "Step_D"]
            )
            dup_sel = [app.tree.index(i) for i in app.tree.selection()]
            self.assertEqual(dup_sel, [3, 4])

            # Remove with confirmation mocked to True
            with patch("tkinter.messagebox.askyesno", return_value=True):
                app._remove_selected()

            self.assertEqual(len(app.click_actions), 4)
            self.assertEqual(
                [a.description for a in app.click_actions],
                ["Step_A", "Step_B", "Step_C", "Step_D"]
            )
        finally:
            app.click_actions.clear()
            app.clipboard_actions.clear()
            app._refresh_tree()

    def test_start_from_selected_sets_step_index(self):
        app = self.app
        try:
            app.click_actions = [
                ClickAction(description="Step_0"),
                ClickAction(description="Step_1"),
                ClickAction(description="Step_2"),
                ClickAction(description="Step_3")
            ]
            app._refresh_tree()
            children = app.tree.get_children()

            # Select Step_2 (index 2)
            app.tree.selection_set(children[2])
            
            with patch.object(app, "_start_clicker") as mock_start:
                app._start_from_selected()
                mock_start.assert_called_once_with(from_step=2)

            # Direct call to _start_clicker with from_step=2 (no countdown)
            app.start_countdown_sec = 0
            with patch.object(app, "_clicker_loop"):
                app._start_clicker(from_step=2)
                self.assertEqual(app.start_step_index, 2)
                self.assertTrue(app.is_running)
                self.assertEqual(app.start_btn["state"], "disabled")
                self.assertEqual(app.start_sel_btn["state"], "disabled")
                app._set_stopped()
                self.assertFalse(app.is_running)
                self.assertEqual(app.start_btn["state"], "normal")
                self.assertEqual(app.start_sel_btn["state"], "normal")
        finally:
            app.click_actions.clear()
            app.clipboard_actions.clear()
            app._refresh_tree()

    def _create_mock_app(self):
        import threading
        from unittest.mock import MagicMock
        app = AutoClickerApp.__new__(AutoClickerApp)
        app.root = MagicMock()
        app.stop_event = threading.Event()
        app.pause_event = threading.Event()
        app.pause_event.set()
        app._read_settings = MagicMock()
        app._highlight_step = MagicMock()
        app._log = MagicMock()
        app.loop_mode_var = MagicMock()
        app.loop_count_var = MagicMock()
        app.duration_var = MagicMock()
        app.duration_var.get = MagicMock(return_value="30")
        app.auto_track_loot_var = MagicMock()
        app.auto_track_loot_var.get = MagicMock(return_value=False)
        app.beep_enabled = False
        app.start_step_index = 0
        app.click_actions = []
        return app

    def test_clicker_loop_executes_from_selected_step(self):
        app = self._create_mock_app()
        executed_steps = []
        def fake_perform(action, idx):
            executed_steps.append(idx)
            return ("next", idx + 1)

        app.click_actions = [
            ClickAction(description="Step_0"),
            ClickAction(description="Step_1"),
            ClickAction(description="Step_2"),
            ClickAction(description="Step_3")
        ]
        app.loop_mode_var.get = lambda: "count"
        app.loop_count_var.get = lambda: "1"
        app.start_step_index = 2
        app._perform_click = fake_perform

        app._clicker_loop()

        # Loop 1 must have started directly at Step_2 (index 2), then Step_3 (index 3)
        self.assertEqual(executed_steps, [2, 3])
        # And reset start_step_index back to 0
        self.assertEqual(app.start_step_index, 0)

    def test_clicker_loop_subsequent_iteration_resets_to_step_1(self):
        app = self._create_mock_app()
        executed_steps = []
        def fake_perform(action, idx):
            executed_steps.append(idx)
            return ("next", idx + 1)

        app.click_actions = [
            ClickAction(description="Step_0"),
            ClickAction(description="Step_1"),
            ClickAction(description="Step_2"),
            ClickAction(description="Step_3")
        ]
        app.loop_mode_var.get = lambda: "count"
        app.loop_count_var.get = lambda: "2"
        app.start_step_index = 2
        app._perform_click = fake_perform

        app._clicker_loop()

        # Loop 1 ran [2, 3]; Loop 2 cycled from Step 1 [0, 1, 2, 3]
        self.assertEqual(executed_steps, [2, 3, 0, 1, 2, 3])

    def test_wall_detection_from_user_screenshot(self):
        import cv2
        import os
        img_path = r"C:/Users/91980/.gemini/antigravity/brain/0a6a181f-a0dd-4f69-a5db-be4de0a1f61b/.user_uploaded/media_1792129348567_d4c67668.png"
        if not os.path.exists(img_path):
            return

        user_img = cv2.imread(img_path)
        # Mock full BlueStacks screen with user menu on the right
        # r = {'x': 0, 'y': 0, 'w': 1280, 'h': 720}
        # menu_x1 = int(1280 * 0.68) = 870, menu_x2 = int(1280 * 0.985) = 1260 -> width ~ 390
        screen = cv2.resize(user_img, (390, 576))
        full_screen = cv2.copyMakeBorder(screen, 58, 86, 870, 20, cv2.BORDER_CONSTANT, value=[0, 0, 0])

        with patch.object(self.engine, "_get_rect", return_value={"x": 0, "y": 0, "w": 1280, "h": 720}), \
             patch("wall_dumper.capture_screen_rect", return_value=full_screen):

            walls = self.engine._find_all_visible_walls()
            self.assertEqual(len(walls), 2)
            # Rank 1: Wall x 20 (240k Gold coin) -> has_elixir MUST be False!
            self.assertEqual(walls[0]["rank"], 1)
            self.assertFalse(walls[0]["has_elixir"])

            # Rank 2: Wall x 69 (400k Purple elixir drop) -> has_elixir MUST be True!
            self.assertEqual(walls[1]["rank"], 2)
            self.assertTrue(walls[1]["has_elixir"])

            # Gold search picks Rank 1
            cheapest_gold = self.engine.find_cheapest_wall_gold(select=False, auto_open=False, scroll=False)
            self.assertIsNotNone(cheapest_gold)
            self.assertEqual(cheapest_gold["rank"], 1)

            # Elixir search picks Rank 2
            cheapest_elixir = self.engine.find_cheapest_wall_elixir(min_cost=400000, select=False, auto_open=False, scroll=False)
            self.assertIsNotNone(cheapest_elixir)
            self.assertEqual(cheapest_elixir["rank"], 2)

    def test_home_village_wall_detection_th17_levels(self):
        """Verify Home Village and Builder Base wall cost and level mapping up to TH18 (Level 19)."""
        from wall_dumper import (
            HOME_WALL_COSTS, HOME_COST_TO_LEVEL, resolve_home_wall_level,
            BUILDER_WALL_COSTS, BUILDER_COST_TO_LEVEL, resolve_builder_wall_level
        )
        # Home Village Tests
        self.assertEqual(len(HOME_WALL_COSTS), 19)
        self.assertEqual(HOME_WALL_COSTS[19], 10000000)
        self.assertEqual(HOME_WALL_COSTS[18], 7000000)
        self.assertEqual(HOME_WALL_COSTS[17], 5000000)
        self.assertEqual(HOME_WALL_COSTS[16], 4000000)
        self.assertEqual(HOME_WALL_COSTS[15], 3000000)
        self.assertEqual(HOME_WALL_COSTS[14], 2000000)
        self.assertEqual(HOME_WALL_COSTS[13], 1500000)
        self.assertEqual(HOME_WALL_COSTS[12], 1000000)
        self.assertEqual(HOME_WALL_COSTS[11], 500000)
        self.assertEqual(HOME_WALL_COSTS[10], 200000)
        self.assertEqual(HOME_WALL_COSTS[9], 100000)
        self.assertEqual(HOME_WALL_COSTS[8], 75000)
        self.assertEqual(HOME_WALL_COSTS[7], 50000)
        self.assertEqual(HOME_WALL_COSTS[6], 30000)
        self.assertEqual(HOME_WALL_COSTS[5], 20000)
        self.assertEqual(HOME_WALL_COSTS[4], 10000)
        self.assertEqual(HOME_WALL_COSTS[3], 5000)
        self.assertEqual(HOME_WALL_COSTS[2], 1000)
        self.assertEqual(HOME_WALL_COSTS[1], 0)

        # Builder Base Tests
        self.assertEqual(len(BUILDER_WALL_COSTS), 10)
        self.assertEqual(BUILDER_WALL_COSTS[10], 1000000)
        self.assertEqual(BUILDER_WALL_COSTS[9], 800000)
        self.assertEqual(BUILDER_WALL_COSTS[8], 600000)
        self.assertEqual(BUILDER_WALL_COSTS[7], 400000)
        self.assertEqual(BUILDER_WALL_COSTS[6], 200000)
        self.assertEqual(BUILDER_WALL_COSTS[5], 100000)
        self.assertEqual(BUILDER_WALL_COSTS[4], 30000)
        self.assertEqual(BUILDER_WALL_COSTS[3], 10000)
        self.assertEqual(BUILDER_WALL_COSTS[2], 3000)
        self.assertEqual(BUILDER_WALL_COSTS[1], 1000)

        # Resolution Tests (including discounts)
        self.assertEqual(resolve_home_wall_level(10000000), 19)
        self.assertEqual(resolve_home_wall_level(8000000), 19)   # 20% discount on 10M
        self.assertEqual(resolve_home_wall_level(7000000), 18)
        self.assertEqual(resolve_home_wall_level(5600000), 18)   # 20% discount on 7M
        self.assertEqual(resolve_home_wall_level(5000000), 17)
        self.assertEqual(resolve_home_wall_level(4000000), 16)
        self.assertEqual(resolve_home_wall_level(3200000), 16)   # 20% discount on 4M
        self.assertEqual(resolve_home_wall_level(3000000), 15)
        self.assertEqual(resolve_home_wall_level(2000000), 14)
        self.assertEqual(resolve_home_wall_level(1500000), 13)
        self.assertEqual(resolve_home_wall_level(20000), 5)
        self.assertEqual(resolve_home_wall_level(10000), 4)

        self.assertEqual(resolve_builder_wall_level(1000000), 10)
        self.assertEqual(resolve_builder_wall_level(800000), 9)
        self.assertEqual(resolve_builder_wall_level(600000), 8)
        self.assertEqual(resolve_builder_wall_level(400000), 7)
        self.assertEqual(resolve_builder_wall_level(200000), 6)
        self.assertEqual(resolve_builder_wall_level(100000), 5)
        self.assertEqual(resolve_builder_wall_level(30000), 4)
        self.assertEqual(resolve_builder_wall_level(10000), 3)
        self.assertEqual(resolve_builder_wall_level(3000), 2)
        self.assertEqual(resolve_builder_wall_level(1000), 1)

    def test_home_village_user_wall_rows(self):
        """Verify user's Home Village wall rows (Level 14, 15, 16) are accurately recognized and selected."""
        import cv2
        import os

        p1 = r"C:/Users/91980/.gemini/antigravity/brain/0a6a181f-a0dd-4f69-a5db-be4de0a1f61b/.user_uploaded/media_1792782944392_1fc5b082.png"
        p2 = r"C:/Users/91980/.gemini/antigravity/brain/0a6a181f-a0dd-4f69-a5db-be4de0a1f61b/.user_uploaded/media_1792782954098_3463f989.png"
        p3 = r"C:/Users/91980/.gemini/antigravity/brain/0a6a181f-a0dd-4f69-a5db-be4de0a1f61b/.user_uploaded/media_1792782964428_3aa94481.png"

        if not (os.path.exists(p1) and os.path.exists(p2) and os.path.exists(p3)):
            return

        row14 = cv2.imread(p1)
        row15 = cv2.imread(p2)
        row16 = cv2.imread(p3)

        # Test individual row parsing via _parse_price_from_row
        pr14, purple14, _ = self.engine._parse_price_from_row(row14)
        pr15, purple15, _ = self.engine._parse_price_from_row(row15)
        pr16, purple16, _ = self.engine._parse_price_from_row(row16)

        self.assertEqual(pr14, 2000000)
        self.assertTrue(purple14)
        self.assertEqual(pr15, 3000000)
        self.assertTrue(purple15)
        self.assertEqual(pr16, 4000000)
        self.assertTrue(purple16)

        # Construct a synthetic Builder Menu containing Level 16 (top), Level 15 (middle), Level 14 (bottom)
        # Resize all to 390 width
        r16_390 = cv2.resize(row16, (390, 70))
        r15_390 = cv2.resize(row15, (390, 70))
        r14_390 = cv2.resize(row14, (390, 70))
        menu_content = np.vstack([r16_390, r15_390, r14_390])
        # Pad to full screen 1280x720
        full_screen = cv2.copyMakeBorder(menu_content, 58, 720 - 58 - menu_content.shape[0], 870, 1280 - 870 - 390, cv2.BORDER_CONSTANT, value=[0, 0, 0])

        self.engine.village_mode = "home"
        with patch.object(self.engine, "_get_rect", return_value={"x": 0, "y": 0, "w": 1280, "h": 720}), \
             patch("wall_dumper.capture_screen_rect", return_value=full_screen):

            walls = self.engine._find_all_visible_walls()
            self.assertEqual(len(walls), 3)

            # Rank 1: Level 16 (4,000,000)
            self.assertEqual(walls[0]["rank"], 1)
            self.assertEqual(walls[0]["detected_level"], 16)
            self.assertEqual(walls[0]["price"], 4000000)
            self.assertTrue(walls[0]["has_elixir"])

            # Rank 2: Level 15 (3,000,000)
            self.assertEqual(walls[1]["rank"], 2)
            self.assertEqual(walls[1]["detected_level"], 15)
            self.assertEqual(walls[1]["price"], 3000000)
            self.assertTrue(walls[1]["has_elixir"])

            # Rank 3: Level 14 (2,000,000)
            self.assertEqual(walls[2]["rank"], 3)
            self.assertEqual(walls[2]["detected_level"], 14)
            self.assertEqual(walls[2]["price"], 2000000)
            self.assertTrue(walls[2]["has_elixir"])

            # Gold search MUST pick cheapest wall (Rank 3: Level 14 at 2,000,000)
            cheapest_gold = self.engine.find_cheapest_wall_gold(select=False, auto_open=False, scroll=False)
            self.assertIsNotNone(cheapest_gold)
            self.assertEqual(cheapest_gold["rank"], 3)
            self.assertEqual(cheapest_gold["price"], 2000000)
            self.assertEqual(cheapest_gold["detected_level"], 14)

            # Elixir search MUST pick cheapest eligible wall (Rank 3: Level 14 at 2,000,000)
            cheapest_elixir = self.engine.find_cheapest_wall_elixir(min_cost=300000, select=False, auto_open=False, scroll=False)
            self.assertIsNotNone(cheapest_elixir)
            self.assertEqual(cheapest_elixir["rank"], 3)
            self.assertEqual(cheapest_elixir["price"], 2000000)
            self.assertEqual(cheapest_elixir["detected_level"], 14)

            # Verify direct selection does not skip or deselect
            with patch("wall_dumper.send_click") as mock_click:
                selected = self.engine.find_cheapest_wall_elixir(min_cost=300000, select=True, auto_open=False, scroll=False)
                self.assertIsNotNone(selected)
                self.assertTrue(selected.get("selected"))
                self.assertEqual(selected["rank"], 3)
                mock_click.assert_called_once_with(selected["click_x"], selected["click_y"])

    def test_resource_ocr_topology_accuracy(self):
        """Verify topological feature analysis + 1:1 Supercell font templates achieve 100% accuracy."""
        import cv2
        import os
        from resource_tracker import read_resource_numbers
        img_path = r"C:/Users/91980/.gemini/antigravity/brain/0a6a181f-a0dd-4f69-a5db-be4de0a1f61b/.user_uploaded/media_1792131865236_bc74bc3f.png"
        if not os.path.exists(img_path):
            return
        img = cv2.imread(img_path)
        gold, elixir, g_str, e_str, meta = read_resource_numbers(img)
        # Must correctly distinguish 5 from 9 and 6 from 8
        self.assertEqual(gold, 2548343, f"Gold misread as {gold}")
        self.assertEqual(elixir, 575641, f"Elixir misread as {elixir}")
        self.assertEqual(g_str, "2548343")
        self.assertEqual(e_str, "575641")

    def test_anti_spike_delta_guard(self):
        """Verify LootSessionTracker blocks impossible spikes (>2M gain, >12M storage, or plunge)."""
        from resource_tracker import LootSessionTracker
        tracker = LootSessionTracker()
        tracker.start_session(initial_gold=2500000, initial_elixir=500000)

        # Normal run (+150k gold, +100k elixir)
        tracker.update_resources(2650000, 600000, increment_run=True)
        self.assertEqual(tracker.total_gold_gained, 150000)
        self.assertEqual(tracker.total_elixir_gained, 100000)
        self.assertEqual(tracker.runs_completed, 1)

        # Glitch spike: Gold falsely reads 18,000,000 (+15.35M jump)
        tracker.update_resources(18000000, 600000)
        # Must be rejected completely
        self.assertEqual(tracker.total_gold_gained, 150000)
        self.assertEqual(tracker.current_gold, 2650000)

        # Glitch plunge: Elixir reads 0 or 250 while baseline was 600k
        tracker.update_resources(2650000, 250)
        # Must be rejected
        self.assertEqual(tracker.total_elixir_gained, 100000)
        self.assertEqual(tracker.current_elixir, 600000)

        # Another normal run (+200k gold, +180k elixir)
        tracker.update_resources(2850000, 780000, increment_run=True)
        self.assertEqual(tracker.total_gold_gained, 350000)
        self.assertEqual(tracker.total_elixir_gained, 280000)
        self.assertEqual(tracker.runs_completed, 2)

    def test_consensus_majority_voting(self):
        """Verify multi-frame consensus filters out occasional glitch/transition frames."""
        import numpy as np
        from resource_tracker import BlueStacksResourceReader
        reader = BlueStacksResourceReader()

        # Simulate 3 frames: frame 1 (good), frame 2 (cloud/transition glitch), frame 3 (good)
        sample_crops = [
            (2548343, 575641, "2548343", "575641", {"is_clouds": False, "is_blank": False}),
            (9999999, 1111111, "9999999", "1111111", {"is_clouds": False, "is_blank": False}),
            (2548343, 575641, "2548343", "575641", {"is_clouds": False, "is_blank": False}),
        ]
        dummy_crop = np.zeros((10, 10, 3), dtype=np.uint8)

        with patch.object(reader, "capture_roi", return_value=dummy_crop), \
             patch("resource_tracker.read_resource_numbers", side_effect=sample_crops), \
             patch("time.sleep"):
            res = reader.read({"x": 0, "y": 0, "w": 1280, "h": 720}, num_samples=3, sample_interval_sec=0.0)

            self.assertTrue(res["success"])
            # Majority vote must select 2548343 and 575641, discarding 9999999
            self.assertEqual(res["gold"], 2548343)
            self.assertEqual(res["elixir"], 575641)

    def test_elixir_meniscus_artifact_rejection_and_ceiling(self):
        """Verify that purple meniscus highlights behind 3 are rejected and 10M ceiling prevents 31M."""
        import cv2
        import os
        from resource_tracker import read_resource_numbers, BlueStacksResourceReader

        # 1. Real screenshot test
        img_path = r"C:/Users/91980/.gemini/antigravity/brain/0a6a181f-a0dd-4f69-a5db-be4de0a1f61b/.user_uploaded/media_1792138855148_d503d8d7.png"
        if os.path.exists(img_path):
            img = cv2.imread(img_path)
            gold, elixir, g_str, e_str, meta = read_resource_numbers(img)
            self.assertEqual(gold, 2211299)
            self.assertEqual(elixir, 3627219, f"Elixir must be 3,627,219, NOT 31,xxx,xxx! Got {elixir}")
            self.assertNotEqual(elixir, 31627219)

        # 2. Reader ceiling test: Any sample > 10M is sanitized
        reader = BlueStacksResourceReader()
        sample_with_31m = [
            (2211299, 31627219, "2211299", "31627219", {"is_clouds": False, "is_blank": False}),
            (2211299, 31627219, "2211299", "31627219", {"is_clouds": False, "is_blank": False}),
        ]
        dummy_crop = np.zeros((10, 10, 3), dtype=np.uint8)
        with patch.object(reader, "capture_roi", return_value=dummy_crop), \
             patch("resource_tracker.read_resource_numbers", side_effect=sample_with_31m), \
             patch("time.sleep"):
            res = reader.read({"x": 0, "y": 0, "w": 1280, "h": 720}, num_samples=2, sample_interval_sec=0.0)
            # Elixir 31M must be sanitized to None because it exceeds the 10M ceiling
            self.assertIsNone(res["elixir"])
            self.assertEqual(res["gold"], 2211299)

    def test_wait_retry_timeout_action_routing(self):
        """Verify that when Wait & Retry times out, it executes the configured timeout_action (e.g. Jump to Step X)."""
        from autoclicker import ClickAction, AutoClickerApp, FAIL_WAIT_RETRY, TIMEOUT_JUMP, TIMEOUT_NEXT, TIMEOUT_RESTART
        from anomaly_detector import CheckResult

        app = MagicMock(spec=AutoClickerApp)
        app.stop_event = threading.Event()
        app.pause_event = threading.Event()
        app.pause_event.set()
        app.emergency_restart_requested = False
        app.beep_enabled = False
        app._log = MagicMock()
        app._build_checks_config = MagicMock(return_value={})

        check_fail = CheckResult(passed=False, check_name="Pixel Check", message="Color mismatch")

        # Case 1: Timeout with Jump to Step 33
        action_jump = ClickAction(
            on_failure=FAIL_WAIT_RETRY,
            wait_timeout=0.05,
            timeout_action=TIMEOUT_JUMP,
            fail_jump_target=33
        )
        with patch("autoclicker.run_pre_click_checks", return_value=check_fail):
            outcome = AutoClickerApp._handle_check_failure(app, action_jump, check_fail)
            self.assertEqual(outcome, ("jump", 32))  # 33 - 1 = index 32

        # Case 2: Timeout with Skip to Next Op
        action_skip = ClickAction(
            on_failure=FAIL_WAIT_RETRY,
            wait_timeout=0.05,
            timeout_action=TIMEOUT_NEXT
        )
        with patch("autoclicker.run_pre_click_checks", return_value=check_fail):
            outcome = AutoClickerApp._handle_check_failure(app, action_skip, check_fail)
            self.assertEqual(outcome, "skip")

        # Case 3: Timeout with Restart Loop from Step 1
        action_restart = ClickAction(
            on_failure=FAIL_WAIT_RETRY,
            wait_timeout=0.05,
            timeout_action=TIMEOUT_RESTART
        )
        with patch("autoclicker.run_pre_click_checks", return_value=check_fail):
            outcome = AutoClickerApp._handle_check_failure(app, action_restart, check_fail)
            self.assertEqual(outcome, "restart")

    def test_click_action_timeout_serialization(self):
        """Verify that timeout_action persists through JSON to_dict and from_dict."""
        from autoclicker import ClickAction, FAIL_WAIT_RETRY, TIMEOUT_JUMP
        action = ClickAction(
            description="Upgrade Button Check",
            check_pixel=True,
            reference_color=(177, 59, 255),
            on_failure=FAIL_WAIT_RETRY,
            wait_timeout=3.0,
            timeout_action=TIMEOUT_JUMP,
            fail_jump_target=33
        )
        data = action.to_dict()
        self.assertEqual(data["timeout_action"], "jump")
        self.assertEqual(data["fail_jump_target"], 33)
        self.assertEqual(data["wait_timeout"], 3.0)

        restored = ClickAction.from_dict(data)
        self.assertEqual(restored.timeout_action, "jump")
        self.assertEqual(restored.fail_jump_target, 33)
        self.assertEqual(restored.wait_timeout, 3.0)

    def test_layer6_temporal_continuity_guard(self):
        """Verify Layer 6 rejects impossible resource increases (>2x & >1M, or >2M) in Reader and Tracker."""
        from resource_tracker import BlueStacksResourceReader, LootSessionTracker
        import numpy as np

        # 1. Reader test: 2.5M -> 7M glitch falls back to 2.5M
        reader = BlueStacksResourceReader()
        reader._last_gold = 2500000
        reader._last_elixir = 2500000

        # Glitch frame: Elixir misread as 7,000,000 (+180%, +4.5M)
        glitch_sample = [
            (2600000, 7000000, "2600000", "7000000", {"is_clouds": False, "is_blank": False}),
            (2600000, 7000000, "2600000", "7000000", {"is_clouds": False, "is_blank": False}),
        ]
        dummy_crop = np.zeros((10, 10, 3), dtype=np.uint8)
        with patch.object(reader, "capture_roi", return_value=dummy_crop), \
             patch("resource_tracker.read_resource_numbers", side_effect=glitch_sample), \
             patch("time.sleep"):
            res = reader.read({"x": 0, "y": 0, "w": 1280, "h": 720}, num_samples=2, sample_interval_sec=0.0)
            self.assertTrue(res["success"])
            self.assertEqual(res["gold"], 2600000)  # +100k accepted
            self.assertEqual(res["elixir"], 2500000)  # 7M rejected, fell back to 2.5M!

        # 2. Tracker test: impossible gain discarded, current_elixir protected
        tracker = LootSessionTracker()
        tracker.start_session(initial_gold=2500000, initial_elixir=2500000)
        self.assertEqual(tracker.current_elixir, 2500000)

        # Update with glitch: Gold 2,600,000, Elixir 7,000,000
        tracker.update_resources(2600000, 7000000)
        self.assertEqual(tracker.current_gold, 2600000)
        self.assertEqual(tracker.current_elixir, 2500000)  # Preserved!
        self.assertEqual(tracker.prev_elixir, 2500000)    # Preserved!
        self.assertEqual(tracker.total_elixir_gained, 0)  # NOT polluted!

        # Normal subsequent attack (+200k elixir) accepted
        tracker.update_resources(2700000, 2700000)
        self.assertEqual(tracker.current_elixir, 2700000)
        self.assertEqual(tracker.total_elixir_gained, 200000)

        # 3. Legitimate lower-resource battle win (+300k when baseline is 200k) accepted
        low_tracker = LootSessionTracker()
        low_tracker.start_session(initial_gold=200000, initial_elixir=200000)
        low_tracker.update_resources(500000, 500000)  # +300k legitimate win
        self.assertEqual(low_tracker.current_gold, 500000)
        self.assertEqual(low_tracker.current_elixir, 500000)

    def test_layer4_structural_tiebreak_pairs(self):
        """Verify _structural_tiebreak disambiguates confusable digits when IoU margin < 0.08."""
        from resource_tracker import _structural_tiebreak
        import numpy as np

        # Synthetic 2: heavy bottom bar
        patch_2 = np.zeros((18, 12), dtype=np.uint8)
        patch_2[13:18, :] = 255  # bottom base
        patch_2[0:4, 4:12] = 255 # top curve
        self.assertEqual(_structural_tiebreak(patch_2, "2", "7", 0.60, 0.58), "2")

        # Synthetic 7: heavy top bar, light bottom
        patch_7 = np.zeros((18, 12), dtype=np.uint8)
        patch_7[0:5, :] = 255    # heavy top
        patch_7[5:18, 0:3] = 255 # diagonal stem
        self.assertEqual(_structural_tiebreak(patch_7, "2", "7", 0.60, 0.58), "7")

        # Synthetic 1 vs 7 (aspect ratio)
        patch_1 = np.zeros((20, 6), dtype=np.uint8)  # narrow aspect = 6/20 = 0.30
        patch_1[:, 2:4] = 255
        self.assertEqual(_structural_tiebreak(patch_1, "1", "7", 0.55, 0.52), "1")

    def test_layer6_under_read_lockout_recovery(self):
        """Verify Layer 6 consensus recovery breaks lockout after under-reads and prevents phantom loot."""
        from resource_tracker import BlueStacksResourceReader, LootSessionTracker
        import numpy as np

        # 1. Reader recovery test: Under-read drop (2.5M -> 700K) recovered by 2 consecutive reads
        reader = BlueStacksResourceReader()
        reader._last_gold = 2500000
        reader._last_elixir = 2500000
        dummy = np.zeros((10, 10, 3), dtype=np.uint8)

        def mock_samples(val):
            return [
                (val, 2500000, str(val), "2500000", {"is_clouds": False, "is_blank": False}),
                (val, 2500000, str(val), "2500000", {"is_clouds": False, "is_blank": False}),
            ]

        # Frame 1: 700k under-read -> suppressed by plunge guard
        with patch.object(reader, "capture_roi", return_value=dummy), \
             patch("resource_tracker.read_resource_numbers", side_effect=mock_samples(700000)), \
             patch("time.sleep"):
            r1 = reader.read({"x": 0, "y": 0, "w": 100, "h": 100}, num_samples=2)
            self.assertEqual(r1["gold"], 2500000)

        # Frame 2: 700k confirmed -> accepted
        with patch.object(reader, "capture_roi", return_value=dummy), \
             patch("resource_tracker.read_resource_numbers", side_effect=mock_samples(700000)), \
             patch("time.sleep"):
            r2 = reader.read({"x": 0, "y": 0, "w": 100, "h": 100}, num_samples=2)
            self.assertEqual(r2["gold"], 700000)

        # Frame 3: 2.5M true reading arrives -> 1st time guarded against jump
        with patch.object(reader, "capture_roi", return_value=dummy), \
             patch("resource_tracker.read_resource_numbers", side_effect=mock_samples(2500000)), \
             patch("time.sleep"):
            r3 = reader.read({"x": 0, "y": 0, "w": 100, "h": 100}, num_samples=2)
            self.assertEqual(r3["gold"], 700000)

        # Frame 4: 2.5M confirmed -> RECOVERS! Lockout eliminated!
        with patch.object(reader, "capture_roi", return_value=dummy), \
             patch("resource_tracker.read_resource_numbers", side_effect=mock_samples(2500000)), \
             patch("time.sleep"):
            r4 = reader.read({"x": 0, "y": 0, "w": 100, "h": 100}, num_samples=2)
            self.assertEqual(r4["gold"], 2500000)
            self.assertEqual(reader._last_gold, 2500000)

        # 2. Tracker recovery test: Under-read drop (2.5M -> 700K) recovers to 2.5M with ZERO phantom loot
        tracker = LootSessionTracker()
        tracker.start_session(2500000, 2500000)

        tracker.update_resources(700000, 2500000)
        self.assertEqual(tracker.current_gold, 2500000)  # 1st plunge suppressed

        tracker.update_resources(700000, 2500000)
        self.assertEqual(tracker.current_gold, 700000)   # 2nd plunge confirmed

        tracker.update_resources(2500000, 2500000)
        self.assertEqual(tracker.current_gold, 700000)   # 1st jump suppressed

        tracker.update_resources(2500000, 2500000)
        self.assertEqual(tracker.current_gold, 2500000)  # 2nd jump RECOVERS!
        self.assertEqual(tracker.total_gold_gained, 0)   # ZERO phantom loot!

        # Normal attack (+200k) accepted
        tracker.update_resources(2700000, 2500000)
        self.assertEqual(tracker.current_gold, 2700000)
        self.assertEqual(tracker.total_gold_gained, 200000)

    def test_scroll_to_walls_hard_stop_on_first_wall(self):
        """Verify scroll_to_walls hard-stops immediately upon detecting the first wall row."""
        # 1. Hard stop immediately if walls are already visible on screen
        with patch.object(self.engine, "_get_rect", return_value={"x": 0, "y": 0, "w": 1280, "h": 720}), \
             patch.object(self.engine, "_is_builder_menu_open", return_value=True), \
             patch.object(self.engine, "_find_all_visible_walls", return_value=[{"rank": 1, "menu_y": 300, "click_x": 900, "click_y": 300}]), \
             patch.object(self.engine, "_menu_scroll_drag") as mock_drag:

            res = self.engine.scroll_to_walls()
            self.assertTrue(res)
            # Must NOT scroll at all if walls already visible!
            mock_drag.assert_not_called()

        # 2. Hard stop after finding wall on scroll attempt 3 (does not continue to 40)
        find_returns = [
            [],  # initial check
            [],  # after scroll 1
            [],  # after scroll 2
            [{"rank": 1, "menu_y": 400, "click_x": 900, "click_y": 400}],  # after scroll 3 -> HARD STOP!
        ]
        with patch.object(self.engine, "_get_rect", return_value={"x": 0, "y": 0, "w": 1280, "h": 720}), \
             patch.object(self.engine, "_is_builder_menu_open", return_value=True), \
             patch.object(self.engine, "_find_all_visible_walls", side_effect=find_returns), \
             patch.object(self.engine, "_menu_scroll_drag") as mock_drag, \
             patch("wall_dumper.capture_screen_rect", return_value=np.zeros((720, 1280, 3), dtype=np.uint8)), \
             patch.object(self.engine, "_sleep_interruptible", return_value=True):

            res2 = self.engine.scroll_to_walls()
            self.assertTrue(res2)
            # Must have stopped exactly after 3 scrolls
            self.assertEqual(mock_drag.call_count, 3)

if __name__ == "__main__":
    unittest.main()


