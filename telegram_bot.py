"""
telegram_bot.py — Telegram Remote Control & Village Observer for Clash of Clans
================================================================================
Provides bi-directional Telegram Bot integration for:
1. Dynamic live status button showing current village (Home Village vs. Builder Base).
2. Village mode switching: /home_village, /builder_base.
3. Alert & Auto-Travel: Alerts in chat if game is in the opposite village, then travels via boat.
4. /build_list: Scans and reports available building upgrades with costs and timers.
5. /builder_status: Reports active ongoing upgrades, countdown timers, and apprentice builders.
6. /upgrade_building: Interactive clickable selection menu to trigger building upgrades.
7. /status: Rich status report with live screenshot of BlueStacks window attached.
8. /reboot_game: Cleanly force-stops and restarts Clash of Clans on BlueStacks.
9. Auto-Recovery: Detects disconnects, out-of-sync, and Personal Breaks, sending alerts and recovering.
"""

import os
import json
import time
import logging
import threading
import re
from typing import Dict, List, Optional, Any, Tuple
import requests
import cv2
import numpy as np

from builder_vision import BuilderVisionScanner

CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "telegram_config.json")

DEFAULT_CONFIG = {
    "bot_token": "",
    "admin_chat_id": "",
    "enabled": False,
    "village_mode": "home",  # "home" or "builder"
}

def load_telegram_config() -> Dict[str, Any]:
    """Loads telegram configuration from json file."""
    if not os.path.exists(CONFIG_FILE):
        save_telegram_config(DEFAULT_CONFIG)
        return dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
            merged = dict(DEFAULT_CONFIG)
            merged.update(cfg)
            return merged
    except Exception:
        return dict(DEFAULT_CONFIG)

def save_telegram_config(config: Dict[str, Any]):
    """Saves telegram configuration to json file."""
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=2)
    except Exception as e:
        print(f"Error saving telegram config: {e}")


# ═══════════════════════════════════════════════════════════════════
#  SEQUENCE CATALOG & VIP PROFILES
# ═══════════════════════════════════════════════════════════════════

BASE_SEQ_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sequences")
VIP_SEQ_DIR = os.path.join(BASE_SEQ_DIR, "vips")

VIP_PROFILES_META = {
    "home village dump farming.json": {
        "title": "HV Dump Farming",
        "desc": "Home Village resource farming + automatic Wall Dumping",
        "icon": "🏰",
        "village": "home",
        "priority": 1
    },
    "home village quick farming.json": {
        "title": "HV Quick Farming",
        "desc": "Fast Home Village resource harvesting cycles",
        "icon": "⚡",
        "village": "home",
        "priority": 2
    },
    "quick farming builder base(with dumping).json": {
        "title": "BB Quick Farm (with Dump)",
        "desc": "Builder Base rapid attacks + wall resource dumping",
        "icon": "⛵",
        "village": "builder",
        "priority": 3
    },
    "full match builder base(without dumping).json": {
        "title": "BB Full Match (no Dump)",
        "desc": "Builder Base full 2-stage attacks for trophies",
        "icon": "🏆",
        "village": "builder",
        "priority": 4
    }
}

def get_sequences_catalog() -> Dict[str, List[Dict[str, Any]]]:
    """
    Scans sequences directory and categorizes into:
    - 'vips': Prioritized list of VIP sequences
    - 'general': Alphabetical list of all standard sequences
    """
    vips = []
    if os.path.isdir(VIP_SEQ_DIR):
        raw_vips = [f for f in os.listdir(VIP_SEQ_DIR) if f.endswith(".json")]
        def vip_sort_key(fn):
            meta = VIP_PROFILES_META.get(fn.lower())
            return meta.get("priority", 99) if meta else 99

        sorted_vips = sorted(raw_vips, key=vip_sort_key)
        for i, fn in enumerate(sorted_vips):
            full_path = os.path.join(VIP_SEQ_DIR, fn)
            meta = VIP_PROFILES_META.get(fn.lower(), {})
            actions_count = 0
            village = meta.get("village")
            try:
                with open(full_path, "r", encoding="utf-8") as fp:
                    data = json.load(fp)
                    actions_count = len(data.get("actions", []))
                    if not village:
                        village = data.get("village_mode")
            except Exception:
                pass

            if not village:
                fn_lower = fn.lower()
                if "builder" in fn_lower or "bb" in fn_lower:
                    village = "builder"
                else:
                    village = "home"

            title = meta.get("title") or fn.replace(".json", "").title()
            icon = meta.get("icon", "⭐")
            desc = meta.get("desc", f"{title} profile")
            v_name = "🏡 Home Village" if village == "home" else "⛵ Builder Base"

            vips.append({
                "index": i,
                "id": f"vip_{i}",
                "title": title,
                "icon": icon,
                "desc": desc,
                "filename": fn,
                "rel_path": os.path.join("vips", fn).replace("\\", "/"),
                "full_path": full_path,
                "village": village,
                "village_name": v_name,
                "actions_count": actions_count,
                "is_vip": True
            })

    general = []
    if os.path.isdir(BASE_SEQ_DIR):
        raw_general = [
            f for f in sorted(os.listdir(BASE_SEQ_DIR)) 
            if f.endswith(".json") and os.path.isfile(os.path.join(BASE_SEQ_DIR, f))
        ]
        for i, fn in enumerate(raw_general):
            full_path = os.path.join(BASE_SEQ_DIR, fn)
            actions_count = 0
            village = None
            try:
                with open(full_path, "r", encoding="utf-8") as fp:
                    data = json.load(fp)
                    actions_count = len(data.get("actions", []))
                    village = data.get("village_mode")
            except Exception:
                pass

            if not village:
                fn_lower = fn.lower()
                if "builder" in fn_lower or "bb" in fn_lower:
                    village = "builder"
                else:
                    village = "home"

            title = fn.replace(".json", "")
            icon = "⛵" if village == "builder" else "🏰"
            v_name = "🏡 Home Village" if village == "home" else "⛵ Builder Base"

            general.append({
                "index": i,
                "id": f"gen_{i}",
                "title": title,
                "icon": icon,
                "desc": f"{title} standard profile",
                "filename": fn,
                "rel_path": fn,
                "full_path": full_path,
                "village": village,
                "village_name": v_name,
                "actions_count": actions_count,
                "is_vip": False
            })

    abilities_dir = os.path.join(BASE_SEQ_DIR, "abilities")
    if os.path.isdir(abilities_dir):
        raw_abilities = [
            f for f in sorted(os.listdir(abilities_dir))
            if f.endswith(".json") and os.path.isfile(os.path.join(abilities_dir, f))
        ]
        for fn in raw_abilities:
            full_path = os.path.join(abilities_dir, fn)
            actions_count = 0
            village = "home"
            try:
                with open(full_path, "r", encoding="utf-8") as fp:
                    data = json.load(fp)
                    actions_count = len(data.get("actions", []))
                    village = data.get("village_mode", "home")
            except Exception:
                pass
            title = fn.replace(".json", "")
            icon = "⚡"
            v_name = "🏡 Home Village" if village == "home" else "⛵ Builder Base"
            idx = len(general)
            general.append({
                "index": idx,
                "id": f"gen_{idx}",
                "title": f"⚡ {title}",
                "icon": icon,
                "desc": f"Ability: {title}",
                "filename": fn,
                "rel_path": os.path.join("abilities", fn).replace("\\", "/"),
                "full_path": full_path,
                "village": village,
                "village_name": v_name,
                "actions_count": actions_count,
                "is_vip": False
            })

    return {"vips": vips, "general": general}


class TelegramBotService:
    """
    Background long-polling Telegram Bot daemon.
    Coordinates with BuilderVisionScanner and BlueStacks.
    """

    def __init__(self, scanner: Optional[BuilderVisionScanner] = None, logger=None):
        self.scanner = scanner or BuilderVisionScanner()
        self.logger = logger or print
        self.config = load_telegram_config()
        self.bot_token = self.config.get("bot_token", "").strip()
        self.admin_chat_id = str(self.config.get("admin_chat_id", "")).strip()
        self.village_mode = self.config.get("village_mode", "home")
        
        self.app = None
        self.active_sequence_name = ""
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._last_update_id = 0
        self._action_lock = threading.Lock()
        self._reply_waiters: List[Dict[str, Any]] = []
        self._start_time = time.time()
        self._last_disconnect_check = 0.0

    def _log(self, msg: str):
        try:
            self.logger(f"[TelegramBot] {msg}")
        except Exception:
            pass

    def is_running(self) -> bool:
        return self._running and self._thread is not None and self._thread.is_alive()

    def set_app(self, app):
        """Sets reference to AutoClickerApp instance for remote execution."""
        self.app = app

    def is_macro_running(self) -> bool:
        """Returns True if the autoclicker macro is actively running."""
        if self.app:
            return getattr(self.app, "is_running", False)
        return False

    def is_macro_paused(self) -> bool:
        """Returns True if the autoclicker macro is currently paused."""
        if self.app:
            return getattr(self.app, "is_paused", False)
        return False

    def reload_config(self):
        """Reloads settings from disk."""
        self.config = load_telegram_config()
        self.bot_token = self.config.get("bot_token", "").strip()
        self.admin_chat_id = str(self.config.get("admin_chat_id", "")).strip()
        self.village_mode = self.config.get("village_mode", "home")

    # ═══════════════════════════════════════════════════════════════════
    #  TELEGRAM API CLIENT (Zero External SDK)
    # ═══════════════════════════════════════════════════════════════════

    def _api_url(self, method: str) -> str:
        return f"https://api.telegram.org/bot{self.bot_token}/{method}"

    def send_message(self, chat_id: str, text: str, reply_markup: Optional[dict] = None) -> bool:
        """Sends a text message with optional inline keyboard."""
        if not self.bot_token:
            return False
        payload: Dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
        }
        if reply_markup:
            payload["reply_markup"] = json.dumps(reply_markup)
        try:
            resp = requests.post(self._api_url("sendMessage"), json=payload, timeout=10)
            return resp.status_code == 200
        except Exception as e:
            self._log(f"Send message error: {e}")
            return False

    def send_photo(self, chat_id: str, photo_bytes: bytes, caption: str = "", reply_markup: Optional[dict] = None) -> bool:
        """
        Sends a photo image with optional caption and inline keyboard.
        Automatically falls back to send_message if photo upload times out or fails,
        guaranteeing the user always receives the status text and buttons immediately.
        """
        if not self.bot_token:
            return False
        if not photo_bytes:
            if caption:
                return self.send_message(chat_id, caption, reply_markup)
            return False
        data: Dict[str, Any] = {
            "chat_id": chat_id,
            "parse_mode": "HTML",
        }
        if caption:
            data["caption"] = caption
        if reply_markup:
            data["reply_markup"] = json.dumps(reply_markup)
        files = {
            "photo": ("screenshot.jpg", photo_bytes, "image/jpeg")
        }
        try:
            # 5s connect timeout, 12s read/write timeout
            resp = requests.post(self._api_url("sendPhoto"), data=data, files=files, timeout=(5.0, 12.0))
            if resp.status_code == 200:
                return True
            self._log(f"Send photo failed with status {resp.status_code}: {resp.text[:120]}")
        except Exception as e:
            self._log(f"Send photo error ({len(photo_bytes)} bytes): {e}")

        # Automatic reliable fallback: deliver status text + buttons immediately
        if caption:
            self._log("Photo delivery failed or timed out. Falling back to immediate text delivery...")
            return self.send_message(chat_id, caption, reply_markup)
        return False

    def capture_bluestacks_frame(self) -> Optional[np.ndarray]:
        """
        Captures BlueStacks window frame as BGR numpy array using pure Windows API.
        Prioritizes direct PrintWindow (works even when window is covered or in background),
        falling back to GDI BitBlt screen capture. Zero external binaries/ADB used.
        """
        import ctypes
        user32 = ctypes.windll.user32
        h_desk = None
        try:
            h_desk = user32.OpenInputDesktop(0, False, 0x01FF)
            if h_desk:
                user32.SetThreadDesktop(h_desk)
        except Exception:
            pass

        # 1. Try Direct PrintWindow (pure Windows API)
        try:
            import win32gui, win32ui
            from anomaly_detector import find_bluestacks_window
            hwnd = find_bluestacks_window()
            if hwnd and user32.IsWindow(hwnd):
                left, top, right, bot = win32gui.GetWindowRect(hwnd)
                w, h = right - left, bot - top
                if w >= 200 and h >= 200:
                    hwndDC = win32gui.GetWindowDC(hwnd)
                    mfcDC = win32ui.CreateDCFromHandle(hwndDC)
                    saveDC = mfcDC.CreateCompatibleDC()
                    saveBitMap = win32ui.CreateBitmap()
                    saveBitMap.CreateCompatibleBitmap(mfcDC, w, h)
                    saveDC.SelectObject(saveBitMap)

                    # PW_RENDERFULLCONTENT = 2
                    res = user32.PrintWindow(hwnd, saveDC.GetSafeHdc(), 2)
                    if not res:
                        res = user32.PrintWindow(hwnd, saveDC.GetSafeHdc(), 0)

                    bmpinfo = saveBitMap.GetInfo()
                    bmpstr = saveBitMap.GetBitmapBits(True)
                    raw_arr = np.frombuffer(bmpstr, dtype=np.uint8).reshape((bmpinfo['bmHeight'], bmpinfo['bmWidth'], 4))

                    win32gui.DeleteObject(saveBitMap.GetHandle())
                    saveDC.DeleteDC()
                    mfcDC.DeleteDC()
                    win32gui.ReleaseDC(hwnd, hwndDC)

                    if raw_arr is not None and raw_arr.size > 0:
                        bgr = cv2.cvtColor(raw_arr, cv2.COLOR_BGRA2BGR)
                        if bgr.mean() > 5.0:
                            return bgr
        except Exception:
            pass

        # 2. Fallback to GDI BitBlt screen capture
        try:
            r = self.scanner._get_window_rect()
            if r:
                from resource_tracker import capture_screen_rect
                screen = capture_screen_rect(r["x"], r["y"], r["w"], r["h"])
                if screen is not None and screen.size > 0:
                    return screen
        except Exception:
            pass

        return None

    def encode_frame_for_telegram(self, frame: Optional[np.ndarray], max_width: int = 960, quality: int = 70) -> Optional[bytes]:
        """
        Compresses and encodes an OpenCV frame into a lightweight JPEG buffer optimized for Telegram.
        Resizes to max_width to keep byte payload under ~40-70 KB while preserving crisp legibility.
        """
        if frame is None or getattr(frame, "size", 0) == 0:
            return None
        try:
            h, w = frame.shape[:2]
            if w > max_width:
                scale = max_width / float(w)
                new_h = max(1, int(h * scale))
                frame = cv2.resize(frame, (max_width, new_h), interpolation=cv2.INTER_AREA)
            success, buffer = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
            if success:
                return buffer.tobytes()
        except Exception as e:
            self._log(f"Frame encode error: {e}")
        return None

    def capture_bluestacks_screenshot(self, max_width: int = 960, quality: int = 70) -> Optional[bytes]:
        """Captures BlueStacks window and encodes as lightweight JPG bytes."""
        frame = self.capture_bluestacks_frame()
        return self.encode_frame_for_telegram(frame, max_width=max_width, quality=quality)

    def answer_callback_query(self, callback_query_id: str, text: Optional[str] = None):
        """Acknowledges a button callback."""
        if not self.bot_token:
            return
        payload = {"callback_query_id": callback_query_id}
        if text:
            payload["text"] = text
        try:
            requests.post(self._api_url("answerCallbackQuery"), json=payload, timeout=6)
        except Exception:
            pass

    def send_alert(self, text: str) -> bool:
        """Sends notification to configured admin chat ID."""
        if self.admin_chat_id:
            return self.send_message(self.admin_chat_id, text)
        return False

    def ping(self, text: str) -> bool:
        """Alias for send_alert - used as the Brain's mouth for auto-pinging."""
        return self.send_alert(text)

    def wait_for_reply(
        self,
        prompt: str,
        options: Optional[List[str]] = None,
        timeout_sec: float = 300.0,
        chat_id: Optional[str] = None
    ) -> Optional[str]:
        """
        Sends an alert or prompt to Telegram and waits for the user's reply.
        If options are provided, attaches 1-tap inline buttons.
        """
        target_chat = chat_id or self.admin_chat_id
        if not target_chat or not self.bot_token:
            self._log(f"wait_for_reply skipped: target_chat or bot_token missing (prompt: '{prompt[:40]}...')")
            return None

        reply_markup = None
        if options:
            buttons = [[{"text": opt, "callback_data": f"reply:{opt}"} for opt in options]]
            reply_markup = {"inline_keyboard": buttons}

        ev = threading.Event()
        waiter = {
            "chat_id": str(target_chat),
            "event": ev,
            "result": None,
            "options": options
        }
        with self._action_lock:
            self._reply_waiters.append(waiter)

        self.send_message(target_chat, prompt, reply_markup=reply_markup)
        self._log(f"Waiting up to {timeout_sec:.0f}s for user reply to prompt: '{prompt[:60]}...'")

        got_reply = ev.wait(timeout=timeout_sec)
        with self._action_lock:
            if waiter in self._reply_waiters:
                self._reply_waiters.remove(waiter)

        if got_reply:
            self._log(f"Received user reply: '{waiter['result']}'")
            return waiter["result"]
        else:
            self._log(f"User reply timed out after {timeout_sec:.0f}s.")
            return None

    # ═══════════════════════════════════════════════════════════════════
    #  DYNAMIC LIVE STATUS KEYBOARD
    # ═══════════════════════════════════════════════════════════════════

    def get_status_keyboard(self, village: Optional[str] = None) -> dict:
        """
        Builds the dynamic live status inline keyboard:
        - Row 0: Dynamic village badge button: [ 📍 Current: 🏡 Home Village ]
        - Row 1: Switch button: [ ⛵ Switch to Builder Base ]
        - Row 2: Actions: [ 📋 Available Upgrades ] [ 🔨 Builder Status ]
        - Row 3: Execute: [ 🏗️ Upgrade Building ] [ 📜 Sequences ]
        - Row 4: Controls: [ 🔄 Refresh Status ] [ ⏹ Stop Macro ]
        """
        curr = village or self.village_mode
        if curr == "home":
            badge_text = "📍 Current: 🏡 Home Village"
            switch_text = "⛵ Switch to Builder Base"
            switch_cb = "set_builder"
        else:
            badge_text = "📍 Current: ⛵ Builder Base"
            switch_text = "🏡 Switch to Home Village"
            switch_cb = "set_home"

        keyboard = {
            "inline_keyboard": [
                [
                    {"text": badge_text, "callback_data": "toggle_village"}
                ],
                [
                    {"text": switch_text, "callback_data": switch_cb}
                ],
                [
                    {"text": "📋 Available Upgrades", "callback_data": "build_list"},
                    {"text": "🔨 Builder Status", "callback_data": "builder_status"}
                ],
                [
                    {"text": "🎯 Upgrade Specific", "callback_data": "upgrade_specific_menu"},
                    {"text": "🏗️ Upgrade Building", "callback_data": "upgrade_menu"}
                ],
                [
                    {"text": "🗺️ Village Map", "callback_data": "village_map"},
                    {"text": "📜 Sequences", "callback_data": "cmd_seq"}
                ],
                [
                    {"text": "💰 Resources", "callback_data": "status_resource"},
                    {"text": "🔄 Refresh Status", "callback_data": "refresh_status"}
                ],
                [
                    {"text": "⏹ Stop Macro", "callback_data": "stop_macro"}
                ]
            ]
        }
        return keyboard

    def get_sequence_menu_keyboard(self) -> dict:
        """Builds inline keyboard for VIP sequences."""
        catalog = get_sequences_catalog()
        buttons = []
        for v in catalog["vips"]:
            label = f"⭐ {v['icon']} {v['title']} ({v['actions_count']} ops)"
            buttons.append([{"text": label, "callback_data": f"seq_run:{v['id']}"}])

        buttons.append([{"text": f"📂 Browse All Sequences ({len(catalog['general'])})", "callback_data": "seq_page:0"}])
        buttons.append([
            {"text": "⏹ Stop Macro", "callback_data": "stop_macro"},
            {"text": "🔙 Main Menu", "callback_data": "refresh_status"}
        ])
        return {"inline_keyboard": buttons}

    def get_general_sequence_page_keyboard(self, page: int = 0) -> dict:
        """Builds paginated inline keyboard for standard sequences (6 per page)."""
        catalog = get_sequences_catalog()
        general = catalog["general"]
        page_size = 6
        total_pages = max(1, (len(general) + page_size - 1) // page_size)
        p = max(0, min(page, total_pages - 1))

        start = p * page_size
        end = min(start + page_size, len(general))
        items = general[start:end]

        buttons = []
        for item in items:
            v_badge = "🏡" if item["village"] == "home" else "⛵"
            label = f"{v_badge} {item['title'][:26]} ({item['actions_count']} ops)"
            buttons.append([{"text": label, "callback_data": f"seq_run:{item['id']}"}])

        # Navigation row
        nav_row = []
        if p > 0:
            nav_row.append({"text": "◀️ Prev", "callback_data": f"seq_page:{p - 1}"})
        nav_row.append({"text": f"⭐ VIPs ({p + 1}/{total_pages})", "callback_data": "cmd_seq"})
        if p + 1 < total_pages:
            nav_row.append({"text": "Next ▶️", "callback_data": f"seq_page:{p + 1}"})
        buttons.append(nav_row)

        buttons.append([{"text": "🔙 Main Menu", "callback_data": "refresh_status"}])
        return {"inline_keyboard": buttons}

    # ═══════════════════════════════════════════════════════════════════
    #  ALERT & AUTO-TRAVEL WORKFLOW
    # ═══════════════════════════════════════════════════════════════════

    def ensure_target_village(self, target: str, chat_id: str) -> bool:
        """
        Checks if the game is currently showing the target village.
        If in the opposite village:
        1. Sends an alert in Telegram chat: "Game is currently in X. Traveling to Y via boat..."
        2. Clicks boat to travel.
        3. Confirms arrival.
        """
        actual = self.scanner.detect_current_village()
        if actual == "unknown":
            actual = self.village_mode

        if actual != target:
            src_name = "🏡 Home Village" if actual == "home" else "⛵ Builder Base"
            dest_name = "🏡 Home Village" if target == "home" else "⛵ Builder Base"
            self.send_message(
                chat_id,
                f"⚠️ <b>Notice:</b> Game is currently in <b>{src_name}</b>.\n"
                f"⛵ Traveling to <b>{dest_name}</b> via boat..."
            )
            success = self.scanner.travel_via_boat(target)
            if success:
                self.send_message(
                    chat_id,
                    f"⚓ <b>Arrival confirmed!</b> Now in <b>{dest_name}</b>."
                )
            else:
                self.send_message(
                    chat_id,
                    f"⚠️ Boat travel dispatched. Verifying <b>{dest_name}</b>..."
                )
        
        self.village_mode = target
        self.config["village_mode"] = target
        save_telegram_config(self.config)
        return True

    # ═══════════════════════════════════════════════════════════════════
    #  COMMAND DISPATCHERS
    # ═══════════════════════════════════════════════════════════════════

    def handle_command(self, chat_id: str, command: str, args: str = ""):
        """Handles incoming slash commands and text triggers."""
        raw_full = f"{command} {args}".strip()
        clean_full = re.sub(r"^@\w+\s*", "", raw_full).strip()
        cmd = command.lower().strip()
        self._log(f"Handling command '{cmd}' (full: '{clean_full}') from chat {chat_id}")

        # Check for 'upgrade a specific building' pattern
        spec_match = re.match(
            r'^(?:/?upgrade[_\s]+a?[_\s]*spec(?:i|e)fic[_\s]*(?:building)?|/?upgrade[_\s]*spec(?:i|e)fic)\s*(.*)$',
            clean_full,
            re.IGNORECASE
        )
        if spec_match:
            target_str = spec_match.group(1).strip().strip('\'"')
            if not self._action_lock.acquire(blocking=True, timeout=1.5):
                self.send_message(chat_id, "⏳ <i>An operation is already in progress. Please wait a moment...</i>")
                return
            try:
                if target_str:
                    self.execute_upgrade_specific_action(chat_id, target_str)
                else:
                    self.execute_upgrade_specific_menu(chat_id)
            finally:
                self._action_lock.release()
            return

        if cmd in ("/start", "/help"):
            v_name = "🏡 Home Village" if self.village_mode == "home" else "⛵ Builder Base"
            msg = (
                f"👑 <b>Clash of Clans Remote Bot</b>\n\n"
                f"Current Mode: <b>{v_name}</b>\n\n"
                f"<b>Automation & Sequences:</b>\n"
                f"• /seq — Choose & run VIP farming sequences (or /seq 1-4)\n"
                f"• /stop — Immediately halt running sequence/macro\n"
                f"• /pause — Pause / resume running macro\n\n"
                f"<b>Village Commands:</b>\n"
                f"• /home_village — Switch to Home Village (auto-travels via boat)\n"
                f"• /builder_base — Switch to Builder Base (auto-travels via boat)\n\n"
                f"<b>Scanner & Action Commands:</b>\n"
                f"• /village_map — Detailed village map & upgrade analysis (builders, lab, pets, buildings)\n"
                f"• /upgrade_specific — Select from scanned cards to run custom upgrade sequence\n"
                f"• /status_resorce — Live resources (Gold, Elixir, DE, Gems) & snapshot\n"
                f"• /upgrade_building — Clickable list of buildings to upgrade\n"
                f"• /status — Status report with <b>Live Screenshot</b> of BlueStacks\n"
                f"• /reboot_game — Cleanly restart Clash of Clans on BlueStacks\n\n"
                f"<i>Tap below to switch villages, launch sequences, or inspect upgrades:</i>"
            )
            self.send_message(chat_id, msg, self.get_status_keyboard())

        elif cmd in ("/village_map", "/map", "/villagemap"):
            self.execute_village_map_command(chat_id)

        elif cmd in ("/status_resorce", "/status_resource", "/status_resources", "/resource", "/resources"):
            self.execute_resource_status(chat_id)

        elif cmd in ("/seq", "/sequences"):
            self.execute_seq_command(chat_id, args)

        elif cmd in ("/stop", "/stop_macro"):
            self.execute_stop_macro(chat_id)

        elif cmd in ("/pause", "/resume"):
            self.execute_pause_macro(chat_id)

        elif cmd == "/status":
            self.execute_status_with_screenshot(chat_id)

        elif cmd == "/home_village":
            if not self._action_lock.acquire(blocking=True, timeout=1.5):
                self.send_message(chat_id, "⏳ <i>An operation is already in progress. Please wait a moment...</i>")
                return
            try:
                self.ensure_target_village("home", chat_id)
                self.send_message(
                    chat_id,
                    "🏡 <b>Context set to Home Village</b>\nReady for Home Village upgrades.",
                    self.get_status_keyboard("home")
                )
            finally:
                self._action_lock.release()

        elif cmd == "/builder_base":
            if not self._action_lock.acquire(blocking=True, timeout=1.5):
                self.send_message(chat_id, "⏳ <i>An operation is already in progress. Please wait a moment...</i>")
                return
            try:
                self.ensure_target_village("builder", chat_id)
                self.send_message(
                    chat_id,
                    "⛵ <b>Context set to Builder Base</b>\nReady for Builder Base upgrades.",
                    self.get_status_keyboard("builder")
                )
            finally:
                self._action_lock.release()

        elif cmd == "/build_list":
            if not self._action_lock.acquire(blocking=True, timeout=1.5):
                self.send_message(chat_id, "⏳ <i>Scanning is already in progress. Please wait a moment...</i>")
                return
            try:
                self.execute_build_list(chat_id)
            finally:
                self._action_lock.release()

        elif cmd == "/builder_status":
            if not self._action_lock.acquire(blocking=True, timeout=1.5):
                self.send_message(chat_id, "⏳ <i>Checking builder status in progress. Please wait a moment...</i>")
                return
            try:
                self.execute_builder_status(chat_id)
            finally:
                self._action_lock.release()

        elif cmd == "/upgrade_building":
            if not self._action_lock.acquire(blocking=True, timeout=1.5):
                self.send_message(chat_id, "⏳ <i>An operation is already in progress. Please wait a moment...</i>")
                return
            try:
                self.execute_upgrade_building_menu(chat_id)
            finally:
                self._action_lock.release()

        elif cmd == "/reboot_game":
            if not self._action_lock.acquire(blocking=True, timeout=1.5):
                self.send_message(chat_id, "⏳ <i>An operation is already in progress. Please wait a moment...</i>")
                return
            try:
                self.execute_reboot_game(chat_id)
            finally:
                self._action_lock.release()

        else:
            self.send_message(
                chat_id,
                f"❓ Unknown command <code>{command}</code>. Use /help to see all commands.",
                self.get_status_keyboard()
            )

    def handle_callback_query(self, chat_id: str, query_id: str, data: str):
        """Handles inline keyboard button clicks."""
        self.answer_callback_query(query_id)
        self._log(f"Callback data '{data}' received")

        if data == "toggle_village":
            target = "builder" if self.village_mode == "home" else "home"
            with self._action_lock:
                self.ensure_target_village(target, chat_id)
                v_name = "🏡 Home Village" if target == "home" else "⛵ Builder Base"
                self.send_message(
                    chat_id,
                    f"Switched context to <b>{v_name}</b>.",
                    self.get_status_keyboard(target)
                )

        elif data == "set_home":
            with self._action_lock:
                self.ensure_target_village("home", chat_id)
                self.send_message(chat_id, "Set to 🏡 <b>Home Village</b>.", self.get_status_keyboard("home"))

        elif data == "set_builder":
            with self._action_lock:
                self.ensure_target_village("builder", chat_id)
                self.send_message(chat_id, "Set to ⛵ <b>Builder Base</b>.", self.get_status_keyboard("builder"))

        elif data == "build_list":
            with self._action_lock:
                self.execute_build_list(chat_id)

        elif data == "builder_status":
            with self._action_lock:
                self.execute_builder_status(chat_id)

        elif data == "village_map":
            self.execute_village_map_command(chat_id)

        elif data == "upgrade_menu":
            with self._action_lock:
                self.execute_upgrade_building_menu(chat_id)

        elif data == "upgrade_specific_menu":
            with self._action_lock:
                self.execute_upgrade_specific_menu(chat_id)

        elif data.startswith("upg_spec_page:"):
            try:
                page = int(data[14:].strip())
            except Exception:
                page = 0
            with self._action_lock:
                self.execute_upgrade_specific_menu(chat_id, page)

        elif data.startswith("upg_spec_run:"):
            target_building = data[13:].strip()
            with self._action_lock:
                self.execute_upgrade_specific_action(chat_id, target_building)

        elif data == "noop":
            pass

        elif data.startswith("upg:"):
            building_name = data[4:].strip()
            with self._action_lock:
                self.execute_upgrade_building_action(chat_id, building_name)

        elif data == "upg_cancel":
            self.send_message(chat_id, "❌ Building upgrade selection cancelled.", self.get_status_keyboard())

        elif data == "cmd_seq":
            with self._action_lock:
                self.execute_seq_command(chat_id, "")

        elif data.startswith("seq_run:"):
            ident = data[8:].strip()
            with self._action_lock:
                self.execute_run_sequence(chat_id, ident)

        elif data.startswith("seq_page:"):
            try:
                page = int(data[9:].strip())
            except Exception:
                page = 0
            with self._action_lock:
                self.execute_seq_page(chat_id, page)

        elif data in ("status_resource", "status_resorce"):
            with self._action_lock:
                self.execute_resource_status(chat_id)

        elif data == "stop_macro":
            with self._action_lock:
                self.execute_stop_macro(chat_id)

        elif data in ("pause_macro", "resume_macro"):
            with self._action_lock:
                self.execute_pause_macro(chat_id)

        elif data == "main_menu":
            v_name = "🏡 Home Village" if self.village_mode == "home" else "⛵ Builder Base"
            self.send_message(chat_id, f"📍 <b>Main Menu ({v_name})</b>", self.get_status_keyboard())

        elif data == "refresh_status":
            actual = self.scanner.detect_current_village()
            if actual != "unknown":
                self.village_mode = actual
                self.config["village_mode"] = actual
                save_telegram_config(self.config)
            v_name = "🏡 Home Village" if self.village_mode == "home" else "⛵ Builder Base"
            self.send_message(chat_id, f"🔄 Refreshed. Current village: <b>{v_name}</b>", self.get_status_keyboard())

    # ═══════════════════════════════════════════════════════════════════
    #  ACTION EXECUTIONS: /village_map, /build_list, /builder_status, /upgrade_building
    # ═══════════════════════════════════════════════════════════════════

    def execute_village_map_command(self, chat_id: str):
        """Executes or queues the village map analysis routine without interrupting ongoing macro."""
        if not self.app:
            self.send_message(chat_id, "⚠️ Autoclicker app is not attached.", self.get_status_keyboard())
            return

        is_running = getattr(self.app, "is_running", False)
        if is_running:
            # Macro is currently executing an ongoing sequence.
            # Queue for execution right when the current loop cycle finishes.
            self.app.pending_cycle_task = ("village_map", chat_id)
            self.send_message(
                chat_id,
                "⏳ <b>Village Map Queued</b>\n"
                "An ongoing macro loop is currently active.\n"
                "The bot will <b>not interrupt</b> the active battle/loop.\n\n"
                "As soon as this cycle completes, it will automatically run <code>rdc</code>, "
                "map your village, send the detailed analysis, and smoothly continue the ongoing macro!",
                self.get_status_keyboard()
            )
        else:
            # Bot is idle: execute immediately in background thread
            self.send_message(
                chat_id,
                "🗺️ <b>Mapping Village...</b>\n"
                "Executing <code>rdc</code> sequence to read village data...",
                self.get_status_keyboard()
            )
            def _worker():
                self.app.run_village_map_subroutine(chat_id)
            threading.Thread(target=_worker, daemon=True).start()

    def execute_build_list(self, chat_id: str):
        """Scans Builder Menu for available building upgrades and sends summary."""
        v_name = "🏡 Home Village" if self.village_mode == "home" else "⛵ Builder Base"
        self.send_message(chat_id, f"📋 <i>Scanning available upgrades in {v_name}... Please wait.</i>")

        self.ensure_target_village(self.village_mode, chat_id)

        upgrades = self.scanner.get_available_build_list(max_scrolls=40, village=self.village_mode)
        if not upgrades:
            self.send_message(
                chat_id,
                f"ℹ️ <b>No available upgrades found</b> in {v_name}.\n"
                f"All buildings may be maxed, or builders are fully occupied.",
                self.get_status_keyboard()
            )
            return

        lines = [
            f"📋 <b>Available Upgrades — {v_name}</b>",
            "━━━━━━━━━━━━━━━━━━━━━━━━━"
        ]

        for u in upgrades:
            cost = u.get("cost")
            if cost is not None and isinstance(cost, (int, float)):
                cost_str = f"{int(cost):,}"
            else:
                cost_str = "N/A"
            res = u.get("resource", "Gold")
            res_icon = "💰" if "Gold" in res else ("🧪" if "Elixir" in res and "Dark" not in res else "🛢️")
            sub = f" ({u['subtitle']})" if u.get("subtitle") and u["subtitle"] != "Available" else ""
            t_str = u.get("time", "Ready")
            lines.append(f"• <b>{u['name']}{sub}</b>")
            lines.append(f"  {res_icon} {cost_str} {res}  |  ⏱️ {t_str}")

        lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━")
        lines.append(f"Total: <b>{len(upgrades)}</b> upgrades detected.")
        lines.append("\n<i>Send /upgrade_building to upgrade any of these directly!</i>")

        self.send_message(chat_id, "\n".join(lines), self.get_status_keyboard())

    def execute_builder_status(self, chat_id: str):
        """Reads active ongoing upgrades from builder banner and sends summary."""
        v_name = "🏡 Home Village" if self.village_mode == "home" else "⛵ Builder Base"
        self.send_message(chat_id, f"🔨 <i>Checking active builders in {v_name}...</i>")

        self.ensure_target_village(self.village_mode, chat_id)

        active = self.scanner.get_builder_status(village=self.village_mode)
        max_b = 2 if self.village_mode == "builder" else 6
        if not active:
            self.send_message(
                chat_id,
                f"🔨 <b>Builder Status — {v_name}</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                f"All builders are currently <b>Free / Idle</b>! (0/{max_b})\n"
                f"━━━━━━━━━━━━━━━━━━━━━━━━━",
                self.get_status_keyboard()
            )
            return

        lines = [
            f"🔨 <b>Active Builders — {v_name}</b>",
            "━━━━━━━━━━━━━━━━━━━━━━━━━"
        ]

        for i, b in enumerate(active, start=1):
            apprentice_badge = " 🧑‍🎓 [Apprentice]" if b.get("has_apprentice") else ""
            time_rem = b.get("time_remaining", "Upgrading")
            lines.append(f"<b>{i}. {b['building']}</b>{apprentice_badge}")
            lines.append(f"   ⏱️ {time_rem} remaining")

        lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━")
        lines.append(f"Busy: <b>{len(active)}</b> builder(s) working.")

        self.send_message(chat_id, "\n".join(lines), self.get_status_keyboard())

    def execute_upgrade_building_menu(self, chat_id: str):
        """Scans upgrades and presents a clickable inline keyboard for selecting an upgrade."""
        v_name = "🏡 Home Village" if self.village_mode == "home" else "⛵ Builder Base"
        self.send_message(chat_id, f"🔍 <i>Scanning available upgrades in {v_name} to generate clickable menu...</i>")

        self.ensure_target_village(self.village_mode, chat_id)

        upgrades = self.scanner.get_available_build_list(max_scrolls=40, village=self.village_mode)
        if not upgrades:
            self.send_message(
                chat_id,
                f"ℹ️ No available building upgrades found in {v_name}.",
                self.get_status_keyboard()
            )
            return

        buttons = []
        for u in upgrades[:8]:  # Up to 8 items per page
            cost = u.get("cost")
            if cost is not None and isinstance(cost, (int, float)):
                if cost >= 1_000_000:
                    cost_str = f"{cost/1_000_000:.1f}M"
                else:
                    cost_str = f"{cost/1_000:.0f}k"
            else:
                cost_str = ""
            res = u.get("resource", "Gold")
            res_icon = "💰" if "Gold" in res else ("🧪" if "Dark" not in res else "🛢️")
            t_str = u.get("time", "Ready")
            label = f"{u['name']} — {res_icon} {cost_str} | ⏱️ {t_str}"
            buttons.append([{"text": label, "callback_data": f"upg:{u['name']}"}])

        buttons.append([{"text": "❌ Cancel", "callback_data": "upg_cancel"}])
        kb = {"inline_keyboard": buttons}

        msg = (
            f"🏗️ <b>Select Building to Upgrade ({v_name}):</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"Tap any button below. BlueStacks will automatically scroll to it, "
            f"center the camera, and start the upgrade."
        )
        self.send_message(chat_id, msg, kb)

    def execute_upgrade_building_action(self, chat_id: str, building_name: str):
        """Executes the full automated upgrade of the chosen building."""
        v_name = "🏡 Home Village" if self.village_mode == "home" else "⛵ Builder Base"
        self.send_message(
            chat_id,
            f"⏳ <b>Initiating Upgrade for {building_name}</b>...\n"
            f"Locating building in {v_name} Builder Menu and centering camera."
        )

        self.ensure_target_village(self.village_mode, chat_id)

        res = self.scanner.upgrade_building(building_name)
        if res.get("success"):
            msg = (
                f"🎉 <b>Upgrade Successfully Started!</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🏰 <b>Building:</b> {res['building']}\n"
                f"💰 <b>Cost:</b> {res['cost']}\n"
                f"⏱️ <b>Duration:</b> {res['time']}\n"
                f"🔨 <b>Active Builders:</b> {res['builders']} busy\n"
                f"━━━━━━━━━━━━━━━━━━━━━━━━━"
            )
            # Send confirmation with screenshot of upgrading village
            photo = self.capture_bluestacks_screenshot()
            if photo:
                self.send_photo(chat_id, photo, caption=msg, reply_markup=self.get_status_keyboard())
            else:
                self.send_message(chat_id, msg, self.get_status_keyboard())
        else:
            err = res.get("error", "Unknown error occurred.")
            self.send_message(
                chat_id,
                f"❌ <b>Upgrade Aborted:</b>\n{err}",
                self.get_status_keyboard()
            )

    def find_upgrade_specific_sequence(self) -> Optional[Dict[str, Any]]:
        """
        Searches sequences directory and subdirectories for any user sequence containing
        an action of type 'upgrade a specific building' (or equivalent).
        Returns metadata dict including path, title, village, and actions_count.
        """
        target_types = {
            "upgrade a specific building",
            "upgrade a specefic building",
            "upgrade_specific_building",
            "upgrade_specific",
            "upgrade_building"
        }

        search_dirs = [BASE_SEQ_DIR]
        if os.path.isdir(VIP_SEQ_DIR):
            search_dirs.append(VIP_SEQ_DIR)
        
        try:
            for entry in os.scandir(BASE_SEQ_DIR):
                if entry.is_dir() and entry.path not in search_dirs:
                    search_dirs.append(entry.path)
        except Exception:
            pass

        candidates = []
        for s_dir in search_dirs:
            if not os.path.isdir(s_dir):
                continue
            for fn in os.listdir(s_dir):
                if not fn.endswith(".json"):
                    continue
                fpath = os.path.join(s_dir, fn)
                if not os.path.isfile(fpath):
                    continue
                try:
                    with open(fpath, "r", encoding="utf-8") as fp:
                        data = json.load(fp)
                        actions = data.get("actions", [])
                        has_upgrade_action = False
                        for act in actions:
                            act_type = str(act.get("click_type") or act.get("type") or "").strip().lower()
                            if act_type in target_types:
                                has_upgrade_action = True
                                break
                        if has_upgrade_action:
                            mtime = os.path.getmtime(fpath)
                            candidates.append({
                                "path": fpath,
                                "filename": fn,
                                "title": data.get("name") or fn.replace(".json", ""),
                                "village": data.get("village_mode", "home"),
                                "actions_count": len(actions),
                                "mtime": mtime
                            })
                except Exception:
                    continue

        if not candidates:
            return None

        # Prioritize currently active sequence if it matches
        if self.active_sequence_name:
            for c in candidates:
                if c["title"].lower() == self.active_sequence_name.lower():
                    return c

        # Otherwise sort by most recently modified
        candidates.sort(key=lambda x: x["mtime"], reverse=True)
        return candidates[0]

    def execute_upgrade_specific_menu(self, chat_id: str, page: int = 0):
        """
        Reads recent scan data from logs/recorded_info.json and presents
        selectable options with switch_inline_query_current_chat buttons.
        When user clicks a building card button, Telegram immediately writes:
        'upgrade a specefic building "<card_label>"' into their chat input!
        """
        log_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
        rec_path = os.path.join(log_dir, "recorded_info.json")

        cards = []
        scan_meta = {}
        if os.path.exists(rec_path):
            try:
                with open(rec_path, "r", encoding="utf-8") as fp:
                    data = json.load(fp)
                    cards = data.get("cards", [])
                    scan_meta = data
            except Exception as e:
                self._log(f"Error reading recorded_info.json: {e}")

        if not cards:
            msg = (
                "ℹ️ <b>No Recorded Building Data Found</b>\n"
                "━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                "No scanned cards were found in <code>logs/recorded_info.json</code>.\n\n"
                "To record buildings:\n"
                "• Run a sequence containing the <b>record info</b> action, OR\n"
                "• Use /build_list to scan available upgrades.\n\n"
                "Once scanned, return here to pick any building for upgrade!"
            )
            self.send_message(chat_id, msg, self.get_status_keyboard())
            return

        valid_cards = [c for c in cards if c.get("name") and c["name"].strip()]
        if not valid_cards:
            valid_cards = cards

        page_size = 6
        total_pages = max(1, (len(valid_cards) + page_size - 1) // page_size)
        p = max(0, min(page, total_pages - 1))
        start = p * page_size
        end = min(start + page_size, len(valid_cards))
        page_items = valid_cards[start:end]

        buttons = []
        for c in page_items:
            name = c.get("name", "Unknown")
            sub = c.get("subtitle", "")
            sub_str = f" {sub}" if sub and sub != "Available" else ""
            cost = c.get("cost")
            res = c.get("resource", "Gold")
            if cost is not None and isinstance(cost, (int, float)):
                cost_str = f"{int(cost):,} {res}"
            else:
                cost_str = ""

            # Full label e.g. "Wizard Tower Lvl 8 1,000,000 Gold"
            full_card_label = f"{name}{sub_str} {cost_str}".strip() if cost_str else f"{name}{sub_str}".strip()

            # Display button text
            res_icon = "💰" if "Gold" in res else ("🧪" if "Dark" not in res else "🛢️")
            t_str = c.get("time", "")
            time_badge = f" | ⏱️ {t_str}" if t_str else ""
            btn_label = f"🏗️ {name}{sub_str} — {res_icon} {cost_str}{time_badge}"
            if len(btn_label) > 42:
                btn_label = f"🏗️ {name}{sub_str} — {res_icon} {cost_str}"
            if len(btn_label) > 42:
                btn_label = btn_label[:41] + "…"

            # Inline query button (Telegram API inserts "@BotUsername <query>" into input field)
            query_text = f'upgrade a specefic building "{full_card_label}"'
            buttons.append([
                {"text": btn_label, "switch_inline_query_current_chat": query_text}
            ])

        # Pagination controls
        nav_row = []
        if p > 0:
            nav_row.append({"text": "◀️ Prev", "callback_data": f"upg_spec_page:{p - 1}"})
        nav_row.append({"text": f"📄 {p + 1}/{total_pages} ({len(valid_cards)} items)", "callback_data": "noop"})
        if p + 1 < total_pages:
            nav_row.append({"text": "Next ▶️", "callback_data": f"upg_spec_page:{p + 1}"})
        if nav_row:
            buttons.append(nav_row)

        buttons.append([
            {"text": "🔄 Refresh Scans", "callback_data": "upg_spec_page:0"},
            {"text": "🔙 Main Menu", "callback_data": "refresh_status"}
        ])

        v_str = scan_meta.get("village_name") or ("Home Village" if scan_meta.get("village") == "home" else "Builder Base")
        msg = (
            f"🎯 <b>Select Building to Upgrade ({v_str})</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"Loaded <b>{len(valid_cards)}</b> buildings from recent <code>record info</code> scan.\n\n"
            f"👇 <b>Tap any building below:</b>\n"
            f"It will automatically fill your message box with:\n"
            f"<code>upgrade a specefic building \"&lt;name&gt;\"</code>\n\n"
            f"Send the message, and your custom upgrade sequence will automatically run!"
        )
        self.send_message(chat_id, msg, {"inline_keyboard": buttons})

    def execute_upgrade_specific_action(self, chat_id: str, target_building: str):
        """
        Executes the user's custom sequence containing the 'upgrade a specific building' action.
        Injects target_building into the sequence action, loads it into the autoclicker app,
        and starts the sequence safe run.
        Falls back to direct scanner execution if no custom sequence is found.
        """
        target_building = target_building.strip().strip('\'"')
        if not target_building:
            self.send_message(chat_id, "⚠️ No target building specified.", self.get_status_keyboard())
            return

        v_name = "🏡 Home Village" if self.village_mode == "home" else "⛵ Builder Base"
        self.send_message(
            chat_id,
            f"🎯 <b>Upgrade Target:</b> <b>{target_building}</b>\n"
            f"Searching for user-created sequence with 'upgrade a specific building' action..."
        )

        seq_info = self.find_upgrade_specific_sequence()
        target_types = {
            "upgrade a specific building",
            "upgrade a specefic building",
            "upgrade_specific_building",
            "upgrade_specific",
            "upgrade_building"
        }

        if seq_info and self.app:
            title = seq_info["title"]
            ops = seq_info["actions_count"]
            v_target = seq_info.get("village", self.village_mode)

            self.send_message(
                chat_id,
                f"🚀 <b>Found Custom Sequence:</b> <b>{title}</b>\n"
                f"⚡ Total Steps: <b>{ops}</b> ops | 📍 Village: <b>{v_target.title()}</b>\n"
                f"Injecting target building: <code>{target_building}</code>\n"
                f"Launching sequence from scratch..."
            )

            # Stop active run if running
            if getattr(self.app, "is_running", False):
                self._log("Stopping active clicker before loading user sequence...")
                self.app.stop_clicker_safe()
                time.sleep(0.4)

            # Ensure target village
            if v_target in ("home", "builder"):
                self.ensure_target_village(v_target, chat_id)

            # Load sequence file into autoclicker
            loaded = self.app.load_sequence_file(seq_info["path"])
            if loaded:
                def _inject_target_and_start():
                    actions_list = getattr(self.app, "click_actions", None) or getattr(self.app, "actions", [])
                    injected_count = 0
                    for act in actions_list:
                        act_type = str(getattr(act, "click_type", None) or getattr(act, "type", None) or "").strip().lower()
                        if act_type in target_types:
                            act.target_building = target_building
                            injected_count += 1

                    if hasattr(self.app, "_refresh_tree"):
                        try:
                            self.app._refresh_tree()
                        except Exception:
                            pass
                    self.app.start_clicker_safe()
                    self._log(f"Started custom sequence '{title}' with target '{target_building}' (injected in {injected_count} action(s)).")

                if hasattr(self.app, "root") and self.app.root and threading.current_thread() is not threading.main_thread():
                    self.app.root.after(30, _inject_target_and_start)
                else:
                    _inject_target_and_start()

                self.active_sequence_name = title
                time.sleep(1.2)
                photo = self.capture_bluestacks_screenshot()
                caption = (
                    f"🚀 <b>Custom Sequence Successfully Running!</b>\n"
                    f"━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                    f"📜 Sequence: <b>{title}</b>\n"
                    f"🎯 Target: <b>{target_building}</b>\n"
                    f"⚡ Actions: <b>{ops}</b> steps\n"
                    f"🟢 Engine State: <b>RUNNING</b>\n"
                    f"━━━━━━━━━━━━━━━━━━━━━━━━━"
                )
                if photo:
                    self.send_photo(chat_id, photo, caption=caption, reply_markup=self.get_status_keyboard())
                else:
                    self.send_message(chat_id, caption, self.get_status_keyboard())
                return
            else:
                self._log(f"Failed to load sequence file {seq_info['path']}, falling back to direct upgrade...")

        # Fallback to direct execution on BlueStacks if no user sequence found or app not connected
        self.send_message(
            chat_id,
            f"ℹ️ <i>No custom sequence found containing this action.</i>\n"
            f"Executing direct building upgrade for <b>{target_building}</b> in {v_name}..."
        )
        self.ensure_target_village(self.village_mode, chat_id)
        res = self.scanner.scroll_to_and_select_building(target_building, village=self.village_mode, confirm_upgrade=True)
        if res.get("success"):
            b_name = res.get("card", {}).get("name", target_building)
            cost_val = res.get("card", {}).get("cost", "N/A")
            cost_fmt = f"{int(cost_val):,}" if isinstance(cost_val, (int, float)) else str(cost_val)
            res_type = res.get("card", {}).get("resource", "Gold")
            time_val = res.get("card", {}).get("time", "Ready")
            msg = (
                f"🎉 <b>Building Selected & Upgraded!</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🏰 <b>Building:</b> {b_name}\n"
                f"💰 <b>Cost:</b> {cost_fmt} {res_type}\n"
                f"⏱️ <b>Duration:</b> {time_val}\n"
                f"━━━━━━━━━━━━━━━━━━━━━━━━━"
            )
            photo = self.capture_bluestacks_screenshot()
            if photo:
                self.send_photo(chat_id, photo, caption=msg, reply_markup=self.get_status_keyboard())
            else:
                self.send_message(chat_id, msg, self.get_status_keyboard())
        else:
            err = res.get("error", "Could not locate building on screen.")
            self.send_message(chat_id, f"❌ <b>Upgrade Aborted:</b> {err}", self.get_status_keyboard())

    # ═══════════════════════════════════════════════════════════════════
    #  ACTION EXECUTIONS: /seq, /stop, /pause, Sequence Profiles
    # ═══════════════════════════════════════════════════════════════════

    def execute_seq_command(self, chat_id: str, args: str = ""):
        """Lists VIP sequences or executes specified sequence."""
        sub = args.strip().lower()
        if sub in ("stop", "halt"):
            self.execute_stop_macro(chat_id)
            return
        if sub in ("pause", "resume"):
            self.execute_pause_macro(chat_id)
            return
        if sub in ("all", "list", "more"):
            self.execute_seq_page(chat_id, 0)
            return
        if sub:
            # Direct execution attempt (e.g. /seq 1, /seq vip1, /seq dump)
            self.execute_run_sequence(chat_id, sub)
            return

        catalog = get_sequences_catalog()
        vips = catalog["vips"]

        lines = [
            "📜 <b>Automation Sequences & VIP Profiles</b>",
            "━━━━━━━━━━━━━━━━━━━━━━━━━",
            "⭐ <b>VIP PROFILES (Recommended):</b>"
        ]

        for i, v in enumerate(vips, start=1):
            lines.append(f"\n{i}️⃣ <b>{v['icon']} {v['title']}</b>")
            lines.append(f"   • Village: <b>{v['village_name']}</b> | ⚡ <b>{v['actions_count']}</b> ops")
            lines.append(f"   • <i>{v['desc']}</i>")

        lines.append("\n━━━━━━━━━━━━━━━━━━━━━━━━━")
        lines.append(f"📁 <i>{len(catalog['general'])} additional standard profiles available.</i>")
        lines.append("<i>Tap below to load and run immediately, or send <code>/seq 1-4</code>:</i>")

        self.send_message(chat_id, "\n".join(lines), self.get_sequence_menu_keyboard())

    def execute_seq_page(self, chat_id: str, page: int = 0):
        """Displays paginated list of general sequences."""
        catalog = get_sequences_catalog()
        general = catalog["general"]
        page_size = 6
        total_pages = max(1, (len(general) + page_size - 1) // page_size)
        p = max(0, min(page, total_pages - 1))

        msg = (
            f"📂 <b>All Available Sequences (Page {p + 1}/{total_pages})</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"Total profiles: <b>{len(general)}</b>\n"
            f"Tap any profile to load and start execution:"
        )
        self.send_message(chat_id, msg, self.get_general_sequence_page_keyboard(p))

    def execute_run_sequence(self, chat_id: str, identifier: str):
        """Loads and starts a sequence remotely."""
        catalog = get_sequences_catalog()
        target_seq = None

        ident = identifier.strip()
        if ident.startswith("seq_run:"):
            ident = ident[8:].strip()

        if ident.startswith("vip_"):
            try:
                idx = int(ident[4:])
                if 0 <= idx < len(catalog["vips"]):
                    target_seq = catalog["vips"][idx]
            except Exception:
                pass
        elif ident.startswith("gen_"):
            try:
                idx = int(ident[4:])
                if 0 <= idx < len(catalog["general"]):
                    target_seq = catalog["general"][idx]
            except Exception:
                pass
        elif ident.isdigit():
            idx = int(ident) - 1
            if 0 <= idx < len(catalog["vips"]):
                target_seq = catalog["vips"][idx]
        elif ident.startswith("vip") and ident[3:].isdigit():
            idx = int(ident[3:]) - 1
            if 0 <= idx < len(catalog["vips"]):
                target_seq = catalog["vips"][idx]
        else:
            # Match by relative path, filename, or title
            ident_clean = ident.lower().replace("\\", "/").replace(".json", "")
            for item in catalog["vips"] + catalog["general"]:
                cand_rel = item["rel_path"].lower().replace("\\", "/").replace(".json", "")
                cand_fn = item["filename"].lower().replace(".json", "")
                cand_title = item["title"].lower()
                if ident_clean in (cand_rel, cand_fn, cand_title) or ident_clean in cand_title:
                    target_seq = item
                    break

        if not target_seq or not os.path.isfile(target_seq["full_path"]):
            self.send_message(
                chat_id,
                f"❌ <b>Sequence Not Found:</b> <code>{identifier}</code>\n"
                f"Use /seq to view all available VIP profiles.",
                self.get_sequence_menu_keyboard()
            )
            return

        title = target_seq["title"]
        v_target = target_seq["village"]
        v_name = target_seq["village_name"]
        ops = target_seq["actions_count"]

        # Alert Telegram that sequence is being loaded
        self.send_message(
            chat_id,
            f"⏳ <b>Loading Profile:</b> <b>{title}</b>\n"
            f"📍 Target Village: <b>{v_name}</b> | ⚡ <b>{ops}</b> actions\n"
            f"Verifying village alignment before starting..."
        )

        # Auto-travel if required
        if v_target in ("home", "builder"):
            self.ensure_target_village(v_target, chat_id)

        # Load and launch in autoclicker app if available
        if self.app:
            if getattr(self.app, "is_running", False):
                self._log("Stopping active clicker run before loading new sequence...")
                self.app.stop_clicker_safe()
                time.sleep(0.4)

            loaded = self.app.load_sequence_file(target_seq["full_path"])
            if loaded:
                self.app.start_clicker_safe()
                self._log(f"Started sequence '{title}' on autoclicker app.")
            else:
                self._log(f"Warning: load_sequence_file returned False for {target_seq['full_path']}")

        self.active_sequence_name = title

        # Wait a moment and send screenshot confirmation
        time.sleep(1.2)
        photo = self.capture_bluestacks_screenshot()
        caption = (
            f"🚀 <b>Sequence Successfully Running!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"📜 Profile: <b>{title}</b>\n"
            f"📍 Village: <b>{v_name}</b>\n"
            f"⚡ Total Operations: <b>{ops}</b> ops\n"
            f"🟢 Engine State: <b>RUNNING</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"<i>Tap below to monitor status or stop macro:</i>"
        )
        if photo:
            self.send_photo(chat_id, photo, caption=caption, reply_markup=self.get_status_keyboard(v_target))
        else:
            self.send_message(chat_id, caption, self.get_status_keyboard(v_target))

    def execute_stop_macro(self, chat_id: str):
        """Remotely stops the currently running autoclicker macro."""
        if self.app:
            self.app.stop_clicker_safe()
        self._log("⏹ Macro stopped via Telegram command.")
        time.sleep(0.5)
        photo = self.capture_bluestacks_screenshot()
        caption = (
            "⏹ <b>Macro Stopped!</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            "Autoclicker loop has been halted.\n"
            "BlueStacks is safe and idle."
        )
        if photo:
            self.send_photo(chat_id, photo, caption=caption, reply_markup=self.get_status_keyboard())
        else:
            self.send_message(chat_id, caption, self.get_status_keyboard())

    def execute_pause_macro(self, chat_id: str):
        """Remotely pauses or resumes the macro."""
        if not self.app:
            self.send_message(chat_id, "ℹ️ No autoclicker macro currently connected.", self.get_status_keyboard())
            return
        is_paused = getattr(self.app, "is_paused", False)
        self.app.pause_clicker_safe()
        if is_paused:
            msg = "▶️ <b>Macro Resumed.</b>\nClicker execution continued."
        else:
            msg = "⏸ <b>Macro Paused.</b>\nClicker execution paused."
        self.send_message(chat_id, msg, self.get_status_keyboard())

    def execute_resource_status(self, chat_id: str):
        """Scans current resource storage bars and sends report with live screenshot."""
        frame = self.capture_bluestacks_frame()
        if frame is None:
            self.send_message(chat_id, "❌ <b>Error:</b> Could not capture BlueStacks screen.", self.get_status_keyboard())
            return

        actual = self.scanner.detect_current_village(frame)
        if actual == "unknown":
            actual = self.village_mode
        v_name = "🏡 Home Village" if actual == "home" else "⛵ Builder Base"

        lines = [
            f"📊 <b>Resource Status — {v_name}</b>",
            "━━━━━━━━━━━━━━━━━━━━━━━━━"
        ]

        if actual == "home":
            from home_village.storage_reader import HomeVillageStorageReader
            reader = HomeVillageStorageReader()
            res = reader.scan_image(frame, is_roi=False)
            if res.get("success"):
                g = res.get("gold")
                e = res.get("elixir")
                de = res.get("dark_elixir")
                gems = res.get("gems")

                g_fmt = f"{int(g):,}" if (g is not None and isinstance(g, (int, float))) else "Not detected"
                e_fmt = f"{int(e):,}" if (e is not None and isinstance(e, (int, float))) else "Not detected"
                de_fmt = f"{int(de):,}" if (de is not None and isinstance(de, (int, float))) else "Not detected"

                lines.append(f"🪙 <b>Gold:</b> {g_fmt}")
                lines.append(f"🧪 <b>Elixir:</b> {e_fmt}")
                lines.append(f"💧 <b>Dark Elixir:</b> {de_fmt}")
                if gems is not None and isinstance(gems, (int, float)):
                    lines.append(f"💎 <b>Gems:</b> {int(gems):,}")
                lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━")
                total = (int(g) if isinstance(g, (int, float)) else 0) + (int(e) if isinstance(e, (int, float)) else 0) + (int(de) if isinstance(de, (int, float)) else 0)
                lines.append(f"💰 <b>Total Loot Stored:</b> {total:,}")
            else:
                lines.append("⚠️ <i>Could not parse digits (screen may be obscured or modal dialog open).</i>")
        else:
            from resource_tracker import BlueStacksResourceReader
            r_dict = self.scanner._get_window_rect() or {"x": 0, "y": 0, "w": frame.shape[1], "h": frame.shape[0]}
            reader = BlueStacksResourceReader()
            res = reader.read(r_dict, num_samples=1)
            if res.get("success"):
                g = res.get("gold")
                e = res.get("elixir")
                g_fmt = f"{int(g):,}" if (g is not None and isinstance(g, (int, float))) else "Not detected"
                e_fmt = f"{int(e):,}" if (e is not None and isinstance(e, (int, float))) else "Not detected"
                lines.append(f"🪙 <b>Builder Gold:</b> {g_fmt}")
                lines.append(f"🧪 <b>Builder Elixir:</b> {e_fmt}")
                lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━")
                total = (int(g) if isinstance(g, (int, float)) else 0) + (int(e) if isinstance(e, (int, float)) else 0)
                lines.append(f"💰 <b>Total Stored:</b> {total:,}")
            else:
                lines.append("⚠️ <i>Could not parse digits (screen may be transitioning).</i>")

        lines.append("━━━━━━━━━━━━━━━━━━━━━━━━━")
        lines.append("<i>Live BlueStacks snapshot attached:</i>")

        caption = "\n".join(lines)
        buf = self.encode_frame_for_telegram(frame)
        if buf:
            sent = self.send_photo(chat_id, buf, caption=caption, reply_markup=self.get_status_keyboard(actual))
            if not sent:
                self.send_message(chat_id, caption, self.get_status_keyboard(actual))
        else:
            self.send_message(chat_id, caption, self.get_status_keyboard(actual))

    def execute_status_with_screenshot(self, chat_id: str):
        """Replies with detailed status and attaches a live BlueStacks screenshot."""
        actual = self.scanner.detect_current_village()
        v_name = "🏡 Home Village" if actual == "home" else ("⛵ Builder Base" if actual == "builder" else "❓ Unknown")
        mode_name = "🏡 Home Village" if self.village_mode == "home" else "⛵ Builder Base"
        
        # Calculate uptime
        uptime_sec = int(time.time() - self._start_time)
        hrs = uptime_sec // 3600
        mins = (uptime_sec % 3600) // 60

        macro_state = "🟢 RUNNING" if self.is_macro_running() else ("⏸ PAUSED" if self.is_macro_paused() else "⏹ IDLE")
        active_seq = self.active_sequence_name or "None loaded"

        caption = (
            f"📊 <b>Game Status & Live Feed</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"• Target Village Mode: <b>{mode_name}</b>\n"
            f"• Game Screen: <b>{v_name}</b>\n"
            f"• Active Sequence: <b>{active_seq}</b>\n"
            f"• Macro Engine: <b>{macro_state}</b>\n"
            f"• Bot Runtime: <b>{hrs}h {mins}m</b>\n"
            f"• BlueStacks Link: <b>Active & Streaming</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"<i>Tap below to switch village, run sequences, or trigger upgrades:</i>"
        )

        kb = self.get_status_keyboard(actual if actual != "unknown" else self.village_mode)
        photo = self.capture_bluestacks_screenshot()
        if photo:
            sent = self.send_photo(chat_id, photo, caption=caption, reply_markup=kb)
            if not sent:
                self.send_message(chat_id, caption, kb)
        else:
            self.send_message(chat_id, caption, kb)

    def execute_reboot_game(self, chat_id: str):
        """Executes clean reboot of Clash of Clans on BlueStacks."""
        self.send_message(chat_id, "🔄 <b>Rebooting Clash of Clans...</b>\nTerminating and reloading app on BlueStacks.")
        ok = self.scanner.reboot_game()
        time.sleep(1.5)
        photo = self.capture_bluestacks_screenshot()
        if ok:
            caption = "✅ <b>Game Reboot Complete!</b>\nVillage is back online and centered."
            if photo:
                self.send_photo(chat_id, photo, caption=caption, reply_markup=self.get_status_keyboard())
            else:
                self.send_message(chat_id, caption, self.get_status_keyboard())
        else:
            self.send_message(chat_id, "⚠️ Reboot completed with warnings. Verifying game...", self.get_status_keyboard())

    # ═══════════════════════════════════════════════════════════════════
    #  DAEMON POLLING LOOP & DISCONNECT WATCHDOG
    # ═══════════════════════════════════════════════════════════════════

    def _poll_loop(self):
        self._log("Telegram polling thread started.")
        while self._running:
            if not self.bot_token:
                time.sleep(2.0)
                continue

            # Periodic Auto-Recovery check (Removed as requested)
            # Long polling for updates
            try:
                url = self._api_url("getUpdates")
                params = {"offset": self._last_update_id + 1, "timeout": 15}
                resp = requests.get(url, params=params, timeout=20)
                if resp.status_code != 200:
                    time.sleep(3.0)
                    continue

                data = resp.json()
                if not data.get("ok"):
                    time.sleep(3.0)
                    continue

                for update in data.get("result", []):
                    self._last_update_id = update["update_id"]

                    # 1. Message update
                    if "message" in update and "text" in update["message"]:
                        msg = update["message"]
                        chat_id = str(msg["chat"]["id"])
                        text = msg["text"].strip()
                        clean_text = re.sub(r"^@\w+\s*", "", text).strip()

                        # Check if any brain waiter is awaiting a reply from this chat
                        handled_by_waiter = False
                        with self._action_lock:
                            for w in list(self._reply_waiters):
                                if w["chat_id"] == chat_id:
                                    w["result"] = clean_text or text
                                    w["event"].set()
                                    self._reply_waiters.remove(w)
                                    handled_by_waiter = True
                                    break
                        if handled_by_waiter:
                            self.send_message(chat_id, f"✅ <b>Received:</b> <i>{clean_text or text}</i>. Brain resuming...")
                            continue

                        parts = clean_text.split(maxsplit=1)
                        cmd = parts[0] if parts else ""
                        args = parts[1] if len(parts) > 1 else ""

                        def _run_cmd(c_id=chat_id, c=cmd, a=args):
                            try:
                                self.handle_command(c_id, c, a)
                            except Exception as e:
                                import traceback
                                self._log(f"Error handling command {c}: {e}\n{traceback.format_exc()}")
                                self.send_message(c_id, f"⚠️ <b>Error executing {c}:</b> {e}")

                        threading.Thread(target=_run_cmd, daemon=True).start()

                    # 2. Callback query update
                    elif "callback_query" in update:
                        cb = update["callback_query"]
                        q_id = cb["id"]
                        chat_id = str(cb["message"]["chat"]["id"])
                        cb_data = cb.get("data", "")

                        # Check if button click is a response to wait_for_reply
                        if cb_data.startswith("reply:"):
                            ans = cb_data[len("reply:"):]
                            self.answer_callback_query(q_id, f"Selected: {ans}")
                            with self._action_lock:
                                for w in list(self._reply_waiters):
                                    if w["chat_id"] == chat_id:
                                        w["result"] = ans
                                        w["event"].set()
                                        self._reply_waiters.remove(w)
                                        break
                            self.send_message(chat_id, f"✅ <b>Selected:</b> <i>{ans}</i>. Brain resuming...")
                            continue

                        def _run_cb(c_id=chat_id, q=q_id, d=cb_data):
                            try:
                                self.handle_callback_query(c_id, q, d)
                            except Exception as e:
                                import traceback
                                self._log(f"Error handling callback {d}: {e}\n{traceback.format_exc()}")
                                self.send_message(c_id, f"⚠️ <b>Error executing action:</b> {e}")

                        threading.Thread(target=_run_cb, daemon=True).start()

            except requests.exceptions.Timeout:
                continue
            except Exception as e:
                import traceback
                self._log(f"Polling loop exception: {e}\n{traceback.format_exc()}")
                time.sleep(3.0)

        self._log("Telegram polling thread terminated.")

    def register_commands_menu(self) -> bool:
        """Registers the bot command autocomplete popup menu with Telegram via setMyCommands."""
        if not self.bot_token:
            return False
        commands = [
            {"command": "village_map", "description": "🗺️ Detailed village map & upgrade analysis"},
            {"command": "status", "description": "📊 Live status & BlueStacks screenshot"},
            {"command": "status_resorce", "description": "💰 Live resources (Gold, Elixir, DE, Gems) & ss"},
            {"command": "seq", "description": "⭐ VIP farming sequences & profiles"},
            {"command": "stop", "description": "⏹ Stop running macro"},
            {"command": "pause", "description": "⏸ Pause or resume running macro"},
            {"command": "upgrade_specific", "description": "🎯 Choose scanned building & run custom sequence"},
            {"command": "upgrade_building", "description": "🏗️ Select & upgrade building"},
            {"command": "home_village", "description": "🏡 Switch to Home Village"},
            {"command": "builder_base", "description": "⛵ Switch to Builder Base"},
            {"command": "reboot_game", "description": "🔄 Clean restart Clash of Clans"},
            {"command": "help", "description": "ℹ️ Help guide & controls"}
        ]
        try:
            url = self._api_url("setMyCommands")
            resp = requests.post(url, json={"commands": commands}, timeout=10)
            if resp.status_code == 200 and resp.json().get("ok"):
                self._log("Bot commands menu registered successfully with Telegram.")
                return True
        except Exception as e:
            self._log(f"Failed to register commands menu: {e}")
        return False

    def start(self) -> bool:
        """Starts the Telegram daemon thread."""
        self.reload_config()
        if not self.bot_token:
            self._log("Cannot start: bot_token is empty.")
            return False

        if self._running:
            return True

        self.register_commands_menu()
        self._running = True
        self._thread = threading.Thread(target=self._poll_loop, name="TelegramBotDaemon", daemon=True)
        self._thread.start()
        self._log("Telegram Bot started successfully.")
        return True

    def stop(self):
        """Stops the Telegram daemon thread."""
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._log("Telegram Bot stopped.")


# Singleton service instance
_bot_instance: Optional[TelegramBotService] = None

def get_telegram_service() -> TelegramBotService:
    global _bot_instance
    if _bot_instance is None:
        _bot_instance = TelegramBotService()
    return _bot_instance
