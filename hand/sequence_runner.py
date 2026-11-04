"""
Sequence Runner: Decoupled player for .json click sequences.
Replays actions with humanized timing delays, coordinate scaling, drag support, and visible progress.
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
            total_actions = len(actions)
            logger.info(f"Loaded sequence '{seq_name}' with {total_actions} actions (live_mode={self.live_mode}).")

            if self.live_mode:
                win_rect = self.window_mgr.get_window_rect()
                if not win_rect:
                    self.window_mgr.bring_to_foreground()
                    win_rect = self.window_mgr.get_window_rect()

                if not win_rect:
                    logger.error(f"Cannot execute sequence '{seq_name}': BlueStacks window not found or inactive!")
                    return Event(
                        event_type=EventType.COMMAND_FAILED,
                        cmd_id=command.cmd_id,
                        success=False,
                        error="BlueStacks window not found or inactive"
                    )

                baseline = data.get("baseline_window_rect", {"w": 1526, "h": 891})
                base_w = baseline.get("w", 1526)
                base_h = baseline.get("h", 891)

                win_x = win_rect.get("x", 0) if win_rect else 0
                win_y = win_rect.get("y", 0) if win_rect else 0
                curr_w = win_rect.get("w", base_w) if win_rect else base_w
                curr_h = win_rect.get("h", base_h) if win_rect else base_h

                scale_x = curr_w / float(base_w) if base_w > 0 else 1.0
                scale_y = curr_h / float(base_h) if base_h > 0 else 1.0

                for idx, act in enumerate(actions, start=1):
                    click_type = act.get("click_type", "left")
                    act_x = act.get("x", 0)
                    act_y = act.get("y", 0)
                    delay = float(act.get("delay_to_next", 0.5))
                    desc = act.get("description", "step")

                    target_x = win_x + int(act_x * scale_x)
                    target_y = win_y + int(act_y * scale_y)

                    # Log step progress
                    logger.info(f"[{seq_name} Step {idx}/{total_actions}] {desc} | type={click_type} pos=({act_x}, {act_y}) delay={delay:.1f}s")

                    # Handle Action Execution
                    if click_type == "drag":
                        drag_to_x = act.get("drag_to_x", act_x)
                        drag_to_y = act.get("drag_to_y", act_y)
                        t_drag_x = win_x + int(drag_to_x * scale_x)
                        t_drag_y = win_y + int(drag_to_y * scale_y)
                        self.mouse.drag(target_x, target_y, t_drag_x, t_drag_y, duration_sec=0.6)
                    elif click_type in ["none", "capacity_trigger", "read_loot", "hotkey"] or (act_x == 0 and act_y == 0):
                        # Non-clicking sensory check or skip
                        pass
                    else:
                        # Standard click
                        self.mouse.click(target_x, target_y, delay_after=0.0)

                    # Handle Delay (with transparent countdown for long sleeps like tea breaks)
                    if delay > 5.0:
                        logger.info(f"   ⏳ Waiting {delay:.0f}s cooldown/pause (press Ctrl+C to abort)...")
                        remain = delay
                        while remain > 0:
                            sleep_chunk = min(5.0, remain)
                            time.sleep(sleep_chunk)
                            remain -= sleep_chunk
                            if remain > 0 and int(remain) % 15 == 0:
                                logger.info(f"   ⏳ {remain:.0f}s remaining in sequence pause...")
                    elif delay > 0:
                        time.sleep(delay)

            return Event(
                event_type=EventType.COMMAND_SUCCESS,
                cmd_id=command.cmd_id,
                success=True,
                payload={"sequence": seq_name, "actions_executed": total_actions, "live": self.live_mode}
            )
        except Exception as e:
            logger.error(f"Error executing sequence '{seq_name}': {e}")
            return Event(
                event_type=EventType.COMMAND_FAILED,
                cmd_id=command.cmd_id,
                success=False,
                error=str(e)
            )
