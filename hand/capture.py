"""
Capture: Screen grabber, image processing, and Telegram photo downscaler.
Optimized for high-speed frame capture with minimal memory bandwidth.
"""

import io
import logging
from typing import Optional, Tuple
from PIL import Image

logger = logging.getLogger("Hand.Capture")

class ScreenCapture:
    def __init__(self, max_width_for_telegram: int = 960, jpeg_quality: int = 70):
        self.max_width = max_width_for_telegram
        self.quality = jpeg_quality

    def grab_screen(self, region: Optional[Tuple[int, int, int, int]] = None) -> Optional[Image.Image]:
        """Capture screenshot of screen or specific bounding box (x, y, w, h)."""
        try:
            import pyautogui
            if region:
                return pyautogui.screenshot(region=region)
            return pyautogui.screenshot()
        except Exception as e:
            logger.error(f"Failed to grab screenshot: {e}")
            return None

    def encode_for_telegram(self, img: Image.Image) -> bytes:
        """Downscale frame if w > max_width and compress to JPEG byte stream (~40KB)."""
        w, h = img.size
        if w > self.max_width:
            ratio = self.max_width / float(w)
            new_size = (self.max_width, int(h * ratio))
            img = img.resize(new_size, Image.Resampling.LANCZOS)

        if img.mode in ("RGBA", "P"):
            img = img.convert("RGB")

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=self.quality, optimize=True)
        return buf.getvalue()
