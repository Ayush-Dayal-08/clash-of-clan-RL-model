"""
Mouse Driver: Physical actuator for humanized Bezier / WindMouse cursor movements.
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
        """Execute a human-like click at (x, y)."""
        logger.debug(f"Click at ({x}, {y}) with delay {delay_after}s")
        try:
            import human_mouse
            human_mouse.human_click(x, y, speed_factor=self.human_speed)
        except Exception:
            # Fallback if outside interactive desktop
            pass
        if delay_after > 0:
            time.sleep(delay_after)

    def move_to(self, x: int, y: int) -> None:
        """Move cursor organically to (x, y)."""
        try:
            import human_mouse
            human_mouse.human_move(x, y, speed_factor=self.human_speed)
        except Exception:
            pass

    def drag(self, start_x: int, start_y: int, end_x: int, end_y: int, duration_sec: float = 1.0) -> None:
        """Drag cursor between coordinates."""
        try:
            import human_mouse
            human_mouse.human_drag(start_x, start_y, end_x, end_y, duration_sec=duration_sec)
        except Exception:
            pass
