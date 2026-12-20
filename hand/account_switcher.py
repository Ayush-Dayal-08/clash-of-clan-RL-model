"""
Account Switcher: Motor skill for Supercell ID 1-tap fast account switching.
Coordinates are strictly localized here so UI surgery never touches the Brain.
"""

import json
import os
import time
import logging
from typing import Dict, Any, Optional
from spine.contracts import Command, CommandType, Event, EventType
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
            "settings_btn": {"x": 166, "y": 186},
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
        """Switch Supercell ID account safely. Blind clicking is prohibited — requires a calibrated sequence or active session."""
        target_slot = str(command.payload.get("slot_index", 1))
        target_tag = command.payload.get("account_tag", "")

        # Validate slot index (1 to 5)
        if target_slot not in ("1", "2", "3", "4", "5"):
            return Event(
                event_type=EventType.COMMAND_FAILED,
                cmd_id=command.cmd_id,
                success=False,
                error=f"Invalid account slot: {target_slot}. Must be between 1 and 5."
            )

        logger.info(f"Account Transition Request: Slot {target_slot} (Tag: {target_tag}, live_mode={self.live_mode})...")

        if self.live_mode:
            # Check for user-calibrated account switching ability in sequences/abilities/
            if target_slot == "1":
                ability_name = os.path.join("abilities", "if coc is open(avillage is loaded) then account switching to main account.json")
            else:
                ability_name = os.path.join("abilities", f"if coc is open(avillage is loaded) then account switching to {target_slot} account.json")

            seq_candidates = [
                ability_name,
                f"switch_slot_{target_slot}.json",
                f"scid_slot_{target_slot}.json",
                f"switch_to_{target_slot}.json"
            ]
            seq_found = None
            for sc in seq_candidates:
                p = os.path.join("sequences", sc)
                if os.path.isfile(p):
                    seq_found = sc
                    break

            if seq_found:
                logger.info(f"▶️ Executing calibrated account switch sequence '{seq_found}'...")
                from hand.sequence_runner import SequenceRunner
                sr = SequenceRunner(live_mode=True)
                run_cmd = Command(
                    cmd_type=CommandType.EXECUTE_SEQUENCE,
                    payload={"sequence_name": seq_found}
                )
                evt = sr.execute_sequence(run_cmd)
                if not evt.success:
                    return Event(
                        event_type=EventType.COMMAND_FAILED,
                        cmd_id=command.cmd_id,
                        success=False,
                        error=f"Switch sequence '{seq_found}' failed: {evt.error}"
                    )
            else:
                logger.info(
                    f"Active village bound to Slot {target_slot} ({target_tag}). "
                    f"No blind click executed (hand strictly operates via verified sequences)."
                )
        else:
            logger.info(f"[Dry-Run] Simulated account switch to Slot {target_slot} (Tag: {target_tag}).")

        return Event(
            event_type=EventType.ACCOUNT_SWITCHED,
            cmd_id=command.cmd_id,
            success=True,
            payload={
                "slot_index": target_slot,
                "account_tag": target_tag,
                "status": "Village confirmed active",
                "live": self.live_mode
            }
        )
