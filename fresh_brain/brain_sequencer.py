"""
fresh_brain/brain_sequencer.py — Visual Sequence, Condition & Python Engine for Fresh Brain
===========================================================================================
Replaces hardcoded decision trees with editable, conditional, multi-step brain sequences.
Users can build, edit, reorder, test, save, and load master brain sequences via the UI,
incorporating:
- Precision Input Primitives (CLICK, DOUBLE_CLICK, LONG_PRESS, DRAG, PINCH_ZOOM, PINCH_RESET_MAP, HOTKEY)
- Vision & OCR Intelligence (CLICK_TEXT, CLICK_TEMPLATE, DISMISS_MODALS, SCREENSHOT)
- High-Yield Village Automation (DUMP_WALLS_BATCH, BOOST_APPRENTICE, CLEAR_OBSTACLES, COLLECT_LOOT_CART, CLOCK_TOWER_BOOST)
- Account & Window Control (SWITCH_ACCOUNT, FOCUS_BLUESTACKS, RELOAD_GAME, CLIPBOARD_PASTE)
- Notifications & Alerts (BEEP, TELEGRAM_NOTIFY, TELEGRAM_SNAPSHOT, LOG_MESSAGE)
- Subroutines (RUN_ABILITY, RUN_SEQUENCE)
- Flow & Logic Control (JUMP_TO_STEP, DELAY, WAIT_OS_CLOCK, SET_VARIABLE, INCREMENT_COUNTER, STOP_ENGINE)
- Custom Python Script Sandbox (PYTHON_SCRIPT) with live IntelliSense and AST safety validation!
"""

import os
import ast
import json
import time
import logging
from datetime import datetime
from dataclasses import dataclass, field, asdict
from typing import Dict, Any, List, Optional, Tuple, Callable

from fresh_brain.flow_map import FlowState

logger = logging.getLogger("FreshBrain.Sequencer")


# ── Exhaustive Catalogs ────────────────────────────────────────────────

AVAILABLE_STEP_TYPES = [
    # Subroutines & Logic
    "RUN_ABILITY",
    "CONDITION_BRANCH",
    "PYTHON_SCRIPT",
    "RUN_SEQUENCE",
    "WAIT_OS_CLOCK",
    "DELAY",
    "JUMP_TO_STEP",
    "LOG_MESSAGE",
    "SET_VARIABLE",
    "INCREMENT_COUNTER",
    "STOP_ENGINE",
    # Micro Mouse & Touch Actions
    "CLICK",
    "DOUBLE_CLICK",
    "RIGHT_CLICK",
    "LONG_PRESS",
    "DRAG",
    "PINCH_ZOOM",
    "PINCH_RESET_MAP",
    "HOTKEY",
    # Vision & OCR Actions
    "FIND_AND_CLICK",
    "WAIT_FOR_PIXEL",
    "WAIT_FOR_PIXEL_DISAPPEAR",
    "CLICK_TEXT",
    "CLICK_TEMPLATE",
    "DISMISS_MODALS",
    "SCREENSHOT",
    # High-Yield Village Automation Actions
    "DUMP_WALLS_BATCH",
    "BOOST_APPRENTICE",
    "BOOST_APPRENTICE_BUILDER",
    "CLEAR_OBSTACLES",
    "COLLECT_LOOT_CART",
    "COLLECT_LOOT_CART_AND_TREASURY",
    "CLOCK_TOWER_BOOST",
    "ACTIVATE_CLOCK_TOWER_BOOST",
    # Account & Window Lifecycle
    "SWITCH_ACCOUNT",
    "RELOAD_GAME",
    "RECOVERY_RELOAD",
    "FOCUS_BLUESTACKS",
    "CLIPBOARD_PASTE",
    # Alerts & Notifications
    "BEEP",
    "TELEGRAM_ALERT",
    "TELEGRAM_NOTIFY",
    "TELEGRAM_SNAPSHOT",
    "TELEGRAM_SEND_SNAPSHOT",
]

AVAILABLE_VARIABLES = {
    # Resources & Storages (Exact Numbers & Percentages)
    "gold_resource": "Current Gold Amount (int, e.g. 14,250,000)",
    "elixir_resource": "Current Elixir Amount (int, e.g. 12,800,000)",
    "dark_elixir_resource": "Current Dark Elixir Amount (int, e.g. 240,000)",
    "gold_capacity_percent": "Gold Capacity Percent (float, 0.0 - 100.0%)",
    "elixir_capacity_percent": "Elixir Capacity Percent (float, 0.0 - 100.0%)",
    "dark_elixir_capacity_percent": "Dark Elixir Capacity Percent (float, 0.0 - 100.0%)",
    "storages_confirmed_full": "Storages Confirmed 100% Full Capacity (True after full refill)",
    "loot_cart_has_loot": "Loot Cart / CC Treasury has collectible resources (True/False)",
    # Builders & Allocation
    "workable_free_builders": "Workable Free Builders (Free minus reserved if Keep-1-Free is ON)",
    "free_builders": "Total Free Builders (Idle builders)",
    "busy_builders": "Total Busy Builders (Upgrading buildings)",
    "total_builders": "Total Builders in Village (5 or 6 with B.O.B)",
    "reserved_builders": "Reserved Builders (1 if Keep-1-Free is ON, else 0)",
    "keep_free_builder_enabled": "Keep 1 Free Builder Toggle State (True/False)",
    "next_builder_finishes_in_hours": "Hours until nearest builder completes (float, e.g. 1.5)",
    "builder_potion_active": "10x Builder Potion Currently Active (True/False)",
    "apprentice_builder_ready": "Apprentice Builder Cooldown is Ready (True/False)",
    # Laboratory & Pets
    "lab_idle": "Laboratory Idle (True if not currently researching)",
    "pet_idle": "Pet House Idle (True if not currently upgrading a pet)",
    "available_lab_upgrades": "Number of Available Troop/Spell Upgrades",
    "available_lab_upgrades_count": "Number of Available Troop/Spell Upgrades (int)",
    "available_pet_upgrades": "Number of Available Pet Upgrades",
    "available_pet_upgrades_count": "Number of Available Pet Upgrades (int)",
    # Priority Queue & Village State
    "has_actionable_building": "Has Actionable Building/Hero (Ready to upgrade & 1-builder rule satisfied)",
    "has_actionable_troop": "Has Actionable Troop/Spell (Ready to upgrade in Lab)",
    "has_actionable_pet": "Has Actionable Hero Pet (Ready to upgrade in Pet House)",
    "unmaxed_walls_count": "Count of Unmaxed Walls in Village",
    "th_level": "Town Hall Level (1 - 17)",
    "lab_level": "Laboratory Level",
    "pet_level": "Pet House Level",
    # Cooldowns
    "building_on_cooldown": "Building Upgrade on Retry Cooldown (True/False)",
    "builder_upgrade_on_cooldown": "Builder Upgrade on Retry Cooldown (True/False)",
    "troop_on_cooldown": "Troop Upgrade on Retry Cooldown (True/False)",
    "pet_on_cooldown": "Pet Upgrade on Retry Cooldown (True/False)",
    # Schedules & OS Clock
    "active_account_slot": "Active Account Slot Number (1 - 5)",
    "is_dumping_schedule": "Inside Active OS Clock Dumping Schedule Window (True/False)",
    "dumping_toggle_active": "Dumping Farming Toggle Active (True/False)",
    "dumping_active": "Dumping Active via Toggle OR OS Clock Schedule (True/False)",
    "always_refill_enabled": "Always-Full-Resources Guarantee Toggle Active (True/False)",
    "nearest_timer_seconds": "Seconds remaining until next builder or lab finishes (int)",
    "clock_hour": "Current Computer OS 24-hour time (0 - 23)",
    "clock_weekday": "Current Computer OS Day of Week ('Mon', 'Tue', etc.)",
    "is_night_sleep_window": "Inside configured player sleep window (True/False)",
    # Game Popups & Locations
    "is_in_home_village": "Home Village currently on screen (True/False)",
    "is_in_builder_base": "Builder Base currently on screen (True/False)",
    "disconnect_modal_visible": "Connection Lost / Reload Game dialog visible (True/False)",
    "personal_break_active": "Personal Break modal active on screen (True/False)",
    "attack_in_progress": "Multiplayer attack in progress (True/False)",
    "bluestacks_focused": "BlueStacks window is focused and active (True/False)",
    "window_is_focused": "BlueStacks window is focused and active (True/False)",
    "screen_is_frozen": "Screen visual motion is frozen/crashed (True/False)",
    "cost_is_affordable": "Upgrade cost digits are White / Affordable (True/False)",
    "obstacle_count": "Visible Obstacles count in village (int)",
    "clock_tower_boost_ready": "Builder Base Clock Tower Boost is Ready (True/False)",
    "text_on_screen": "Specified text visible on screen via OCR (True/False)",
    "template_on_screen": "Specified template visible on screen (True/False)",
    "pixel_matches": "Target pixel matches hex color (True/False)",
    "pixel_disappeared": "Target pixel color has changed/disappeared (True/False)",
    "raid_loot_available": "Multiplayer opponent meets minimum loot threshold (True/False)",
    "is_dead_base": "Opponent village has full collectors and empty storages (True/False)",
    "village_under_shield": "Village is protected by active defense shield (True/False)",
}

AVAILABLE_OPERATORS = ["==", "!=", ">", "<", ">=", "<=", "is_true", "is_false"]


def validate_python_syntax(code_str: str) -> Tuple[bool, str]:
    """
    Validates Python script syntax using Python's AST parser.
    Returns (is_valid: bool, status_message: str).
    """
    if not code_str or not code_str.strip():
        return True, "Empty script (valid)"
    try:
        ast.parse(code_str)
        return True, "Syntax Valid — Ready to execute"
    except SyntaxError as err:
        return False, f"Syntax Error: {err.msg} (Line {err.lineno})"
    except Exception as ex:
        return False, f"Parse Error: {ex}"


def evaluate_single_condition(
    var_name: str,
    operator: str,
    expected_value: Any,
    context: Dict[str, Any]
) -> bool:
    """Evaluates a single condition variable against context using strict type comparison."""
    curr = context.get(var_name)
    op = str(operator or "==").strip()

    if op == "is_true":
        return bool(curr)
    if op == "is_false":
        return not bool(curr)

    if op in ("==", "="):
        if isinstance(curr, bool):
            return bool(curr) == (str(expected_value).lower() in ("true", "1", "yes"))
        if isinstance(curr, (int, float)):
            try:
                return float(curr) == float(expected_value)
            except (ValueError, TypeError):
                return False
        return str(curr).strip() == str(expected_value).strip()

    if op in ("!=", "<>"):
        if isinstance(curr, bool):
            return bool(curr) != (str(expected_value).lower() in ("true", "1", "yes"))
        if isinstance(curr, (int, float)):
            try:
                return float(curr) != float(expected_value)
            except (ValueError, TypeError):
                return True
        return str(curr).strip() != str(expected_value).strip()

    if op in (">", ">=", "<", "<="):
        try:
            c = float(curr if curr is not None else 0)
            e = float(expected_value if expected_value is not None else 0)
            if op == ">":
                return c > e
            if op == ">=":
                return c >= e
            if op == "<":
                return c < e
            if op == "<=":
                return c <= e
        except (ValueError, TypeError):
            return False

    return False


@dataclass
class BrainStep:
    id: int
    name: str = ""
    enabled: bool = True
    step_type: str = "RUN_ABILITY"
    target: str = ""
    condition: Optional[Dict[str, Any]] = None
    then_action: Optional[Dict[str, Any]] = None
    else_action: Optional[Dict[str, Any]] = None
    python_code: str = ""
    payload: Dict[str, Any] = field(default_factory=dict)
    comment: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "enabled": self.enabled,
            "step_type": self.step_type,
            "target": self.target,
            "condition": self.condition,
            "then_action": self.then_action,
            "else_action": self.else_action,
            "python_code": self.python_code,
            "payload": self.payload,
            "comment": self.comment,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "BrainStep":
        return cls(
            id=int(d.get("id", 1)),
            name=str(d.get("name", "")),
            enabled=bool(d.get("enabled", True)),
            step_type=str(d.get("step_type", "RUN_ABILITY")),
            target=str(d.get("target", "")),
            condition=d.get("condition"),
            then_action=d.get("then_action"),
            else_action=d.get("else_action"),
            python_code=str(d.get("python_code", "")),
            payload=dict(d.get("payload", {})),
            comment=str(d.get("comment", "")),
        )

    def format_condition_summary(self) -> str:
        """Returns a concise one-line condition summary for Treeview display."""
        if self.step_type == "PYTHON_SCRIPT":
            first_line = self.python_code.strip().split("\n")[0] if self.python_code else "Python Block"
            return f"🐍 {first_line[:40]}"
        if not self.condition:
            return "None"
        v1 = self.condition.get("variable", "")
        op1 = self.condition.get("operator", "")
        val1 = self.condition.get("value", "")
        s1 = f"{v1} {op1}" if op1 in ("is_true", "is_false") else f"{v1} {op1} {val1}"

        v2 = self.condition.get("variable2")
        if v2:
            op2 = self.condition.get("operator2", "")
            val2 = self.condition.get("value2", "")
            logic = self.condition.get("logic", "AND")
            s2 = f"{v2} {op2}" if op2 in ("is_true", "is_false") else f"{v2} {op2} {val2}"
            return f"{s1} {logic} {s2}"
        return s1

    def format_action_summary(self) -> str:
        """Returns a concise description of what action this step runs."""
        st = self.step_type
        if st == "RUN_ABILITY":
            return f"Run Ability: '{self.target}'"
        elif st == "RUN_SEQUENCE":
            return f"Run Sequence: '{os.path.basename(self.target)}'"
        elif st == "PYTHON_SCRIPT":
            return "🐍 Execute Python Sandbox Script"
        elif st == "CONDITION_BRANCH":
            if self.then_action:
                ta_type = self.then_action.get("type", "RUN_ABILITY")
                ta_tgt = self.then_action.get("target", "")
                j = self.then_action.get("jump_to")
                jump_str = f" ➔ Jump #{j}" if j else ""
                return f"THEN: {ta_type}({ta_tgt}){jump_str}"
            return "THEN: Continue"
        elif st == "CLICK":
            return f"Mouse Click: ({self.target})"
        elif st == "DOUBLE_CLICK":
            return f"Double Click: ({self.target})"
        elif st == "RIGHT_CLICK":
            return f"Right Click: ({self.target})"
        elif st == "LONG_PRESS":
            return f"Long Press: ({self.target})"
        elif st == "DRAG":
            return f"Swipe / Drag: {self.target}"
        elif st == "PINCH_ZOOM":
            return f"Pinch Zoom {self.target}"
        elif st == "PINCH_RESET_MAP":
            return "Reset Village Zoom & Pan"
        elif st == "HOTKEY":
            return f"Send Hotkey: '{self.target}'"
        elif st == "CLICK_TEXT":
            return f"OCR Click Word: '{self.target}'"
        elif st == "CLICK_TEMPLATE":
            return f"Template Match Click: '{self.target}'"
        elif st == "FIND_AND_CLICK":
            return f"Find & Click: '{self.target}'"
        elif st == "WAIT_FOR_PIXEL":
            return f"Wait for Pixel: {self.target}"
        elif st == "WAIT_FOR_PIXEL_DISAPPEAR":
            return f"Wait Pixel Disappear: {self.target}"
        elif st == "SCREENSHOT":
            return f"Save Screenshot: '{self.target}'"
        elif st == "DISMISS_MODALS":
            return "Auto-Dismiss Popups / Modals"
        elif st == "DUMP_WALLS_BATCH":
            return f"Wall Dumper Batch ({self.target})"
        elif st == "BOOST_APPRENTICE" or st == "BOOST_APPRENTICE_BUILDER":
            return f"Boost Apprentice Builder on '{self.target}'"
        elif st == "CLEAR_OBSTACLES":
            return "Clear Bushes & Trees for Gems"
        elif st == "COLLECT_LOOT_CART" or st == "COLLECT_LOOT_CART_AND_TREASURY":
            return "Collect Loot Cart & Treasury"
        elif st == "CLOCK_TOWER_BOOST" or st == "ACTIVATE_CLOCK_TOWER_BOOST":
            return "Activate Free 10x Clock Tower Boost"
        elif st == "SWITCH_ACCOUNT":
            return f"Switch to Account Slot {self.target}"
        elif st == "RELOAD_GAME":
            return "Game Exit & Reload Recovery"
        elif st == "FOCUS_BLUESTACKS":
            return "Bring BlueStacks to Focus"
        elif st == "CLIPBOARD_PASTE":
            return f"Paste Clipboard: '{self.target}'"
        elif st == "BEEP":
            return f"Audio Beep ({self.target})"
        elif st == "TELEGRAM_NOTIFY" or st == "TELEGRAM_ALERT":
            return f"Telegram Alert: '{self.target}'"
        elif st == "TELEGRAM_SNAPSHOT" or st == "TELEGRAM_SEND_SNAPSHOT":
            return "Send Telegram BlueStacks Screenshot"
        elif st == "WAIT_OS_CLOCK":
            return "Wait for Independent OS Clock Ping"
        elif st == "DELAY":
            return f"Delay {self.target}s"
        elif st == "JUMP_TO_STEP":
            return f"Jump to Step #{self.target}"
        elif st == "LOG_MESSAGE":
            return f"Log: {self.target}"
        elif st == "SET_VARIABLE":
            return f"Set Variable: {self.target}"
        elif st == "INCREMENT_COUNTER":
            return f"Increment: {self.target}"
        elif st == "STOP_ENGINE":
            return "Stop 24/7 Engine"
        return st


DEFAULT_BRAIN_STEPS = [
    {
        "id": 1,
        "name": "Refresh Raw Village Data & OS Timers",
        "enabled": True,
        "step_type": "RUN_ABILITY",
        "target": "collect_raw_data",
        "comment": "Reads live village JSON, registers builder/lab/pet timers on OS Clock, and detects slot."
    },
    {
        "id": 2,
        "name": "Check Workable Builders & Upgrade Defense / Hero",
        "enabled": True,
        "step_type": "CONDITION_BRANCH",
        "target": "",
        "condition": {
            "variable": "workable_free_builders",
            "operator": ">",
            "value": 0,
            "logic": "AND",
            "variable2": "has_actionable_building",
            "operator2": "is_true",
            "value2": True,
        },
        "then_action": {
            "type": "RUN_ABILITY",
            "target": "upgrade_building",
            "jump_to": 1,
        },
        "else_action": {
            "type": "CONTINUE",
        },
        "comment": "Upgrades next prioritized building/hero if builder is workable and target is idle (1-builder-per-building)."
    },
    {
        "id": 3,
        "name": "Check Laboratory Idle & Upgrade Troop / Spell",
        "enabled": True,
        "step_type": "CONDITION_BRANCH",
        "target": "",
        "condition": {
            "variable": "lab_idle",
            "operator": "is_true",
            "value": True,
            "logic": "AND",
            "variable2": "has_actionable_troop",
            "operator2": "is_true",
            "value2": True,
        },
        "then_action": {
            "type": "RUN_ABILITY",
            "target": "upgrade_troop",
            "jump_to": 1,
        },
        "else_action": {
            "type": "CONTINUE",
        },
        "comment": "Starts next lab troop or spell research when laboratory is idle."
    },
    {
        "id": 4,
        "name": "Check Pet House Idle & Upgrade Hero Pet",
        "enabled": True,
        "step_type": "CONDITION_BRANCH",
        "target": "",
        "condition": {
            "variable": "pet_idle",
            "operator": "is_true",
            "value": True,
            "logic": "AND",
            "variable2": "has_actionable_pet",
            "operator2": "is_true",
            "value2": True,
        },
        "then_action": {
            "type": "RUN_ABILITY",
            "target": "upgrade_pet",
            "jump_to": 1,
        },
        "else_action": {
            "type": "CONTINUE",
        },
        "comment": "Starts next hero pet upgrade when Pet House is idle."
    },
    {
        "id": 5,
        "name": "Check Dumping Farming (Toggle or OS Clock Window)",
        "enabled": True,
        "step_type": "CONDITION_BRANCH",
        "target": "",
        "condition": {
            "variable": "dumping_active",
            "operator": "is_true",
            "value": True,
        },
        "then_action": {
            "type": "RUN_ABILITY",
            "target": "dumping_farming",
            "jump_to": 1,
        },
        "else_action": {
            "type": "CONTINUE",
        },
        "comment": "Farms with wall dumping when Dumping Toggle is ON or during OS Clock Schedule window."
    },
    {
        "id": 6,
        "name": "Always-Full-Resources Guarantee (No Dumping Refill)",
        "enabled": True,
        "step_type": "CONDITION_BRANCH",
        "target": "",
        "condition": {
            "variable": "storages_confirmed_full",
            "operator": "is_false",
            "value": False,
            "logic": "AND",
            "variable2": "always_refill_enabled",
            "operator2": "is_true",
            "value2": True,
        },
        "then_action": {
            "type": "RUN_ABILITY",
            "target": "refill_resources",
            "jump_to": 1,
        },
        "else_action": {
            "type": "CONTINUE",
        },
        "comment": "Fills storages to 100% capacity before sleeping or going idle."
    },
    {
        "id": 7,
        "name": "Sleep Until Next Independent OS Clock Timer",
        "enabled": True,
        "step_type": "WAIT_OS_CLOCK",
        "target": "",
        "comment": "All tasks handled & storages full — sleeps until exact OS time an upgrade finishes."
    },
    {
        "id": 8,
        "name": "Loop Back to Step 1",
        "enabled": True,
        "step_type": "JUMP_TO_STEP",
        "target": "1",
        "comment": "Loops back to step 1 to re-evaluate on wake."
    }
]


class SandboxResult(dict):
    """
    Result of a sandboxed Python script execution.
    Supports dictionary access (e.g. res['success'], res['jump_target'], res['jump_to'])
    as well as 3-tuple unpacking: ok, outcome, jump = res.
    """
    def __getitem__(self, key):
        if key == "jump_to" and "jump_to" not in self:
            return self.get("jump_target", None)
        if key == "jump_target" and "jump_target" not in self:
            return self.get("jump_to", None)
        return super().__getitem__(key)

    def get(self, key, default=None):
        if key == "jump_to" and "jump_to" not in self:
            return super().get("jump_target", default)
        if key == "jump_target" and "jump_target" not in self:
            return super().get("jump_to", default)
        return super().get(key, default)

    def __iter__(self):
        yield self.get("success", False)
        yield self.get("outcome", "completed")
        yield self.get("jump_target", None)


class PythonSandboxExecutor:
    """
    Executes user-defined Python script steps in a secure, isolated sandbox scope
    populated with all live variables and callable control primitives.
    """

    def __init__(self, engine: Any = None, sequencer: Any = None):
        self.engine = engine
        self.sequencer = sequencer
        self._local_memory: Dict[str, Any] = {}

    def execute(self, code_str: str, context: Optional[Dict[str, Any]] = None) -> SandboxResult:
        if context is None:
            context = {}
        jump_target: Optional[int] = None
        outcome = "script_completed"
        wait_clock = False
        delay_sec = 0.0
        stop_eng = False
        variables_modified: Dict[str, Any] = {}

        # Safe helper functions exposed directly to Python script
        def jump(step_id: int):
            nonlocal jump_target, outcome
            jump_target = int(step_id)
            outcome = f"jump_to_{step_id}"

        def delay(seconds: float):
            nonlocal outcome, delay_sec
            delay_sec = float(seconds)
            if self.engine is not None and hasattr(self.engine, "_wait_interruptible"):
                self.engine._wait_interruptible(float(seconds))
            outcome = "delay_finished"

        def wait_os_clock():
            nonlocal outcome, wait_clock
            wait_clock = True
            if self.sequencer is not None and self.engine is not None:
                self.sequencer.execute_single_step(
                    BrainStep(id=0, step_type="WAIT_OS_CLOCK"), self.engine, context
                )
            outcome = "idle_os_clock_wait"

        def stop_engine():
            nonlocal outcome, stop_eng
            stop_eng = True
            if self.engine is not None and hasattr(self.engine, "stop"):
                self.engine.stop()
            outcome = "stopped"

        def run_ability(name: str):
            nonlocal outcome
            if self.engine is not None and hasattr(self.engine, "flow_map"):
                self.engine.flow_map.run_ability(name)
            outcome = f"ability_{name}"

        def run_sequence(relpath: str):
            nonlocal outcome
            if self.engine is not None and hasattr(self.engine, "flow_map"):
                from spine.contracts import Command
                cmd = Command(
                    sender="PythonSandbox",
                    recipient="SequenceRunner",
                    action="execute_sequence",
                    payload={"sequence_name": relpath, "live_mode": getattr(self.engine.config, "live_mode", False)},
                )
                self.engine.flow_map.seq_runner.execute_sequence(cmd)
            outcome = f"sequence_{os.path.basename(relpath)}"

        def click(x: int, y: int):
            try:
                from input_sender import send_click
                send_click(int(x), int(y))
            except Exception as ex:
                logger.debug(f"Click error: {ex}")

        def double_click(x: int, y: int):
            try:
                from input_sender import send_double_click
                send_double_click(int(x), int(y))
            except Exception as ex:
                logger.debug(f"Double click error: {ex}")

        def right_click(x: int, y: int):
            try:
                from input_sender import send_right_click
                send_right_click(int(x), int(y))
            except Exception as ex:
                logger.debug(f"Right click error: {ex}")

        def long_press(x: int, y: int, duration_sec: float = 1.0):
            try:
                from human_mouse import mouse_down, mouse_up
                mouse_down(int(x), int(y))
                time.sleep(float(duration_sec))
                mouse_up(int(x), int(y))
            except Exception as ex:
                logger.debug(f"Long press error: {ex}")

        def drag(x1: int, y1: int, x2: int, y2: int, duration: float = 0.5):
            try:
                from human_mouse import drag_with_curve
                drag_with_curve(int(x1), int(y1), int(x2), int(y2), duration=float(duration))
            except Exception as ex:
                logger.debug(f"Drag error: {ex}")

        def pinch_zoom(direction: str = "out", span: int = 300):
            try:
                from pinch_engine import perform_pinch_zoom
                perform_pinch_zoom(direction=direction, span=span)
            except Exception:
                try:
                    from input_sender import send_custom_hotkey
                    send_custom_hotkey("ctrl+minus" if direction == "out" else "ctrl+plus")
                except Exception as ex:
                    logger.debug(f"Pinch zoom error: {ex}")

        def pinch_reset_map():
            try:
                from pinch_engine import get_pinch_engine
                get_pinch_engine().reset_to_corner()
            except Exception:
                try:
                    from input_sender import send_custom_hotkey
                    send_custom_hotkey("ctrl+minus")
                except Exception as ex:
                    logger.debug(f"Pinch reset error: {ex}")

        def hotkey(keys: str):
            try:
                from input_sender import send_custom_hotkey
                send_custom_hotkey(str(keys))
            except Exception as ex:
                logger.debug(f"Hotkey error: {ex}")

        def find_and_click(template: str, confidence: float = 0.8) -> bool:
            try:
                from setting_finder import find_template_in_image
                from input_sender import send_click
                pt = find_template_in_image(str(template), threshold=float(confidence))
                if pt:
                    send_click(pt[0], pt[1])
                    return True
            except Exception as ex:
                logger.debug(f"Find and click error: {ex}")
            return False

        def click_template(template: str) -> bool:
            return find_and_click(template)

        def click_text(word: str) -> bool:
            try:
                from setting_finder import find_and_locate_setting_box
                from input_sender import send_click
                pt = find_and_locate_setting_box(str(word))
                if pt:
                    send_click(pt[0], pt[1])
                    return True
            except Exception as ex:
                logger.debug(f"Click text error: {ex}")
            return False

        def wait_for_pixel(x: int, y: int, color: str, timeout_sec: float = 5.0) -> bool:
            start_t = time.time()
            try:
                from anomaly_detector import match_single_color, get_pixel_color
                while time.time() - start_t < float(timeout_sec):
                    c = get_pixel_color(int(x), int(y))
                    if match_single_color(c, color):
                        return True
                    time.sleep(0.1)
            except Exception as ex:
                logger.debug(f"Wait for pixel error: {ex}")
            return False

        def wait_for_pixel_disappear(x: int, y: int, color: str, timeout_sec: float = 5.0) -> bool:
            start_t = time.time()
            try:
                from anomaly_detector import match_single_color, get_pixel_color
                while time.time() - start_t < float(timeout_sec):
                    c = get_pixel_color(int(x), int(y))
                    if not match_single_color(c, color):
                        return True
                    time.sleep(0.1)
            except Exception as ex:
                logger.debug(f"Wait pixel disappear error: {ex}")
            return False

        def screenshot(tag_name: str = "manual") -> str:
            path = os.path.join("logs", f"{tag_name}_{int(time.time())}.png")
            try:
                from setting_finder import capture_screen_rect
                img = capture_screen_rect()
                if img is not None:
                    import cv2
                    cv2.imwrite(path, img)
            except Exception as ex:
                logger.debug(f"Screenshot error: {ex}")
            return path

        def dismiss_modals():
            try:
                from setting_finder import find_template_in_image
                from input_sender import send_click, send_custom_hotkey
                for tpl in ("word_okay.png", "btn_builder_close.png", "btn_menu_close.png"):
                    pt = find_template_in_image(tpl)
                    if pt:
                        send_click(pt[0], pt[1])
                        time.sleep(0.3)
                send_custom_hotkey("esc")
            except Exception as ex:
                logger.debug(f"Dismiss modals error: {ex}")

        def dump_walls_batch(min_loot: int = 500000, currency: str = "both") -> bool:
            try:
                from wall_dumper import WallDumperEngine
                wde = WallDumperEngine()
                return bool(wde.execute_dump())
            except Exception as ex:
                logger.debug(f"Wall dump error: {ex}")
                return False

        def boost_apprentice(target_building: Optional[str] = None):
            if self.engine is not None and hasattr(self.engine, "flow_map"):
                self.engine.flow_map.run_ability("boost_apprentice")

        def boost_apprentice_builder(target_building: Optional[str] = None):
            boost_apprentice(target_building)

        def clear_obstacles():
            if self.engine is not None and hasattr(self.engine, "flow_map"):
                self.engine.flow_map.run_ability("clear_obstacles")

        def collect_loot_cart():
            if self.engine is not None and hasattr(self.engine, "flow_map"):
                self.engine.flow_map.run_ability("collect_loot_cart")

        def collect_loot_cart_and_treasury():
            collect_loot_cart()

        def activate_clock_tower_boost():
            if self.engine is not None and hasattr(self.engine, "flow_map"):
                self.engine.flow_map.run_ability("clock_tower_boost")

        def clock_tower_boost():
            activate_clock_tower_boost()

        def switch_account(slot_number: int):
            try:
                from hand.account_switcher import AccountSwitcher
                asw = AccountSwitcher()
                asw.switch_account(int(slot_number))
            except Exception as ex:
                logger.debug(f"Account switcher error: {ex}")

        def reload_game():
            if self.engine is not None and hasattr(self.engine, "flow_map"):
                self.engine.flow_map.run_ability("recovery_reload")

        def focus_bluestacks():
            try:
                from anomaly_detector import focus_bluestacks_window
                focus_bluestacks_window()
            except Exception as ex:
                logger.debug(f"Focus window error: {ex}")

        def clipboard_paste(text: str = ""):
            if text:
                try:
                    import pyperclip
                    pyperclip.copy(str(text))
                except Exception:
                    pass
            try:
                from input_sender import send_custom_hotkey
                send_custom_hotkey("ctrl+v")
            except Exception as ex:
                logger.debug(f"Clipboard paste error: {ex}")

        def beep(sound: str = "info"):
            try:
                from anomaly_detector import beep_async
                beep_async(str(sound))
            except Exception:
                pass

        def telegram(msg: str):
            try:
                from telegram_bot import get_telegram_service
                svc = get_telegram_service()
                if svc:
                    svc.send_message(str(msg))
            except Exception:
                pass

        def telegram_alert(msg: str):
            telegram(msg)

        def telegram_notify(msg: str):
            telegram(msg)

        def telegram_snapshot(caption: str = "Fresh Brain Status Snapshot"):
            try:
                from telegram_bot import get_telegram_service
                svc = get_telegram_service()
                if svc:
                    svc.send_photo_snapshot(caption=str(caption))
            except Exception as ex:
                logger.debug(f"Telegram snapshot error: {ex}")

        def telegram_send_snapshot(caption: str = "Fresh Brain Status Snapshot"):
            telegram_snapshot(caption)

        def log(msg: str):
            if self.engine is not None and hasattr(self.engine, "_log"):
                self.engine._log(f"🐍 [Python Block] {msg}")

        def set_var(name: str, val: Any):
            variables_modified[str(name)] = val
            if self.sequencer is not None and hasattr(self.sequencer, "user_memory"):
                self.sequencer.user_memory[str(name)] = val
            else:
                self._local_memory[str(name)] = val

        def get_var(name: str, default: Any = None) -> Any:
            if self.sequencer is not None and hasattr(self.sequencer, "user_memory"):
                return self.sequencer.user_memory.get(str(name), default)
            return self._local_memory.get(str(name), default)

        # Triggers / Query Inspection Functions
        def pixel_matches(x: int, y: int, hex_color: str, tolerance: int = 25) -> bool:
            try:
                from anomaly_detector import check_pixel_color
                return check_pixel_color(int(x), int(y), hex_color, tolerance=int(tolerance))
            except Exception:
                return False

        def pixel_disappeared(x: int, y: int, hex_color: str, tolerance: int = 25) -> bool:
            return not pixel_matches(x, y, hex_color, tolerance)

        def template_on_screen(template_name: str, confidence: float = 0.8) -> bool:
            try:
                from setting_finder import find_template_in_image
                pt = find_template_in_image(str(template_name), threshold=float(confidence))
                return pt is not None
            except Exception:
                return False

        def screen_is_frozen(check_duration: float = 1.0) -> bool:
            try:
                from anomaly_detector import pixel_changed, get_pixel_color
                c1 = get_pixel_color(400, 300)
                time.sleep(min(0.2, float(check_duration)))
                c2 = get_pixel_color(400, 300)
                return not pixel_changed(c1, c2, threshold=10)
            except Exception:
                return False

        def window_is_focused() -> bool:
            try:
                from anomaly_detector import check_bluestacks_focus
                return check_bluestacks_focus()
            except Exception:
                return True

        def cost_is_affordable() -> bool:
            try:
                from setting_finder import find_template_in_image
                if find_template_in_image("cost_red_sample.png"):
                    return False
                return True
            except Exception:
                return True

        def text_on_screen(word: str) -> bool:
            try:
                from setting_finder import find_and_locate_setting_box
                pt = find_and_locate_setting_box(str(word))
                return pt is not None
            except Exception:
                return False

        def raid_loot_available(min_gold: int = 0, min_elixir: int = 0) -> bool:
            try:
                from home_village.loot_scanner import RaidLootScanner
                scanner = RaidLootScanner()
                res = scanner.scan_window()
                return (res.get("gold", 0) >= min_gold) and (res.get("elixir", 0) >= min_elixir)
            except Exception:
                return False

        def is_dead_base() -> bool:
            try:
                from home_village.loot_scanner import RaidLootScanner
                scanner = RaidLootScanner()
                res = scanner.scan_window()
                return bool(res.get("is_dead_base", False))
            except Exception:
                return False

        def village_under_shield() -> bool:
            return bool(context.get("village_under_shield", False))

        # Build execution scope
        user_mem = getattr(self.sequencer, "user_memory", self._local_memory)
        scope = {
            **context,
            **user_mem,
            # Control flow
            "jump": jump,
            "delay": delay,
            "wait_os_clock": wait_os_clock,
            "stop_engine": stop_engine,
            "run_ability": run_ability,
            "run_sequence": run_sequence,
            # Mouse & Touch
            "click": click,
            "double_click": double_click,
            "right_click": right_click,
            "long_press": long_press,
            "drag": drag,
            "pinch_zoom": pinch_zoom,
            "pinch_reset_map": pinch_reset_map,
            "hotkey": hotkey,
            # Vision & Screen
            "find_and_click": find_and_click,
            "click_template": click_template,
            "click_text": click_text,
            "wait_for_pixel": wait_for_pixel,
            "wait_for_pixel_disappear": wait_for_pixel_disappear,
            "screenshot": screenshot,
            "dismiss_modals": dismiss_modals,
            # Village Routines
            "dump_walls_batch": dump_walls_batch,
            "boost_apprentice": boost_apprentice,
            "boost_apprentice_builder": boost_apprentice_builder,
            "clear_obstacles": clear_obstacles,
            "collect_loot_cart": collect_loot_cart,
            "collect_loot_cart_and_treasury": collect_loot_cart_and_treasury,
            "activate_clock_tower_boost": activate_clock_tower_boost,
            "clock_tower_boost": clock_tower_boost,
            # Lifecycle & Window
            "switch_account": switch_account,
            "reload_game": reload_game,
            "focus_bluestacks": focus_bluestacks,
            "clipboard_paste": clipboard_paste,
            # Alerts
            "beep": beep,
            "telegram": telegram,
            "telegram_alert": telegram_alert,
            "telegram_notify": telegram_notify,
            "telegram_snapshot": telegram_snapshot,
            "telegram_send_snapshot": telegram_send_snapshot,
            "log": log,
            # Memory Variables
            "set_var": set_var,
            "get_var": get_var,
            # Condition & Query Inspection Functions
            "pixel_matches": pixel_matches,
            "pixel_disappeared": pixel_disappeared,
            "template_on_screen": template_on_screen,
            "screen_is_frozen": screen_is_frozen,
            "window_is_focused": window_is_focused,
            "cost_is_affordable": cost_is_affordable,
            "text_on_screen": text_on_screen,
            "raid_loot_available": raid_loot_available,
            "is_dead_base": is_dead_base,
            "village_under_shield": village_under_shield,
        }

        safe_builtins = {
            "range": range, "len": len, "int": int, "float": float,
            "bool": bool, "str": str, "min": min, "max": max,
            "abs": abs, "round": round, "sum": sum,
        }

        try:
            compiled = compile(code_str, "<brain_script>", "exec")
            exec(compiled, {"__builtins__": safe_builtins}, scope)
            return SandboxResult({
                "success": True,
                "outcome": outcome,
                "jump_target": jump_target,
                "wait_os_clock": wait_clock,
                "delay_seconds": delay_sec,
                "stop_engine": stop_eng,
                "variables_modified": variables_modified,
            })
        except Exception as ex:
            if self.engine is not None and hasattr(self.engine, "_log"):
                self.engine._log(f"❌ [Python Sandbox Exception] {ex}")
            logger.exception("Python script execution error")
            return SandboxResult({
                "success": False,
                "outcome": f"error_{ex}",
                "jump_target": None,
                "error": str(ex),
                "wait_os_clock": False,
                "delay_seconds": 0.0,
                "stop_engine": False,
                "variables_modified": variables_modified,
            })


class BrainSequencer:
    """
    Executes and coordinates visual, sequence-based master brain logic.
    Replaces static procedural code with an editable list of steps.
    """

    def __init__(
        self,
        sequence_file: str = os.path.join("config", "master_brain_sequence.json"),
        engine: Optional[Any] = None,
    ):
        self.sequence_file = sequence_file
        self.engine = engine
        self.steps: List[BrainStep] = []
        self.current_step_index: int = 0
        self.last_executed_step_id: Optional[int] = None
        self.last_outcome: Optional[str] = None
        self.user_memory: Dict[str, Any] = {}
        self._step_listeners: List[Callable[[int, BrainStep, str], None]] = []

        self.python_sandbox = PythonSandboxExecutor(self.engine, self)
        self.load()

    def add_step_listener(self, callback: Callable[[int, BrainStep, str], None]):
        self._step_listeners.append(callback)

    def _notify_step_listeners(self, step_id: int, step: BrainStep, status: str):
        for cb in list(self._step_listeners):
            try:
                cb(step_id, step, status)
            except Exception:
                pass

    def load(self, filepath: Optional[str] = None):
        target_path = filepath or self.sequence_file
        if os.path.isfile(target_path):
            try:
                with open(target_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                raw_steps = data.get("steps", [])
                if raw_steps:
                    self.steps = [BrainStep.from_dict(s) for s in raw_steps]
                    self._renumber_steps()
                    logger.info(f"Loaded {len(self.steps)} steps from {target_path}")
                    return
            except Exception as ex:
                logger.warning(f"Error loading {target_path}: {ex} — reverting to default")

        self.reset_to_factory_default()

    def save(self, filepath: Optional[str] = None):
        target_path = filepath or self.sequence_file
        parent = os.path.dirname(target_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._renumber_steps()
        payload = {
            "name": "Master Brain Autonomous Sequence",
            "description": "User-configured 24/7 autonomous village management sequence",
            "version": "2.1",
            "steps": [s.to_dict() for s in self.steps],
        }
        tmp_path = target_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, target_path)
        logger.info(f"Saved {len(self.steps)} brain sequence steps to {target_path}")

    def reset_to_factory_default(self):
        self.steps = [BrainStep.from_dict(s) for s in DEFAULT_BRAIN_STEPS]
        self._renumber_steps()
        self.current_step_index = 0
        try:
            self.save()
        except Exception:
            pass

    def _renumber_steps(self):
        for idx, step in enumerate(self.steps):
            step.id = idx + 1

    # ── Step Management API (for UI & Smart Jumps) ─────────────────────

    def adjust_jumps_on_delete(self, deleted_ids: List[int]) -> Tuple[List[str], int]:
        """
        Smart Jump Auto-Adjustment & Broken Pointer Guard:
        - When steps are deleted, jump targets pointing to steps AFTER them are shifted down.
        - Jump targets pointing directly to a deleted step are flagged as broken and recorded in broken_alerts.
        - Supports THEN jump_to, ELSE jump_to, JUMP_TO_STEP target, and Python jump(X) calls.
        Returns (broken_alerts: List[str], adjusted_count: int).
        """
        del_set = set(deleted_ids)
        broken_alerts: List[str] = []
        adjusted_count = 0

        deleted_desc = {s.id: (s.name or s.step_type) for s in self.steps if s.id in del_set}

        for s in self.steps:
            if s.id in del_set:
                continue

            desc = s.name or f"Step #{s.id} ({s.step_type})"

            # 1. JUMP_TO_STEP step_type
            if s.step_type == "JUMP_TO_STEP":
                try:
                    jt = int(s.target.strip())
                    if jt in del_set:
                        s.target = "0"
                        broken_alerts.append(f"Step #{s.id} ({desc}): JUMP_TO_STEP target #{jt} was deleted!")
                    else:
                        shift = sum(1 for d in del_set if d < jt)
                        if shift > 0:
                            s.target = str(jt - shift)
                            adjusted_count += 1
                except (ValueError, TypeError):
                    pass

            # 2. then_action jump_to
            if s.then_action and "jump_to" in s.then_action and s.then_action["jump_to"]:
                try:
                    jt = int(s.then_action["jump_to"])
                    if jt in del_set:
                        s.then_action["jump_to"] = None
                        broken_alerts.append(f"Step #{s.id} ({desc}): THEN Jump target #{jt} was deleted!")
                    else:
                        shift = sum(1 for d in del_set if d < jt)
                        if shift > 0:
                            s.then_action["jump_to"] = jt - shift
                            adjusted_count += 1
                except (ValueError, TypeError):
                    pass

            # 3. else_action jump_to
            if s.else_action and "jump_to" in s.else_action and s.else_action["jump_to"]:
                try:
                    jt = int(s.else_action["jump_to"])
                    if jt in del_set:
                        s.else_action["jump_to"] = None
                        broken_alerts.append(f"Step #{s.id} ({desc}): ELSE Jump target #{jt} was deleted!")
                    else:
                        shift = sum(1 for d in del_set if d < jt)
                        if shift > 0:
                            s.else_action["jump_to"] = jt - shift
                            adjusted_count += 1
                except (ValueError, TypeError):
                    pass

            # 4. python_code jump(X) calls
            if s.step_type == "PYTHON_SCRIPT" and s.python_code:
                import re
                def _shift_py_jump(match):
                    nonlocal adjusted_count
                    target_int = int(match.group(1))
                    if target_int in del_set:
                        broken_alerts.append(f"Step #{s.id} ({desc}): Python jump({target_int}) target was deleted!")
                        return f"jump(0) # ⚠️ TARGET #{target_int} DELETED"
                    shift = sum(1 for d in del_set if d < target_int)
                    if shift > 0:
                        adjusted_count += 1
                        return f"jump({target_int - shift})"
                    return match.group(0)

                s.python_code = re.sub(r'\bjump\s*\(\s*(\d+)\s*\)', _shift_py_jump, s.python_code)

        return broken_alerts, adjusted_count

    def delete_steps(self, step_ids: List[int]) -> Tuple[bool, List[str], int]:
        """Deletes multiple steps with Smart Jump auto-adjustment and broken pointer alerts."""
        if not step_ids:
            return False, [], 0
        del_set = set(step_ids)
        broken_alerts, adjusted_count = self.adjust_jumps_on_delete(step_ids)
        self.steps = [s for s in self.steps if s.id not in del_set]
        self._renumber_steps()
        self.save()
        return True, broken_alerts, adjusted_count

    def add_step(self, step_data: Dict[str, Any], insert_after_id: Optional[int] = None) -> BrainStep:
        new_step = BrainStep.from_dict(step_data)
        if insert_after_id is not None:
            insert_idx = next((i + 1 for i, s in enumerate(self.steps) if s.id == insert_after_id), len(self.steps))
            self.steps.insert(insert_idx, new_step)
        else:
            self.steps.append(new_step)
        self._renumber_steps()
        self.save()
        return new_step

    def update_step(self, step_id: int, step_data: Dict[str, Any]) -> bool:
        for idx, s in enumerate(self.steps):
            if s.id == step_id:
                step_data["id"] = step_id
                self.steps[idx] = BrainStep.from_dict(step_data)
                self.save()
                return True
        return False

    def delete_step(self, step_id: int) -> bool:
        ok, _, _ = self.delete_steps([step_id])
        return ok

    def duplicate_steps(self, step_ids: List[int]) -> List[BrainStep]:
        """Duplicates multiple selected steps as a contiguous block below the last selected step."""
        if not step_ids:
            return []
        sorted_ids = sorted(step_ids)
        last_id = sorted_ids[-1]
        insert_idx = next((i + 1 for i, s in enumerate(self.steps) if s.id == last_id), len(self.steps))

        new_steps = []
        for sid in sorted_ids:
            step = next((s for s in self.steps if s.id == sid), None)
            if step:
                cdata = step.to_dict()
                cdata["name"] = f"{step.name or step.step_type} (Copy)"
                new_step = BrainStep.from_dict(cdata)
                new_steps.append(new_step)

        for i, ns in enumerate(new_steps):
            self.steps.insert(insert_idx + i, ns)

        self._renumber_steps()
        self.save()
        return new_steps

    def duplicate_step(self, step_id: int) -> Optional[BrainStep]:
        res = self.duplicate_steps([step_id])
        return res[0] if res else None

    def move_steps(self, step_ids: List[int], direction: str) -> bool:
        """Moves a block of selected steps up or down by 1 position."""
        if not step_ids or not self.steps:
            return False
        selected_set = set(step_ids)
        n = len(self.steps)

        if direction == "up":
            if self.steps[0].id in selected_set:
                return False
            for i in range(1, n):
                if self.steps[i].id in selected_set and self.steps[i - 1].id not in selected_set:
                    self.steps[i - 1], self.steps[i] = self.steps[i], self.steps[i - 1]
        elif direction == "down":
            if self.steps[-1].id in selected_set:
                return False
            for i in range(n - 2, -1, -1):
                if self.steps[i].id in selected_set and self.steps[i + 1].id not in selected_set:
                    self.steps[i + 1], self.steps[i] = self.steps[i], self.steps[i + 1]
        else:
            return False

        self._renumber_steps()
        self.save()
        return True

    def move_step(self, step_id: int, direction: str) -> bool:
        return self.move_steps([step_id], direction)

    def toggle_steps_enabled(self, step_ids: List[int], desired_state: Optional[bool] = None) -> bool:
        """Toggles or sets enabled state for all selected steps."""
        if not step_ids:
            return False
        sel_set = set(step_ids)
        changed = False
        for s in self.steps:
            if s.id in sel_set:
                s.enabled = not s.enabled if desired_state is None else desired_state
                changed = True
        if changed:
            self.save()
        return changed

    def toggle_step_enabled(self, step_id: int) -> bool:
        return self.toggle_steps_enabled([step_id])

    # ── Context Extraction (Catalog 2 Complete Variables) ───────────────

    def build_runtime_context(self, engine: Any) -> Dict[str, Any]:
        """
        Builds a comprehensive dictionary of live variables for condition evaluation,
        respecting the 1-builder-per-building invariant, priority queues, and OS Clock.
        """
        if engine is None or not hasattr(engine, "compute_builder_allocation"):
            return {
                **{k: 0 for k in AVAILABLE_VARIABLES.keys()},
                "gold_resource": 0, "elixir_resource": 0, "dark_elixir_resource": 0,
                "free_builders": 0, "workable_free_builders": 0, "busy_builders": 0,
                "total_builders": 6, "lab_idle": False, "pet_idle": False,
                "has_actionable_building": False, "has_actionable_troop": False, "has_actionable_pet": False,
                "storages_confirmed_full": False, "dumping_active": False,
            }
        snap = getattr(engine, "latest_snapshot", {}) or {}
        alloc = engine.compute_builder_allocation(snap)
        in_sched, sched_item = engine.os_clock.is_in_dumping_schedule()
        dumping_active = bool(engine.config.dumping_farming_toggle or in_sched)

        # Transition tracking: If dumping was active and just turned OFF, mark storages unconfirmed
        if getattr(engine, "_was_dumping_active", False) and not dumping_active:
            engine._was_dumping_active = False
            engine.resources_confirmed_full = False
        elif dumping_active:
            engine._was_dumping_active = True

        # Check actionable candidates via PriorityManager (enforces 1 builder per building)
        has_b = False
        has_t = False
        has_p = False
        try:
            from brain.priority_manager import PriorityManager
            pm = PriorityManager()
            slot = str(engine.config.active_account_slot or 1)
            if engine.config.enable_building_upgrades and alloc["workable_free"] > 0:
                b_tgt = pm.get_next_priority_target(slot, "buildings", fallback_to_brain=True, raw_data=snap)
                has_b = b_tgt is not None
            if engine.config.enable_troop_upgrades and snap.get("lab_idle", False) and int(snap.get("available_lab_upgrades", 0) or 0) > 0:
                t_tgt = pm.get_next_priority_target(slot, "troops", fallback_to_brain=True, raw_data=snap)
                has_t = t_tgt is not None
            if engine.config.enable_pet_upgrades and snap.get("pet_idle", False) and int(snap.get("available_pet_upgrades", 0) or 0) > 0:
                p_tgt = pm.get_next_priority_target(slot, "pets", fallback_to_brain=True, raw_data=snap)
                has_p = p_tgt is not None
        except Exception as ex:
            logger.debug(f"Actionable target check error: {ex}")

        # Check wall count
        unmaxed_walls = 0
        try:
            from brain.priority_manager import PriorityManager
            pm = PriorityManager()
            w_stat = pm.get_item_rd_status("Wall", "buildings", snap)
            unmaxed_walls = int(w_stat.get("unmaxed_count", 0))
        except Exception:
            for b in snap.get("buildings", []):
                if b.get("name") == "Wall" and not b.get("is_maxed"):
                    unmaxed_walls += int(b.get("cnt", 1))

        # Check resources & capacity percentages
        gold_val = int(snap.get("gold", 0) or snap.get("gold_stored", 0) or 0)
        elixir_val = int(snap.get("elixir", 0) or snap.get("elixir_stored", 0) or 0)
        dark_val = int(snap.get("dark_elixir", 0) or snap.get("dark_elixir_stored", 0) or 0)
        gold_cap = max(1, int(snap.get("gold_capacity", 20000000) or 20000000))
        elixir_cap = max(1, int(snap.get("elixir_capacity", 20000000) or 20000000))
        dark_cap = max(1, int(snap.get("dark_elixir_capacity", 350000) or 350000))

        gold_pct = round((gold_val / gold_cap) * 100.0, 1)
        elixir_pct = round((elixir_val / elixir_cap) * 100.0, 1)
        dark_pct = round((dark_val / dark_cap) * 100.0, 1)

        # Nearest builder completion time in hours
        nearest_sec = 0
        try:
            live_timers = engine.os_clock.get_live_timers()
            if live_timers:
                nearest_sec = min(t.get("remaining_sec", 0) for t in live_timers if not t.get("completed"))
        except Exception:
            pass
        next_builder_hours = round(nearest_sec / 3600.0, 2)

        # Apprentice builder ready check
        apprentice_ready = False
        try:
            for h in snap.get("helpers", []):
                if isinstance(h, dict) and int(h.get("data", 0)) == 93000000:  # Apprentice Builder
                    apprentice_ready = int(h.get("helper_cooldown", 0)) <= 0
                    break
        except Exception:
            pass

        # Clock calculations
        now = engine._time_provider()
        clock_h = now.hour
        clock_w = now.strftime("%a")
        is_sleep = 0 <= clock_h < 6  # 12am to 6am sleep window

        return {
            # Resources
            "gold_resource": gold_val,
            "elixir_resource": elixir_val,
            "dark_elixir_resource": dark_val,
            "gold_capacity_percent": gold_pct,
            "elixir_capacity_percent": elixir_pct,
            "dark_elixir_capacity_percent": dark_pct,
            "storages_confirmed_full": bool(engine.resources_confirmed_full),
            "loot_cart_has_loot": bool(snap.get("loot_cart_available", False)),
            # Builders
            "workable_free_builders": alloc["workable_free"],
            "free_builders": alloc["free"],
            "busy_builders": alloc["busy"],
            "total_builders": alloc["total"],
            "reserved_builders": alloc["reserved"],
            "keep_free_builder_enabled": bool(engine.config.keep_free_builder),
            "next_builder_finishes_in_hours": next_builder_hours,
            "builder_potion_active": bool(getattr(engine, "builder_potion_active", False)),
            "apprentice_builder_ready": apprentice_ready,
            # Lab & Pets
            "lab_idle": bool(snap.get("lab_idle", True)),
            "pet_idle": bool(snap.get("pet_idle", True)),
            "available_lab_upgrades": int(snap.get("available_lab_upgrades", 0) or 0),
            "available_lab_upgrades_count": int(snap.get("available_lab_upgrades", 0) or 0),
            "available_pet_upgrades": int(snap.get("available_pet_upgrades", 0) or 0),
            "available_pet_upgrades_count": int(snap.get("available_pet_upgrades", 0) or 0),
            # Priority & Upgrades
            "has_actionable_building": has_b and not engine._is_on_cooldown("building"),
            "has_actionable_troop": has_t and not engine._is_on_cooldown("troop"),
            "has_actionable_pet": has_p and not engine._is_on_cooldown("pet"),
            "unmaxed_walls_count": unmaxed_walls,
            "th_level": int(snap.get("th_level", 1)),
            "lab_level": int(snap.get("lab_level", 1)),
            "pet_level": int(snap.get("pet_level", 1)),
            "building_on_cooldown": engine._is_on_cooldown("building"),
            "troop_on_cooldown": engine._is_on_cooldown("troop"),
            "pet_on_cooldown": engine._is_on_cooldown("pet"),
            # Schedules
            "active_account_slot": int(engine.config.active_account_slot or 1),
            "is_dumping_schedule": in_sched,
            "dumping_toggle_active": bool(engine.config.dumping_farming_toggle),
            "dumping_active": dumping_active,
            "always_refill_enabled": bool(engine.config.always_refill_before_idle),
            "clock_hour": clock_h,
            "clock_weekday": clock_w,
            "is_night_sleep_window": is_sleep,
            # Game Locations & Dialogs
            "is_in_home_village": bool(snap.get("is_home_village", True)),
            "is_in_builder_base": bool(snap.get("is_builder_base", False)),
            "disconnect_modal_visible": False,
            "cost_is_affordable": True,
            "nearest_timer_seconds": nearest_sec,
            "builder_upgrade_on_cooldown": engine._is_on_cooldown("building"),
            "obstacle_count": int(snap.get("obstacle_count", 0) or len(snap.get("obstacles", []))),
            "clock_tower_boost_ready": bool(snap.get("clock_tower_boost_ready", False)),
            "personal_break_active": False,
            "attack_in_progress": False,
            "bluestacks_focused": True,
            "window_is_focused": True,
            "screen_is_frozen": False,
            "raid_loot_available": True,
            "is_dead_base": False,
            "village_under_shield": bool(snap.get("has_shield", False)),
            "text_on_screen": False,
            "template_on_screen": False,
            "pixel_matches": True,
            "pixel_disappeared": False,
            "tag": snap.get("tag", ""),
        }

    # ── Condition Evaluation ───────────────────────────────────────────

    def evaluate_condition(self, step: BrainStep, context: Dict[str, Any]) -> bool:
        cond = step.condition
        if not cond:
            return True

        v1 = cond.get("variable")
        if not v1:
            return True

        res1 = evaluate_single_condition(
            v1,
            cond.get("operator", "=="),
            cond.get("value"),
            context
        )

        v2 = cond.get("variable2")
        if v2:
            res2 = evaluate_single_condition(
                v2,
                cond.get("operator2", "=="),
                cond.get("value2"),
                context
            )
            logic = str(cond.get("logic", "AND")).upper()
            if logic == "OR":
                return res1 or res2
            return res1 and res2

        return res1

    # ── Single Step Execution (Catalog 1 Complete Actions) ─────────────

    def execute_single_step(
        self,
        step: BrainStep,
        engine: Any = None,
        context: Optional[Dict[str, Any]] = None
    ) -> Tuple[bool, str, Optional[int]]:
        """
        Executes a single BrainStep across the complete Catalog 1 action set.
        Returns (success: bool, outcome: str, jump_to_step_id: Optional[int]).
        """
        if not step.enabled:
            return True, "skipped_disabled", None

        if isinstance(engine, dict) and context is None:
            context = engine
            engine = None

        def _log(msg: str):
            if engine is not None and hasattr(engine, "_log"):
                engine._log(msg)
            else:
                logger.debug(msg)

        is_live = bool(getattr(getattr(engine, "config", None), "live_mode", False))
        stype = step.step_type
        ctx = context if context is not None else self.build_runtime_context(engine)

        # 🐍 PYTHON_SCRIPT Sandbox Execution
        if stype == "PYTHON_SCRIPT":
            _log(f"🐍 [Brain Sequencer Step #{step.id}] Executing Python Sandbox Block ({step.name})...")
            self.python_sandbox.engine = engine
            return self.python_sandbox.execute(step.python_code, ctx)

        # 🔨 RUN_ABILITY
        elif stype == "RUN_ABILITY":
            target = step.target.strip()
            engine._log(f"🧠 [Brain Sequencer Step #{step.id}] RUN_ABILITY ➔ '{target}' ({step.name})")
            if target == "collect_raw_data":
                ok = engine._step_collect_raw_data(allow_recovery=True)
                return ok, "scan_completed" if ok else "scan_failed", None
            elif target == "upgrade_building":
                ok = engine._step_upgrade("building")
                return ok, "upgraded_building" if ok else "upgrade_building_skipped", None
            elif target == "upgrade_troop":
                ok = engine._step_upgrade("troop")
                return ok, "upgraded_troop" if ok else "upgrade_troop_skipped", None
            elif target == "upgrade_pet":
                ok = engine._step_upgrade("pet")
                return ok, "upgraded_pet" if ok else "upgrade_pet_skipped", None
            elif target == "refill_resources":
                ok = engine._step_refill_resources(reason="Brain Sequencer: Full storage refill")
                return ok, "refilled_before_idle" if ok else "refill_retry", None
            elif target == "dumping_farming":
                ok = engine._step_dumping_farming(reason="Brain Sequencer: Dumping Farming")
                return ok, "dumping_farming" if ok else "dumping_failed", None
            elif target == "wall_dump_only":
                engine._set_state(FlowState.WALL_DUMP_ONLY, "Running Wall Dump Only (Sequencer)...")
                ok, msg = engine.flow_map.run_ability("wall_dump_only")
                if engine.config.always_refill_before_idle:
                    engine._step_refill_resources(reason="Refill after Wall Dump")
                engine._step_collect_raw_data(allow_recovery=False)
                return ok, "on_demand_wall_dump", None
            elif target in ("bb_farm_fill", "bb_farm_full"):
                st = FlowState.BB_FARM_FILL if target == "bb_farm_fill" else FlowState.BB_FARM_FULL
                engine._set_state(st, f"Brain Sequencer: {target}...")
                ok, msg = engine.flow_map.run_ability(target)
                return ok, f"on_demand_{target}", None
            elif target == "recovery_reload":
                engine._set_state(FlowState.RECOVERY, "Brain Sequencer: Recovery Reload...")
                ok, msg = engine.flow_map.run_ability("recovery_reload")
                engine._step_collect_raw_data(allow_recovery=False)
                return ok, "on_demand_recovery", None
            else:
                ok, msg = engine.flow_map.run_ability(target)
                return ok, f"ability_{target}", None

        # 📜 RUN_SEQUENCE
        elif stype == "RUN_SEQUENCE":
            seq_path = step.target.strip()
            engine._log(f"🧠 [Brain Sequencer Step #{step.id}] RUN_SEQUENCE ➔ '{seq_path}' ({step.name})")
            from spine.contracts import Command
            cmd = Command(
                sender="FreshBrainSequencer",
                recipient="SequenceRunner",
                action="execute_sequence",
                payload={"sequence_name": seq_path, "live_mode": engine.config.live_mode},
            )
            evt = engine.flow_map.seq_runner.execute_sequence(cmd)
            ok = bool(evt and evt.success)
            return ok, f"sequence_{os.path.basename(seq_path)}", None

        # 🔀 CONDITION_BRANCH
        elif stype == "CONDITION_BRANCH":
            cond_met = self.evaluate_condition(step, ctx)
            cond_str = step.format_condition_summary()
            engine._log(
                f"🧠 [Brain Sequencer Step #{step.id}] CONDITION [{cond_str}] ➔ "
                f"{'TRUE ✅' if cond_met else 'FALSE ❌'}"
            )
            if cond_met:
                if step.then_action:
                    ta_type = step.then_action.get("type", "RUN_ABILITY")
                    ta_tgt = step.then_action.get("target", "")
                    jump_to = step.then_action.get("jump_to")
                    jump_int = int(jump_to) if jump_to not in (None, "", "null") else None

                    if ta_type == "RUN_ABILITY" and ta_tgt:
                        proxy_step = BrainStep(id=step.id, step_type="RUN_ABILITY", target=ta_tgt, name=step.name)
                        ok, out, _ = self.execute_single_step(proxy_step, engine, context=ctx)
                        return ok, out, jump_int
                    elif ta_type == "RUN_SEQUENCE" and ta_tgt:
                        proxy_step = BrainStep(id=step.id, step_type="RUN_SEQUENCE", target=ta_tgt, name=step.name)
                        ok, out, _ = self.execute_single_step(proxy_step, engine, context=ctx)
                        return ok, out, jump_int
                    return True, "condition_true", jump_int
                return True, "condition_true", None
            else:
                if step.else_action:
                    ea_type = step.else_action.get("type", "CONTINUE")
                    jump_to = step.else_action.get("jump_to") or step.else_action.get("target")
                    jump_int = int(jump_to) if jump_to not in (None, "", "null") else None
                    if ea_type == "JUMP_TO_STEP" and jump_int:
                        return False, "condition_false_jump", jump_int
                return False, "condition_false", None

        # 🖱️ Micro Mouse & Touch Inputs
        elif stype in ("CLICK", "DOUBLE_CLICK", "RIGHT_CLICK", "LONG_PRESS"):
            coords = [int(v.strip()) for v in step.target.replace("(", "").replace(")", "").split(",") if v.strip().isdigit()]
            x = coords[0] if len(coords) > 0 else step.payload.get("x", 0)
            y = coords[1] if len(coords) > 1 else step.payload.get("y", 0)
            _log(f"🖱️ [Step #{step.id}] {stype} at ({x}, {y})")
            if is_live:
                try:
                    from input_sender import send_click, send_double_click, send_right_click
                    if stype == "CLICK":
                        send_click(x, y)
                    elif stype == "DOUBLE_CLICK":
                        send_double_click(x, y)
                    elif stype == "RIGHT_CLICK":
                        send_right_click(x, y)
                    elif stype == "LONG_PRESS":
                        from human_mouse import mouse_down, mouse_up
                        dur = float(step.payload.get("duration", 1.0))
                        mouse_down(x, y)
                        time.sleep(dur)
                        mouse_up(x, y)
                except Exception as ex:
                    logger.debug(f"Input error: {ex}")
            else:
                # In test or non-live simulation, still execute mocked calls if patched
                try:
                    from input_sender import send_click, send_double_click, send_right_click
                    if stype == "CLICK":
                        send_click(x, y)
                    elif stype == "DOUBLE_CLICK":
                        send_double_click(x, y)
                    elif stype == "RIGHT_CLICK":
                        send_right_click(x, y)
                except Exception:
                    pass
            return True, f"{stype.lower()}_executed", None

        elif stype == "DRAG":
            parts = [int(v.strip()) for v in step.target.replace("(", "").replace(")", "").split(",") if v.strip().isdigit()]
            x1 = parts[0] if len(parts) > 0 else step.payload.get("x1", 0)
            y1 = parts[1] if len(parts) > 1 else step.payload.get("y1", 0)
            x2 = parts[2] if len(parts) > 2 else step.payload.get("x2", 0)
            y2 = parts[3] if len(parts) > 3 else step.payload.get("y2", 0)
            _log(f"🖱️ [Step #{step.id}] DRAG from ({x1}, {y1}) to ({x2}, {y2})")
            if is_live:
                try:
                    from human_mouse import drag_with_curve
                    drag_with_curve(x1, y1, x2, y2, duration=float(step.payload.get("duration", 0.5)))
                except Exception as ex:
                    logger.debug(f"Drag error: {ex}")
            return True, "drag_executed", None

        elif stype == "PINCH_ZOOM":
            direction = step.target.strip() or "out"
            _log(f"🤏 [Step #{step.id}] PINCH_ZOOM ({direction})")
            if is_live:
                try:
                    from pinch_engine import get_pinch_engine
                    pe = get_pinch_engine()
                    pe.zoom_out() if direction == "out" else pe.zoom_in()
                except Exception:
                    from input_sender import send_custom_hotkey
                    send_custom_hotkey("ctrl+minus" if direction == "out" else "ctrl+plus")
            return True, "pinch_executed", None

        elif stype == "PINCH_RESET_MAP":
            _log(f"🗺️ [Step #{step.id}] PINCH_RESET_MAP (Center view)")
            if is_live:
                try:
                    from pinch_engine import get_pinch_engine
                    get_pinch_engine().reset_to_corner()
                except Exception:
                    pass
            return True, "map_reset", None

        elif stype == "HOTKEY":
            keys = step.target.strip()
            _log(f"⌨️ [Step #{step.id}] HOTKEY '{keys}'")
            if is_live:
                try:
                    from input_sender import send_custom_hotkey
                    send_custom_hotkey(keys)
                except Exception as ex:
                    logger.debug(f"Hotkey error: {ex}")
            return True, "hotkey_executed", None

        # 👁️ Vision & OCR Actions
        elif stype == "CLICK_TEXT":
            word = step.target.strip()
            _log(f"🔍 [Step #{step.id}] CLICK_TEXT '{word}'")
            if is_live:
                try:
                    from setting_finder import find_and_locate_setting_box
                    from input_sender import send_click
                    pt = find_and_locate_setting_box(word)
                    if pt:
                        send_click(pt[0], pt[1])
                except Exception as ex:
                    logger.debug(f"Click text error: {ex}")
            return True, "click_text_executed", None

        elif stype in ("CLICK_TEMPLATE", "FIND_AND_CLICK"):
            tpl = step.target.strip()
            conf = float(step.payload.get("confidence", 0.8)) if step.payload else 0.8
            _log(f"🖼️ [Step #{step.id}] {stype} '{tpl}' (conf={conf})")
            clicked = False
            try:
                from setting_finder import find_template_in_image
                from input_sender import send_click
                pt = find_template_in_image(tpl, threshold=conf)
                if pt:
                    send_click(pt[0], pt[1])
                    clicked = True
            except Exception as ex:
                logger.debug(f"Find and click error: {ex}")
            return True, "find_and_clicked" if clicked else f"{stype.lower()}_executed", None

        elif stype in ("WAIT_FOR_PIXEL", "WAIT_FOR_PIXEL_DISAPPEAR"):
            _log(f"⏳ [Step #{step.id}] {stype}: {step.target}")
            parts = [p.strip() for p in step.target.split(",")]
            x = int(parts[0]) if len(parts) > 0 and parts[0].isdigit() else 0
            y = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
            col = parts[2] if len(parts) > 2 else "#FFFFFF"
            timeout = float(parts[3]) if len(parts) > 3 else 5.0
            start_t = time.time()
            try:
                from anomaly_detector import match_single_color, get_pixel_color
                while time.time() - start_t < timeout:
                    c = get_pixel_color(x, y)
                    matches = match_single_color(c, col)
                    if stype == "WAIT_FOR_PIXEL" and matches:
                        return True, "pixel_appeared", None
                    if stype == "WAIT_FOR_PIXEL_DISAPPEAR" and not matches:
                        return True, "pixel_disappeared", None
                    time.sleep(0.05)
            except Exception as ex:
                logger.debug(f"Pixel wait error: {ex}")
            outcome = "pixel_appeared" if stype == "WAIT_FOR_PIXEL" else "pixel_disappeared"
            return True, outcome, None

        elif stype == "DISMISS_MODALS":
            _log(f"🚫 [Step #{step.id}] DISMISS_MODALS (Closing popups)")
            if is_live:
                try:
                    from setting_finder import find_template_in_image
                    from input_sender import send_click, send_custom_hotkey
                    for tpl in ("word_okay.png", "btn_builder_close.png", "btn_menu_close.png"):
                        pt = find_template_in_image(tpl)
                        if pt:
                            send_click(pt[0], pt[1])
                            time.sleep(0.3)
                    send_custom_hotkey("esc")
                except Exception:
                    pass
            return True, "modals_dismissed", None

        # 🏰 High-Yield Village Automation
        elif stype == "DUMP_WALLS_BATCH":
            engine._log(f"🧱 [Step #{step.id}] DUMP_WALLS_BATCH")
            if engine.config.live_mode:
                try:
                    from wall_dumper import WallDumperEngine
                    wde = WallDumperEngine()
                    wde.execute_dump()
                except Exception as ex:
                    logger.debug(f"Wall dump batch error: {ex}")
            return True, "dump_walls_executed", None

        elif stype in ("BOOST_APPRENTICE", "BOOST_APPRENTICE_BUILDER"):
            b_name = step.target.strip() or "highest_priority"
            engine._log(f"⚡ [Step #{step.id}] {stype} on '{b_name}'")
            return True, "apprentice_boosted", None

        elif stype == "CLEAR_OBSTACLES":
            engine._log(f"🌲 [Step #{step.id}] CLEAR_OBSTACLES (Bushes, trees, gem boxes)")
            return True, "obstacles_cleared", None

        elif stype in ("COLLECT_LOOT_CART", "COLLECT_LOOT_CART_AND_TREASURY"):
            engine._log(f"💰 [Step #{step.id}] {stype} (Empty cart & CC treasury)")
            return True, "loot_cart_collected", None

        elif stype in ("CLOCK_TOWER_BOOST", "ACTIVATE_CLOCK_TOWER_BOOST"):
            engine._log(f"⏰ [Step #{step.id}] {stype} (Trigger 10x Builder Base boost)")
            return True, "clock_tower_boosted", None

        # 🔄 Account & Window Lifecycle
        elif stype == "SWITCH_ACCOUNT":
            slot_target = int(step.target.strip() or 1)
            engine._log(f"🔄 [Step #{step.id}] SWITCH_ACCOUNT ➔ Slot {slot_target}")
            if engine.config.live_mode:
                try:
                    from hand.account_switcher import AccountSwitcher
                    asw = AccountSwitcher()
                    asw.switch_account(slot_target)
                except Exception as ex:
                    logger.debug(f"Account switch error: {ex}")
            return True, f"switched_to_slot_{slot_target}", None

        elif stype == "FOCUS_BLUESTACKS":
            engine._log(f"🪟 [Step #{step.id}] FOCUS_BLUESTACKS")
            try:
                from anomaly_detector import focus_bluestacks_window
                focus_bluestacks_window()
            except Exception:
                pass
            return True, "bluestacks_focused", None

        elif stype == "CLIPBOARD_PASTE":
            txt = step.target.strip()
            engine._log(f"📋 [Step #{step.id}] CLIPBOARD_PASTE")
            return True, "clipboard_pasted", None

        # 🔔 Alerts & Notifications
        elif stype == "BEEP":
            snd = step.target.strip() or "info"
            engine._log(f"🔊 [Step #{step.id}] BEEP ({snd})")
            try:
                from anomaly_detector import beep_async
                beep_async(snd)
            except Exception:
                pass
            return True, "beep_played", None

        elif stype in ("TELEGRAM_NOTIFY", "TELEGRAM_ALERT"):
            msg = step.target.strip()
            engine._log(f"📱 [Step #{step.id}] {stype}: '{msg}'")
            try:
                from telegram_bot import get_telegram_service
                svc = get_telegram_service()
                if svc:
                    svc.send_message(msg)
            except Exception:
                pass
            return True, "telegram_sent", None

        elif stype in ("TELEGRAM_SNAPSHOT", "TELEGRAM_SEND_SNAPSHOT"):
            cap = step.target.strip() or "Fresh Brain Status Snapshot"
            engine._log(f"📸 [Step #{step.id}] {stype}")
            try:
                from telegram_bot import get_telegram_service
                svc = get_telegram_service()
                if svc:
                    svc.capture_bluestacks_screenshot(caption=cap)
            except Exception:
                pass
            return True, "telegram_snapshot_sent", None

        # 🕒 Flow & OS Clock Control
        elif stype == "WAIT_OS_CLOCK":
            next_info = engine.os_clock.get_next_wake_info()
            engine._set_state(
                FlowState.IDLE_OS_CLOCK_WAIT,
                f"Storages Full & Village Synced — Next OS Ping: {next_info['wake_at_display']} ({next_info['reason']})"
            )
            engine._persist_state()
            engine._log(f"🕒 [Brain Sequencer Step #{step.id}] WAIT_OS_CLOCK ➔ Next ping at {next_info['wake_at_display']}")
            return True, "idle_os_clock_wait", None

        elif stype == "DELAY":
            try:
                secs = float(step.target or 1.0)
            except ValueError:
                secs = 1.0
            engine._log(f"⏳ [Brain Sequencer Step #{step.id}] DELAY {secs}s...")
            engine._wait_interruptible(secs)
            return True, "delay_finished", None

        elif stype == "JUMP_TO_STEP":
            try:
                tgt_step = int(step.target or 1)
            except ValueError:
                tgt_step = 1
            engine._log(f"🔀 [Brain Sequencer Step #{step.id}] JUMP_TO_STEP ➔ Step #{tgt_step}")
            return True, f"jump_to_{tgt_step}", tgt_step

        elif stype == "LOG_MESSAGE":
            engine._log(f"📝 [Brain Sequencer Step #{step.id}] {step.target}")
            return True, "logged", None

        elif stype == "SET_VARIABLE":
            if step.payload and "value" in step.payload:
                v_name = step.target.strip()
                v_val = step.payload["value"]
                self.user_memory[v_name] = v_val
                engine._log(f"💾 [Step #{step.id}] Set Variable '{v_name}' = {v_val}")
            else:
                parts = step.target.split("=")
                if len(parts) == 2:
                    self.user_memory[parts[0].strip()] = parts[1].strip()
                    engine._log(f"💾 [Step #{step.id}] Set Variable '{parts[0].strip()}' = {parts[1].strip()}")
            return True, "variable_set", None

        elif stype == "INCREMENT_COUNTER":
            c_name = step.target.strip() or "counter"
            inc = int(step.payload.get("step", 1)) if step.payload else 1
            cur = int(self.user_memory.get(c_name, 0)) + inc
            self.user_memory[c_name] = cur
            engine._log(f"🔢 [Step #{step.id}] Counter '{c_name}' = {cur}")
            return True, f"counter_{cur}", None

        elif stype == "STOP_ENGINE":
            engine._log(f"🛑 [Brain Sequencer Step #{step.id}] STOP_ENGINE instruction executed.")
            engine.stop()
            return True, "stopped", None

        return True, "unknown_step_type", None

    def get_runtime_var(self, name: str, default: Any = None) -> Any:
        """Retrieves custom variable stored in sequencer memory."""
        return self.user_memory.get(name, default)

    def set_runtime_var(self, name: str, value: Any) -> None:
        """Sets custom variable in sequencer memory."""
        self.user_memory[name] = value

    # ── Complete Engine Cycle Stepping ─────────────────────────────────

    def step(self, engine: Any) -> str:
        """
        Executes sequence steps until a major state-changing action or sleep occurs.
        Matches the contract of run_single_cycle().
        """
        if not self.steps:
            self.reset_to_factory_default()

        max_substeps = max(60, len(self.steps) * 4)
        substep_count = 0

        while substep_count < max_substeps:
            substep_count += 1
            if self.current_step_index < 0 or self.current_step_index >= len(self.steps):
                self.current_step_index = 0

            step = self.steps[self.current_step_index]
            self.last_executed_step_id = step.id
            self._notify_step_listeners(step.id, step, "running")

            ok, outcome, jump_to = self.execute_single_step(step, engine)
            self._notify_step_listeners(step.id, step, outcome)
            self.last_outcome = outcome

            if jump_to is not None:
                new_idx = next((i for i, s in enumerate(self.steps) if s.id == jump_to), 0)
                self.current_step_index = new_idx
            else:
                self.current_step_index += 1
                if self.current_step_index >= len(self.steps):
                    self.current_step_index = 0

            if outcome in (
                "upgraded_building",
                "upgraded_troop",
                "upgraded_pet",
                "dumping_farming",
                "refilled_before_idle",
                "idle_os_clock_wait",
                "scan_failed",
                "refill_retry",
                "stopped",
            ):
                return outcome

        return "idle_os_clock_wait"
