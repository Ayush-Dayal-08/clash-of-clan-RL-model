"""
Account Switcher: Motor skill for Supercell ID 1-tap fast account switching.
Coordinates are strictly localized here so UI surgery never touches the Brain.
"""

import json
import os
import time
import logging
from typing import Dict, Any, Optional
from spine.contracts import Command, Event, EventType
from hand.window_manager import WindowManager
from hand.mouse_driver import MouseDriver

logger = logging.getLogger("Hand.AccountSwitcher")

DEFAULT_CALIBRATION_PATH = os.path.join("config", "motor_calibration.json")

class AccountSwitcher:
    def __init__(self, calibration_path: str = DEFAULT_CALIBRATION_PATH, live_mode: bool = False):
        self.calibration_path = calibration_path
        self.live_mode = live_mode
        self.window_mgr = WindowManager()
        self.mouse = MouseDriver()
        self.calibration: Dict[str, Any] = {
            "baseline_window_rect": {"w": 1526, "h": 891},
            "settings_btn": {"x": 1475, "y": 790},
            "scid_switch_icon": {"x": 1280, "y": 280},
            "account_slots": {
                "1": {"x": 760, "y": 320},
                "2": {"x": 760, "y": 420},
                "3": {"x": 760, "y": 520},
                "4": {"x": 760, "y": 620},
                "5": {"x": 760, "y": 720}
            },
            "load_wait_sec": 3.0
        }
        self.load_calibration()

    def load_calibration(self) -> None:
        if os.path.exists(self.calibration_path):
            try:
                with open(self.calibration_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.calibration.update(data)
            except Exception:
                pass
        else:
            self.save_calibration()

    def save_calibration(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.calibration_path), exist_ok=True)
            with open(self.calibration_path, "w", encoding="utf-8") as f:
                json.dump(self.calibration, f, indent=2)
        except Exception:
            pass

    def switch_account(self, command: Command) -> Event:
        """Execute physical taps to switch Supercell ID account."""
        target_slot = str(command.payload.get("slot_index", 1))
        target_tag = command.payload.get("account_tag", "")

        slot_coords = self.calibration["account_slots"].get(target_slot)
        if not slot_coords:
            return Event(
                event_type=EventType.COMMAND_FAILED,
                cmd_id=command.cmd_id,
                success=False,
                error=f"Invalid account slot: {target_slot}"
            )

        logger.info(f"Switching to Account Slot {target_slot} (Tag: {target_tag}, live_mode={self.live_mode})...")

        if self.live_mode:
            self.window_mgr.bring_to_foreground()
            time.sleep(0.5)

            win_rect = self.window_mgr.get_window_rect()
            if not win_rect:
                logger.error("BlueStacks window not found or inactive for account switch.")
                return Event(
                    event_type=EventType.COMMAND_FAILED,
                    cmd_id=command.cmd_id,
                    success=False,
                    error="BlueStacks window not found or inactive"
                )

            baseline = self.calibration.get("baseline_window_rect", {"w": 1526, "h": 891})
            base_w = baseline.get("w", 1526)
            base_h = baseline.get("h", 891)
            win_x = win_rect.get("x", 0)
            win_y = win_rect.get("y", 0)
            scale_x = win_rect.get("w", base_w) / float(base_w) if base_w > 0 else 1.0
            scale_y = win_rect.get("h", base_h) / float(base_h) if base_h > 0 else 1.0

            settings_btn = self.calibration.get("settings_btn", {"x": 1475, "y": 790})
            scid_switch_icon = self.calibration.get("scid_switch_icon", {"x": 1280, "y": 280})
            load_wait = float(self.calibration.get("load_wait_sec", 3.0))

            s_x = win_x + int(settings_btn["x"] * scale_x)
            s_y = win_y + int(settings_btn["y"] * scale_y)
            sc_x = win_x + int(scid_switch_icon["x"] * scale_x)
            sc_y = win_y + int(scid_switch_icon["y"] * scale_y)
            slot_x = win_x + int(slot_coords["x"] * scale_x)
            slot_y = win_y + int(slot_coords["y"] * scale_y)

            # Step 1: Tap settings
            logger.debug(f"Tapping Settings at ({s_x}, {s_y})")
            self.mouse.click(s_x, s_y, delay_after=1.2)

            # Step 2: Tap SCID switcher
            logger.debug(f"Tapping Supercell ID Switcher at ({sc_x}, {sc_y})")
            self.mouse.click(sc_x, sc_y, delay_after=1.5)

            # Step 3: Tap Slot coordinates
            logger.debug(f"Tapping Slot {target_slot} at ({slot_x}, {slot_y})")
            self.mouse.click(slot_x, slot_y, delay_after=load_wait)

            # Step 4: Village reloaded
            logger.info(f"Account switch to Slot {target_slot} completed.")
        else:
            logger.info(f"[Dry-Run] Simulated account switch to Slot {target_slot} (Tag: {target_tag}).")

        return Event(
            event_type=EventType.ACCOUNT_SWITCHED,
            cmd_id=command.cmd_id,
            success=True,
            payload={
                "slot_index": target_slot,
                "account_tag": target_tag,
                "status": "Village reloaded successfully",
                "live": self.live_mode
            }
        )
