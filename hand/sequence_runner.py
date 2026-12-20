"""
Sequence Runner: Delegates sequence execution directly to autoclicker.AutoClickerApp.
Guarantees 100% fidelity with user-configured pixel matching, tolerances, jumps, 
branching conditions, capacity triggers, and visual wall detection.
"""

import os
import json
import time
import logging
from typing import Optional, Tuple
from spine.contracts import Command, Event, EventType

logger = logging.getLogger("Hand.SequenceRunner")

class SequenceRunner:
    def __init__(self, sequences_dir: str = "sequences", live_mode: bool = False):
        self.sequences_dir = sequences_dir
        self.live_mode = live_mode
        self._app = None

    def validate_sequence_payload(self, seq_path: str) -> Tuple[bool, str, int]:
        """Validates JSON structure, coordinates boundary, and non-empty actions."""
        try:
            with open(seq_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            actions = data.get("actions", [])
            if not isinstance(actions, list):
                return False, "Malformed sequence: 'actions' must be a list", 0
            if not actions:
                return False, "Sequence has no actions", 0

            # Boundary checks for coordinates
            for idx, act in enumerate(actions):
                if not isinstance(act, dict):
                    return False, f"Action #{idx+1} is not a valid dictionary", 0
                x = act.get("x", 0)
                y = act.get("y", 0)
                if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
                    return False, f"Action #{idx+1} has invalid non-numeric coordinates: ({x}, {y})", 0
                if x < 0 or y < 0 or x > 10000 or y > 10000:
                    return False, f"Action #{idx+1} coordinates out of safety bounds: ({x}, {y})", 0
            return True, "", len(actions)
        except Exception as e:
            return False, f"Failed to parse sequence JSON: {e}", 0

    def _get_app(self):
        """Lazily initialize AutoClickerApp so headless unit tests don't incur overhead."""
        if self._app is None:
            try:
                import autoclicker
                self._app = autoclicker.AutoClickerApp()
                # Withdraw root window so it doesn't block or pop up unnecessarily
                self._app.root.withdraw()

                # Bridge autoclicker GUI logs directly to terminal and logger
                orig_log = self._app._log
                def bridge_log(msg):
                    print(f"[{time.strftime('%H:%M:%S')}] {msg}")
                    logger.info(msg)
                    try:
                        orig_log(msg)
                    except Exception:
                        pass
                self._app._log = bridge_log
                logger.info("Connected directly to AutoClicker execution engine.")
            except Exception as e:
                logger.error(f"Failed to initialize AutoClickerApp engine: {e}")
        return self._app

    def execute_sequence(self, command: Command) -> Event:
        """Execute a .json sequence file using AutoClicker's full engine."""
        default_ability = os.path.join("abilities", "only reading or copying raw data inside a account.json")
        seq_name = command.payload.get("sequence_name", default_ability)
        seq_path = os.path.join(self.sequences_dir, seq_name)
        if not os.path.isfile(seq_path):
            return Event(
                event_type=EventType.COMMAND_FAILED,
                cmd_id=command.cmd_id,
                success=False,
                error=f"Sequence file not found: {seq_path}"
            )

        valid, err_msg, act_cnt = self.validate_sequence_payload(seq_path)
        if not valid:
            logger.error(f"❌ Sequence validation error in '{seq_name}': {err_msg}")
            return Event(
                event_type=EventType.COMMAND_FAILED,
                cmd_id=command.cmd_id,
                success=False,
                error=f"Sequence validation failed: {err_msg}"
            )

        if not self.live_mode:
            logger.info(f"[Dry-Run] Simulated sequence '{seq_name}' (autoclicker execution bypassed in dry-run, {act_cnt} actions verified).")
            return Event(
                event_type=EventType.COMMAND_SUCCESS,
                cmd_id=command.cmd_id,
                success=True,
                payload={"sequence": seq_name, "actions_executed": act_cnt, "live": False}
            )

        # In live mode, execute through autoclicker's real engine
        app = self._get_app()
        if not app:
            return Event(
                event_type=EventType.COMMAND_FAILED,
                cmd_id=command.cmd_id,
                success=False,
                error="AutoClickerApp engine could not be initialized"
            )

        logger.info(f"▶️ Executing '{seq_name}' via AutoClicker Engine (with pixel verification & smart jumps)...")
        success = app.run_standalone_sequence(seq_path)

        if success:
            logger.info(f"✅ Sequence '{seq_name}' executed successfully by AutoClicker.")
            return Event(
                event_type=EventType.COMMAND_SUCCESS,
                cmd_id=command.cmd_id,
                success=True,
                payload={"sequence": seq_name, "live": True}
            )
        else:
            logger.warning(f"⚠️ Sequence '{seq_name}' ended with failure or stopped by AutoClicker.")
            return Event(
                event_type=EventType.COMMAND_FAILED,
                cmd_id=command.cmd_id,
                success=False,
                error=f"AutoClicker execution reported failure for '{seq_name}'"
            )
