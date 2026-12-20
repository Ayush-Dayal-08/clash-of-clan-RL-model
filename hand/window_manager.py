"""
Window Manager: Discovers, activates, and handles coordinates for BlueStacks window.
Integrates directly with battle-tested anomaly_detector window identification.
"""

import logging
from typing import Optional, Tuple, Dict, Any

logger = logging.getLogger("Hand.WindowManager")

class WindowManager:
    def __init__(self, target_title: str = "BlueStacks App Player"):
        self.target_title = target_title
        self._hwnd: Optional[int] = None

    def find_window(self) -> Optional[int]:
        """Find the HWND of the target BlueStacks window using anomaly_detector or win32 fallback."""
        try:
            from anomaly_detector import find_bluestacks_window
            hwnd = find_bluestacks_window()
            if hwnd:
                self._hwnd = hwnd
                logger.info(f"Connected to BlueStacks window handle: {hex(hwnd)}")
                return hwnd
        except Exception as e:
            logger.debug(f"anomaly_detector.find_bluestacks_window error: {e}")

        # Fallback search
        try:
            import win32gui
            hwnd = win32gui.FindWindow(None, self.target_title)
            if hwnd:
                self._hwnd = hwnd
                return hwnd

            def enum_cb(h, acc):
                if win32gui.IsWindowVisible(h):
                    title = win32gui.GetWindowText(h)
                    t_lower = title.lower()
                    c_name = win32gui.GetClassName(h).lower()
                    if any(k in t_lower for k in ["bluestacks", "hd-player", "clash of clan"]) or any(cn in c_name for cn in ["qt5qwindowicon", "qt6qwindowicon", "bluestacksapp"]):
                        acc.append(h)
                return True

            matches = []
            win32gui.EnumWindows(enum_cb, matches)
            if matches:
                self._hwnd = matches[0]
                return matches[0]
        except Exception as e:
            logger.debug(f"win32 fallback error: {e}")

        return None

    def get_window_rect(self) -> Optional[Dict[str, int]]:
        """Return {'x': x, 'y': y, 'w': w, 'h': h}."""
        try:
            from anomaly_detector import get_bluestacks_rect
            rect = get_bluestacks_rect()
            if rect and len(rect) == 4:
                # get_bluestacks_rect returns (left, top, width, height)
                return {
                    "x": int(rect[0]),
                    "y": int(rect[1]),
                    "w": int(rect[2]),
                    "h": int(rect[3])
                }
        except Exception:
            pass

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
        try:
            from anomaly_detector import focus_bluestacks_window
            ok = focus_bluestacks_window()
            if ok:
                return True
        except Exception:
            pass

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
