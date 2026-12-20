"""
test_scanners.py — Unit Tests for 3 Dedicated Overview Menu Vision Scanners:
1. BuildingHeroVisionScanner (Tab 1)
2. ArmyLabVisionScanner (Tab 2)
3. HeroPetVisionScanner (Tab 4)
"""

import unittest
from builder_vision import (
    BuildingHeroVisionScanner,
    ArmyLabVisionScanner,
    HeroPetVisionScanner,
    BuilderVisionScanner,
    HOME_VILLAGE_BUILDINGS,
    HOME_VILLAGE_TROOPS,
    HERO_PETS
)

class TestDedicatedMenuScanners(unittest.TestCase):
    def setUp(self):
        self.logs = []
        def mock_log(msg):
            self.logs.append(msg)
        self.mock_log = mock_log

    def test_building_hero_scanner(self):
        scanner = BuildingHeroVisionScanner(logger=self.mock_log)
        self.assertEqual(scanner.category, "buildings")
        # Check vocabulary includes core buildings, merged towers, and heroes
        self.assertIn("Town Hall", scanner.vocabulary)
        self.assertIn("Inferno Artillery", scanner.vocabulary)
        self.assertIn("Ricochet Cannon", scanner.vocabulary)
        self.assertIn("Minion Prince", scanner.vocabulary)
        self.assertIn("Barbarian King", scanner.vocabulary)

        self.assertTrue(hasattr(scanner, "select_priority_building"))
        self.assertTrue(hasattr(scanner, "select_building_or_hero"))

    def test_army_lab_scanner(self):
        scanner = ArmyLabVisionScanner(logger=self.mock_log)
        self.assertEqual(scanner.category, "troops")
        # Check vocabulary includes troops, spells, and sieges (including new 2026 additions)
        self.assertIn("Electro Dragon", scanner.vocabulary)
        self.assertIn("Root Rider", scanner.vocabulary)
        self.assertIn("Angry Spell", scanner.vocabulary)
        self.assertIn("Ice Block Spell", scanner.vocabulary)
        self.assertIn("Overgrowth Spell", scanner.vocabulary)
        self.assertIn("Sky Wagon", scanner.vocabulary)
        self.assertIn("Troop Launcher", scanner.vocabulary)

        self.assertTrue(hasattr(scanner, "select_priority_troop"))
        self.assertTrue(hasattr(scanner, "select_army_research"))

    def test_hero_pet_scanner(self):
        scanner = HeroPetVisionScanner(logger=self.mock_log)
        self.assertEqual(scanner.category, "pets")
        # Check vocabulary includes all 12 pets
        self.assertIn("Spirit Fox", scanner.vocabulary)
        self.assertIn("Angry Jelly", scanner.vocabulary)
        self.assertIn("Phoenix", scanner.vocabulary)
        self.assertIn("Diggy", scanner.vocabulary)
        self.assertIn("Sneezy", scanner.vocabulary)
        self.assertIn("Greedy Raven", scanner.vocabulary)

        self.assertTrue(hasattr(scanner, "select_priority_pet"))
        self.assertTrue(hasattr(scanner, "select_pet"))

    def test_builder_vision_delegation(self):
        main_scanner = BuilderVisionScanner(logger=self.mock_log)
        self.assertTrue(hasattr(main_scanner, "select_priority_building"))
        self.assertTrue(hasattr(main_scanner, "select_priority_troop"))
        self.assertTrue(hasattr(main_scanner, "select_priority_pet"))

    def test_header_verification_and_mismatch_routing(self):
        import cv2, os
        scanner = BuildingHeroVisionScanner(logger=self.mock_log)

        # 1. Test Buildings & Heroes header
        bldg_img_path = r'C:/Users/91980/.gemini/antigravity/brain/0a6a181f-a0dd-4f69-a5db-be4de0a1f61b/.user_uploaded/media_1793790786159_a59acc36.jpg'
        if os.path.exists(bldg_img_path):
            img = cv2.imread(bldg_img_path)
            # Correct category matches
            res_bldg = scanner.verify_menu_header(img, "buildings")
            self.assertTrue(res_bldg["verified"])
            self.assertEqual(res_bldg["expected"], "Buildings & Heroes")
            self.assertEqual(res_bldg["detected"], "Buildings & Heroes")
            self.assertGreaterEqual(res_bldg["score"], 0.80)

            # Incorrect category detects mismatch
            res_wrong = scanner.verify_menu_header(img, "troops")
            self.assertFalse(res_wrong["verified"])
            self.assertEqual(res_wrong["expected"], "Army Upgrades")
            self.assertEqual(res_wrong["detected"], "Buildings & Heroes")
            self.assertIn("Header verification failed", res_wrong["error"])

        # 2. Test Army Upgrades header
        army_img_path = r'C:/Users/91980/.gemini/antigravity/brain/0a6a181f-a0dd-4f69-a5db-be4de0a1f61b/.user_uploaded/media_1793787923095_9febed6d.jpg'
        if os.path.exists(army_img_path):
            img_army = cv2.imread(army_img_path)
            res_army = scanner.verify_menu_header(img_army, "troops")
            self.assertTrue(res_army["verified"])
            self.assertEqual(res_army["expected"], "Army Upgrades")
            self.assertEqual(res_army["detected"], "Army Upgrades")

        # 3. Test Hero Pets header
        pet_img_path = r'C:/Users/91980/.gemini/antigravity/brain/0a6a181f-a0dd-4f69-a5db-be4de0a1f61b/.user_uploaded/media_1793787977018_feba614f.jpg'
        if os.path.exists(pet_img_path):
            img_pet = cv2.imread(pet_img_path)
            res_pet = scanner.verify_menu_header(img_pet, "pets")
            self.assertTrue(res_pet["verified"])
            self.assertEqual(res_pet["expected"], "Hero Pets")
            self.assertEqual(res_pet["detected"], "Hero Pets")

    def test_auto_open_and_retrigger_protection(self):
        from unittest.mock import MagicMock
        scanner = BuildingHeroVisionScanner(logger=self.mock_log)
        mock_engine = MagicMock()
        mock_engine.is_stopped.return_value = False
        scanner._engine = mock_engine

        r = {"x": 100, "y": 50, "w": 1000, "h": 600}

        # Case 1: Menu already open -> ensure_menu_open returns True without re-triggering
        mock_engine._is_builder_menu_open.return_value = True
        self.assertTrue(scanner.ensure_menu_open(r, auto_open=True))
        mock_engine.open_builder_menu.assert_not_called()

        # Case 2: Menu closed, auto_open=False -> returns False, does not open
        mock_engine._is_builder_menu_open.return_value = False
        self.assertFalse(scanner.ensure_menu_open(r, auto_open=False))
        mock_engine.open_builder_menu.assert_not_called()

        # Case 3: Menu closed, auto_open=True -> deselects, calls open_builder_menu()
        mock_engine.open_builder_menu.return_value = True
        mock_engine._is_builder_menu_open.side_effect = [False, True]
        self.assertTrue(scanner.ensure_menu_open(r, auto_open=True))
        mock_engine.deselect_any_selection.assert_called_once()
        mock_engine.open_builder_menu.assert_called_once()

    def test_auto_tab_switching_protection(self):
        from unittest.mock import patch, MagicMock
        import numpy as np
        scanner = ArmyLabVisionScanner(logger=self.mock_log)
        r = {"x": 0, "y": 0, "w": 1000, "h": 600}

        # Tab 2 for troops: menu_x1 = 680, menu_w = 305 -> 680 + int(305 * 0.375) = 794
        # y = int(600 * 0.915) = 549
        mock_clicks = []
        dummy_screen = np.zeros((600, 1000, 3), dtype=np.uint8)
        with patch("builder_vision.send_click", side_effect=lambda x, y: mock_clicks.append((x, y))):
            with patch("builder_vision.capture_screen_rect", return_value=dummy_screen):
                with patch.object(scanner, "verify_menu_header", return_value={"verified": True, "score": 0.92, "expected": "Army Upgrades"}):
                    mock_engine = MagicMock()
                    mock_engine.is_stopped.return_value = False
                    mock_engine._sleep_interruptible.return_value = True
                    scanner._engine = mock_engine

                    success = scanner.switch_to_category_tab(r, "troops")
                    self.assertTrue(success)
                    self.assertEqual(len(mock_clicks), 1)
                    self.assertEqual(mock_clicks[0], (794, 549))

    def test_tab_coordinates_for_all_categories(self):
        scanner = HeroPetVisionScanner(logger=self.mock_log)
        self.assertEqual(scanner.TAB_REL_X["buildings"], 0.125)
        self.assertEqual(scanner.TAB_REL_X["troops"], 0.375)
        self.assertEqual(scanner.TAB_REL_X["blacksmith"], 0.625)
        self.assertEqual(scanner.TAB_REL_X["pets"], 0.875)

    def test_failure_clean_deselect(self):
        from unittest.mock import patch, MagicMock
        scanner = HeroPetVisionScanner(logger=self.mock_log)
        mock_engine = MagicMock()
        mock_engine.is_stopped.return_value = False
        mock_engine._is_builder_menu_open.return_value = True
        mock_engine.open_builder_menu.return_value = True
        mock_engine._sleep_interruptible.return_value = True
        scanner._engine = mock_engine

        r = {"x": 0, "y": 0, "w": 1000, "h": 600}
        with patch.object(scanner, "_get_window_rect", return_value=r):
            with patch("builder_vision.capture_screen_rect", return_value=None):
                res = scanner.select_pet("NonExistentPet", auto_open=True)
                self.assertFalse(res["success"])
                # Deselect should be called to ensure screen cleanliness
                mock_engine.deselect_any_selection.assert_called()

    def test_direct_text_line_recognition_and_ongoing_filter(self):
        import cv2, os
        from unittest.mock import patch, MagicMock
        scanner = BuildingHeroVisionScanner(logger=self.mock_log)

        img_path = r'C:/Users/91980/.gemini/antigravity/brain/0a6a181f-a0dd-4f69-a5db-be4de0a1f61b/.user_uploaded/media_1793790786159_a59acc36.jpg'
        if os.path.exists(img_path):
            img = cv2.imread(img_path)
            h, w = img.shape[:2]

            # Construct mock screen where menu crop corresponds to img
            w_full = int(w / 0.305)
            h_full = int(h / 0.80)
            full_img = cv2.resize(img, (int(w_full * 0.305), int(h_full * 0.80)))
            canvas = cv2.copyMakeBorder(full_img, int(h_full * 0.08), int(h_full * 0.12), int(w_full * 0.68), int(w_full * 0.015), cv2.BORDER_CONSTANT, value=[40, 40, 40])

            r = {"x": 0, "y": 0, "w": canvas.shape[1], "h": canvas.shape[0]}
            mock_engine = MagicMock()
            mock_engine.is_stopped.return_value = False
            mock_engine._is_builder_menu_open.return_value = True
            mock_engine._sleep_interruptible.return_value = True
            scanner._engine = mock_engine

            with patch.object(scanner, "_get_window_rect", return_value=r):
                with patch("builder_vision.capture_screen_rect", return_value=canvas):
                    with patch("builder_vision.send_click"):
                        # Slot 1 is TH17: Pet House is valid (TH17 >= 14)
                        res = scanner.select_building_or_hero("Pet House", slot_index=1, auto_open=True)
                        self.assertTrue(res["success"])
                        self.assertEqual(res["matched_name"], "Pet House")
                        self.assertIsNotNone(res["click_pos"])

                        # Slot 2 is TH8: Pet House requires TH14 -> Gated and rejected immediately!
                        res_th8 = scanner.select_building_or_hero("Pet House", slot_index=2, auto_open=True)
                        self.assertFalse(res_th8["success"])
                        self.assertTrue(res_th8.get("invalid_th"))
                        self.assertEqual(res_th8.get("account_th"), 8)
                        self.assertEqual(res_th8.get("hall_req"), 14)

    def test_barracks_detection_on_th8_screenshot(self):
        import cv2, os
        from unittest.mock import patch, MagicMock
        scanner = BuildingHeroVisionScanner(logger=self.mock_log)

        img_path = r'C:/Users/91980/.gemini/antigravity/brain/0a6a181f-a0dd-4f69-a5db-be4de0a1f61b/.user_uploaded/media_1793807440324_69d4e277.jpg'
        if os.path.exists(img_path):
            img = cv2.imread(img_path)
            h, w = img.shape[:2]
            r = {"x": 0, "y": 0, "w": w, "h": h}

            mock_engine = MagicMock()
            mock_engine.is_stopped.return_value = False
            mock_engine._is_builder_menu_open.return_value = True
            mock_engine._sleep_interruptible.return_value = True
            scanner._engine = mock_engine

            clicks = []
            with patch.object(scanner, "_get_window_rect", return_value=r):
                with patch("builder_vision.capture_screen_rect", return_value=img):
                    with patch("builder_vision.send_click", side_effect=lambda x, y: clicks.append((x, y))):
                        res = scanner.select_building_or_hero("Barracks", slot_index=2, auto_open=True)
                        self.assertTrue(res["success"], f"Failed to detect Barracks: {res}")
                        self.assertEqual(res["target"], "Barracks")
                        self.assertEqual(res["matched_name"], "Barracks")
                        self.assertEqual(len(clicks), 1)

    def test_barracks_detection_on_1526x891_window(self):
        import cv2, os, numpy as np
        from unittest.mock import patch, MagicMock
        scanner = BuildingHeroVisionScanner(logger=self.mock_log)

        img_path = r'C:/Users/91980/.gemini/antigravity/brain/0a6a181f-a0dd-4f69-a5db-be4de0a1f61b/.user_uploaded/media_1793810870145_940fd210.jpg'
        if os.path.exists(img_path):
            img = cv2.imread(img_path)
            canvas = np.zeros((891, 1526, 3), dtype=np.uint8)
            canvas[0:img.shape[0], 1526-img.shape[1]:1526] = img

            r = {"x": 87, "y": 71, "w": 1526, "h": 891}
            mock_engine = MagicMock()
            mock_engine.is_stopped.return_value = False
            mock_engine._is_builder_menu_open.return_value = True
            mock_engine._sleep_interruptible.return_value = True
            scanner._engine = mock_engine

            clicks = []
            mock_pm = MagicMock()
            mock_pm.get_next_priority_target.return_value = {"name": "Barracks", "target_level": 10, "source": "user_priority"}
            with patch.object(scanner, "_get_window_rect", return_value=r):
                with patch("builder_vision.capture_screen_rect", return_value=canvas):
                    with patch("builder_vision.send_click", side_effect=lambda x, y: clicks.append((x, y))):
                        with patch("brain.priority_manager.PriorityManager", return_value=mock_pm):
                            # Verify targeting Slot 2 priority (Barracks -> Lvl 10)
                            res = scanner.select_priority_building(slot_index=2, auto_open=True)
                            self.assertTrue(res["success"], f"Failed to select priority Barracks: {res}")
                            self.assertEqual(res["target"], "Barracks")
                            self.assertEqual(res["matched_name"], "Barracks")
                            self.assertEqual(res["target_level"], 10)
                            self.assertEqual(len(clicks), 1)

    def test_slot2_priority_selection_on_th8_base(self):
        import cv2, os, numpy as np
        from unittest.mock import patch, MagicMock
        scanner = BuildingHeroVisionScanner(logger=self.mock_log)

        img_path = r'C:/Users/91980/.gemini/antigravity/brain/0a6a181f-a0dd-4f69-a5db-be4de0a1f61b/.user_uploaded/media_1793812850109_cb529526.jpg'
        if os.path.exists(img_path):
            img = cv2.imread(img_path)
            canvas = np.zeros((891, 1526, 3), dtype=np.uint8)
            canvas[0:img.shape[0], 1526-img.shape[1]:1526] = img

            r = {"x": 87, "y": 71, "w": 1526, "h": 891}
            mock_engine = MagicMock()
            mock_engine.is_stopped.return_value = False
            mock_engine._is_builder_menu_open.return_value = True
            mock_engine._sleep_interruptible.return_value = True
            scanner._engine = mock_engine

            clicks = []
            mock_pm = MagicMock()
            mock_pm.get_next_priority_target.return_value = {"name": "Barracks", "target_level": 10, "source": "user_priority"}
            with patch.object(scanner, "_get_window_rect", return_value=r):
                with patch("builder_vision.capture_screen_rect", return_value=canvas):
                    with patch("builder_vision.send_click", side_effect=lambda x, y: clicks.append((x, y))):
                        with patch("brain.priority_manager.PriorityManager", return_value=mock_pm):
                            # With auto-guessing removed, selecting slot_index=2 directly targets Slot 2 priority (Barracks)
                            res = scanner.select_priority_building(slot_index=2, auto_open=True)
                            self.assertTrue(res["success"], f"Slot 2 selection failed on TH8 base: {res}")
                            self.assertEqual(res["target"], "Barracks")
                            self.assertEqual(res["matched_name"], "Barracks")
                            self.assertEqual(len(clicks), 1)

    def test_no_silent_account_desync_override(self):
        import cv2, os, numpy as np
        from unittest.mock import patch, MagicMock
        scanner = BuildingHeroVisionScanner(logger=self.mock_log)

        img_path = r'C:/Users/91980/.gemini/antigravity/brain/0a6a181f-a0dd-4f69-a5db-be4de0a1f61b/.user_uploaded/media_1793812850109_cb529526.jpg'
        if os.path.exists(img_path):
            img = cv2.imread(img_path)
            canvas = np.zeros((891, 1526, 3), dtype=np.uint8)
            canvas[0:img.shape[0], 1526-img.shape[1]:1526] = img

            r = {"x": 87, "y": 71, "w": 1526, "h": 891}
            mock_engine = MagicMock()
            mock_engine.is_stopped.return_value = False
            mock_engine._is_builder_menu_open.return_value = True
            mock_engine._sleep_interruptible.return_value = True
            scanner._engine = mock_engine

            clicks = []
            with patch.object(scanner, "_get_window_rect", return_value=r):
                with patch("builder_vision.capture_screen_rect", return_value=canvas):
                    with patch("builder_vision.send_click", side_effect=lambda x, y: clicks.append((x, y))):
                        with patch("brain.priority_manager.PriorityManager.get_next_priority_target", return_value={"name": "Pet House", "category": "buildings", "slot": "1", "source": "user_priority"}):
                            # Verify that Slot 1 (Pet House) does NOT silently morph into Barracks/Account 2
                            res = scanner.select_priority_building(slot_index=1, auto_open=True)
                            self.assertFalse(res["success"])
                            self.assertEqual(res["target"], "Pet House")
                            self.assertIsNone(res.get("click_pos"))
                            self.assertNotIn("matched_name", res)

    def test_hero_pet_selection_and_ongoing_filter(self):
        import cv2, os, numpy as np
        from unittest.mock import patch, MagicMock
        scanner = HeroPetVisionScanner(logger=self.mock_log)

        img_path = r'C:/Users/91980/.gemini/antigravity/brain/0a6a181f-a0dd-4f69-a5db-be4de0a1f61b/.user_uploaded/media_1793787977018_feba614f.jpg'
        if os.path.exists(img_path):
            img = cv2.imread(img_path)
            canvas = np.zeros((891, 1526, 3), dtype=np.uint8)
            canvas[0:img.shape[0], 1526-img.shape[1]:1526] = img

            r = {"x": 0, "y": 0, "w": 1526, "h": 891}
            mock_engine = MagicMock()
            mock_engine.is_stopped.return_value = False
            mock_engine._is_builder_menu_open.return_value = True
            mock_engine._sleep_interruptible.return_value = True
            scanner._engine = mock_engine

            clicks = []
            with patch.object(scanner, "_get_window_rect", return_value=r):
                with patch("builder_vision.capture_screen_rect", return_value=canvas):
                    with patch("builder_vision.send_click", side_effect=lambda x, y: clicks.append((x, y))):
                        # 1. Available pet: Frosty
                        res_frosty = scanner.select_pet("Frosty", slot_index=1, auto_open=True)
                        self.assertTrue(res_frosty["success"], f"Failed to select Frosty: {res_frosty}")
                        self.assertEqual(res_frosty["matched_name"], "Frosty")

                        # 2. Available pet: Angry Jelly
                        res_jelly = scanner.select_pet("Angry Jelly", slot_index=1, auto_open=True)
                        self.assertTrue(res_jelly["success"], f"Failed to select Angry Jelly: {res_jelly}")
                        self.assertEqual(res_jelly["matched_name"], "Angry Jelly")

                        # 3. Active ongoing pet upgrade: Spirit Fox (has green progress bar) -> filtered out!
                        res_fox = scanner.select_pet("Spirit Fox", slot_index=1, auto_open=True)
                        self.assertFalse(res_fox["success"], "Ongoing Spirit Fox should have been filtered out")

                        # 4. Town Hall gating: Slot 2 is TH8 -> Hero pets gated and rejected immediately!
                        res_th8 = scanner.select_pet("Diggy", slot_index=2, auto_open=True)
                        self.assertFalse(res_th8["success"])
                        self.assertTrue(res_th8.get("invalid_th"))
                        self.assertEqual(res_th8.get("account_th"), 8)

    def test_army_lab_selection_and_modifier_protection(self):
        import cv2, os, numpy as np
        from unittest.mock import patch, MagicMock
        scanner = ArmyLabVisionScanner(logger=self.mock_log)

        img_path = r'C:/Users/91980/.gemini/antigravity/brain/0a6a181f-a0dd-4f69-a5db-be4de0a1f61b/.user_uploaded/media_1793787923095_9febed6d.jpg'
        if os.path.exists(img_path):
            img = cv2.imread(img_path)
            canvas = np.zeros((891, 1526, 3), dtype=np.uint8)
            canvas[0:img.shape[0], 1526-img.shape[1]:1526] = img

            r = {"x": 0, "y": 0, "w": 1526, "h": 891}
            mock_engine = MagicMock()
            mock_engine.is_stopped.return_value = False
            mock_engine._is_builder_menu_open.return_value = True
            mock_engine._sleep_interruptible.return_value = True
            scanner._engine = mock_engine

            clicks = []
            with patch.object(scanner, "_get_window_rect", return_value=r):
                with patch("builder_vision.capture_screen_rect", return_value=canvas):
                    with patch("builder_vision.send_click", side_effect=lambda x, y: clicks.append((x, y))):
                        # 1. Available siege/troop: Sky Wagon
                        res_wagon = scanner.select_army_research("Sky Wagon", slot_index=1, auto_open=True)
                        self.assertTrue(res_wagon["success"], f"Failed to select Sky Wagon: {res_wagon}")
                        self.assertEqual(res_wagon["matched_name"], "Sky Wagon")

                        # 2. Available spell: Overgrowth Spell
                        res_spell = scanner.select_army_research("Overgrowth Spell", slot_index=1, auto_open=True)
                        self.assertTrue(res_spell["success"], f"Failed to select Overgrowth Spell: {res_spell}")
                        self.assertEqual(res_spell["matched_name"], "Overgrowth Spell")

                        # 3. Active ongoing lab research: Electro Dragon (has green progress bar) -> filtered out!
                        res_edrag = scanner.select_army_research("Electro Dragon", slot_index=1, auto_open=True)
                        self.assertFalse(res_edrag["success"], "Ongoing Electro Dragon should have been filtered out")

                        # 4. Modifier collision protection: Targeting "Dragon" must NOT match visible "Electro Dragon"
                        res_drag = scanner.select_army_research("Dragon", slot_index=1, auto_open=True)
                        self.assertFalse(res_drag["success"], "Targeting Dragon must not false-match Electro Dragon")

                        # 5. Town Hall gating: Root Rider requires TH15, Slot 2 is TH8 -> Rejected!
                        res_th8 = scanner.select_army_research("Root Rider", slot_index=2, auto_open=True)
                        self.assertFalse(res_th8["success"])
                        self.assertTrue(res_th8.get("invalid_th"))
                        self.assertEqual(res_th8.get("account_th"), 8)

if __name__ == '__main__':
    unittest.main()
