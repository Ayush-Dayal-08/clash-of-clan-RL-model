"""
Mouse Driver: Physical actuator for humanized Bezier / WindMouse cursor movements.
Wires to input_sender and human_mouse for guaranteed hardware-level injection.
"""

import time
import logging
from typing import Tuple

logger = logging.getLogger("Hand.MouseDriver")

class MouseDriver:
    def __init__(self, human_speed: float = 1.0, jitter_pct: float = 0.05):
        self.human_speed = human_speed
        self.jitter_pct = jitter_pct

    def click(self, x: int, y: int, delay_after: float = 0.5) -> None:
        """Execute a physical mouse click at (x, y) with human movement."""
        logger.info(f"Physical Click at ({x}, {y})")
        try:
            from human_mouse import move_human
            from input_sender import send_click
            move_human(x, y, speed=self.human_speed)
            send_click(x, y, button="left")
        except Exception as e:
            logger.warning(f"move_human failed, falling back to direct send_click: {e}")
            try:
                from input_sender import send_click
                send_click(x, y, button="left")
            except Exception as e2:
                logger.error(f"Hardware send_click failed: {e2}")

        if delay_after > 0:
            time.sleep(delay_after)

    def move_to(self, x: int, y: int) -> None:
        """Move cursor organically to (x, y)."""
        try:
            from human_mouse import move_human
            move_human(x, y, speed=self.human_speed)
        except Exception:
            try:
                from input_sender import set_cursor_pos
                set_cursor_pos(x, y)
            except Exception:
                pass

    def drag(self, start_x: int, start_y: int, end_x: int, end_y: int, duration_sec: float = 0.6) -> None:
        """Drag cursor between coordinates."""
        logger.info(f"Physical Drag from ({start_x}, {start_y}) to ({end_x}, {end_y})")
        try:
            from human_mouse import drag_with_curve
            drag_with_curve(start_x, start_y, end_x, end_y, speed=self.human_speed, duration_sec=duration_sec)
        except Exception as e:
            logger.warning(f"drag_with_curve failed, falling back to direct drag: {e}")
            try:
                from input_sender import set_cursor_pos, mouse_down, mouse_up
                set_cursor_pos(start_x, start_y)
                time.sleep(0.06)
                mouse_down(start_x, start_y, button="left")
                time.sleep(duration_sec)
                set_cursor_pos(end_x, end_y)
                time.sleep(0.06)
                mouse_up(end_x, end_y, button="left")
            except Exception as e2:
                logger.error(f"Fallback drag failed: {e2}")
