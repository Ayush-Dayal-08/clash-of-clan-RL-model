"""
Sequence Runner: Delegates sequence execution directly to autoclicker.AutoClickerApp.
Guarantees 100% fidelity with user-configured pixel matching, tolerances, jumps, 
branching conditions, capacity triggers, and visual wall detection.
"""

import os
import time
import logging
from typing import Optional
from spine.contracts import Command, Event, EventType

logger = logging.getLogger("Hand.SequenceRunner")

class SequenceRunner:
    def __init__(self, sequences_dir: str = "sequences", live_mode: bool = False):
        self.sequences_dir = sequences_dir
        self.live_mode = live_mode
        self._app = None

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
        seq_name = command.payload.get("sequence_name", "rdc.json")
        seq_path = os.path.join(self.sequences_dir, seq_name)
        if not os.path.isfile(seq_path):
            return Event(
                event_type=EventType.COMMAND_FAILED,
                cmd_id=command.cmd_id,
                success=False,
                error=f"Sequence file not found: {seq_path}"
            )

        if not self.live_mode:
            logger.info(f"[Dry-Run] Simulated sequence '{seq_name}' (autoclicker execution bypassed in dry-run).")
            cnt = 0
            try:
                import json
                with open(seq_path, "r", encoding="utf-8") as f:
                    cnt = len(json.load(f).get("actions", []))
            except Exception:
                pass
            return Event(
                event_type=EventType.COMMAND_SUCCESS,
                cmd_id=command.cmd_id,
                success=True,
                payload={"sequence": seq_name, "actions_executed": cnt, "live": False}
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
