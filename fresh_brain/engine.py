"""
fresh_brain/engine.py — Brand-New 24/7 Single-Account Autonomous Village Brain
==============================================================================
Orchestrates:
- Raw Village Data Collection (via sequences/abilities/)
- Independent Computer OS Real-Time Clock (never start-relative)
- Single-Account Builder Management with optional "Keep 1 Free Builder" toggle
- Always-Full-Resources policy (no-dumping refill after upgrades & before idle)
- Dumping Farming via On-Demand button, Toggle, or Real OS Clock Schedule
- Complete Flow Map routing across every calibrated ability
"""

import os
import queue
import threading
import time
import logging
from collections import deque
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional, Callable, Tuple

from fresh_brain.config import FreshBrainConfig, ConfigStore, DumpingScheduleItem
from fresh_brain.os_clock import IndependentOSClock
from fresh_brain.raw_collector import RawVillageCollector
from fresh_brain.flow_map import AbilitiesFlowMap, FlowState

logger = logging.getLogger("FreshBrain.Engine")


class FreshBrainEngine:
    """
    24/7 Single-Account Autonomous Brain powered by an Independent Computer OS Clock
    and a deterministic Abilities Flow Map.
    """

    def __init__(
        self,
        config_store: Optional[ConfigStore] = None,
        flow_map: Optional[AbilitiesFlowMap] = None,
        collector: Optional[RawVillageCollector] = None,
        os_clock: Optional[IndependentOSClock] = None,
        time_provider: Optional[Callable[[], datetime]] = None,
        live_mode: Optional[bool] = None,
    ):
        self.store = config_store or ConfigStore()
        self.config: FreshBrainConfig = self.store.load_config()
        if live_mode is not None:
            self.config.live_mode = bool(live_mode)

        self._time_provider = time_provider or datetime.now
        self._state_lock = threading.RLock()
        self._logs: deque = deque(maxlen=400)
        self._log_callbacks: List[Callable[[str], None]] = []

        # Core Subsystems
        self.flow_map = flow_map or AbilitiesFlowMap(
            live_mode=self.config.live_mode,
            custom_mappings=self.config.ability_sequences,
        )
        self.flow_map.set_all_custom_mappings(self.config.ability_sequences)
        self.flow_map.set_live_mode(self.config.live_mode)

        self.collector = collector or RawVillageCollector(
            flow_map=self.flow_map,
            live_mode=self.config.live_mode,
        )
        self.collector.live_mode = self.config.live_mode

        self.os_clock = os_clock or IndependentOSClock(
            time_provider=self._time_provider,
            on_ping_due=self._on_os_clock_ping,
            completion_buffer_sec=self.config.completion_buffer_sec,
            ping_interval_minutes=self.config.ping_interval_minutes,
        )
        self.os_clock.set_schedules(self.config.get_schedule_items())

        # Runtime State
        self.current_state: FlowState = FlowState.STOPPED
        self.status_message: str = "Ready — Press Start to run 24/7"
        self.latest_snapshot: Optional[Dict[str, Any]] = None
        self.resources_confirmed_full: bool = False
        self._was_dumping_active: bool = False
        self.cycles_completed: int = 0

        # Cooldowns (anchored to real OS datetime, NOT monotonic)
        self._cooldown_until: Dict[str, datetime] = {}
        self._refill_attempted_for_upgrade: Dict[str, bool] = {}

        # On-demand command queue from UI / CLI
        self._command_queue: "queue.Queue[Dict[str, Any]]" = queue.Queue()

        # Thread control
        self._running = False
        self._paused = False
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        # Restore persisted village snapshot & OS timers (if any)
        self._restore_persisted_state()

        # Brain Sequencer (User-Configurable Visual Autonomous Decision Engine)
        from fresh_brain.brain_sequencer import BrainSequencer
        seq_path = getattr(self.config, "master_sequence_path", os.path.join("config", "master_brain_sequence.json"))
        self.brain_sequencer = BrainSequencer(sequence_file=seq_path, engine=self)

    # ── Logging & Observability ────────────────────────────────────────

    def add_log_listener(self, callback: Callable[[str], None]):
        self._log_callbacks.append(callback)

    def _log(self, msg: str):
        ts = self._time_provider().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        with self._state_lock:
            self._logs.append(line)
        logger.info(msg)
        for cb in list(self._log_callbacks):
            try:
                cb(line)
            except Exception:
                pass

    def get_recent_logs(self, limit: int = 120) -> List[str]:
        with self._state_lock:
            return list(self._logs)[-limit:]

    def _set_state(self, state: FlowState, message: str):
        with self._state_lock:
            self.current_state = state
            self.flow_map.current_state = state
            self.status_message = message

    # ── Persistence ────────────────────────────────────────────────────

    def _restore_persisted_state(self):
        saved = self.store.load_state()
        if not saved:
            return
        snap = saved.get("latest_snapshot")
        if isinstance(snap, dict):
            self.latest_snapshot = snap
        clock_data = saved.get("os_clock", {})
        if isinstance(clock_data, dict):
            self.os_clock.load_persisted_timers(
                clock_data.get("timers", {}),
                clock_data.get("last_scan_iso"),
            )
        self.resources_confirmed_full = bool(saved.get("resources_confirmed_full", False))

    def _persist_state(self):
        try:
            self.store.save_state({
                "updated_at_iso": self._time_provider().isoformat(),
                "current_state": self.current_state.value,
                "resources_confirmed_full": self.resources_confirmed_full,
                "latest_snapshot": self.latest_snapshot,
                "os_clock": self.os_clock.export_timers(),
            })
        except Exception as ex:
            logger.debug(f"Persist state warning: {ex}")

    def _find_slot_by_tag(self, tag: str) -> Optional[int]:
        if not tag or tag == "Unknown":
            return None
        accounts_file = "config/accounts.json"
        if os.path.isfile(accounts_file):
            try:
                with open(accounts_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                accs = data.get("accounts", [])
                for idx, acc in enumerate(accs):
                    if acc.get("tag", "").strip() == tag.strip():
                        return idx + 1
            except Exception:
                pass
        pri_file = "config/user_priority.json"
        if os.path.isfile(pri_file):
            try:
                with open(pri_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                for slot_str, info in data.get("accounts", {}).items():
                    if info.get("tag", "").strip() == tag.strip():
                        return int(slot_str)
            except Exception:
                pass
        return None

    def _sync_active_account_slot(self, slot: int, snap: Dict[str, Any]):
        try:
            acc_data = {
                "slot": slot,
                "active_slot": slot,
                "slot_index": slot,
                "name": f"Slot {slot}",
                "tag": snap.get("tag", ""),
                "th": snap.get("th_level", 1),
            }
            if os.path.isfile("config/accounts.json"):
                with open("config/accounts.json", "r", encoding="utf-8") as f:
                    accs = json.load(f).get("accounts", [])
                    if 0 <= slot - 1 < len(accs):
                        acc_data["name"] = accs[slot - 1].get("name", acc_data["name"])
            with open("config/active_account.json", "w", encoding="utf-8") as f:
                json.dump(acc_data, f, indent=2)
        except Exception as ex:
            logger.debug(f"Failed to sync active account slot: {ex}")

    def _on_snapshot_received(self, snap: Dict[str, Any]):
        """Central handler called whenever fresh raw village data is parsed."""
        with self._state_lock:
            self.latest_snapshot = snap
        self.os_clock.sync_from_village_snapshot(snap)

        tag = snap.get("tag", "")
        slot_idx = self._find_slot_by_tag(tag)
        if slot_idx:
            self.config.active_account_slot = slot_idx
            self._sync_active_account_slot(slot_idx, snap)

        try:
            from brain.priority_manager import PriorityManager
            pm = PriorityManager()
            target_slot = slot_idx or self.config.active_account_slot or 1
            removed = pm.clean_maxed_priorities(str(target_slot), snap)
            for r_msg in removed:
                self._log(f"🧹 [Auto-Clean Priority] {r_msg}")
        except Exception as ex:
            logger.debug(f"Priority clean error: {ex}")

        self._persist_state()

    def save_config(self):
        self.os_clock.set_schedules(self.config.get_schedule_items())
        self.os_clock.completion_buffer_sec = self.config.completion_buffer_sec
        self.os_clock.ping_interval_minutes = self.config.ping_interval_minutes
        self.flow_map.set_live_mode(self.config.live_mode)
        self.flow_map.set_all_custom_mappings(self.config.ability_sequences)
        self.collector.live_mode = self.config.live_mode
        self.store.save_config(self.config)
        self._wake_event.set()

    # ── Live Configuration Toggles & Schedule API (for UI) ─────────────

    def set_keep_free_builder(self, enabled: bool):
        self.config.keep_free_builder = bool(enabled)
        self.save_config()
        mode_txt = "ON (1 builder reserved IDLE / not working)" if enabled else "OFF (All builders work 24/7)"
        self._log(f"🛡️ Keep 1 Free Builder Toggle ➔ {mode_txt}")

    def set_dumping_farming_toggle(self, enabled: bool):
        was_on = self.config.dumping_farming_toggle
        self.config.dumping_farming_toggle = bool(enabled)
        if was_on and not enabled:
            # User turned off dumping — ensure storages get refilled to full!
            self.resources_confirmed_full = False
        self.save_config()
        self._log(f"🧱 Dumping Farming Toggle ➔ {'ON (Active)' if enabled else 'OFF'}")

    def set_always_refill(self, enabled: bool):
        self.config.always_refill_after_upgrade = bool(enabled)
        self.config.always_refill_before_idle = bool(enabled)
        self.save_config()
        self._log(f"💰 Always-Full-Resources Refill (No Dumping) ➔ {'ON' if enabled else 'OFF'}")

    def set_live_mode(self, live: bool):
        self.config.live_mode = bool(live)
        self.save_config()
        self._log(f"🎮 Execution Mode ➔ {'LIVE BlueStacks' if live else 'DRY-RUN Simulation'}")

    def add_dumping_schedule(
        self,
        start: str,
        end: str,
        label: str = "Scheduled Dump",
        days: Optional[List[str]] = None,
        enabled: bool = True,
    ) -> DumpingScheduleItem:
        item = self.config.add_schedule(start=start, end=end, label=label, days=days, enabled=enabled)
        self.save_config()
        self._log(f"⏰ Added OS Clock Dumping Schedule: '{item.label}' ({item.start} - {item.end}, {','.join(item.days)})")
        return item

    def remove_dumping_schedule(self, schedule_id: str) -> bool:
        removed = self.config.remove_schedule(schedule_id)
        if removed:
            self.save_config()
            self._log(f"🗑️ Removed Dumping Schedule '{schedule_id}'")
        return removed

    def toggle_dumping_schedule(self, schedule_id: str, enabled: bool) -> bool:
        updated = self.config.set_schedule_enabled(schedule_id, enabled)
        if updated:
            self.save_config()
            self._log(f"⏰ Schedule '{schedule_id}' ➔ {'ENABLED' if enabled else 'DISABLED'}")
        return updated

    # ── Custom Ability Sequence Mapping API (for UI & CLI) ─────────────

    def set_ability_sequence(self, ability_id: str, seq_path: Optional[str]):
        """Sets a custom sequence file for an ability, saves config, and syncs flow map."""
        self.config.set_ability_sequence(ability_id, seq_path)
        self.flow_map.set_custom_mapping(ability_id, seq_path)
        self.save_config()
        if seq_path:
            self._log(f"⚙️ [Ability Config] Remapped '{ability_id}' ➔ '{seq_path}'")
        else:
            self._log(f"⚙️ [Ability Config] Reverted '{ability_id}' to default sequence.")

    def reset_ability_sequence(self, ability_id: str):
        """Reverts an ability's sequence back to its default calibrated file."""
        self.set_ability_sequence(ability_id, None)

    def reset_all_ability_sequences(self):
        """Reverts all abilities back to their default calibrated sequences."""
        self.config.reset_ability_sequences()
        self.flow_map.set_all_custom_mappings({})
        self.save_config()
        self._log("⚙️ [Ability Config] All abilities reverted to default sequences.")

    def get_available_sequence_files(self) -> List[str]:
        """Discovers all .json sequence files under sequences/ for the UI dropdown."""
        seqs_dir = getattr(self.flow_map, "sequences_dir", "sequences")
        found = []
        if os.path.isdir(seqs_dir):
            for root, _, files in os.walk(seqs_dir):
                for f in files:
                    if f.lower().endswith(".json"):
                        full = os.path.join(root, f)
                        rel = os.path.relpath(full, seqs_dir).replace("\\", "/")
                        found.append(rel)
        return sorted(found, key=lambda s: s.lower())

    # ── On-Demand Triggers (From UI or CLI) ────────────────────────────

    def enqueue_command(self, action: str, **kwargs):
        """Queues an immediate on-demand action and wakes the brain."""
        self._command_queue.put({"action": action, **kwargs})
        self._wake_event.set()
        self._log(f"⚡ On-Demand Request Queued: {action}")
        if not self._running:
            # If 24/7 loop is stopped/paused, execute this on-demand action in a dedicated worker thread
            threading.Thread(
                target=self._execute_single_command_standalone,
                args=(action,),
                kwargs=kwargs,
                daemon=True,
            ).start()

    def _execute_single_command_standalone(self, action: str, **kwargs):
        """Executes a single on-demand action while the 24/7 engine loop is stopped or paused."""
        try:
            self._log(f"⚡ [Standalone Action] Starting '{action}'...")
            if action == "collect_raw_data":
                self._step_collect_raw_data(allow_recovery=False)
            elif action == "refill_resources":
                self._step_refill_resources(reason="On-Demand Refill (Standalone)")
            elif action == "dumping_farming":
                self._step_dumping_farming(reason="On-Demand (Standalone)")
                if self.config.always_refill_before_idle:
                    self._step_refill_resources(reason="Refill after Standalone Dumping")
                self._step_collect_raw_data(allow_recovery=False)
            elif action == "wall_dump_only":
                self._set_state(FlowState.WALL_DUMP_ONLY, "Running Wall Dump Only (Standalone)...")
                self.flow_map.run_ability("wall_dump_only")
                if self.config.always_refill_before_idle:
                    self._step_refill_resources(reason="Refill after Wall Dump")
                self._step_collect_raw_data(allow_recovery=False)
            elif action in ("upgrade_building", "upgrade_troop", "upgrade_pet"):
                kind = action.replace("upgrade_", "")
                self._step_upgrade(kind)
            elif action in ("bb_farm_fill", "bb_farm_full"):
                st = FlowState.BB_FARM_FILL if action == "bb_farm_fill" else FlowState.BB_FARM_FULL
                self._set_state(st, f"Running Builder Base ability ({action})...")
                self.flow_map.run_ability(action)
            elif action == "recovery_reload":
                self._set_state(FlowState.RECOVERY, "Running Manual Game Exit & Reload...")
                self.flow_map.run_ability("recovery_reload")
                self._step_collect_raw_data(allow_recovery=False)
            self._set_state(FlowState.STOPPED if not self._running else FlowState.IDLE_OS_CLOCK_WAIT, "Standalone action completed.")
        except Exception as ex:
            self._log(f"❌ Standalone action '{action}' error: {ex}")
            logger.exception("Standalone action failure")

    def trigger_scan_now(self):
        self.enqueue_command("collect_raw_data")

    def trigger_dumping_farming_now(self):
        self.enqueue_command("dumping_farming")

    def trigger_wall_dump_only_now(self):
        self.enqueue_command("wall_dump_only")

    def trigger_refill_resources_now(self):
        self.resources_confirmed_full = False
        self.enqueue_command("refill_resources")

    def trigger_upgrade_now(self, kind: str = "building"):
        mapping = {
            "building": "upgrade_building",
            "troop": "upgrade_troop",
            "pet": "upgrade_pet",
        }
        self.enqueue_command(mapping.get(kind, "upgrade_building"))

    def trigger_bb_farm_now(self, mode: str = "fill"):
        self.enqueue_command("bb_farm_fill" if mode == "fill" else "bb_farm_full")

    def trigger_recovery_now(self):
        self.enqueue_command("recovery_reload")

    # ── OS Clock Callback ──────────────────────────────────────────────

    def _on_os_clock_ping(self, ping_event: Dict[str, Any]):
        ptype = ping_event.get("type", "OS_PING")
        if ptype == "BUILDER_COMPLETE":
            self._log(f"🔔 [OS Clock Ping] Builder finished: {ping_event.get('name')} ➔ Lvl {ping_event.get('target_lvl')} at {ping_event.get('completed_at')}!")
            # Clear building cooldown since a real builder just finished
            self._cooldown_until.pop("building", None)
        elif ptype == "LAB_COMPLETE":
            self._log(f"🔔 [OS Clock Ping] Laboratory finished: {ping_event.get('name')}!")
            self._cooldown_until.pop("troop", None)
        elif ptype == "PET_COMPLETE":
            self._log(f"🔔 [OS Clock Ping] Pet House finished: {ping_event.get('name')}!")
            self._cooldown_until.pop("pet", None)
        elif ptype == "SCHEDULE_DUMP_START":
            self._log(f"⏰ [OS Clock Schedule] Dumping Farming window STARTED: {ping_event.get('label')} ({ping_event.get('window')})")
        elif ptype == "SCHEDULE_DUMP_END":
            self._log("⏰ [OS Clock Schedule] Dumping Farming window ENDED — will refill storages to 100% full!")
            self.resources_confirmed_full = False
        elif ptype == "PERIODIC_OS_PING":
            self._log("🕒 [OS Clock Ping] Periodic builder status verification ping triggered.")
        self._wake_event.set()

    # ── Builder Allocation Math (Keep 1 Free Toggle) ───────────────────

    def compute_builder_allocation(self, snapshot: Optional[Dict[str, Any]] = None) -> Dict[str, int]:
        """
        Calculates exact builder availability respecting the Keep 1 Free Builder toggle:
        - keep_free_builder = True  ➔ reserves 1 builder as NOT WORKING (idle)
        - keep_free_builder = False ➔ all builders are available 24/7
        """
        snap = snapshot or self.latest_snapshot or {}
        total = int(snap.get("total_builders", 6) or 6)
        busy = int(snap.get("busy_builders", 0) or 0)
        free = int(snap.get("free_builders", max(0, total - busy)))
        reserved = 1 if self.config.keep_free_builder else 0
        workable_free = max(0, free - reserved)
        return {
            "total": total,
            "busy": busy,
            "free": free,
            "reserved": reserved,
            "workable_free": workable_free,
        }

    def _is_on_cooldown(self, key: str) -> bool:
        until = self._cooldown_until.get(key)
        if not until:
            return False
        if self._time_provider() >= until:
            self._cooldown_until.pop(key, None)
            return False
        return True

    def _set_cooldown(self, key: str):
        mins = max(1, int(self.config.upgrade_retry_cooldown_min))
        until = self._time_provider() + timedelta(minutes=mins)
        self._cooldown_until[key] = until
        self._log(f"⏳ Cooldown set for '{key}' upgrades until OS time {until.strftime('%H:%M:%S')} ({mins}m)")

    # ── Core Ability Wrappers (Following the Flow Map) ─────────────────

    def _step_collect_raw_data(self, allow_recovery: bool = True) -> bool:
        """
        Flow Map Node: COLLECT_RAW_DATA
        Runs 'only reading or copying raw data inside a account.json'.
        On 2 failures, routes to RECOVERY ('error game exite and reload.json') and retries.
        """
        self._set_state(FlowState.COLLECT_RAW_DATA, "Collecting live raw village data...")
        self._log("👁️ [COLLECT_RAW_DATA] Reading raw village JSON via abilities folder...")

        for attempt in (1, 2):
            ok, snap, msg = self.collector.collect(captured_at=self._time_provider())
            if ok and snap:
                self._on_snapshot_received(snap)
                self._log(f"✅ [COLLECT_RAW_DATA] {msg}")
                return True
            self._log(f"⚠️ [COLLECT_RAW_DATA] Attempt {attempt}/2 failed: {msg}")

        if allow_recovery:
            self._log("🔄 [RECOVERY] Raw data read failed twice — running 'error game exite and reload.json'...")
            self._set_state(FlowState.RECOVERY, "Recovering game via Exit & Reload ability...")
            rec_ok, rec_msg = self.flow_map.run_ability("recovery_reload")
            self._log(f"{'✅' if rec_ok else '❌'} [RECOVERY] {rec_msg}")
            if rec_ok:
                ok, snap, msg = self.collector.collect(captured_at=self._time_provider())
                if ok and snap:
                    self._on_snapshot_received(snap)
                    self._log(f"✅ [COLLECT_RAW_DATA] Post-recovery scan succeeded: {msg}")
                    return True

        return False

    def _step_refill_resources(self, reason: str = "Keep storages 100% full") -> bool:
        """
        Flow Map Node: REFILL_RESOURCES
        Runs 'home village farming without dumping fix full capacity resources.json'.
        Guarantees storages are full after every upgrade and before going idle!
        """
        self._set_state(FlowState.REFILL_RESOURCES, f"Refilling storages to 100% (No Dumping): {reason}")
        self._log(f"💰 [REFILL_RESOURCES] Running no-dump full-capacity farming ({reason})...")
        ok, msg = self.flow_map.run_ability("refill_resources")
        if ok:
            self.resources_confirmed_full = True
            self._persist_state()
            self._log(f"✅ [REFILL_RESOURCES] Storages topped off to full capacity (no dumping).")
            return True
        else:
            self._log(f"⚠️ [REFILL_RESOURCES] Failed: {msg}")
            return False

    def _step_upgrade(self, kind: str) -> bool:
        """
        Flow Map Nodes: UPGRADE_BUILDING / UPGRADE_TROOP / UPGRADE_PET
        Executes upgrade ability, then ALWAYS refills resources (if configured) and re-scans raw data!
        Enforces One-Builder-Per-Building & Facility Locking: Never dispatches an ability if all
        candidates are currently busy or maxed.
        """
        ability_map = {
            "building": ("upgrade_building", FlowState.UPGRADE_BUILDING, "🔨 Building/Hero"),
            "troop": ("upgrade_troop", FlowState.UPGRADE_TROOP, "🧪 Lab Troop"),
            "pet": ("upgrade_pet", FlowState.UPGRADE_PET, "🐾 Hero Pet"),
        }
        aid, fstate, label = ability_map[kind]

        # Pre-flight Check: Ensure an actionable, non-busy target exists before executing ability
        try:
            from brain.priority_manager import PriorityManager
            pm = PriorityManager()
            slot = str(self.config.active_account_slot or 1)
            cat_map = {"building": "buildings", "troop": "troops", "pet": "pets"}
            target_info = pm.get_next_priority_target(
                slot,
                category=cat_map.get(kind, "buildings"),
                fallback_to_brain=True,
                raw_data=self.latest_snapshot
            )
            if not target_info:
                self._log(
                    f"⏳ [{fstate.value}] No actionable {label} upgrade available right now "
                    f"(all candidates currently have active builders/lab working on them or are maxed). "
                    f"1 builder per building rule — waiting for OS Clock completion..."
                )
                return False
            t_name = target_info.get("name", "")
            t_tgt = target_info.get("target_level")
            t_curr = target_info.get("current_level")
            lvl_str = f"Lvl {t_curr} ➔ {t_tgt}" if t_tgt else f"Lvl {t_curr}"
            self._log(f"🎯 [{fstate.value}] Target confirmed: '{t_name}' ({lvl_str}) [Source: {target_info.get('source', 'unknown')}].")
        except Exception as ex:
            logger.debug(f"Pre-flight target check warning: {ex}")

        before_busy = int((self.latest_snapshot or {}).get("busy_builders", 0))
        before_lab_idle = bool((self.latest_snapshot or {}).get("lab_idle", True))
        before_pet_idle = bool((self.latest_snapshot or {}).get("pet_idle", True))

        self._set_state(fstate, f"Running {label} upgrade ability...")
        self._log(f"{label} [{fstate.value}] Executing ability '{aid}'...")
        ok, msg = self.flow_map.run_ability(aid)

        if not ok:
            self._log(f"⚠️ [{fstate.value}] Ability failed: {msg}")
            self._set_cooldown(kind)
            return False

        # Upgrade spent resources -> storages are no longer confirmed full!
        self.resources_confirmed_full = False

        # Immediately verify live state by collecting raw data so OS clock gets the brand-new timer!
        if self._step_collect_raw_data(allow_recovery=True):
            after = self.latest_snapshot or {}
            progressed = False
            if kind == "building":
                progressed = int(after.get("busy_builders", 0)) > before_busy
            elif kind == "troop":
                progressed = before_lab_idle and (not bool(after.get("lab_idle", True)))
            elif kind == "pet":
                progressed = before_pet_idle and (not bool(after.get("pet_idle", True)))

            if progressed:
                self._refill_attempted_for_upgrade[kind] = False
                self._log(f"🎉 [{fstate.value}] Verified new upgrade started & registered on Independent OS Clock!")
                if self.config.always_refill_after_upgrade:
                    self._step_refill_resources(reason=f"Post-{label} upgrade full storage refill")
                return True
            else:
                # Did not increase busy count — maybe storages were low! Refill once, else cooldown.
                if not self._refill_attempted_for_upgrade.get(kind, False):
                    self._refill_attempted_for_upgrade[kind] = True
                    self._log(f"💡 [{fstate.value}] No new timer detected yet — refilling storages first before retrying.")
                    self._step_refill_resources(reason=f"Refill loot for {label} upgrade")
                    return False
                else:
                    self._refill_attempted_for_upgrade[kind] = False
                    self._set_cooldown(kind)
                    return False

        return False

    def _step_dumping_farming(self, reason: str = "On-Demand") -> bool:
        """
        Flow Map Node: DUMPING_FARMING
        Runs 'home village farming with dumping.json'.
        """
        self._set_state(FlowState.DUMPING_FARMING, f"Running Dumping Farming ({reason})...")
        self._log(f"🧱 [DUMPING_FARMING] Executing dumping farming ({reason})...")
        self.resources_confirmed_full = False
        ok, msg = self.flow_map.run_ability("dumping_farming")
        if ok:
            self._log(f"✅ [DUMPING_FARMING] Cycle finished ({reason}).")
            return True
        else:
            self._log(f"⚠️ [DUMPING_FARMING] Failed: {msg}")
            return False

    # ── Single Deterministic Flow Map Evaluation Step ──────────────────

    def run_single_cycle(self) -> str:
        """
        Executes ONE complete deterministic Flow Map cycle.
        Returns an outcome string describing what action was taken.
        (Also called directly by unit tests!)
        """
        # 0. Check On-Demand Commands FIRST
        if not self._command_queue.empty():
            cmd = self._command_queue.get_nowait()
            act = cmd.get("action")
            if act == "collect_raw_data":
                self._step_collect_raw_data(allow_recovery=True)
                if not self._running:
                    return "on_demand_scan"
                # Running 24/7: fall through directly to evaluate state and check full storages!
            elif act == "refill_resources":
                ok = self._step_refill_resources(reason="On-Demand Full Storage Refill")
                if not self._running:
                    return "on_demand_refill"
                if ok:
                    return "refilled_before_idle"
            elif act == "dumping_farming":
                self._step_dumping_farming(reason="On-Demand")
                if self.config.always_refill_before_idle:
                    self._step_refill_resources(reason="Refill to 100% after On-Demand Dumping")
                self._step_collect_raw_data(allow_recovery=False)
                return "on_demand_dumping"
            elif act == "wall_dump_only":
                self._set_state(FlowState.WALL_DUMP_ONLY, "Running Wall Dump Only (On-Demand)...")
                self._log("🧱 [WALL_DUMP_ONLY] Executing wall dump without farming...")
                self.resources_confirmed_full = False
                self.flow_map.run_ability("wall_dump_only")
                if self.config.always_refill_before_idle:
                    self._step_refill_resources(reason="Refill to 100% after Wall Dump")
                self._step_collect_raw_data(allow_recovery=False)
                return "on_demand_wall_dump"
            elif act in ("upgrade_building", "upgrade_troop", "upgrade_pet"):
                kind = act.replace("upgrade_", "")
                self._cooldown_until.pop(kind, None)
                self._step_upgrade(kind)
                return f"on_demand_{act}"
            elif act in ("bb_farm_fill", "bb_farm_full"):
                st = FlowState.BB_FARM_FILL if act == "bb_farm_fill" else FlowState.BB_FARM_FULL
                self._set_state(st, f"Running Builder Base ability ({act})...")
                self._log(f"⚒️ [{st.value}] Running '{act}'...")
                self.flow_map.run_ability(act)
                return f"on_demand_{act}"
            elif act == "recovery_reload":
                self._set_state(FlowState.RECOVERY, "Running Manual Game Exit & Reload...")
                self.flow_map.run_ability("recovery_reload")
                self._step_collect_raw_data(allow_recovery=False)
                return "on_demand_recovery"

        # 1. Execute Decision via User-Editable Brain Sequencer!
        outcome = self.brain_sequencer.step(self)
        self.cycles_completed += 1
        return outcome

    # ── 24/7 Background Runtime Loop ───────────────────────────────────

    def start(self):
        """Starts both the Independent OS Clock thread and the 24/7 Fresh Brain loop."""
        if self._running:
            return
        self._running = True
        self._paused = False
        self._stop_event.clear()
        self.resources_confirmed_full = False  # Reset on startup so starting in middle guarantees refill before idle
        self._wake_event.set()  # Run immediate initial evaluation on start

        self.os_clock.start()
        self._thread = threading.Thread(target=self._main_loop, name="FreshBrainEngine", daemon=True)
        self._thread.start()
        self._log(
            f"🚀 Fresh Brain 24/7 STARTED (Mode: {'LIVE' if self.config.live_mode else 'DRY-RUN'}, "
            f"OS Time: {self.os_clock.now_formatted()})"
        )

    def stop(self):
        """Stops the Brain loop and Independent OS Clock cleanly."""
        self._running = False
        self._stop_event.set()
        self._wake_event.set()
        self.os_clock.stop()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._set_state(FlowState.STOPPED, "Stopped cleanly")
        self._persist_state()
        self._log("🛑 Fresh Brain stopped.")

    def pause(self):
        self._paused = True
        self._set_state(FlowState.PAUSED, "Paused by user")
        self._log("⏸️ Fresh Brain paused.")

    def resume(self):
        self._paused = False
        self._wake_event.set()
        self._log("▶️ Fresh Brain resumed.")

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def is_paused(self) -> bool:
        return self._paused

    def _main_loop(self):
        while self._running and not self._stop_event.is_set():
            if self._paused:
                time.sleep(0.3)
                continue

            try:
                outcome = self.run_single_cycle()
            except Exception as ex:
                self._log(f"❌ Engine cycle exception: {ex}")
                logger.exception("FreshBrain cycle error")
                outcome = "error"

            # If actively upgrading, dumping, or processing commands, continue promptly
            if not self._command_queue.empty():
                continue
            if outcome in (
                "upgraded_building",
                "upgraded_troop",
                "upgraded_pet",
                "on_demand_scan",
                "on_demand_refill",
                "on_demand_dumping",
                "on_demand_wall_dump",
                "refilled_before_idle",
            ):
                continue
            if outcome == "refill_retry":
                self._wait_interruptible(8.0)
                continue
            if outcome == "dumping_farming":
                # Brief breathing pause between dumping loops while still active
                self._wait_interruptible(3.0)
                continue

            # If Always-Full-Resources Guarantee is enabled and storages are not confirmed full:
            # DO NOT sleep — immediately loop back to trigger refill!
            if self.config.always_refill_before_idle and not self.resources_confirmed_full:
                continue

            # Otherwise we are in IDLE_OS_CLOCK_WAIT with 100% full storages — sleep until Independent OS Clock or User wakes us!
            self._wake_event.clear()
            self.os_clock.wake_event.clear()
            while self._running and not self._stop_event.is_set():
                if self._paused:
                    time.sleep(0.3)
                    continue
                if self._wake_event.is_set() or self.os_clock.wake_event.is_set() or not self._command_queue.empty():
                    self._wake_event.clear()
                    self.os_clock.wake_event.clear()
                    break
                time.sleep(0.5)

    def _wait_interruptible(self, seconds: float):
        end = time.time() + seconds
        while time.time() < end and self._running and not self._stop_event.is_set():
            if self._wake_event.is_set() or not self._command_queue.empty():
                break
            time.sleep(0.2)

    # ── Unified UI Dashboard Snapshot ──────────────────────────────────

    def get_ui_status(self) -> Dict[str, Any]:
        """Returns a thread-safe snapshot of everything the Brain UI displays."""
        with self._state_lock:
            snap = self.latest_snapshot or {}
            alloc = self.compute_builder_allocation(snap)
            in_sched, sched_item = self.os_clock.is_in_dumping_schedule()
            return {
                "os_clock_str": self.os_clock.now_formatted(),
                "running": self._running,
                "paused": self._paused,
                "live_mode": self.config.live_mode,
                "state": self.current_state.value,
                "status_message": self.status_message,
                "resources_confirmed_full": self.resources_confirmed_full,
                "cycles_completed": self.cycles_completed,
                "allocation": alloc,
                "snapshot": snap,
                "live_timers": self.os_clock.get_live_timers(),
                "next_wake": self.os_clock.get_next_wake_info(),
                "in_dumping_schedule": in_sched,
                "active_schedule_label": f"{sched_item.label} ({sched_item.start}-{sched_item.end})" if sched_item else None,
                "next_schedule": self.os_clock.get_next_schedule_start(),
                "abilities_audit": self.flow_map.audit_abilities(),
                "config": self.config.to_dict(),
                "sequencer_steps_count": len(self.brain_sequencer.steps) if hasattr(self, "brain_sequencer") else 0,
                "sequencer_last_step": getattr(self.brain_sequencer, "last_executed_step_id", None) if hasattr(self, "brain_sequencer") else None,
                "sequencer_file": getattr(self.brain_sequencer, "sequence_file", "") if hasattr(self, "brain_sequencer") else "",
            }
