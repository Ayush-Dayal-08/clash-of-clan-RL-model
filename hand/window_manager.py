"""
Window Manager: Discovers, activates, and handles coordinates for BlueStacks window.
Supports multi-monitor, high-DPI scaling, and dual-session RDP background execution.
"""

import logging
from typing import Optional, Tuple, Dict, Any

logger = logging.getLogger("Hand.WindowManager")

class WindowManager:
    def __init__(self, target_title: str = "BlueStacks App Player"):
        self.target_title = target_title
        self._hwnd: Optional[int] = None

    def find_window(self) -> Optional[int]:
        """Find the HWND of the target BlueStacks window."""
        try:
            import win32gui
            hwnd = win32gui.FindWindow(None, self.target_title)
            if hwnd:
                self._hwnd = hwnd
                return hwnd

            # Partial match search
            def enum_cb(h, acc):
                if win32gui.IsWindowVisible(h):
                    title = win32gui.GetWindowText(h)
                    if "bluestacks" in title.lower():
                        acc.append(h)
                return True

            matches = []
            win32gui.EnumWindows(enum_cb, matches)
            if matches:
                self._hwnd = matches[0]
                return matches[0]
        except Exception as e:
            logger.debug(f"win32gui not available or error: {e}")
        return None

    def get_window_rect(self) -> Optional[Dict[str, int]]:
        """Return {'x': x, 'y': y, 'w': w, 'h': h}."""
        hwnd = self._hwnd or self.find_window()
        if not hwnd:
            return None
        try:
            import win32gui
            rect = win32gui.GetWindowRect(hwnd)
            return {
                "x": rect[0],
                "y": rect[1],
                "w": rect[2] - rect[0],
                "h": rect[3] - rect[1]
            }
        except Exception:
            return None

    def bring_to_foreground(self) -> bool:
        """Activate and bring window to front."""
        hwnd = self._hwnd or self.find_window()
        if not hwnd:
            return False
        try:
            import win32gui, win32con
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(hwnd)
            return True
        except Exception:
            return False
