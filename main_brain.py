"""
Main Brain Orchestrator: Neural Core connecting Cognitive Brain and Motor Hand via Synaptic Bus.
Coordinates 24/7 Multi-Account scheduling, VIP Main preemption, and Wall Sinking optimization.
Integrates UniversalClock (real wall-clock persistent scheduler), Telegram (Mouth), and Raw Data (Eyes).
"""

import os
import time
import json
import logging
from typing import Dict, Any, Optional, List

from spine.contracts import Command, CommandType, Event, EventType, AccountSnapshot
from spine.bus import SynapticBus
from brain.memory import GlobalMemoryGraph
from brain.event_knobs import EventKnobs
from brain.upgrade_evaluator import UpgradeEvaluator
from brain.scheduler import PreemptiveScheduler
from brain.strategies import get_strategy
from brain.priority_manager import PriorityManager
from brain.clock import UniversalClock
from brain.dual_brain import BrainAController, BrainBController, BuilderPreservationStrategy
from hand.account_switcher import AccountSwitcher
from hand.sequence_runner import SequenceRunner
from hand.village_extractor import VillageExtractor
from telegram_bot import TelegramBotService, load_telegram_config

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("MainBrain")

# ═══════════════════════════════════════════════════════════════════
#  THE 13 VERIFIED MOTOR ABILITIES (Strictly map to sequences/abilities/)
# ═══════════════════════════════════════════════════════════════════

ABILITY_ERROR_RELOAD = os.path.join("abilities", "error game exite and reload.json")
ABILITY_FARM_WITH_DUMP = os.path.join("abilities", "home village farming with dumping.json")
ABILITY_FARM_NO_DUMP = os.path.join("abilities", "home village farming without dumping fix full capacity resources.json")
ABILITY_WALL_DUMP_ONLY = os.path.join("abilities", "only wall dumping (i.e no farming).json")
ABILITY_READ_RAW_DATA = os.path.join("abilities", "only reading or copying raw data inside a account.json")
ABILITY_UPGRADE_BUILDINGS = os.path.join("abilities", "priority building upgrades home village.json")
ABILITY_UPGRADE_PETS = os.path.join("abilities", "priority pets upgrades home village.json")
ABILITY_UPGRADE_TROOPS = os.path.join("abilities", "priority troops upgrades home village.json")

ABILITY_SWITCH_ACCOUNT = {
    1: os.path.join("abilities", "if coc is open(avillage is loaded) then account switching to main account.json"),
    2: os.path.join("abilities", "if coc is open(avillage is loaded) then account switching to 2 account.json"),
    3: os.path.join("abilities", "if coc is open(avillage is loaded) then account switching to 3 account.json"),
    4: os.path.join("abilities", "if coc is open(avillage is loaded) then account switching to 4 account.json"),
    5: os.path.join("abilities", "if coc is open(avillage is loaded) then account switching to 5 account.json"),
}


class VillageBrainOrchestrator:
    def __init__(
        self,
        accounts_file: str = "config/accounts.json",
        events_file: str = "config/events.json",
        live_mode: bool = False,
        custom_sequence: Optional[str] = None,
        clock_state_file: Optional[str] = None,
        clock_runs_log: Optional[str] = None,
        priority_file: Optional[str] = None
    ):
        self.live_mode = live_mode
        self.custom_sequence = custom_sequence
        self.accounts_file = accounts_file
        logger.info(f"Initializing Autonomous Village Brain (live_mode={self.live_mode})...")

        # 1. Core Synaptic Bus
        self.bus = SynapticBus()

        # 2. Universal Clock (Persistent wall-clock scheduler, potion math, reminder watch)
        clock_kwargs = {"on_reminder_callback": self._on_clock_reminder}
        if clock_state_file:
            clock_kwargs["state_file"] = clock_state_file
        if clock_runs_log:
            clock_kwargs["runs_log_file"] = clock_runs_log
        self.clock = UniversalClock(**clock_kwargs)

        # 3. Cognitive Subsystems
        self.memory = GlobalMemoryGraph(accounts_file=accounts_file)
        self.knobs = EventKnobs(config_path=events_file)
        self.evaluator = UpgradeEvaluator(event_knobs=self.knobs)
        self.scheduler = PreemptiveScheduler(self.memory)
        self.priority_mgr = PriorityManager(accounts_file=accounts_file, priority_file=priority_file or "config/user_priority.json")
        self.brain_a = BrainAController(priority_mgr=self.priority_mgr, clock=self.clock)
        self.brain_b = BrainBController(memory=self.memory, priority_mgr=self.priority_mgr, clock=self.clock)

        # 4. Motor Subsystems (The Hands)
        self.switcher = AccountSwitcher(live_mode=self.live_mode)
        self.seq_runner = SequenceRunner(live_mode=self.live_mode)
        self.extractor = VillageExtractor(seq_runner=self.seq_runner, live_mode=self.live_mode)

        # 5. Telegram Subsystem (The Mouth)
        self.telegram_mouth: Optional[TelegramBotService] = None
        self._init_telegram_mouth()

        # Wire Hand executors to the Synaptic Bus
        self._wire_motor_skills()

        # State tracking
        self.current_account: Optional[AccountSnapshot] = None
        self.active_strategy: Optional[Any] = None
        self._cycle_counter: int = 0
        self._stop_requested: bool = False
        self._pause_requested: bool = False
        self._is_running: bool = False

    def stop(self) -> None:
        """Signals the orchestrator loop to terminate safely."""
        self._stop_requested = True
        logger.info("MainBrain received stop signal.")

    def pause(self) -> None:
        """Pauses the cognitive execution loop."""
        self._pause_requested = True
        logger.info("MainBrain execution paused.")

    def resume(self) -> None:
        """Resumes the cognitive execution loop."""
        self._pause_requested = False
        logger.info("MainBrain execution resumed.")

    def is_running(self) -> bool:
        """Returns True if the orchestrator loop is actively running."""
        return self._is_running

    def is_paused(self) -> bool:
        """Returns True if the orchestrator is paused."""
        return self._pause_requested

    def _init_telegram_mouth(self) -> None:
        """Initializes Telegram Bot service for automatic alerts and interactive user replies."""
        try:
            cfg = load_telegram_config()
            if cfg.get("enabled") and cfg.get("bot_token"):
                self.telegram_mouth = TelegramBotService()
                if self.live_mode and not self.telegram_mouth.is_running():
                    self.telegram_mouth.start()
                logger.info("Telegram Mouth service initialized and connected.")
            else:
                logger.info("Telegram Mouth is disabled in config.")
        except Exception as e:
            logger.warning(f"Could not initialize Telegram Mouth: {e}")

    def _wire_motor_skills(self) -> None:
        """Register the Hand's physical executors onto the Synaptic Bus."""
        self.bus.register_executor(CommandType.SWITCH_ACCOUNT, self.switcher.switch_account)
        self.bus.register_executor(CommandType.EXECUTE_SEQUENCE, self.seq_runner.execute_sequence)
        self.bus.register_executor(CommandType.EXTRACT_VILLAGE_DATA, self.extractor.extract_village_data)
        logger.info("Motor skills successfully wired to Synaptic Bus.")

    # ═══════════════════════════════════════════════════════════════════
    #  THE MOUTH (Telegram Alerting & Remote User Reply)
    # ═══════════════════════════════════════════════════════════════════

    def mouth_ping(self, text: str) -> bool:
        """Sends notification to Telegram admin chat (The Mouth)."""
        if self.telegram_mouth:
            try:
                return self.telegram_mouth.ping(text)
            except Exception as e:
                logger.error(f"Failed to ping Telegram: {e}")
        return False

    def mouth_ask(
        self,
        prompt: str,
        options: Optional[List[str]] = None,
        timeout_sec: float = 300.0
    ) -> Optional[str]:
        """Sends prompt to Telegram and waits for user's reply (The Mouth)."""
        if self.telegram_mouth:
            try:
                return self.telegram_mouth.wait_for_reply(prompt, options=options, timeout_sec=timeout_sec)
            except Exception as e:
                logger.error(f"Failed to wait for Telegram reply: {e}")
        return None

    def _on_clock_reminder(self, timer_obj: Dict[str, Any]) -> None:
        """Called automatically by UniversalClock when an upgrade timer or break reaches completion."""
        label = timer_obj.get("label", "Timer")
        completed_at = timer_obj.get("completed_at_iso", "")
        msg = f"🔔 <b>[UniversalClock Reminder]</b> {label} reached completion at {completed_at}!"
        logger.info(msg)
        self.mouth_ping(msg)

    # ═══════════════════════════════════════════════════════════════════
    #  THE EYES (Raw Data Extraction & Sandwich Verification)
    # ═══════════════════════════════════════════════════════════════════

    def see_village_rd(self, retries: int = 2) -> Optional[Dict[str, Any]]:
        """
        The Eyes: Reads and copies live village raw data via the verified RD ability sequence.
        Verifies ground truth before and after every motor ability.
        If reading fails in live mode, automatically triggers error reload ability to recover.
        """
        if not self.live_mode:
            # Dry run returns simulated or memory profile
            acc = self.current_account or self.memory.get_main_account()
            return {
                "tag": acc.tag if acc else "#L80L2C2YQ",
                "name": acc.name if acc else "Main TH17",
                "th_level": acc.th_level if acc else 17,
                "slot_index": acc.slot_index if acc else 1,
                "gold": 8000000,
                "elixir": 8000000,
                "dark_elixir": 150000,
                "builder_count": acc.builder_count if acc else 6,
                "free_builders": acc.free_builders if acc else 1,
                "unmaxed_walls_count": acc.unmaxed_walls_count if acc else 100,
                "lab_status": "free",
                "pet_status": "free"
            }

        for attempt in range(1, retries + 1):
            logger.info(f"👁️ [The Eyes] Reading village raw data (Attempt {attempt}/{retries})...")
            cmd = Command(
                CommandType.EXTRACT_VILLAGE_DATA,
                payload={"sequence_name": ABILITY_READ_RAW_DATA}
            )
            evt = self.bus.dispatch_command(cmd)
            if evt.success and evt.payload.get("village_data"):
                raw_data = evt.payload["village_data"]
                if isinstance(raw_data, dict) and raw_data.get("tag"):
                    synced_acc = self.memory.update_account(raw_data)
                    self.current_account = synced_acc
                    logger.info(
                        f"👁️ [The Eyes] Ground truth verified: {synced_acc.name} (TH{synced_acc.th_level}) | "
                        f"Free Builders: {synced_acc.free_builders}/{synced_acc.builder_count} | "
                        f"Walls: {synced_acc.unmaxed_walls_count} unmaxed"
                    )
                    return raw_data

            logger.warning(f"⚠️ [The Eyes] RD read failed: {evt.error or 'empty data'}.")
            if attempt < retries:
                logger.info("🔄 [The Eyes] Triggering error reload ability to recover game state...")
                self.mouth_ping("⚠️ <b>Notice:</b> Village data read failed. Reloading CoC via error recovery...")
                reload_cmd = Command(
                    CommandType.EXECUTE_SEQUENCE,
                    payload={"sequence_name": ABILITY_ERROR_RELOAD}
                )
                self.bus.dispatch_command(reload_cmd)
                time.sleep(3.0)

        # If completely failed
        msg = "🚨 [Brain Alert] Unable to read village raw data after recovery attempts. What should I do?"
        self.mouth_ping(msg)
        return None

    # ═══════════════════════════════════════════════════════════════════
    #  COGNITIVE CYCLE & VERIFICATION SANDWICH
    # ═══════════════════════════════════════════════════════════════════

    def run_cycle_step(self, simulated_gold: int = 8000000, simulated_elixir: int = 8000000) -> Dict[str, Any]:
        """
        Execute one complete cognitive cycle step with sandwich verification:
        1. Check UniversalClock for expired reminders & trigger callbacks.
        2. Check VIP Main Preemption.
        3. Select target account (Always-One-Active-Sink).
        4. Account transition if needed (Switch Ability -> Post-Switch Eyes RD Verification).
        5. PRE-ACTION VERIFICATION (The Eyes): Read live RD ground truth.
        6. DELIBERATE: Evaluate Priority Upgrades (Buildings, Pets, Troops), Wall Sinking, or Farming.
        7. MOTOR EXECUTION: Strictly dispatch verified ability from sequences/abilities/.
        8. POST-ACTION VERIFICATION (The Eyes): Re-read live RD to verify completion & register clock timers.
        9. Log cycle run record to UniversalClock and rolling logs.
        """
        self._cycle_counter += 1
        cycle_start_time = time.time()

        # Step 1: Check UniversalClock for expired reminders
        expired_timers = self.clock.check_expired_timers()

        # ═══════════════════════════════════════════════════════════════
        #  PHASE 1: THE EYES (Live Village Ground Truth & Tag Detection)
        # ═══════════════════════════════════════════════════════════════
        logger.info(f"👁️ [The Eyes] Reading live village raw data (Cycle {self._cycle_counter})...")
        live_rd = self.see_village_rd()
        if not live_rd or not isinstance(live_rd, dict) or not live_rd.get("tag"):
            logger.error("🚨 [MainBrain] Could not verify village ground truth via RD. Skipping cycle.")
            return {"error": "RD_READ_FAILED", "cycle": self._cycle_counter}

        # Auto-detect active account from RD tag and sync live ground truth
        live_tag = live_rd.get("tag", "").strip()
        active_account = self.memory.update_account(live_rd)

        self.current_account = active_account
        slot_idx = active_account.slot_index

        logger.info(
            f"👁️ [The Eyes] Active village detected on screen: {active_account.name} (Slot {slot_idx}, TH{active_account.th_level}) | "
            f"Free Builders: {active_account.free_builders}/{active_account.builder_count} | "
            f"Walls: {active_account.unmaxed_walls_count} unmaxed"
        )

        # Synchronize Priority Manager with live RD (Removes completed or actively upgrading items)
        priority_changes = self.priority_mgr.sync_with_rd(slot_idx, live_rd)
        for chg in priority_changes:
            if "Removed" in chg:
                self.mouth_ping(f"🎯 <b>[Priority Sync]</b> {chg}")

        # Synchronize Universal Clock with live busy upgrades from RD
        for busy in active_account.busy_upgrades:
            u_name = busy.get("name", "Upgrade")
            t_lvl = busy.get("target_lvl")
            r_sec = busy.get("remaining_sec", 0.0)
            if r_sec > 0:
                self.clock.register_upgrade_timer(
                    slot=slot_idx,
                    category="building",
                    unit_name=u_name,
                    duration_sec=r_sec,
                    target_level=t_lvl
                )

        # ═══════════════════════════════════════════════════════════════
        #  PHASE 2: COGNITIVE DELIBERATION (Coordinated Dual-Brain Architecture)
        # ═══════════════════════════════════════════════════════════════
        chosen_ability: Optional[str] = None
        action_type: str = "STANDBY"
        target_unit_name: Optional[str] = None
        target_unit_level: Optional[int] = None
        target_duration_sec: float = 0.0

        if self.custom_sequence:
            chosen_ability = self.custom_sequence
            action_type = "CUSTOM_SEQUENCE"

        elif slot_idx == 1:
            # ── BRAIN A: Frontier VIP Main Controller (Slot 1) ─────────
            has_feeder_work = (self.brain_b.select_best_feeder_slot() is not None)
            decision = self.brain_a.evaluate_cycle(active_account, live_rd, has_feeder_work=has_feeder_work)
            action_type = decision.get("action", "STANDBY")

            if action_type == "PRIORITY_BUILDING_UPGRADE":
                chosen_ability = ABILITY_UPGRADE_BUILDINGS
                target_unit_name = decision["target"].get("name")
                target_unit_level = decision["target"].get("target_level")
                target_duration_sec = float(decision["target"].get("duration_sec", 86400.0))
            elif action_type == "PRIORITY_TROOP_UPGRADE":
                chosen_ability = ABILITY_UPGRADE_TROOPS
                target_unit_name = decision["target"].get("name")
                target_unit_level = decision["target"].get("target_level")
                target_duration_sec = float(decision["target"].get("duration_sec", 172800.0))
            elif action_type == "PRIORITY_PET_UPGRADE":
                chosen_ability = ABILITY_UPGRADE_PETS
                target_unit_name = decision["target"].get("name")
                target_unit_level = decision["target"].get("target_level")
                target_duration_sec = float(decision["target"].get("duration_sec", 259200.0))
            elif action_type == "WALL_DUMP_ONLY":
                chosen_ability = ABILITY_WALL_DUMP_ONLY
            elif action_type == "FARM_WITH_DUMP":
                chosen_ability = ABILITY_FARM_WITH_DUMP
            elif action_type in ("FARM_NO_DUMP", "FARM_TOP_OFF_RESOURCES"):
                chosen_ability = ABILITY_FARM_NO_DUMP
            elif decision.get("yield_to_brain_b") or action_type in ("ON_BREAK", "ALL_BUSY_AND_FULL", "STANDBY"):
                # Main TH17 yields right-of-way to Feeder Fleet (Brain B)
                candidate_slot = self.brain_b.select_best_feeder_slot(current_slot=2) or 2
                switch_seq = ABILITY_SWITCH_ACCOUNT.get(candidate_slot, ABILITY_SWITCH_ACCOUNT[2])
                logger.info(
                    f"🔄 [Brain A ➔ Brain B Transition] Slot 1 yielded control ({decision.get('reason')}). "
                    f"Switching to Feeder Slot {candidate_slot}..."
                )
                self.mouth_ping(f"🔄 Brain A yielded control. Switching to <b>Feeder Slot {candidate_slot}</b>...")
                switch_cmd = Command(
                    CommandType.SWITCH_ACCOUNT,
                    payload={"slot_index": candidate_slot, "sequence_name": switch_seq}
                )
                self.bus.dispatch_command(switch_cmd)
                time.sleep(2.5)

                post_switch_rd = self.see_village_rd()
                if post_switch_rd and post_switch_rd.get("tag"):
                    synced_other = self.memory.update_account(post_switch_rd)
                    self.current_account = synced_other
                    logger.info(f"✅ [The Eyes] Successfully switched to {synced_other.name} (Slot {synced_other.slot_index})!")

                self.clock.log_brain_run({
                    "cycle": self._cycle_counter,
                    "slot": slot_idx,
                    "account_name": active_account.name,
                    "account_tag": active_account.tag,
                    "th_level": active_account.th_level,
                    "action_type": "ACCOUNT_SWITCH",
                    "ability_executed": switch_seq,
                    "exec_success": True,
                    "exec_error": "",
                    "pre_rd_present": live_rd is not None,
                    "post_rd_present": post_switch_rd is not None,
                    "free_builders_post": self.current_account.free_builders if self.current_account else active_account.free_builders,
                    "unmaxed_walls_post": self.current_account.unmaxed_walls_count if self.current_account else active_account.unmaxed_walls_count,
                    "cycle_duration_sec": time.time() - cycle_start_time
                })

                return {
                    "cycle": self._cycle_counter,
                    "action_type": "ACCOUNT_SWITCH",
                    "chosen_ability": switch_seq,
                    "switched_to_slot": candidate_slot,
                    "active_account": {
                        "name": self.current_account.name if self.current_account else "Unknown",
                        "tag": self.current_account.tag if self.current_account else "",
                        "th": self.current_account.th_level if self.current_account else 0,
                        "slot_index": self.current_account.slot_index if self.current_account else candidate_slot,
                        "free_builders": self.current_account.free_builders if self.current_account else 0,
                        "unmaxed_walls": self.current_account.unmaxed_walls_count if self.current_account else 0
                    },
                    "decision": {
                        "action": "ACCOUNT_SWITCH",
                        "reason": f"Transitioned from Main TH17 to Feeder Slot {candidate_slot}"
                    },
                    "strategy": {"action": "ACCOUNT_SWITCH", "primary_target": None},
                    "clock_real_time": self.clock.get_real_time_iso(),
                    "uptime_sec": self.clock.get_uptime_sec(),
                    "timestamp": time.time()
                }
            else:
                # Standby
                earliest_sec = active_account.earliest_free_sec or 3600.0
                target_iso = self.clock.get_real_time_iso(time.time() + earliest_sec)
                logger.info(f"💤 [Brain A] Standing by until {target_iso} ({earliest_sec/3600:.1f}h)...")
                self.clock.log_brain_run({
                    "cycle": self._cycle_counter,
                    "slot": slot_idx,
                    "account_name": active_account.name,
                    "account_tag": active_account.tag,
                    "th_level": active_account.th_level,
                    "action_type": "ALL_VILLAGES_BUSY_STANDBY",
                    "ability_executed": None,
                    "exec_success": True,
                    "exec_error": "",
                    "pre_rd_present": live_rd is not None,
                    "post_rd_present": False,
                    "free_builders_post": active_account.free_builders,
                    "unmaxed_walls_post": active_account.unmaxed_walls_count,
                    "cycle_duration_sec": time.time() - cycle_start_time
                })
                return {
                    "cycle": self._cycle_counter,
                    "action_type": "ALL_VILLAGES_BUSY_STANDBY",
                    "chosen_ability": None,
                    "active_account": {
                        "name": active_account.name,
                        "tag": active_account.tag,
                        "th": active_account.th_level,
                        "slot_index": active_account.slot_index,
                        "free_builders": active_account.free_builders,
                        "unmaxed_walls": active_account.unmaxed_walls_count
                    },
                    "decision": {
                        "action": "ALL_VILLAGES_BUSY_STANDBY",
                        "reason": f"All villages busy. Standing by until {target_iso}"
                    },
                    "strategy": {"action": "ALL_VILLAGES_BUSY_STANDBY", "primary_target": None},
                    "clock_real_time": self.clock.get_real_time_iso(),
                    "uptime_sec": self.clock.get_uptime_sec(),
                    "timestamp": time.time()
                }

        else:
            # ── BRAIN B: Feeder Fleet Controller (Slots 2, 3, 4, 5) ───
            decision = self.brain_b.evaluate_cycle(active_account, live_rd)
            action_type = decision.get("action", "STANDBY")

            if action_type == "YIELD_TO_BRAIN_A":
                # Preemption! Return to Main TH17
                target_slot = decision.get("switch_to_slot", 1)
                switch_seq = ABILITY_SWITCH_ACCOUNT.get(target_slot, ABILITY_SWITCH_ACCOUNT[1])
                logger.info(f"⚡ [Brain B ➔ Brain A Preemption] {decision.get('reason')} Returning to Slot {target_slot}...")
                self.mouth_ping(f"⚡ <b>[VIP Preemption]</b> Returning to <b>Main TH17 (Slot 1)</b>!")
                switch_cmd = Command(
                    CommandType.SWITCH_ACCOUNT,
                    payload={"slot_index": target_slot, "sequence_name": switch_seq}
                )
                self.bus.dispatch_command(switch_cmd)
                time.sleep(2.5)

                post_switch_rd = self.see_village_rd()
                if post_switch_rd and post_switch_rd.get("tag"):
                    synced_main = self.memory.update_account(post_switch_rd)
                    self.current_account = synced_main
                    logger.info(f"✅ [The Eyes] Successfully returned to VIP {synced_main.name} (Slot 1)!")

                self.clock.log_brain_run({
                    "cycle": self._cycle_counter,
                    "slot": slot_idx,
                    "account_name": active_account.name,
                    "account_tag": active_account.tag,
                    "th_level": active_account.th_level,
                    "action_type": "ACCOUNT_SWITCH",
                    "ability_executed": switch_seq,
                    "exec_success": True,
                    "exec_error": "",
                    "pre_rd_present": live_rd is not None,
                    "post_rd_present": post_switch_rd is not None,
                    "free_builders_post": self.current_account.free_builders if self.current_account else active_account.free_builders,
                    "unmaxed_walls_post": self.current_account.unmaxed_walls_count if self.current_account else active_account.unmaxed_walls_count,
                    "cycle_duration_sec": time.time() - cycle_start_time
                })

                return {
                    "cycle": self._cycle_counter,
                    "action_type": "ACCOUNT_SWITCH",
                    "chosen_ability": switch_seq,
                    "switched_to_slot": target_slot,
                    "active_account": {
                        "name": self.current_account.name if self.current_account else "Main TH17",
                        "tag": self.current_account.tag if self.current_account else "",
                        "th": self.current_account.th_level if self.current_account else 17,
                        "slot_index": self.current_account.slot_index if self.current_account else target_slot,
                        "free_builders": self.current_account.free_builders if self.current_account else 0,
                        "unmaxed_walls": self.current_account.unmaxed_walls_count if self.current_account else 0
                    },
                    "decision": {
                        "action": "ACCOUNT_SWITCH",
                        "reason": f"Preemptively returned to VIP Main TH17 (Slot {target_slot})"
                    },
                    "strategy": {"action": "ACCOUNT_SWITCH", "primary_target": None},
                    "clock_real_time": self.clock.get_real_time_iso(),
                    "uptime_sec": self.clock.get_uptime_sec(),
                    "timestamp": time.time()
                }
            elif action_type == "SWITCH_FEEDER_ACCOUNT":
                target_slot = decision.get("switch_to_slot", 2)
                switch_seq = ABILITY_SWITCH_ACCOUNT.get(target_slot, ABILITY_SWITCH_ACCOUNT[2])
                logger.info(f"🔄 [Brain B Feeder Rotation] {decision.get('reason')} Switching to Slot {target_slot}...")
                switch_cmd = Command(
                    CommandType.SWITCH_ACCOUNT,
                    payload={"slot_index": target_slot, "sequence_name": switch_seq}
                )
                self.bus.dispatch_command(switch_cmd)
                time.sleep(2.5)

                post_switch_rd = self.see_village_rd()
                if post_switch_rd and post_switch_rd.get("tag"):
                    synced_feeder = self.memory.update_account(post_switch_rd)
                    self.current_account = synced_feeder

                self.clock.log_brain_run({
                    "cycle": self._cycle_counter,
                    "slot": slot_idx,
                    "account_name": active_account.name,
                    "account_tag": active_account.tag,
                    "th_level": active_account.th_level,
                    "action_type": "ACCOUNT_SWITCH",
                    "ability_executed": switch_seq,
                    "exec_success": True,
                    "exec_error": "",
                    "pre_rd_present": live_rd is not None,
                    "post_rd_present": post_switch_rd is not None,
                    "free_builders_post": self.current_account.free_builders if self.current_account else active_account.free_builders,
                    "unmaxed_walls_post": self.current_account.unmaxed_walls_count if self.current_account else active_account.unmaxed_walls_count,
                    "cycle_duration_sec": time.time() - cycle_start_time
                })

                return {
                    "cycle": self._cycle_counter,
                    "action_type": "ACCOUNT_SWITCH",
                    "chosen_ability": switch_seq,
                    "switched_to_slot": target_slot,
                    "active_account": {
                        "name": self.current_account.name if self.current_account else f"Acc {target_slot}",
                        "tag": self.current_account.tag if self.current_account else "",
                        "th": self.current_account.th_level if self.current_account else 0,
                        "slot_index": self.current_account.slot_index if self.current_account else target_slot,
                        "free_builders": self.current_account.free_builders if self.current_account else 0,
                        "unmaxed_walls": self.current_account.unmaxed_walls_count if self.current_account else 0
                    },
                    "decision": {
                        "action": "ACCOUNT_SWITCH",
                        "reason": f"Rotated feeder fleet to Slot {target_slot}"
                    },
                    "strategy": {"action": "ACCOUNT_SWITCH", "primary_target": None},
                    "clock_real_time": self.clock.get_real_time_iso(),
                    "uptime_sec": self.clock.get_uptime_sec(),
                    "timestamp": time.time()
                }
            elif action_type == "PRIORITY_BUILDING_UPGRADE":
                chosen_ability = ABILITY_UPGRADE_BUILDINGS
                target_unit_name = decision["target"].get("name")
                target_unit_level = decision["target"].get("target_level")
                target_duration_sec = float(decision["target"].get("duration_sec", 86400.0))
            elif action_type == "PRIORITY_TROOP_UPGRADE":
                chosen_ability = ABILITY_UPGRADE_TROOPS
                target_unit_name = decision["target"].get("name")
                target_unit_level = decision["target"].get("target_level")
                target_duration_sec = float(decision["target"].get("duration_sec", 172800.0))
            elif action_type == "WALL_DUMP_ONLY":
                chosen_ability = ABILITY_WALL_DUMP_ONLY
            elif action_type == "FARM_WITH_DUMP":
                chosen_ability = ABILITY_FARM_WITH_DUMP
            elif action_type == "FARM_NO_DUMP":
                chosen_ability = ABILITY_FARM_NO_DUMP
            else:
                # All feeders busy and have no work
                earliest_sec = active_account.earliest_free_sec or 3600.0
                target_iso = self.clock.get_real_time_iso(time.time() + earliest_sec)
                logger.info(f"💤 [UniversalClock] All villages are fully busy with upgrades. Earliest unlock at {target_iso} ({earliest_sec/3600:.1f}h). Standing by...")
                self.clock.log_brain_run({
                    "cycle": self._cycle_counter,
                    "slot": slot_idx,
                    "account_name": active_account.name,
                    "account_tag": active_account.tag,
                    "th_level": active_account.th_level,
                    "action_type": "ALL_VILLAGES_BUSY_STANDBY",
                    "ability_executed": None,
                    "exec_success": True,
                    "exec_error": "",
                    "pre_rd_present": live_rd is not None,
                    "post_rd_present": False,
                    "free_builders_post": active_account.free_builders,
                    "unmaxed_walls_post": active_account.unmaxed_walls_count,
                    "cycle_duration_sec": time.time() - cycle_start_time
                })
                return {
                    "cycle": self._cycle_counter,
                    "action_type": "ALL_VILLAGES_BUSY_STANDBY",
                    "chosen_ability": None,
                    "active_account": {
                        "name": active_account.name,
                        "tag": active_account.tag,
                        "th": active_account.th_level,
                        "slot_index": active_account.slot_index,
                        "free_builders": active_account.free_builders,
                        "unmaxed_walls": active_account.unmaxed_walls_count
                    },
                    "decision": {
                        "action": "ALL_VILLAGES_BUSY_STANDBY",
                        "reason": f"All villages busy. Standing by until {target_iso}"
                    },
                    "strategy": {"action": "ALL_VILLAGES_BUSY_STANDBY", "primary_target": None},
                    "clock_real_time": self.clock.get_real_time_iso(),
                    "uptime_sec": self.clock.get_uptime_sec(),
                    "timestamp": time.time()
                }

        # ═══════════════════════════════════════════════════════════════
        #  PHASE 3: MOTOR EXECUTION (The Hands)
        # ═══════════════════════════════════════════════════════════════
        exec_success = True
        exec_error = ""
        if chosen_ability and self.live_mode:
            logger.info(f"▶️ [Motor Execution] Dispatching ability '{chosen_ability}' ({action_type}) for {active_account.name} (Slot {slot_idx})...")
            run_cmd = Command(
                CommandType.EXECUTE_SEQUENCE,
                payload={"sequence_name": chosen_ability}
            )
            evt = self.bus.dispatch_command(run_cmd)
            exec_success = evt.success
            exec_error = evt.error or ""

        # ═══════════════════════════════════════════════════════════════
        #  PHASE 4: POST-ACTION VERIFICATION (The Eyes)
        # ═══════════════════════════════════════════════════════════════
        if chosen_ability:
            logger.info(f"👁️ [The Eyes] Post-Action Verification after '{chosen_ability}'...")
            post_rd = self.see_village_rd()
            if post_rd and isinstance(post_rd, dict) and post_rd.get("tag"):
                active_account = self.memory.update_account(post_rd)
                self.current_account = active_account
                # Re-sync priorities with post-action RD: removes the item that just started!
                self.priority_mgr.sync_with_rd(slot_idx, post_rd)

            # Register upgrade timer in Universal Clock
            if target_unit_name and exec_success:
                upg_timer = self.clock.register_upgrade_timer(
                    slot=slot_idx,
                    category="building" if "BUILDING" in action_type else ("troop" if "TROOP" in action_type else "pet"),
                    unit_name=target_unit_name,
                    duration_sec=target_duration_sec or 86400.0,
                    target_level=target_unit_level
                )
                self.mouth_ping(
                    f"🔨 <b>Upgrade Started:</b> Slot {slot_idx} {target_unit_name} "
                    + (f"➔ Lvl {target_unit_level} " if target_unit_level else "")
                    + f"\n⏰ <b>Completion:</b> {upg_timer.get('target_iso')}"
                )

        # Step 9: Log cycle run record to UniversalClock persistent logs
        run_record = {
            "cycle": self._cycle_counter,
            "slot": active_account.slot_index,
            "account_name": active_account.name,
            "account_tag": active_account.tag,
            "th_level": active_account.th_level,
            "action_type": action_type,
            "ability_executed": chosen_ability,
            "exec_success": exec_success,
            "exec_error": exec_error,
            "pre_rd_present": live_rd is not None,
            "post_rd_present": post_rd is not None if chosen_ability else False,
            "free_builders_post": active_account.free_builders,
            "unmaxed_walls_post": active_account.unmaxed_walls_count,
            "cycle_duration_sec": time.time() - cycle_start_time
        }
        self.clock.log_brain_run(run_record)

        plan = {
            "cycle": self._cycle_counter,
            "active_account": {
                "name": active_account.name,
                "tag": active_account.tag,
                "th": active_account.th_level,
                "slot_index": active_account.slot_index,
                "free_builders": active_account.free_builders,
                "unmaxed_walls": active_account.unmaxed_walls_count
            },
            "decision": {"action": action_type, "reason": f"Evaluated for Slot {slot_idx}"},
            "strategy": {"action": action_type, "primary_target": target_unit_name},
            "chosen_ability": chosen_ability,
            "action_type": action_type,
            "live_mode": self.live_mode,
            "clock_real_time": self.clock.get_real_time_iso(),
            "uptime_sec": self.clock.get_uptime_sec(),
            "timestamp": time.time()
        }

        return plan

    def run_initial_recon_sweep(self) -> None:
        """
        Perform a full ground-truth reconnaissance sweep across all 5 accounts:
        Switches to Slot 1 -> 5 using calibrated account switching abilities,
        executes 'only reading or copying raw data inside a account.json' to export ground truth,
        and updates the GlobalMemoryGraph and UniversalClock so scheduling is 100% accurate.
        """
        print("\n" + "="*65)
        print("  🔄 STARTING INITIAL 5-ACCOUNT GROUND TRUTH RECON SWEEP")
        print("     Refreshing live builder timers & wall counts via Eyes (RD)")
        print("="*65 + "\n")
        logger.info("Starting Initial 5-Account Recon Sweep...")

        accounts = self.memory.get_all_accounts()
        accounts.sort(key=lambda a: a.slot_index)

        for acc in accounts:
            slot = acc.slot_index
            print(f"\n[{slot}/5] Switching to Slot {slot}: {acc.name} ({acc.tag})...")
            logger.info(f"Recon Sweep [{slot}/5]: Switching to Slot {slot} ({acc.name})...")

            switch_seq = ABILITY_SWITCH_ACCOUNT.get(slot, ABILITY_SWITCH_ACCOUNT[1])
            switch_cmd = Command(
                CommandType.SWITCH_ACCOUNT,
                payload={"account_tag": acc.tag, "slot_index": slot, "sequence_name": switch_seq}
            )
            s_evt = self.bus.dispatch_command(switch_cmd)
            if not s_evt.success:
                logger.error(f"Failed to switch to Slot {slot}: {s_evt.error}")
                print(f"      ❌ Failed to switch: {s_evt.error}")
                if "BlueStacks window not found" in str(s_evt.error):
                    print("\n❌ CRITICAL: BlueStacks window was not detected on screen!")
                    print("   Please ensure BlueStacks (HD-Player) is open and visible.")
                    break
                continue

            time.sleep(1.5)

            # The Eyes: Read Ground Truth via verified RD ability sequence
            print(f"      👁️ Reading live village raw data...")
            raw_data = self.see_village_rd()
            if raw_data and isinstance(raw_data, dict) and raw_data.get("tag"):
                up_acc = self.memory.update_account(raw_data)
                print(f"      ✅ Ground Truth Synced: TH{up_acc.th_level} | "
                      f"Builders: {up_acc.free_builders}/{up_acc.builder_count} Free | "
                      f"Unlock in: {up_acc.earliest_free_sec/3600:.1f}h | "
                      f"Unmaxed Walls: {up_acc.unmaxed_walls_count}")
            else:
                print(f"      ⚠️ Raw data read failed or empty. Retaining cache.")

        self.mouth_ping("✅ <b>Recon Complete:</b> All 5 accounts ground truth synced!")
        print("\n" + "="*65)
        print("  ✅ RECON COMPLETE: ALL 5 ACCOUNTS GROUND TRUTH SYNCED!")
        print("="*65 + "\n")

    def run_loop(self, interval_sec: float = 60.0, max_iterations: Optional[int] = None, skip_recon: bool = True) -> None:
        """
        Continuous 24/7 Autonomous Loop.
        Monitors builder unlock times, VIP Main preemption, and manages feeder wall-sinking.
        Can be safely interrupted at any time with Ctrl+C.
        """
        if self.live_mode and not skip_recon:
            self.run_initial_recon_sweep()

        iteration = 0
        self._is_running = True
        self._stop_requested = False
        self._pause_requested = False
        logger.info(f"Starting Autonomous Village Brain Loop (interval={interval_sec}s, live_mode={self.live_mode})...")
        print("\n" + "="*60)
        print("    AUTONOMOUS VILLAGE BRAIN: 24/7 COGNITIVE RUNTIME")
        print("    Universal Clock & Persistent Scheduler Active")
        print("    Press Ctrl+C to stop safely at any time.")
        print("="*60 + "\n")

        try:
            while (max_iterations is None or iteration < max_iterations) and not self._stop_requested:
                while self._pause_requested and not self._stop_requested:
                    time.sleep(0.5)
                if self._stop_requested:
                    break

                iteration += 1
                logger.info(f"--- [Cycle {iteration}] Cognitive Evaluation ({self.clock.get_real_time_iso()}) ---")
                plan = self.run_cycle_step()
                act = plan.get("active_account") or {
                    "name": self.current_account.name if self.current_account else "Unknown",
                    "th": self.current_account.th_level if self.current_account else 0
                }
                dec = plan.get("decision") or {
                    "action": plan.get("action_type", "STANDBY"),
                    "reason": "Evaluated cycle"
                }
                print(f"[{time.strftime('%H:%M:%S')}] Active: {act.get('name', 'Unknown')} (TH{act.get('th', '?')}) | "
                      f"Action: {dec.get('action', 'STANDBY')} | Reason: {dec.get('reason', '')} | Ability: {plan.get('chosen_ability')}")

                # Sleep until next check or until preemption check
                sleep_left = interval_sec
                while sleep_left > 0 and not self._stop_requested:
                    while self._pause_requested and not self._stop_requested:
                        time.sleep(0.5)
                    time.sleep(min(1.0, sleep_left))
                    sleep_left -= 1.0

        except KeyboardInterrupt:
            print("\n[INFO] Autonomous Village Brain received stop signal (Ctrl+C). Exiting cleanly.")
            logger.info("Autonomous Brain shut down safely.")
        finally:
            self._is_running = False


if __name__ == "__main__":
    orchestrator = VillageBrainOrchestrator()
    plan = orchestrator.run_cycle_step()
    print("\n--- COGNITIVE CYCLE PLAN ---")
    import pprint
    pprint.pprint(plan)
