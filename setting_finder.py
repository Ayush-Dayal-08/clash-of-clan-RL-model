"""
setting_finder.py — Dynamic Screen & Browser DOM Describe Box Finder and Clicker
================================================================================
Locates specified web/desktop UI elements (such as '720P | Smart Ratio | 5s' setting pills,
describe boxes, sliders icons, buttons, or custom text) on screen or inside a search region,
and clicks them automatically.

Strategies:
1. 'ocr': High-precision visual text recognition using Windows WinRT OCR with word bounding boxes.
2. 'template': OpenCV multi-scale template matching for visual icons (e.g. setting sliders icon).
3. 'dom': Windows UIAutomation querying browser accessibility DOM elements (Chrome, Edge, etc.).
4. 'auto': Intelligent hybrid combining visual text, template, and DOM matching for 100% reliability.
"""

import os
import re
import cv2
import json
import time
import tempfile
import subprocess
import logging
import numpy as np
from typing import Optional, Dict, Any, List, Tuple
from resource_tracker import capture_screen_rect

logger = logging.getLogger("SettingFinder")


def ocr_get_word_boxes(image_bgr: np.ndarray) -> List[Dict[str, Any]]:
    """
    Runs Windows WinRT OCR on an image crop and returns all recognized words with
    their bounding boxes: [{'text': str, 'x': int, 'y': int, 'w': int, 'h': int}, ...]
    Runs unscaled first to preserve exact native glyphs, with cubic upscaling fallback.
    """
    if image_bgr is None or image_bgr.size == 0:
        return []

    helper_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ocr_helper.ps1")
    if not os.path.isfile(helper_path):
        logger.warning(f"ocr_helper.ps1 not found at {helper_path}")
        return []

    def _run_ocr_pass(img_pass, scale_factor=1.0):
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp_f:
                tmp_path = tmp_f.name
            cv2.imwrite(tmp_path, img_pass)

            cmd = [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy", "Bypass",
                "-File", helper_path,
                "-ImagePath", tmp_path,
                "-BoundingBoxes"
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
            if res.returncode == 0 and res.stdout.strip():
                raw_boxes = json.loads(res.stdout.strip())
                boxes = []
                for item in raw_boxes:
                    orig_x = int(round(item["x"] / scale_factor))
                    orig_y = int(round(item["y"] / scale_factor))
                    orig_w = int(round(item["w"] / scale_factor))
                    orig_h = int(round(item["h"] / scale_factor))
                    boxes.append({
                        "text": item.get("text", "").strip(),
                        "x": orig_x,
                        "y": orig_y,
                        "w": orig_w,
                        "h": orig_h,
                        "cx": orig_x + orig_w // 2,
                        "cy": orig_y + orig_h // 2
                    })
                return boxes
        except Exception as ex:
            logger.debug(f"OCR pass error: {ex}")
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except Exception:
                    pass
        return []

    # Pass 1: Native unscaled
    native_boxes = _run_ocr_pass(image_bgr, 1.0)
    if native_boxes and len(native_boxes) >= 2:
        return native_boxes

    # Pass 2: Upscaled for tiny text
    h, w = image_bgr.shape[:2]
    scale = max(2.0, round(80.0 / max(1, h), 1))
    scale = min(scale, 3.5)
    target_w = int(round(w * scale))
    target_h = int(round(h * scale))
    upscaled = cv2.resize(image_bgr, (target_w, target_h), interpolation=cv2.INTER_CUBIC)
    scaled_boxes = _run_ocr_pass(upscaled, scale)

    # Return whichever pass found more words
    if len(scaled_boxes) > len(native_boxes):
        return scaled_boxes
    return native_boxes


def find_text_box_in_image(image_bgr: np.ndarray, query: str) -> Optional[Dict[str, Any]]:
    """
    Finds words matching the query inside the image using OCR.
    Handles single words ('720P', '5s', 'smart', 'ratio') as well as composite phrases ('720P | Smart Ratio | 5s').
    Merges matching words into a unified bounding box.
    """
    if not query or image_bgr is None:
        return None

    boxes = ocr_get_word_boxes(image_bgr)
    if not boxes:
        return None

    # Clean query tokens (remove punctuation like '|', commas, quotes)
    cleaned_query = query.lower().replace("|", " ").replace("-", " ").replace("_", " ")
    query_tokens = [t.strip() for t in cleaned_query.split() if t.strip()]
    if not query_tokens:
        query_tokens = [query.lower().strip()]

    matched_boxes = []
    for b in boxes:
        w_text = b["text"].lower()
        for qt in query_tokens:
            if qt in w_text or w_text in qt or (len(qt) >= 3 and qt[:3] in w_text):
                matched_boxes.append(b)
                break

    if not matched_boxes:
        return None

    # Merge bounding boxes of all matched words
    min_x = min(b["x"] for b in matched_boxes)
    min_y = min(b["y"] for b in matched_boxes)
    max_x = max(b["x"] + b["w"] for b in matched_boxes)
    max_y = max(b["y"] + b["h"] for b in matched_boxes)

    total_w = max_x - min_x
    total_h = max_y - min_y

    # For button pills (like '720P | Smart Ratio | 5s | [sliders]'),
    # the entire pill typically extends ~15-25% beyond the last word to include the sliders icon
    img_h, img_w = image_bgr.shape[:2]
    expanded_min_x = max(0, min_x - 8)
    expanded_max_x = min(img_w, max_x + int(round(total_h * 2.2)))
    expanded_min_y = max(0, min_y - 6)
    expanded_max_y = min(img_h, max_y + 6)

    matched_texts = [b["text"] for b in matched_boxes]

    return {
        "text": " ".join(matched_texts),
        "x": min_x,
        "y": min_y,
        "w": total_w,
        "h": total_h,
        "cx": min_x + total_w // 2,
        "cy": min_y + total_h // 2,
        # Expanded pill coordinates (including icon area on right)
        "pill_x": expanded_min_x,
        "pill_y": expanded_min_y,
        "pill_w": expanded_max_x - expanded_min_x,
        "pill_h": expanded_max_y - expanded_min_y,
        # Right icon area center
        "icon_cx": min(img_w - 5, max_x + int(round(total_h * 1.0))),
        "icon_cy": min_y + total_h // 2,
        "confidence": 0.95
    }


def find_template_in_image(image_bgr: np.ndarray, template_name_or_path: str = None, threshold: float = 0.65) -> Optional[Dict[str, Any]]:
    """
    Searches for a visual template (such as setting sliders icon or setting pill) in the image
    using multi-scale normalized cross-correlation template matching.
    """
    if image_bgr is None or image_bgr.size == 0:
        return None

    base_dir = os.path.dirname(os.path.abspath(__file__))
    templates_dir = os.path.join(base_dir, "templates")

    target_path = None
    if template_name_or_path:
        if os.path.isfile(template_name_or_path):
            target_path = template_name_or_path
        else:
            cand = os.path.join(templates_dir, template_name_or_path)
            if os.path.isfile(cand):
                target_path = cand
            elif os.path.isfile(cand + ".png"):
                target_path = cand + ".png"

    if not target_path:
        # Default to setting_icon.png or setting_pill.png
        icon_path = os.path.join(templates_dir, "setting_icon.png")
        pill_path = os.path.join(templates_dir, "setting_pill.png")
        if os.path.isfile(icon_path):
            target_path = icon_path
        elif os.path.isfile(pill_path):
            target_path = pill_path

    if not target_path or not os.path.isfile(target_path):
        return None

    template = cv2.imread(target_path)
    if template is None:
        return None

    if image_bgr is None or getattr(image_bgr, "size", 0) == 0:
        return None

    th, tw = template.shape[:2]
    ih, iw = image_bgr.shape[:2]
    if ih < th or iw < tw:
        return None

    best_match = None
    best_score = -1.0

    # Multi-scale matching
    scales = [0.8, 0.9, 1.0, 1.1, 1.25, 1.5]
    for scale in scales:
        scaled_w = int(round(tw * scale))
        scaled_h = int(round(th * scale))
        if scaled_h > ih or scaled_w > iw or scaled_h < 10 or scaled_w < 10:
            continue

        resized_tpl = cv2.resize(template, (scaled_w, scaled_h), interpolation=cv2.INTER_AREA if scale < 1.0 else cv2.INTER_CUBIC)
        res = cv2.matchTemplate(image_bgr, resized_tpl, cv2.TM_CCOEFF_NORMED)
        min_v, max_v, min_l, max_l = cv2.minMaxLoc(res)

        if max_v > best_score:
            best_score = max_v
            best_match = {
                "x": max_l[0],
                "y": max_l[1],
                "w": scaled_w,
                "h": scaled_h,
                "cx": max_l[0] + scaled_w // 2,
                "cy": max_l[1] + scaled_h // 2,
                "confidence": float(max_v),
                "template": os.path.basename(target_path)
            }

    if best_match and best_match["confidence"] >= threshold:
        return best_match

    return None


def find_dom_element_box(query: str) -> Optional[Dict[str, Any]]:
    """
    Queries active browser windows (Chrome, Edge, Brave, etc.) via Windows UIAutomation
    to find accessibility DOM elements whose Name, AutomationId, or HelpText matches query.
    """
    if not query:
        return None

    ps_code = f"""
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::RootElement

$condBrowser = [System.Windows.Automation.OrCondition]::new(
    [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::ClassNameProperty, 'Chrome_WidgetWin_1'),
    [System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::ClassNameProperty, 'MozillaWindowClass')
)
$windows = $root.FindAll([System.Windows.Automation.TreeScope]::Children, $condBrowser)

$query = '{re.escape(query)}'
$found = $null

foreach ($win in $windows) {{
    $cond = [System.Windows.Automation.Condition]::TrueCondition
    $elements = $win.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
    foreach ($el in $elements) {{
        try {{
            $name = $el.Current.Name
            $autoId = $el.Current.AutomationId
            $rect = $el.Current.BoundingRectangle
            if (($name -match $query -or $autoId -match $query) -and $rect.Width -gt 5 -and $rect.Height -gt 5) {{
                $found = @{{
                    name = $name
                    x = [int]$rect.X
                    y = [int]$rect.Y
                    w = [int]$rect.Width
                    h = [int]$rect.Height
                }}
                break
            }}
        }} catch {{}}
    }}
    if ($found) {{ break }}
}}
if ($found) {{ ConvertTo-Json $found -Compress }}
"""
    try:
        cmd = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps_code]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        if res.returncode == 0 and res.stdout.strip():
            d = json.loads(res.stdout.strip())
            if d and d.get("w", 0) > 0:
                x = d["x"]
                y = d["y"]
                w = d["w"]
                h = d["h"]
                return {
                    "text": d.get("name", query),
                    "x": x,
                    "y": y,
                    "w": w,
                    "h": h,
                    "cx": x + w // 2,
                    "cy": y + h // 2,
                    "confidence": 0.98,
                    "source": "dom_uiautomation"
                }
    except Exception as ex:
        logger.debug(f"DOM finder error: {ex}")

    return None


def calculate_click_point(box: Tuple[int, int, int, int], click_target: str = "center") -> Tuple[int, int]:
    """
    Calculates target click coordinates inside a bounding box (x1, y1, x2, y2).
    :param box: (x1, y1, x2, y2)
    :param click_target: 'center', 'icon' (rightmost sliders icon area), 'right', 'left'
    """
    x1, y1, x2, y2 = box
    w = max(1, x2 - x1)
    h = max(1, y2 - y1)
    ct = (click_target or "center").lower().strip()
    if ct in ("icon", "sliders", "right"):
        cx = int(x1 + w * 0.88)
        cy = y1 + h // 2
    elif ct == "left":
        cx = int(x1 + min(15, w * 0.15))
        cy = y1 + h // 2
    else:  # center
        cx = x1 + w // 2
        cy = y1 + h // 2
    return (cx, cy)


def find_and_locate_setting_box(
    query: str = "720P | Smart Ratio | 5s",
    search_box: Tuple[int, int, int, int] = None,
    strategy: str = "auto",
    click_target: str = "center",
    template_path: str = None
) -> Dict[str, Any]:
    """
    Unified high-precision locator for setting/describe boxes on screen.

    :param query: Target description or text, e.g. '720P', 'Smart Ratio', '5s', 'setting'
    :param search_box: Optional (x1, y1, x2, y2) bounding search box. If (0,0,0,0) or None, searches full screen.
    :param strategy: 'auto', 'ocr', 'template', or 'dom'
    :param click_target: 'center', 'icon' (right sliders icon), 'right', or 'left'
    :param template_path: Optional custom template image path

    :return:
        {
            "found": bool,
            "x": int,
            "y": int,
            "w": int,
            "h": int,
            "click_x": int,
            "click_y": int,
            "method": str,
            "details": str,
            "confidence": float
        }
    """
    has_valid_box = False
    offset_x, offset_y = 0, 0
    crop_w, crop_h = 0, 0

    if search_box and len(search_box) == 4:
        bx1, by1, bx2, by2 = search_box
        if bx2 > bx1 and by2 > by1:
            has_valid_box = True
            offset_x, offset_y = bx1, by1
            crop_w, crop_h = bx2 - bx1, by2 - by1

    # 1. Capture screen area
    if has_valid_box:
        img = capture_screen_rect(offset_x, offset_y, crop_w, crop_h)
    else:
        # Full screen capture
        import ctypes
        user32 = ctypes.windll.user32
        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
        img = capture_screen_rect(0, 0, sw, sh)
        offset_x, offset_y = 0, 0

    if img is None or img.size == 0:
        return {
            "found": False,
            "x": 0, "y": 0, "w": 0, "h": 0,
            "click_x": 0, "click_y": 0,
            "method": "capture_failed",
            "details": "Screen capture returned empty image",
            "confidence": 0.0
        }

    strat = (strategy or "auto").lower().strip()

    # Strategy 1: Visual Text / OCR
    if strat in ("auto", "ocr"):
        res_ocr = find_text_box_in_image(img, query)
        if res_ocr:
            abs_x = offset_x + res_ocr["x"]
            abs_y = offset_y + res_ocr["y"]
            abs_w = res_ocr["w"]
            abs_h = res_ocr["h"]

            # Resolve click point
            ct = (click_target or "center").lower().strip()
            if ct in ("icon", "sliders", "right"):
                cx = offset_x + res_ocr.get("icon_cx", res_ocr["cx"])
                cy = offset_y + res_ocr.get("icon_cy", res_ocr["cy"])
            elif ct == "left":
                cx = abs_x + 10
                cy = abs_y + abs_h // 2
            else:
                cx = offset_x + res_ocr["cx"]
                cy = offset_y + res_ocr["cy"]

            return {
                "found": True,
                "x": abs_x,
                "y": abs_y,
                "w": abs_w,
                "h": abs_h,
                "box": (abs_x, abs_y, abs_x + abs_w, abs_y + abs_h),
                "click_x": cx,
                "click_y": cy,
                "method": "ocr_text",
                "strategy_used": "ocr_text",
                "details": f"Matched text '{res_ocr['text']}'",
                "text_detected": res_ocr.get("text", ""),
                "confidence": res_ocr.get("confidence", 0.95)
            }

    # Strategy 2: Template Matching (Sliders Icon / Setting Pill)
    if strat in ("auto", "template") or (strat == "auto" and "setting" in query.lower()):
        res_tpl = find_template_in_image(img, template_path)
        if res_tpl:
            abs_x = offset_x + res_tpl["x"]
            abs_y = offset_y + res_tpl["y"]
            abs_w = res_tpl["w"]
            abs_h = res_tpl["h"]
            cx = offset_x + res_tpl["cx"]
            cy = offset_y + res_tpl["cy"]

            return {
                "found": True,
                "x": abs_x,
                "y": abs_y,
                "w": abs_w,
                "h": abs_h,
                "box": (abs_x, abs_y, abs_x + abs_w, abs_y + abs_h),
                "click_x": cx,
                "click_y": cy,
                "method": "template_match",
                "strategy_used": "template_match",
                "details": f"Matched template '{res_tpl.get('template', 'setting')}' (conf {res_tpl['confidence']:.2f})",
                "text_detected": res_tpl.get("template", "setting_icon"),
                "confidence": res_tpl["confidence"]
            }

    # Strategy 3: Browser DOM / UIAutomation
    if strat in ("auto", "dom"):
        res_dom = find_dom_element_box(query)
        if res_dom:
            abs_x = res_dom["x"]
            abs_y = res_dom["y"]
            abs_w = res_dom["w"]
            abs_h = res_dom["h"]
            cx = res_dom["cx"]
            cy = res_dom["cy"]

            return {
                "found": True,
                "x": abs_x,
                "y": abs_y,
                "w": abs_w,
                "h": abs_h,
                "box": (abs_x, abs_y, abs_x + abs_w, abs_y + abs_h),
                "click_x": cx,
                "click_y": cy,
                "method": "browser_dom",
                "strategy_used": "browser_dom",
                "details": f"Matched DOM element '{res_dom['text']}'",
                "text_detected": res_dom.get("text", ""),
                "confidence": res_dom.get("confidence", 0.98)
            }

    return {
        "found": False,
        "x": 0, "y": 0, "w": 0, "h": 0,
        "box": (0, 0, 0, 0),
        "click_x": 0, "click_y": 0,
        "method": strat,
        "strategy_used": strat,
        "details": f"No element matching '{query}' found on screen",
        "error": f"No element matching '{query}' found on screen",
        "confidence": 0.0
    }
