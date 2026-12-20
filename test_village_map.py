"""
test_village_map.py — Unit tests for Village Map command, queueing, and clipboard execution
"""

import unittest
from unittest.mock import MagicMock, patch
import json
import os

from telegram_bot import TelegramBotService
from village_data_analyzer import VillageAnalyzer

class TestVillageMapIntegration(unittest.TestCase):
    def setUp(self):
        self.mock_app = MagicMock()
        self.mock_app.is_running = False
        self.mock_app.pending_cycle_task = None
        self.bot = TelegramBotService()
        self.bot.send_message = MagicMock(return_value=True)
        self.bot.set_app(self.mock_app)

    def test_village_map_command_idle_triggers_subroutine(self):
        with patch("threading.Thread") as mock_thread:
            self.bot.handle_command("123456", "/village_map")
            
            # Should send "Mapping Village..." notification
            self.bot.send_message.assert_called_once()
            args = self.bot.send_message.call_args[0]
            self.assertEqual(args[0], "123456")
            self.assertIn("Mapping Village", args[1])
            
            # Should start background thread for run_village_map_subroutine
            mock_thread.assert_called_once()

    def test_village_map_command_queued_when_macro_running(self):
        self.mock_app.is_running = True
        
        self.bot.handle_command("123456", "/village_map")
        
        # Must NOT start execution immediately; must set pending_cycle_task
        self.assertEqual(self.mock_app.pending_cycle_task, ("village_map", "123456"))
        
        # Must notify user that it's queued for cycle completion
        self.bot.send_message.assert_called_once()
        args = self.bot.send_message.call_args[0]
        self.assertIn("Village Map Queued", args[1])
        self.assertIn("not interrupt", args[1])

    def test_village_map_callback_query(self):
        with patch("threading.Thread") as mock_thread:
            self.bot.handle_callback_query("cb_1", "123456", "village_map")
            self.bot.send_message.assert_called_once()
            self.assertIn("Mapping Village", self.bot.send_message.call_args[0][1])

    def test_village_map_formatting_content(self):
        analyzer = VillageAnalyzer("coc_game_data.json")
        sample_json = {
            "tag": "#TESTVILLAGE",
            "buildings": [
                {"data": 1000001, "lvl": 17}, # TH 17
                {"data": 1000008, "lvl": 21}, # Cannon 21 (Max)
                {"data": 1000011, "lvl": 16, "timer": 18000, "helper_recurrent": True}, # Wizard Tower 16
            ],
            "units": [
                {"data": 4000059, "lvl": 5, "timer": 100000}
            ],
            "pets": [
                {"data": 73000010, "lvl": 8, "timer": 50000}
            ],
            "helpers": [
                {"data": 93000000, "lvl": 5, "helper_cooldown": 7200}
            ]
        }
        summary = analyzer.parse_village(sample_json)
        msgs = analyzer.format_telegram_messages(summary)
        
        self.assertEqual(len(msgs), 2)
        # Message 1 assertions
        self.assertIn("VILLAGE MAP & STATUS REPORT", msgs[0])
        self.assertIn("#TESTVILLAGE", msgs[0])
        self.assertIn("Town Hall:</b> 17", msgs[0])
        self.assertIn("Home Builders (1/6 Busy)", msgs[0])
        self.assertIn("Wizard Tower", msgs[0])
        self.assertIn("Apprentice", msgs[0])
        self.assertIn("Laboratory Status", msgs[0])
        self.assertIn("Pet House Status", msgs[0])
        
        # Message 2 assertions
        self.assertIn("Available Upgrades", msgs[1])
        self.assertIn("Maxed for Town Hall 17", msgs[1])
        self.assertIn("Fully Maxed Structures", msgs[1])

    def test_run_village_map_subroutine_success(self):
        from autoclicker import AutoClickerApp
        app = MagicMock(spec=AutoClickerApp)
        # Bind the real method to the mock app
        app.run_standalone_sequence = MagicMock(return_value=True)
        app._log = MagicMock()
        mock_bot = MagicMock()
        app.telegram_bot = mock_bot
        app.last_village_summary = None

        sample_json_str = json.dumps({
            "tag": "#TESTVILLAGE",
            "buildings": [
                {"data": 1000001, "lvl": 17},
                {"data": 1000008, "lvl": 21}
            ]
        })

        with patch("autoclicker.get_windows_clipboard_text", return_value=sample_json_str):
            # Call real method
            success = AutoClickerApp.run_village_map_subroutine(app, chat_id="123456")
            self.assertTrue(success)
            app.run_standalone_sequence.assert_called_once()
            # Ensure telegram messages were sent
            self.assertTrue(mock_bot.send_message.called)
            self.assertIsNotNone(app.last_village_summary)

    def test_run_village_map_subroutine_clipboard_failure(self):
        from autoclicker import AutoClickerApp
        app = MagicMock(spec=AutoClickerApp)
        app.run_standalone_sequence = MagicMock(return_value=True)
        app._log = MagicMock()
        mock_bot = MagicMock()
        app.telegram_bot = mock_bot

        with patch("autoclicker.get_windows_clipboard_text", return_value=None):
            success = AutoClickerApp.run_village_map_subroutine(app, chat_id="123456")
            self.assertFalse(success)
            mock_bot.send_message.assert_called_once()
            self.assertIn("Clipboard is empty", mock_bot.send_message.call_args[0][1])

if __name__ == "__main__":
    unittest.main()
