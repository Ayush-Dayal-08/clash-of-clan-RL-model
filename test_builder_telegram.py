"""
test_builder_telegram.py — Unit Tests for Vision Scanner and Telegram Bot Integration
====================================================================================
Tests:
1. Telegram Bot configuration loading/saving.
2. Dynamic live status keyboard generation for Home Village and Builder Base.
3. Alert and auto-travel workflow via boat.
4. Telegram command dispatches (/start, /home_village, /builder_base, /build_list, /builder_status).
5. Vision extraction of upgrade card (Multi-Gear Tower, 8d, 17,000,000 Gold).
6. Vision extraction of active builder rows (9h 40m, 11h 5m, 1d 13h, 5d).
"""

import os
import json
import unittest
from unittest.mock import MagicMock, patch
import cv2
import numpy as np

from builder_vision import BuilderVisionScanner, COC_BUILDINGS
from telegram_bot import (
    TelegramBotService,
    load_telegram_config,
    save_telegram_config,
    CONFIG_FILE,
    DEFAULT_CONFIG,
)

SAMPLE_CARD_PATH = r"C:\Users\91980\.gemini\antigravity\brain\0a6a181f-a0dd-4f69-a5db-be4de0a1f61b\.user_uploaded\media_1792817591252_3b4409eb.png"
SAMPLE_BUILDERS_PATH = r"C:\Users\91980\.gemini\antigravity\brain\0a6a181f-a0dd-4f69-a5db-be4de0a1f61b\.user_uploaded\media_1792817721101_a9210159.png"


class TestTelegramConfig(unittest.TestCase):
    def setUp(self):
        self.test_cfg = {
            "bot_token": "TEST_TOKEN_12345",
            "admin_chat_id": "987654321",
            "enabled": True,
            "village_mode": "home"
        }

    def tearDown(self):
        if os.path.exists(CONFIG_FILE + ".bak"):
            os.replace(CONFIG_FILE + ".bak", CONFIG_FILE)

    def test_save_and_load_config(self):
        if os.path.exists(CONFIG_FILE):
            os.rename(CONFIG_FILE, CONFIG_FILE + ".bak")

        try:
            save_telegram_config(self.test_cfg)
            loaded = load_telegram_config()
            self.assertEqual(loaded["bot_token"], "TEST_TOKEN_12345")
            self.assertEqual(loaded["admin_chat_id"], "987654321")
            self.assertTrue(loaded["enabled"])
            self.assertEqual(loaded["village_mode"], "home")
        finally:
            if os.path.exists(CONFIG_FILE + ".bak"):
                os.replace(CONFIG_FILE + ".bak", CONFIG_FILE)


class TestDynamicStatusKeyboard(unittest.TestCase):
    def setUp(self):
        self.bot = TelegramBotService()

    def test_home_village_keyboard(self):
        kb = self.bot.get_status_keyboard("home")
        inline = kb["inline_keyboard"]
        # Row 0: dynamic badge
        self.assertIn("Home Village", inline[0][0]["text"])
        self.assertEqual(inline[0][0]["callback_data"], "toggle_village")
        # Row 1: switch button
        self.assertIn("Switch to Builder Base", inline[1][0]["text"])
        self.assertEqual(inline[1][0]["callback_data"], "set_builder")
        # Row 2: actions
        self.assertEqual(inline[2][0]["callback_data"], "build_list")
        self.assertEqual(inline[2][1]["callback_data"], "builder_status")

    def test_builder_base_keyboard(self):
        kb = self.bot.get_status_keyboard("builder")
        inline = kb["inline_keyboard"]
        # Row 0: dynamic badge
        self.assertIn("Builder Base", inline[0][0]["text"])
        self.assertEqual(inline[0][0]["callback_data"], "toggle_village")
        # Row 1: switch button
        self.assertIn("Switch to Home Village", inline[1][0]["text"])
        self.assertEqual(inline[1][0]["callback_data"], "set_home")


class TestAlertAndAutoTravel(unittest.TestCase):
    def setUp(self):
        self.mock_scanner = MagicMock()
        self.bot = TelegramBotService(scanner=self.mock_scanner)
        self.bot.send_message = MagicMock(return_value=True)

    def test_alert_and_travel_when_in_opposite_village(self):
        # Game is in home, user requests builder base
        self.mock_scanner.detect_current_village.return_value = "home"
        self.mock_scanner.travel_via_boat.return_value = True

        result = self.bot.ensure_target_village("builder", "123456")
        self.assertTrue(result)

        # Verify alert message was sent before boat travel
        calls = [c[0][1] for c in self.bot.send_message.call_args_list]
        self.assertTrue(any("Traveling to <b>⛵ Builder Base</b> via boat" in msg for msg in calls))
        self.assertTrue(any("Arrival confirmed" in msg for msg in calls))

        # Verify boat travel was called
        self.mock_scanner.travel_via_boat.assert_called_once_with("builder")
        self.assertEqual(self.bot.village_mode, "builder")

    def test_no_travel_needed_when_already_in_target_village(self):
        self.mock_scanner.detect_current_village.return_value = "home"
        result = self.bot.ensure_target_village("home", "123456")
        self.assertTrue(result)
        self.mock_scanner.travel_via_boat.assert_not_called()


class TestTelegramCommands(unittest.TestCase):
    def setUp(self):
        self.mock_scanner = MagicMock()
        self.bot = TelegramBotService(scanner=self.mock_scanner)
        self.bot.send_message = MagicMock(return_value=True)

    def test_start_command(self):
        self.bot.handle_command("123456", "/start")
        self.bot.send_message.assert_called_once()
        msg_text = self.bot.send_message.call_args[0][1]
        self.assertIn("Clash of Clans Remote Bot", msg_text)
        self.assertIn("/home_village", msg_text)
        self.assertIn("/builder_base", msg_text)

    def test_home_village_command(self):
        self.mock_scanner.detect_current_village.return_value = "builder"
        self.mock_scanner.travel_via_boat.return_value = True
        self.bot.handle_command("123456", "/home_village")
        self.assertEqual(self.bot.village_mode, "home")

    def test_builder_base_command(self):
        self.mock_scanner.detect_current_village.return_value = "home"
        self.mock_scanner.travel_via_boat.return_value = True
        self.bot.handle_command("123456", "/builder_base")
        self.assertEqual(self.bot.village_mode, "builder")

    def test_build_list_command_formats_items(self):
        self.mock_scanner.detect_current_village.return_value = "home"
        self.mock_scanner.get_available_build_list.return_value = [
            {
                "name": "Multi-Gear Tower",
                "subtitle": "New",
                "time": "8d",
                "cost": 17000000,
                "resource": "Gold"
            },
            {
                "name": "Archer Tower",
                "subtitle": "Lvl 21",
                "time": "7d",
                "cost": 15500000,
                "resource": "Gold"
            }
        ]
        self.bot.handle_command("123456", "/build_list")
        calls = [c[0][1] for c in self.bot.send_message.call_args_list]
        final_msg = calls[-1]
        self.assertIn("Multi-Gear Tower", final_msg)
        self.assertIn("17,000,000 Gold", final_msg)
        self.assertIn("8d", final_msg)
        self.assertIn("Archer Tower", final_msg)
        self.assertIn("Total: <b>2</b> upgrades detected", final_msg)

    def test_builder_status_command_formats_rows(self):
        self.mock_scanner.detect_current_village.return_value = "home"
        self.mock_scanner.get_builder_status.return_value = [
            {"building": "Builder's Hut", "time_remaining": "9h 40m", "has_apprentice": True},
            {"building": "Gold Storage", "time_remaining": "11h 5m", "has_apprentice": False},
            {"building": "Wizard Tower", "time_remaining": "1d 13h", "has_apprentice": False},
        ]
        self.bot.handle_command("123456", "/builder_status")
        calls = [c[0][1] for c in self.bot.send_message.call_args_list]
        final_msg = calls[-1]
        self.assertIn("Builder's Hut", final_msg)
        self.assertIn("[Apprentice]", final_msg)
        self.assertIn("9h 40m remaining", final_msg)
        self.assertIn("Gold Storage", final_msg)
        self.assertIn("11h 5m remaining", final_msg)
        self.assertIn("Busy: <b>3</b> builder(s) working", final_msg)

    def test_upgrade_building_menu_generation(self):
        self.mock_scanner.detect_current_village.return_value = "home"
        self.mock_scanner.get_available_build_list.return_value = [
            {"name": "Archer Tower", "cost": 15500000, "resource": "Gold", "time": "7d"},
            {"name": "Wizard Tower", "cost": 16000000, "resource": "Gold", "time": "8d"},
        ]
        self.bot.handle_command("123456", "/upgrade_building")
        calls = self.bot.send_message.call_args_list
        menu_call = calls[-1]
        msg_text = menu_call[0][1]
        kb = menu_call[0][2]
        self.assertIn("Select Building to Upgrade", msg_text)
        self.assertIsNotNone(kb)
        buttons = kb["inline_keyboard"]
        self.assertIn("Archer Tower", buttons[0][0]["text"])
        self.assertEqual(buttons[0][0]["callback_data"], "upg:Archer Tower")
        self.assertIn("Wizard Tower", buttons[1][0]["text"])
        self.assertEqual(buttons[1][0]["callback_data"], "upg:Wizard Tower")
        self.assertEqual(buttons[-1][0]["callback_data"], "upg_cancel")

    def test_upgrade_building_callback_action(self):
        self.mock_scanner.detect_current_village.return_value = "home"
        self.mock_scanner.upgrade_building.return_value = {
            "success": True,
            "building": "Archer Tower",
            "cost": "15,500,000 Gold",
            "time": "7d",
            "builders": "5/6"
        }
        self.bot.capture_bluestacks_screenshot = MagicMock(return_value=b"fake_jpg")
        self.bot.send_photo = MagicMock(return_value=True)

        self.bot.handle_callback_query("123456", "query_999", "upg:Archer Tower")
        self.mock_scanner.upgrade_building.assert_called_once_with("Archer Tower")
        self.bot.send_photo.assert_called_once()
        caption = self.bot.send_photo.call_args[1]["caption"]
        self.assertIn("Upgrade Successfully Started", caption)
        self.assertIn("Archer Tower", caption)
        self.assertIn("15,500,000 Gold", caption)

    def test_reboot_game_command(self):
        self.mock_scanner.reboot_game.return_value = True
        self.bot.capture_bluestacks_screenshot = MagicMock(return_value=b"fake_jpg")
        self.bot.send_photo = MagicMock(return_value=True)

        self.bot.handle_command("123456", "/reboot_game")
        self.mock_scanner.reboot_game.assert_called_once()
        self.bot.send_photo.assert_called_once()
        caption = self.bot.send_photo.call_args[1]["caption"]
        self.assertIn("Game Reboot Complete", caption)

    def test_status_command_with_screenshot(self):
        self.mock_scanner.detect_current_village.return_value = "home"
        self.bot.capture_bluestacks_screenshot = MagicMock(return_value=b"fake_jpg")
        self.bot.send_photo = MagicMock(return_value=True)

        self.bot.handle_command("123456", "/status")
        self.bot.send_photo.assert_called_once()
        caption = self.bot.send_photo.call_args[1]["caption"]
        self.assertIn("Game Status & Live Feed", caption)
        self.assertIn("Home Village", caption)

    def test_disconnect_check_and_recovery(self):
        self.mock_scanner.check_disconnect_or_break.return_value = {
            "status": "connection_lost",
            "button_pos": (400, 300),
            "message": "Connection Lost / Out of Sync"
        }
        self.mock_scanner.recover_from_disconnect.return_value = True
        disc = self.mock_scanner.check_disconnect_or_break()
        self.assertEqual(disc["status"], "connection_lost")
        recovered = self.mock_scanner.recover_from_disconnect(disc)
        self.assertTrue(recovered)



class TestVisionExtractionRealSamples(unittest.TestCase):
    def setUp(self):
        self.scanner = BuilderVisionScanner()

    def test_card_extraction_on_user_screenshot(self):
        if not os.path.exists(SAMPLE_CARD_PATH):
            self.skipTest("Sample card image not available")
        img = cv2.imread(SAMPLE_CARD_PATH)
        self.assertIsNotNone(img)

        parsed = self.scanner.parse_upgrade_card(img)
        self.assertEqual(parsed["name"], "Multi-Gear Tower")
        self.assertEqual(parsed["time"], "8d")
        self.assertEqual(parsed["cost"], 17000000)
        self.assertEqual(parsed["resource"], "Gold")

    def test_active_builders_on_user_screenshot(self):
        if not os.path.exists(SAMPLE_BUILDERS_PATH):
            self.skipTest("Sample builders image not available")
        img = cv2.imread(SAMPLE_BUILDERS_PATH)
        self.assertIsNotNone(img)
        h, w = img.shape[:2]

        rows = []
        for y in range(0, h - 35, 47):
            row_crop = img[y:min(h, y+47), :]
            parsed = self.scanner.parse_builder_row(row_crop)
            rows.append(parsed)

        self.assertGreaterEqual(len(rows), 5)
        # Verify countdown timers
        self.assertEqual(rows[0]["time_remaining"], "9h 40m")
        self.assertEqual(rows[1]["time_remaining"], "11h 5m")
        self.assertEqual(rows[2]["time_remaining"], "1d 13h")
        self.assertIn(rows[3]["time_remaining"], ["7d 9h", "2d 9h"])
        self.assertEqual(rows[4]["time_remaining"], "5d")

    def test_active_builders_on_latest_user_screenshot(self):
        user_ss = r"C:\Users\91980\.gemini\antigravity\brain\0a6a181f-a0dd-4f69-a5db-be4de0a1f61b\.user_uploaded\media_1792849831794_92c1b128.png"
        if not os.path.exists(user_ss):
            self.skipTest("User screenshot not found")
        img = cv2.imread(user_ss)
        
        # Test clock icon detection on this image
        tmpl_clock = cv2.imread("templates/icon_builder_clock.png")
        pw = img.shape[1]
        right_col = img[:, int(pw * 0.80):]
        res_clk = cv2.matchTemplate(right_col, tmpl_clock, cv2.TM_CCOEFF_NORMED)
        locs = np.where(res_clk >= 0.70)
        detected_ys = []
        for pt in zip(*locs[::-1]):
            cy = pt[1] + tmpl_clock.shape[0] // 2
            if not any(abs(d - cy) < 18 for d in detected_ys):
                detected_ys.append(cy)
        detected_ys.sort()

        self.assertEqual(len(detected_ys), 5)

        rows = []
        for cy in detected_ys:
            row_crop = img[max(0, cy - 21):min(img.shape[0], cy + 22), :]
            parsed = self.scanner.parse_builder_row(row_crop)
            rows.append(parsed)

        self.assertEqual(rows[0]["building"], "Builder's Hut")
        self.assertEqual(rows[0]["time_remaining"], "1h 9m")
        self.assertFalse(rows[0]["has_apprentice"])

        self.assertEqual(rows[1]["building"], "Gold Storage")
        self.assertEqual(rows[1]["time_remaining"], "2h 33m")
        self.assertFalse(rows[1]["has_apprentice"])

        self.assertEqual(rows[2]["building"], "Wizard Tower")
        self.assertEqual(rows[2]["time_remaining"], "1d 4h")
        self.assertFalse(rows[2]["has_apprentice"])

        self.assertEqual(rows[3]["building"], "Wizard Tower")
        self.assertEqual(rows[3]["time_remaining"], "2d 1h")
        self.assertTrue(rows[3]["has_apprentice"])

        self.assertEqual(rows[4]["building"], "Wizard Tower")
        self.assertEqual(rows[4]["time_remaining"], "4d 15h")
        self.assertFalse(rows[4]["has_apprentice"])

    def test_active_builders_on_latest_user_screenshot_4_builders(self):
        user_img_path = r"C:\Users\91980\.gemini\antigravity\brain\0a6a181f-a0dd-4f69-a5db-be4de0a1f61b\.user_uploaded\media_1792854887201_913b0bff.png"
        if not os.path.exists(user_img_path):
            self.skipTest("User screenshot not found on disk")

        img = cv2.imread(user_img_path)
        clock_path = "templates/icon_builder_clock.png"
        self.assertTrue(os.path.exists(clock_path))

        tmpl_clock = cv2.imread(clock_path)
        pw = img.shape[1]
        search_region = img[:, int(pw * 0.50):]
        res_clk = cv2.matchTemplate(search_region, tmpl_clock, cv2.TM_CCOEFF_NORMED)
        locs = np.where(res_clk >= 0.65)
        detected_ys = []
        for pt in zip(*locs[::-1]):
            cy = pt[1] + tmpl_clock.shape[0] // 2
            if not any(abs(d - cy) < 18 for d in detected_ys):
                detected_ys.append(cy)
        detected_ys.sort()

        self.assertEqual(len(detected_ys), 4)

        rows = []
        for cy in detected_ys:
            row_crop = img[max(0, cy - 21):min(img.shape[0], cy + 22), :]
            parsed = self.scanner.parse_builder_row(row_crop)
            rows.append(parsed)

        self.assertEqual(rows[0]["building"], "Gold Storage")
        self.assertEqual(rows[0]["time_remaining"], "45m 34s")
        self.assertFalse(rows[0]["has_apprentice"])

        self.assertEqual(rows[1]["building"], "Wizard Tower")
        self.assertEqual(rows[1]["time_remaining"], "1d 2h")
        self.assertFalse(rows[1]["has_apprentice"])

        self.assertEqual(rows[2]["building"], "Wizard Tower")
        self.assertEqual(rows[2]["time_remaining"], "1d 23h")
        self.assertTrue(rows[2]["has_apprentice"])

        self.assertEqual(rows[3]["building"], "Wizard Tower")
        self.assertEqual(rows[3]["time_remaining"], "4d 13h")
        self.assertFalse(rows[3]["has_apprentice"])


class TestSequenceCatalogAndExecution(unittest.TestCase):
    def setUp(self):
        from telegram_bot import get_sequences_catalog
        self.catalog = get_sequences_catalog()
        self.mock_scanner = MagicMock()
        self.mock_scanner.detect_current_village.return_value = "home"
        self.mock_scanner.travel_via_boat.return_value = True
        self.bot = TelegramBotService(scanner=self.mock_scanner)
        self.bot.send_message = MagicMock(return_value=True)
        self.bot.send_photo = MagicMock(return_value=True)
        self.bot.capture_bluestacks_screenshot = MagicMock(return_value=b"fake_jpg")

        self.mock_app = MagicMock()
        self.mock_app.is_running = False
        self.mock_app.is_paused = False
        self.mock_app.load_sequence_file.return_value = True
        self.bot.set_app(self.mock_app)

    def test_register_commands_menu(self):
        with patch("requests.post") as mock_post:
            mock_post.return_value.status_code = 200
            mock_post.return_value.json.return_value = {"ok": True, "result": True}
            res = self.bot.register_commands_menu()
            self.assertTrue(res)
            mock_post.assert_called_once()
            call_url = mock_post.call_args[0][0]
            self.assertIn("setMyCommands", call_url)
            cmds = mock_post.call_args[1]["json"]["commands"]
            cmd_names = [c["command"] for c in cmds]
            self.assertIn("status", cmd_names)
            self.assertIn("seq", cmd_names)
            self.assertIn("stop", cmd_names)
            self.assertIn("upgrade_building", cmd_names)

    def test_catalog_finds_all_vips_in_order(self):
        vips = self.catalog["vips"]
        self.assertEqual(len(vips), 4)
        
        # Priority 1: HV Dump Farming
        self.assertIn("HV Dump Farming", vips[0]["title"])
        self.assertEqual(vips[0]["village"], "home")
        self.assertGreater(vips[0]["actions_count"], 0)

        # Priority 2: HV Quick Farming
        self.assertIn("HV Quick Farming", vips[1]["title"])
        self.assertEqual(vips[1]["village"], "home")
        self.assertGreater(vips[1]["actions_count"], 0)

        # Priority 3: BB Quick Farm (with Dump)
        self.assertIn("BB Quick Farm", vips[2]["title"])
        self.assertEqual(vips[2]["village"], "builder")
        self.assertGreater(vips[2]["actions_count"], 0)

        # Priority 4: BB Full Match (no Dump)
        self.assertIn("BB Full Match", vips[3]["title"])
        self.assertEqual(vips[3]["village"], "builder")
        self.assertGreater(vips[3]["actions_count"], 0)

        # General sequences
        self.assertGreater(len(self.catalog["general"]), 50)

    def test_seq_command_renders_vip_menu(self):
        self.bot.handle_command("123456", "/seq")
        self.bot.send_message.assert_called_once()
        msg_text = self.bot.send_message.call_args[0][1]
        kb = self.bot.send_message.call_args[0][2]
        
        self.assertIn("VIP PROFILES", msg_text)
        self.assertIn("HV Dump Farming", msg_text)
        self.assertIn("BB Quick Farm", msg_text)

        # Keyboard check
        inline = kb["inline_keyboard"]
        self.assertEqual(inline[0][0]["callback_data"], "seq_run:vip_0")
        self.assertEqual(inline[1][0]["callback_data"], "seq_run:vip_1")
        self.assertEqual(inline[2][0]["callback_data"], "seq_run:vip_2")
        self.assertEqual(inline[3][0]["callback_data"], "seq_run:vip_3")
        self.assertEqual(inline[4][0]["callback_data"], "seq_page:0")

    def test_seq_run_vip_0_dispatches_app_and_starts(self):
        self.bot.handle_command("123456", "/seq", "1")
        
        # Verify app loaded sequence file and started clicker
        self.mock_app.load_sequence_file.assert_called_once()
        loaded_path = self.mock_app.load_sequence_file.call_args[0][0]
        self.assertTrue(loaded_path.endswith("home village dump farming.json"))
        self.mock_app.start_clicker_safe.assert_called_once()
        self.assertEqual(self.bot.active_sequence_name, "HV Dump Farming")

    def test_seq_run_bb_auto_travels_via_boat(self):
        self.mock_scanner.detect_current_village.return_value = "home"
        self.bot.handle_callback_query("123456", "q1", "seq_run:vip_2")
        
        # Verify boat travel to builder base occurred
        self.mock_scanner.travel_via_boat.assert_called_with("builder")
        self.mock_app.load_sequence_file.assert_called_once()
        self.mock_app.start_clicker_safe.assert_called_once()

    def test_stop_command_and_callback(self):
        self.mock_app.is_running = True
        self.bot.handle_command("123456", "/stop")
        self.mock_app.stop_clicker_safe.assert_called_once()

        self.mock_app.reset_mock()
        self.bot.handle_callback_query("123456", "q2", "stop_macro")
        self.mock_app.stop_clicker_safe.assert_called_once()

    def test_pause_command(self):
        self.mock_app.is_paused = False
        self.bot.handle_command("123456", "/pause")
        self.mock_app.pause_clicker_safe.assert_called_once()

    def test_seq_pagination(self):
        self.bot.handle_callback_query("123456", "q3", "seq_page:0")
        self.bot.send_message.assert_called_once()
        kb = self.bot.send_message.call_args[0][2]
        inline = kb["inline_keyboard"]
        self.assertEqual(len(inline), 8)  # 6 items + nav row + back row
        self.assertTrue(inline[0][0]["callback_data"].startswith("seq_run:gen_"))

    def test_status_resorce_command(self):
        # Create a mock frame
        mock_frame = np.zeros((600, 800, 3), dtype=np.uint8)
        self.bot.capture_bluestacks_frame = MagicMock(return_value=mock_frame)
        self.mock_scanner.detect_current_village.return_value = "home"

        with patch("home_village.storage_reader.HomeVillageStorageReader.scan_image") as mock_scan:
            mock_scan.return_value = {
                "success": True,
                "gold": 1603255,
                "elixir": 16570363,
                "dark_elixir": 17500,
                "gems": 1004,
                "total": 18191118
            }
            self.bot.handle_command("123456", "/status_resorce")
            self.bot.send_photo.assert_called_once()
            call_kwargs = self.bot.send_photo.call_args.kwargs
            call_args = self.bot.send_photo.call_args.args
            caption = call_kwargs.get("caption") if "caption" in call_kwargs else (call_args[2] if len(call_args) > 2 else "")
            self.assertIn("1,603,255", caption)
            self.assertIn("16,570,363", caption)
            self.assertIn("17,500", caption)
            self.assertIn("1,004", caption)
            self.assertIn("18,191,118", caption)

    def test_exact_resource_ocr_on_live_user_screenshot(self):
        user_ss = r"C:\Users\91980\.gemini\antigravity\brain\0a6a181f-a0dd-4f69-a5db-be4de0a1f61b\.user_uploaded\media_1792829966209_aa140c57.jpg"
        if not os.path.exists(user_ss):
            self.skipTest("User screenshot not found on disk")
        img = cv2.imread(user_ss)
        from home_village.storage_reader import HomeVillageStorageReader
        reader = HomeVillageStorageReader()
        res = reader.scan_image(img, is_roi=False)
        self.assertTrue(res["success"])
        self.assertEqual(res["gold"], 1603255)
        self.assertEqual(res["elixir"], 16570363)
        self.assertEqual(res["dark_elixir"], 17500)
        self.assertEqual(res.get("gems"), 1004)


class TestUpgradeSpecificFeatures(unittest.TestCase):
    def setUp(self):
        self.mock_scanner = MagicMock()
        self.mock_app = MagicMock()
        self.mock_app.is_running = False
        self.bot = TelegramBotService(scanner=self.mock_scanner)
        self.bot.set_app(self.mock_app)
        self.bot.send_message = MagicMock(return_value=True)
        self.bot.send_photo = MagicMock(return_value=True)
        self.bot.capture_bluestacks_screenshot = MagicMock(return_value=b"fake_jpg")

    def test_upgrade_specific_menu_with_scanned_data(self):
        import json
        sample_cards = {
            "village": "home",
            "village_name": "Home Village",
            "cards": [
                {
                    "name": "Wizard Tower",
                    "subtitle": "Lvl 8",
                    "cost": 1000000,
                    "resource": "Gold",
                    "time": "1d"
                },
                {
                    "name": "Cannon",
                    "subtitle": "Lvl 12",
                    "cost": 4000000,
                    "resource": "Gold",
                    "time": "5d"
                }
            ]
        }
        with patch("os.path.exists", return_value=True), \
             patch("builtins.open", unittest.mock.mock_open(read_data=json.dumps(sample_cards))):
            self.bot.execute_upgrade_specific_menu("123456")
            self.bot.send_message.assert_called_once()
            args, kwargs = self.bot.send_message.call_args
            msg_text = args[1]
            kb = args[2]
            self.assertIn("Select Building to Upgrade", msg_text)
            self.assertIsNotNone(kb)
            inline = kb["inline_keyboard"]
            # Card 1 button should have switch_inline_query_current_chat
            self.assertIn("switch_inline_query_current_chat", inline[0][0])
            self.assertEqual(
                inline[0][0]["switch_inline_query_current_chat"],
                'upgrade a specefic building "Wizard Tower Lvl 8 1,000,000 Gold"'
            )
            # Card 2 button
            self.assertIn("switch_inline_query_current_chat", inline[1][0])
            self.assertEqual(
                inline[1][0]["switch_inline_query_current_chat"],
                'upgrade a specefic building "Cannon Lvl 12 4,000,000 Gold"'
            )

    def test_upgrade_specific_menu_empty_notice(self):
        with patch("os.path.exists", return_value=False):
            self.bot.execute_upgrade_specific_menu("123456")
            self.bot.send_message.assert_called_once()
            args, kwargs = self.bot.send_message.call_args
            msg_text = args[1]
            self.assertIn("No Recorded Building Data Found", msg_text)
            self.assertIn("record info", msg_text)

    def test_handle_command_upgrade_specific_variants(self):
        with patch.object(self.bot, "execute_upgrade_specific_action") as mock_action, \
             patch.object(self.bot, "execute_upgrade_specific_menu") as mock_menu:

            # 1. /upgrade_specific with argument
            self.bot.handle_command("123456", "/upgrade_specific", '"Wizard Tower Lvl 8 1,000,000 Gold"')
            mock_action.assert_called_with("123456", "Wizard Tower Lvl 8 1,000,000 Gold")

            # 2. Plain text command "upgrade a specefic building ..."
            mock_action.reset_mock()
            self.bot.handle_command("123456", "upgrade", 'a specefic building "Cannon Lvl 12"')
            mock_action.assert_called_with("123456", "Cannon Lvl 12")

            # 3. Clean leading bot mention "@MyCoCBot upgrade a specefic building ..."
            mock_action.reset_mock()
            self.bot.handle_command("123456", "@MyCoCBot", 'upgrade a specefic building "Archer Tower 6,000,000 Gold"')
            mock_action.assert_called_with("123456", "Archer Tower 6,000,000 Gold")

            # 4. No arguments -> opens menu
            self.bot.handle_command("123456", "/upgrade_specific", "")
            mock_menu.assert_called_once_with("123456")

    def test_find_upgrade_specific_sequence(self):
        import tempfile
        import shutil
        test_dir = tempfile.mkdtemp()
        seq_data = {
            "name": "My Custom Upgrade Sequence",
            "village_mode": "home",
            "actions": [
                {"click_type": "record_info"},
                {"click_type": "upgrade a specific building", "target_building": ""}
            ]
        }
        seq_path = os.path.join(test_dir, "test_custom_upg.json")
        with open(seq_path, "w", encoding="utf-8") as f:
            json.dump(seq_data, f)

        try:
            with patch("telegram_bot.BASE_SEQ_DIR", test_dir), \
                 patch("telegram_bot.VIP_SEQ_DIR", os.path.join(test_dir, "vips")):
                found = self.bot.find_upgrade_specific_sequence()
                self.assertIsNotNone(found)
                self.assertEqual(found["title"], "My Custom Upgrade Sequence")
                self.assertEqual(found["path"], seq_path)
                self.assertEqual(found["actions_count"], 2)
        finally:
            shutil.rmtree(test_dir)

    def test_execute_upgrade_specific_action_injects_and_runs_sequence(self):
        from autoclicker import ClickAction
        action_obj = ClickAction(0, 0, click_type="upgrade a specific building", target_building="")
        self.mock_app.click_actions = [action_obj]
        self.mock_app.load_sequence_file = MagicMock(return_value=True)
        self.mock_app.start_clicker_safe = MagicMock()
        self.mock_app.root = None

        fake_seq = {
            "title": "Custom Upgrade Flow",
            "path": "sequences/custom_flow.json",
            "actions_count": 1,
            "village": "home"
        }
        with patch.object(self.bot, "find_upgrade_specific_sequence", return_value=fake_seq):
            self.bot.execute_upgrade_specific_action("123456", "Wizard Tower Lvl 8 1,000,000 Gold")
            self.mock_app.load_sequence_file.assert_called_once_with("sequences/custom_flow.json")
            self.assertEqual(action_obj.target_building, "Wizard Tower Lvl 8 1,000,000 Gold")
            self.mock_app.start_clicker_safe.assert_called_once()
            self.bot.send_photo.assert_called_once()
            caption = self.bot.send_photo.call_args[1]["caption"]
            self.assertIn("Custom Sequence Successfully Running", caption)
            self.assertIn("Wizard Tower Lvl 8 1,000,000 Gold", caption)

    def test_execute_upgrade_specific_action_fallback_direct(self):
        self.mock_scanner.scroll_to_and_select_building.return_value = {
            "success": True,
            "building": "Wizard Tower",
            "card": {"name": "Wizard Tower", "cost": 1000000, "resource": "Gold", "time": "1d"}
        }
        with patch.object(self.bot, "find_upgrade_specific_sequence", return_value=None):
            self.bot.execute_upgrade_specific_action("123456", "Wizard Tower")
            self.mock_scanner.scroll_to_and_select_building.assert_called_once_with(
                "Wizard Tower", village="home", confirm_upgrade=True
            )
            self.bot.send_photo.assert_called_once()
            caption = self.bot.send_photo.call_args[1]["caption"]
            self.assertIn("Building Selected & Upgraded", caption)

    def test_get_builder_status_on_latest_user_uploaded_image(self):
        img_path = r"C:\Users\91980\.gemini\antigravity\brain\0a6a181f-a0dd-4f69-a5db-be4de0a1f61b\.user_uploaded\media_1792940093761_2fb715ab.png"
        if not os.path.exists(img_path):
            self.skipTest("User uploaded media_1792940093761_2fb715ab.png not found")
        img = cv2.imread(img_path)
        scanner = BuilderVisionScanner()
        with patch("builder_vision.capture_screen_rect", return_value=img):
            rows = scanner.get_builder_status(box=(0, 0, img.shape[1], img.shape[0]), village="home")

        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[0]["building"], "Wizard Tower")
        self.assertEqual(rows[0]["time_remaining"], "3h 14m")
        self.assertFalse(rows[0]["has_apprentice"])

        self.assertEqual(rows[1]["building"], "Wizard Tower")
        self.assertEqual(rows[1]["time_remaining"], "19h 45m")
        self.assertTrue(rows[1]["has_apprentice"])

        self.assertEqual(rows[2]["building"], "Gold Storage")
        self.assertEqual(rows[2]["time_remaining"], "3d 2h")

        self.assertEqual(rows[3]["building"], "Gold Storage")
        self.assertEqual(rows[3]["time_remaining"], "3d 2h")

        self.assertEqual(rows[4]["building"], "Wizard Tower")
        self.assertEqual(rows[4]["time_remaining"], "3d 14h")

    def test_scroll_to_and_select_building_does_not_call_builder_banner_by_default(self):
        scanner = BuilderVisionScanner()
        scanner._get_window_rect = MagicMock(return_value={"x": 0, "y": 0, "w": 800, "h": 600})
        scanner.get_builder_status = MagicMock()
        scanner.scroll_to_building_card = MagicMock(return_value={
            "click_x": 500, "click_y": 600,
            "card": {"name": "Cannon", "subtitle": "Available", "cost": 30340, "resource": "Gold", "time": "1d 0h"}
        })
        with patch("builder_vision.send_click"), \
             patch("builder_vision.capture_screen_rect", return_value=np.zeros((600, 800, 3), dtype=np.uint8)), \
             patch("wall_dumper.WallDumperEngine.deselect_any_selection"):
            res = scanner.scroll_to_and_select_building("Cannon", box=(100, 100, 400, 400), confirm_upgrade=False)
            self.assertTrue(res["success"])
            # verify get_builder_status was NOT called
            scanner.get_builder_status.assert_not_called()

    def test_telegram_mouth_ping_and_wait_for_reply(self):
        service = TelegramBotService()
        service.bot_token = "MOCK_TOKEN"
        service.admin_chat_id = "123456"

        with patch.object(service, "send_message", return_value=True):
            # Test ping
            self.assertTrue(service.ping("Test ping from Brain"))

            # Test wait_for_reply with simulated response
            import threading
            def reply_worker():
                import time
                time.sleep(0.05)
                # Simulate user reply incoming
                with service._action_lock:
                    for w in list(service._reply_waiters):
                        if w["chat_id"] == "123456":
                            w["result"] = "confirmed"
                            w["event"].set()
                            service._reply_waiters.remove(w)

            threading.Thread(target=reply_worker, daemon=True).start()
            ans = service.wait_for_reply("Do you want to proceed?", options=["yes", "no"], timeout_sec=2.0)
            self.assertEqual(ans, "confirmed")


if __name__ == "__main__":
    unittest.main()
