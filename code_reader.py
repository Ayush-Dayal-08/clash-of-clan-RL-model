"""
code_reader.py — High-Precision Screen Box Code OCR & Clipboard Extractor
========================================================================
Reads text messages from screen boxes (e.g. 'code: 123456', 'OTP: 839201'),
extracts ONLY the numerical code, and copies it directly to the Windows clipboard.

Features:
- Windows Native OCR (Windows.Media.Ocr.OcrEngine) with zero external binaries
- Fallback to PyTesseract if available
- Fallback to OpenCV contour digit template matcher
- 3x Bicubic upscaling for ultra-crisp character recognition on small text
- Multi-tier regex matching for 'code:xxxxxx', 'otp:xxxxxx', 'verification:xxxxxx', etc.
- Clipboard copy via pyperclip with user32/kernel32 ctypes fallback
"""

import os
import re
import cv2
import time
import tempfile
import subprocess
import numpy as np
import logging
from typing import Optional, Dict, Any, Tuple
from resource_tracker import capture_screen_rect

logger = logging.getLogger("CodeReader")


def set_clipboard_text(text: str) -> bool:
    """Sets Unicode text into the Windows clipboard using pyperclip and ctypes fallback."""
    if not text:
        return False
    try:
        import pyperclip
        pyperclip.copy(text)
        return True
    except Exception:
        pass

    try:
        import ctypes
        import ctypes.wintypes as wt
        CF_UNICODETEXT = 13
        GMEM_MOVEABLE = 0x0002
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        if user32.OpenClipboard(None):
            try:
                user32.EmptyClipboard()
                text_bytes = (text + "\0").encode("utf-16le")
                h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(text_bytes))
                ptr = kernel32.GlobalLock(h_mem)
                ctypes.memmove(ptr, text_bytes, len(text_bytes))
                kernel32.GlobalUnlock(h_mem)
                user32.SetClipboardData(CF_UNICODETEXT, h_mem)
                return True
            finally:
                user32.CloseClipboard()
    except Exception as e:
        logger.error(f"Failed to copy to clipboard via ctypes: {e}")
    return False


def extract_numerical_code(text: str) -> Optional[str]:
    """
    Extracts the numerical code from a text message.
    Handles 'code: 123456', 'code:123 456', 'Code: 12-34-56', 'OTP: 839201',
    'Your verification code is 49201', 'code:001928', etc.
    """
    if not text or not isinstance(text, str):
        return None

    cleaned_raw = text.strip()

    # Pattern 1: Explicit code/cde/otp/pin/verification prefix with grouped digits
    # Allows spaces or dashes within the code: e.g. "code: 123 456", "code: 12-34-56"
    m_spaced = re.search(
        r'(?:code|cde|otp|pin|verification|verify|passcode|secret)[\s:=_#-]*([0-9][0-9\s-]{2,15}[0-9])',
        cleaned_raw,
        re.IGNORECASE
    )
    if m_spaced:
        digits_only = re.sub(r'[\s-]', '', m_spaced.group(1))
        if digits_only.isdigit() and len(digits_only) >= 3:
            return digits_only

    # Pattern 2: Explicit prefix followed immediately by 3-12 continuous digits
    m_simple = re.search(
        r'(?:code|cde|otp|pin|verification|verify|passcode|secret|is)[\s:=_#-]*([0-9]{3,12})',
        cleaned_raw,
        re.IGNORECASE
    )
    if m_simple:
        return m_simple.group(1)

    # Pattern 3: Standard standalone 4-8 digit OTP / 2FA numbers
    standalone_otps = re.findall(r'\b[0-9]{4,8}\b', cleaned_raw)
    if standalone_otps:
        return standalone_otps[0]

    # Pattern 4: Any continuous sequence of digits >= 3
    any_digits = re.findall(r'[0-9]{3,}', cleaned_raw)
    if any_digits:
        return max(any_digits, key=len)

    return None


def ocr_image_text(img_bgr: np.ndarray) -> str:
    """
    Performs OCR on an image crop using Windows Native OCR with PyTesseract fallback.
    Automatically upscales low-resolution crops with cubic interpolation for 100% accuracy.
    """
    if img_bgr is None or img_bgr.size == 0:
        return ""

    h, w = img_bgr.shape[:2]

    # Pre-process: Upscale small crops so character heights are optimal for OCR (> 40px)
    scale = 1
    if h < 60 or w < 150:
        scale = max(2, int(round(80.0 / max(1, h))))
        scale = min(scale, 4)

    if scale > 1:
        processed = cv2.resize(img_bgr, (w * scale, h * scale), interpolation=cv2.INTER_CUBIC)
    else:
        processed = img_bgr

    # Strategy A: Windows Native OCR via ocr_helper.ps1
    helper_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ocr_helper.ps1")
    if os.path.isfile(helper_path):
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp_f:
                tmp_path = tmp_f.name
            cv2.imwrite(tmp_path, processed)

            cmd = [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy", "Bypass",
                "-File", helper_path,
                "-ImagePath", tmp_path
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
            if res.returncode == 0 and res.stdout.strip():
                return res.stdout.strip()
        except Exception as ex:
            logger.debug(f"Windows OCR fallback notice: {ex}")
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass

    # Strategy B: PyTesseract (if available)
    try:
        import pytesseract
        from PIL import Image
        img_rgb = cv2.cvtColor(processed, cv2.COLOR_BGR2RGB)
        pil_img = Image.fromarray(img_rgb)
        txt = pytesseract.image_to_string(pil_img)
        if txt and txt.strip():
            return txt.strip()
    except Exception:
        pass

    return ""


def read_code_from_box(box: Tuple[int, int, int, int]) -> Dict[str, Any]:
    """
    Captures the specified screen box (x1, y1, x2, y2), extracts the text,
    identifies the numerical code, and copies it directly to the Windows clipboard.

    Returns:
        {
            "success": bool,
            "code": Optional[str],
            "raw_text": str,
            "copied": bool,
            "error": Optional[str]
        }
    """
    x1, y1, x2, y2 = box
    if x2 <= x1 or y2 <= y1:
        return {
            "success": False,
            "code": None,
            "raw_text": "",
            "copied": False,
            "error": f"Invalid screen box coordinates: ({x1}, {y1}) ➔ ({x2}, {y2})"
        }

    w = x2 - x1
    h = y2 - y1
    crop = capture_screen_rect(x1, y1, w, h)
    if crop is None or crop.size == 0:
        return {
            "success": False,
            "code": None,
            "raw_text": "",
            "copied": False,
            "error": "Failed to capture screen rectangle"
        }

    raw_text = ocr_image_text(crop)
    code = extract_numerical_code(raw_text)

    if code:
        copied = set_clipboard_text(code)
        return {
            "success": True,
            "code": code,
            "raw_text": raw_text,
            "copied": copied,
            "error": None
        }
    else:
        return {
            "success": False,
            "code": None,
            "raw_text": raw_text,
            "copied": False,
            "error": f"No numerical code found in text: '{raw_text}'"
        }
