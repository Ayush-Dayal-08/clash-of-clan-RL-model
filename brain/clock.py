"""
Universal Clock: Real-time chronometer, persistent scheduler, and reminder engine for the Brain.
Maintains wall-clock timestamps, offline catchup, boost acceleration math, and event reminders.
"""

import os
import json
import time
import logging
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional, Callable

logger = logging.getLogger("Brain.UniversalClock")

DEFAULT_CLOCK_STATE_PATH = os.path.join("config", "universal_clock.json")
RUNS_LOG_PATH = os.path.join("logs", "brain_runs.jsonl")

class UniversalClock:
    """
    Universal Clock runs independently with real-time date/time synchronization.
    Serves as the persistent timekeeper and reminder watch for all 5 accounts.
    """

    def __init__(
        self,
        state_file: str = DEFAULT_CLOCK_STATE_PATH,
        runs_log_file: str = RUNS_LOG_PATH,
        on_reminder_callback: Optional[Callable[[Dict[str, Any]], None]] = None
    ):
        self.state_file = state_file
        self.runs_log_file = runs_log_file
        self.on_reminder_callback = on_reminder_callback
        
        # In-memory timers registry
        self.timers: Dict[str, Dict[str, Any]] = {}
        self.brain_start_time: float = time.time()
        self.last_tick_time: float = self.brain_start_time
        self.total_lifetime_runtime_sec: float = 0.0

        os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
        os.makedirs(os.path.dirname(self.runs_log_file), exist_ok=True)

        # Load persisted clock state from disk
        self._load_state()

    def get_real_time_iso(self, ts: Optional[float] = None) -> str:
        """Returns ISO formatted real wall-clock string (YYYY-MM-DD HH:MM:SS)."""
        dt = datetime.fromtimestamp(ts if ts is not None else time.time())
        return dt.strftime("%Y-%m-%d %H:%M:%S")

    def get_uptime_sec(self) -> float:
        """Returns total uptime in seconds since Brain started in current session."""
        return max(0.0, time.time() - self.brain_start_time)

    def _load_state(self) -> None:
        """Loads clock state from disk and calculates offline elapsed time progress."""
        if not os.path.exists(self.state_file):
            logger.info("Initializing fresh Universal Clock state...")
            self.save_state()
            return

        try:
            with open(self.state_file, "r", encoding="utf-8") as f:
                data = json.load(f)

            last_saved = data.get("last_tick_epoch", time.time())
            offline_elapsed = max(0.0, time.time() - last_saved)
            self.total_lifetime_runtime_sec = data.get("total_lifetime_runtime_sec", 0.0)

            logger.info(
                f"⏰ [UniversalClock] Restored state. Offline duration: {self._format_duration(offline_elapsed)} "
                f"({offline_elapsed:.0f}s). Re-evaluating pending timers..."
            )

            # Restore and advance timers
            now = time.time()
            saved_timers = data.get("timers", {})
            for tid, t in saved_timers.items():
                target_epoch = t.get("target_epoch", 0.0)
                remaining = max(0.0, target_epoch - now)
                t["remaining_sec"] = remaining
                if remaining <= 0.0 and t.get("status") == "active":
                    t["status"] = "completed"
                    t["completed_at_iso"] = self.get_real_time_iso(target_epoch)
                    logger.info(f"🔔 [UniversalClock] Timer '{tid}' ({t.get('label', '')}) completed while offline!")
                self.timers[tid] = t

            self.save_state()
        except Exception as e:
            logger.error(f"Failed to load clock state: {e}")

    def save_state(self) -> None:
        """Atomically saves clock state to disk."""
        now = time.time()
        self.total_lifetime_runtime_sec += max(0.0, now - self.last_tick_time)
        self.last_tick_time = now

        payload = {
            "current_real_time_iso": self.get_real_time_iso(now),
            "last_tick_epoch": now,
            "brain_start_epoch": self.brain_start_time,
            "session_uptime_sec": self.get_uptime_sec(),
            "total_lifetime_runtime_sec": self.total_lifetime_runtime_sec,
            "active_timers_count": sum(1 for t in self.timers.values() if t.get("status") == "active"),
            "timers": self.timers
        }

        try:
            tmp_path = self.state_file + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            os.replace(tmp_path, self.state_file)
        except Exception as e:
            logger.error(f"Failed to save universal clock state: {e}")

    def schedule_break(self, hours: float, slot: Optional[int] = None, reason: str = "Break") -> Dict[str, Any]:
        """
        Schedules a break for X hours from current real time and date.
        Example: 6 hr break -> current_time + 6 * 3600.
        """
        duration_sec = float(hours * 3600)
        now = time.time()
        target_epoch = now + duration_sec
        timer_id = f"break_slot{slot or 'all'}_{int(now)}"

        timer_obj = {
            "id": timer_id,
            "type": "break",
            "slot": slot,
            "label": f"{reason} ({hours:.1f}h)",
            "start_epoch": now,
            "start_iso": self.get_real_time_iso(now),
            "duration_sec": duration_sec,
            "target_epoch": target_epoch,
            "target_iso": self.get_real_time_iso(target_epoch),
            "remaining_sec": duration_sec,
            "status": "active",
            "metadata": {"hours": hours, "reason": reason}
        }

        self.timers[timer_id] = timer_obj
        self.save_state()
        logger.info(
            f"⏳ [UniversalClock] Break scheduled: {reason} for {hours:.1f}h. "
            f"Starts: {timer_obj['start_iso']} ➔ Ends: {timer_obj['target_iso']}"
        )
        return timer_obj

    def register_upgrade_timer(
        self,
        slot: int,
        category: str,
        unit_name: str,
        duration_sec: float,
        builder_idx: Optional[int] = None,
        target_level: Optional[int] = None
    ) -> Dict[str, Any]:
        """
        Registers an active upgrade timer (building, troop, pet).
        Calculates exact target real date and timestamp (current + duration_sec).
        """
        now = time.time()
        target_epoch = now + duration_sec
        timer_id = f"upgrade_slot{slot}_{category}_{unit_name.lower().replace(' ', '_')}_{int(now)}"

        timer_obj = {
            "id": timer_id,
            "type": f"{category}_upgrade",
            "slot": slot,
            "category": category,
            "unit_name": unit_name,
            "target_level": target_level,
            "builder_idx": builder_idx,
            "label": f"Slot {slot} {category.title()}: {unit_name}" + (f" ➔ Lvl {target_level}" if target_level else ""),
            "start_epoch": now,
            "start_iso": self.get_real_time_iso(now),
            "duration_sec": duration_sec,
            "target_epoch": target_epoch,
            "target_iso": self.get_real_time_iso(target_epoch),
            "remaining_sec": duration_sec,
            "status": "active",
            "metadata": {"builder_idx": builder_idx}
        }

        self.timers[timer_id] = timer_obj
        self.save_state()
        logger.info(
            f"🔨 [UniversalClock] Upgrade timer registered: {timer_obj['label']} ({self._format_duration(duration_sec)}). "
            f"Completion: {timer_obj['target_iso']}"
        )
        return timer_obj

    def apply_potion_boost(
        self,
        potion_type: str = "builder",
        multiplier: float = 10.0,
        boost_duration_hours: float = 1.0,
        slot: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """
        Applies potion boost speedup math to active timers.
        Example: 10x Builder Potion for 1 hr saves 9 hours (32,400s) of progress!
        Target timestamp is mathematically reduced: target_epoch = target_epoch - (boost_duration * (multiplier - 1)).
        """
        time_saved_sec = boost_duration_hours * 3600.0 * (multiplier - 1.0)
        now = time.time()
        affected: List[Dict[str, Any]] = []

        category_filter = "building" if potion_type.lower() == "builder" else (
            "troop" if potion_type.lower() == "research" else (
                "pet" if potion_type.lower() == "pet" else None
            )
        )

        for tid, t in self.timers.items():
            if t.get("status") != "active":
                continue
            if slot is not None and t.get("slot") != slot:
                continue
            if category_filter and category_filter not in t.get("type", ""):
                continue

            # Apply mathematical time reduction
            old_target = t["target_epoch"]
            new_target = max(now, old_target - time_saved_sec)
            actual_saved = old_target - new_target
            t["target_epoch"] = new_target
            t["target_iso"] = self.get_real_time_iso(new_target)
            t["remaining_sec"] = max(0.0, new_target - now)
            t.setdefault("boosts_applied", []).append({
                "type": potion_type,
                "multiplier": multiplier,
                "applied_at_iso": self.get_real_time_iso(now),
                "saved_sec": actual_saved
            })

            logger.info(
                f"⚡ [UniversalClock] Applied {multiplier:.0f}x {potion_type.title()} Potion to '{t.get('label')}': "
                f"Saved {self._format_duration(actual_saved)}! New completion: {t['target_iso']}"
            )
            affected.append(t)

        self.save_state()
        return affected

    def get_active_timers(self, slot: Optional[int] = None) -> List[Dict[str, Any]]:
        """Returns list of active timers, optionally filtered by slot."""
        res = []
        for t in self.timers.values():
            if t.get("status") == "active":
                if slot is None or t.get("slot") == slot:
                    res.append(t)
        return res

    def check_expired_timers(self) -> List[Dict[str, Any]]:
        """
        Checks for expired timers/reminders. Fires callback & updates status to completed.
        Returns list of newly expired timer objects.
        """
        now = time.time()
        expired: List[Dict[str, Any]] = []

        for tid, t in self.timers.items():
            if t.get("status") == "active":
                rem = t.get("target_epoch", 0.0) - now
                t["remaining_sec"] = max(0.0, rem)
                if rem <= 0.0:
                    t["status"] = "completed"
                    t["completed_at_iso"] = self.get_real_time_iso(now)
                    expired.append(t)
                    logger.info(f"⏰ [UniversalClock Reminder] '{t.get('label')}' reached completion at {t['completed_at_iso']}!")
                    if self.on_reminder_callback:
                        try:
                            self.on_reminder_callback(t)
                        except Exception as cb_err:
                            logger.error(f"Error in reminder callback: {cb_err}")

        if expired:
            self.save_state()
        return expired

    def log_brain_run(self, run_record: Dict[str, Any]) -> None:
        """Appends a structured run record to the persistent rolling log for debugging."""
        run_record["timestamp_iso"] = self.get_real_time_iso()
        run_record["epoch"] = time.time()
        run_record["uptime_sec"] = self.get_uptime_sec()

        try:
            with open(self.runs_log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(run_record) + "\n")
        except Exception as e:
            logger.error(f"Failed to append to runs log: {e}")

    def get_recent_runs(self, limit: int = 15) -> List[Dict[str, Any]]:
        """Retrieves the most recent N brain run records for debugging."""
        if not os.path.exists(self.runs_log_file):
            return []
        try:
            with open(self.runs_log_file, "r", encoding="utf-8") as f:
                lines = f.readlines()
            records = []
            for line in lines[-limit:]:
                line = line.strip()
                if line:
                    records.append(json.loads(line))
            return records
        except Exception as e:
            logger.error(f"Failed to read recent runs: {e}")
            return []

    def _format_duration(self, seconds: float) -> str:
        """Formats seconds into readable string (e.g. 2d 04h 15m or 01h 30m)."""
        sec = int(max(0, seconds))
        days = sec // 86400
        sec %= 86400
        hours = sec // 3600
        sec %= 3600
        mins = sec // 60
        sec %= 60
        if days > 0:
            return f"{days}d {hours:02d}h {mins:02d}m"
        return f"{hours:02d}h {mins:02d}m {sec:02d}s"
