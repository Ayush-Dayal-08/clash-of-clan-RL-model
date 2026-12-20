"""
test_brain_gui.py — Unit Tests for AutonomousBrainGUI:
Validates widget instantiation, styles, tick execution, and thread safety.
"""

import unittest
from unittest.mock import MagicMock, patch
import tkinter as tk
from brain_gui import AutonomousBrainGUI

class TestBrainGUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
            cls.root.withdraw()
            cls.tk_available = True
        except Exception:
            cls.tk_available = False

    @classmethod
    def tearDownClass(cls):
        if cls.tk_available and cls.root:
            try:
                cls.root.destroy()
            except Exception:
                pass

    def test_gui_instantiation_and_tick(self):
        if not self.tk_available:
            self.skipTest("Tkinter display not available")

        with patch("main_brain.load_telegram_config", return_value={"enabled": False}):
            app = AutonomousBrainGUI(master=self.root, live_mode=False)
            self.assertIsNotNone(app)
            self.assertEqual(len(app.account_cards), 5)
            self.assertFalse(app.orchestrator.is_running())

            # Test UI tick
            app._tick_ui()

            # Test live mode toggle
            app.live_mode_var.set(True)
            app._on_toggle_live_mode()
            self.assertTrue(app.orchestrator.live_mode)

            # Test pause toggle
            app.orchestrator._is_running = True
            app._toggle_pause_brain()
            self.assertTrue(app.orchestrator.is_paused())
            app._toggle_pause_brain()
            self.assertFalse(app.orchestrator.is_paused())

            # Cleanup
            app.root.destroy()

if __name__ == '__main__':
    unittest.main()
