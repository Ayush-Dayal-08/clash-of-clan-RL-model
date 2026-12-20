"""
Village Extractor: Motor skill for extracting live village JSON from BlueStacks via 'rdc.json' macro and clipboard.
"""

import os
import json
import time
import logging
from typing import Optional, Dict, Any

from spine.contracts import Command, Event, EventType, CommandType
from hand.sequence_runner import SequenceRunner
from hand.clipboard import get_windows_clipboard_text

logger = logging.getLogger("Hand.VillageExtractor")

class VillageExtractor:
    def __init__(self, seq_runner: Optional[SequenceRunner] = None, live_mode: bool = False):
        self.seq_runner = seq_runner or SequenceRunner(live_mode=live_mode)
        self.live_mode = live_mode

    def extract_village_data(self, command: Command) -> Event:
        """Trigger sequence to copy village data and read Windows clipboard."""
        default_ability = os.path.join("abilities", "only reading or copying raw data inside a account.json")
        req_name = command.payload.get("sequence_name")
        if req_name and req_name != "rdc.json":
            seq_name = req_name
        elif os.path.isfile(os.path.join("sequences", default_ability)):
            seq_name = default_ability
        else:
            seq_name = req_name or "rdc.json"

        logger.info(f"Extracting village data using sequence '{seq_name}' (live_mode={self.live_mode})...")

        if self.live_mode:
            # 1. Execute rdc sequence
            run_cmd = Command(
                CommandType.EXECUTE_SEQUENCE,
                payload={"sequence_name": seq_name}
            )
            evt = self.seq_runner.execute_sequence(run_cmd)
            if not evt.success:
                return Event(
                    event_type=EventType.COMMAND_FAILED,
                    cmd_id=command.cmd_id,
                    success=False,
                    error=f"Failed to execute '{seq_name}': {evt.error}"
                )

            # 2. Wait for clipboard propagation
            time.sleep(1.0)

            # 3. Read Windows clipboard
            raw_text = get_windows_clipboard_text()
            if not raw_text:
                return Event(
                    event_type=EventType.COMMAND_FAILED,
                    cmd_id=command.cmd_id,
                    success=False,
                    error="Clipboard was empty after executing extraction sequence"
                )

            try:
                village_data = json.loads(raw_text.strip())
                return Event(
                    event_type=EventType.VILLAGE_DATA_READY,
                    cmd_id=command.cmd_id,
                    success=True,
                    payload={"village_data": village_data, "live": True}
                )
            except Exception as e:
                return Event(
                    event_type=EventType.COMMAND_FAILED,
                    cmd_id=command.cmd_id,
                    success=False,
                    error=f"Failed to parse clipboard JSON: {e}"
                )
        else:
            logger.info("[Dry-Run] Village data extraction simulated.")
            return Event(
                event_type=EventType.VILLAGE_DATA_READY,
                cmd_id=command.cmd_id,
                success=True,
                payload={"village_data": {}, "live": False, "simulated": True}
            )
