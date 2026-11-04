"""
Sequence Runner: Clean, decoupled player for .json click sequences.
Replays actions with humanized timing delays and window coordinate scaling.
"""

import json
import os
import time
import logging
from typing import Dict, Any, Optional
from spine.contracts import Command, Event, EventType
from hand.window_manager import WindowManager
from hand.mouse_driver import MouseDriver

logger = logging.getLogger("Hand.SequenceRunner")

class SequenceRunner:
    def __init__(self, sequences_dir: str = "sequences", live_mode: bool = False):
        self.sequences_dir = sequences_dir
        self.live_mode = live_mode
        self.window_mgr = WindowManager()
        self.mouse = MouseDriver()

    def execute_sequence(self, command: Command) -> Event:
        """Execute a .json sequence file requested by the Brain."""
        seq_name = command.payload.get("sequence_name", "rdc.json")
        seq_path = os.path.join(self.sequences_dir, seq_name)
        if not os.path.exists(seq_path):
            return Event(
                event_type=EventType.COMMAND_FAILED,
                cmd_id=command.cmd_id,
                success=False,
                error=f"Sequence file not found: {seq_path}"
            )

        try:
            with open(seq_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            actions = data.get("actions", [])
            logger.info(f"Loaded sequence '{seq_name}' with {len(actions)} actions (live_mode={self.live_mode}).")

            if self.live_mode:
                win_rect = self.window_mgr.get_window_rect()
                if not win_rect:
                    self.window_mgr.bring_to_foreground()
                    win_rect = self.window_mgr.get_window_rect()

                baseline = data.get("baseline_window_rect", {"w": 1526, "h": 891})
                base_w = baseline.get("w", 1526)
                base_h = baseline.get("h", 891)

                win_x = win_rect.get("x", 0) if win_rect else 0
                win_y = win_rect.get("y", 0) if win_rect else 0
                curr_w = win_rect.get("w", base_w) if win_rect else base_w
                curr_h = win_rect.get("h", base_h) if win_rect else base_h

                scale_x = curr_w / float(base_w) if base_w > 0 else 1.0
                scale_y = curr_h / float(base_h) if base_h > 0 else 1.0

                for act in actions:
                    act_x = act.get("x", 0)
                    act_y = act.get("y", 0)
                    delay = act.get("delay_to_next", 0.5)

                    target_x = win_x + int(act_x * scale_x)
                    target_y = win_y + int(act_y * scale_y)

                    self.mouse.click(target_x, target_y, delay_after=delay)

            return Event(
                event_type=EventType.COMMAND_SUCCESS,
                cmd_id=command.cmd_id,
                success=True,
                payload={"sequence": seq_name, "actions_executed": len(actions), "live": self.live_mode}
            )
        except Exception as e:
            return Event(
                event_type=EventType.COMMAND_FAILED,
                cmd_id=command.cmd_id,
                success=False,
                error=str(e)
            )
