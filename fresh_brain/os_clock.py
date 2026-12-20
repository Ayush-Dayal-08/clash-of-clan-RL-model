"""
fresh_brain/os_clock.py — Independent Real-Time Computer OS Wall-Clock
======================================================================
Operates strictly on the computer OS real-world wall-clock (datetime.now()),
NEVER relative to when the application started.

Responsibilities:
- Runs on its own independent daemon thread ticking every 1 second against OS time.
- Anchors every active Building, Hero, Lab, and Pet upgrade timer to an exact
  real-world OS completion datetime (`complete_at`).
- Automatically detects expired timers even across PC sleep, hibernation, or restarts.
- Pings the Brain Engine immediately when:
  1. Any Builder (building/hero) completes at OS wall-clock time
  2. Lab research completes at OS wall-clock time
  3. Pet House upgrade completes at OS wall-clock time
  4. OS wall-clock enters a scheduled Dumping Farming time window
  5. Periodic OS wall-clock health-check interval elapses
"""

import threading
import time
import logging
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional, Callable, Tuple

from fresh_brain.config import DumpingScheduleItem, ALL_WEEKDAYS

logger = logging.getLogger("FreshBrain.OSClock")


def format_duration_human(seconds: float) -> str:
    """Formats seconds into readable 'Xd Xh Xm Xs' string."""
    sec = max(0, int(round(seconds)))
    if sec == 0:
        return "DONE"
    days, rem = divmod(sec, 86400)
    hours, rem = divmod(rem, 3600)
    mins, secs = divmod(rem, 60)
    parts = []
    if days > 0:
        parts.append(f"{days}d")
    if hours > 0 or days > 0:
        parts.append(f"{hours:02d}h")
    if mins > 0 or hours > 0 or days > 0:
        parts.append(f"{mins:02d}m")
    parts.append(f"{secs:02d}s")
    return " ".join(parts)


class IndependentOSClock:
    """
    Independent real-time computer OS clock & builder status pinger.
    """

    def __init__(
        self,
        time_provider: Optional[Callable[[], datetime]] = None,
        on_ping_due: Optional[Callable[[Dict[str, Any]], None]] = None,
        completion_buffer_sec: int = 15,
        ping_interval_minutes: int = 30,
    ):
        self._time_provider = time_provider or datetime.now
        self._on_ping_due = on_ping_due
        self.completion_buffer_sec = max(0, int(completion_buffer_sec))
        self.ping_interval_minutes = max(1, int(ping_interval_minutes))

        self._lock = threading.RLock()
        self._timers: Dict[str, Dict[str, Any]] = {}
        self._schedules: List[DumpingScheduleItem] = []
        self._last_scan_at: Optional[datetime] = None
        self._was_in_schedule: bool = False

        self._running = False
        self._thread: Optional[threading.Thread] = None
        self.wake_event = threading.Event()

    # ── Real OS Clock Access ───────────────────────────────────────────

    def now(self) -> datetime:
        """Returns live Computer OS wall-clock time."""
        return self._time_provider()

    def now_formatted(self) -> str:
        """Returns formatted OS wall-clock string for UI display."""
        return self.now().strftime("%Y-%m-%d %H:%M:%S (%a)")

    # ── Timer Synchronization (Anchored to Real OS Wall-Clock) ─────────

    def sync_from_village_snapshot(self, snapshot: Dict[str, Any]):
        """
        Replaces active upgrade timers with exact OS wall-clock completion times
        calculated from live `datetime.now() + timedelta(seconds=remaining_sec)`.
        """
        current_os_time = self.now()
        new_timers: Dict[str, Dict[str, Any]] = {}

        # 1. Home Village Building & Hero Builders
        for idx, item in enumerate(snapshot.get("upgrading_buildings", [])):
            rem = int(item.get("remaining_sec", 0) or 0)
            if rem <= 0:
                continue
            complete_at = current_os_time + timedelta(seconds=rem)
            tid = f"builder_{idx}_{item.get('name', 'building').lower().replace(' ', '_')}"
            new_timers[tid] = {
                "id": tid,
                "category": "builder",
                "name": item.get("name", "Building"),
                "current_lvl": item.get("current_lvl", 0),
                "target_lvl": item.get("target_lvl", 0),
                "complete_at_iso": complete_at.isoformat(),
                "complete_at_ts": complete_at.timestamp(),
                "registered_at_iso": current_os_time.isoformat(),
                "pinged": False,
            }

        for idx, item in enumerate(snapshot.get("upgrading_heroes", [])):
            rem = int(item.get("remaining_sec", 0) or 0)
            if rem <= 0:
                continue
            complete_at = current_os_time + timedelta(seconds=rem)
            tid = f"hero_{idx}_{item.get('name', 'hero').lower().replace(' ', '_')}"
            new_timers[tid] = {
                "id": tid,
                "category": "builder",
                "name": item.get("name", "Hero"),
                "current_lvl": item.get("current_lvl", 0),
                "target_lvl": item.get("target_lvl", 0),
                "complete_at_iso": complete_at.isoformat(),
                "complete_at_ts": complete_at.timestamp(),
                "registered_at_iso": current_os_time.isoformat(),
                "pinged": False,
            }

        # 2. Laboratory Research
        lab = snapshot.get("lab_research")
        if isinstance(lab, dict) and int(lab.get("remaining_sec", 0) or 0) > 0:
            rem = int(lab["remaining_sec"])
            complete_at = current_os_time + timedelta(seconds=rem)
            tid = f"lab_{lab.get('name', 'troop').lower().replace(' ', '_')}"
            new_timers[tid] = {
                "id": tid,
                "category": "lab",
                "name": lab.get("name", "Lab Troop"),
                "current_lvl": lab.get("current_lvl", 0),
                "target_lvl": lab.get("target_lvl", 0),
                "complete_at_iso": complete_at.isoformat(),
                "complete_at_ts": complete_at.timestamp(),
                "registered_at_iso": current_os_time.isoformat(),
                "pinged": False,
            }

        # 3. Pet House Upgrade
        pet = snapshot.get("pet_upgrade")
        if isinstance(pet, dict) and int(pet.get("remaining_sec", 0) or 0) > 0:
            rem = int(pet["remaining_sec"])
            complete_at = current_os_time + timedelta(seconds=rem)
            tid = f"pet_{pet.get('name', 'pet').lower().replace(' ', '_')}"
            new_timers[tid] = {
                "id": tid,
                "category": "pet",
                "name": pet.get("name", "Pet"),
                "current_lvl": pet.get("current_lvl", 0),
                "target_lvl": pet.get("target_lvl", 0),
                "complete_at_iso": complete_at.isoformat(),
                "complete_at_ts": complete_at.timestamp(),
                "registered_at_iso": current_os_time.isoformat(),
                "pinged": False,
            }

        with self._lock:
            self._timers = new_timers
            self._last_scan_at = current_os_time

        logger.info(
            f"🕒 [OSClock] Synced {len(new_timers)} real-time OS timers at {current_os_time.strftime('%H:%M:%S')}."
        )

    def load_persisted_timers(self, timers_dict: Dict[str, Dict[str, Any]], last_scan_iso: Optional[str] = None):
        """Restores persisted absolute OS completion timestamps from disk."""
        with self._lock:
            self._timers = dict(timers_dict or {})
            if last_scan_iso:
                try:
                    self._last_scan_at = datetime.fromisoformat(last_scan_iso)
                except Exception:
                    self._last_scan_at = None

    def export_timers(self) -> Dict[str, Any]:
        """Exports timers for JSON persistence."""
        with self._lock:
            return {
                "timers": dict(self._timers),
                "last_scan_iso": self._last_scan_at.isoformat() if self._last_scan_at else None,
            }

    def set_schedules(self, schedules: List[DumpingScheduleItem]):
        """Updates the live list of OS-clock dumping schedules."""
        with self._lock:
            self._schedules = list(schedules or [])

    # ── Live Queries Against Computer OS Time ──────────────────────────

    def get_live_timers(self) -> List[Dict[str, Any]]:
        """
        Computes live countdowns directly from current OS time `datetime.now()`
        against each timer's absolute `complete_at` wall-clock timestamp.
        """
        current = self.now()
        results = []
        with self._lock:
            for t in self._timers.values():
                try:
                    comp_dt = datetime.fromisoformat(t["complete_at_iso"])
                except Exception:
                    comp_dt = datetime.fromtimestamp(t.get("complete_at_ts", 0))
                rem_sec = (comp_dt - current).total_seconds()
                results.append({
                    "id": t["id"],
                    "category": t.get("category", "builder"),
                    "name": t.get("name", "Unknown"),
                    "current_lvl": t.get("current_lvl", 0),
                    "target_lvl": t.get("target_lvl", 0),
                    "complete_at_iso": comp_dt.isoformat(),
                    "complete_at_display": comp_dt.strftime("%b %d %H:%M:%S"),
                    "remaining_sec": max(0.0, rem_sec),
                    "remaining_human": format_duration_human(rem_sec),
                    "completed": rem_sec <= 0,
                    "pinged": bool(t.get("pinged", False)),
                })
        results.sort(key=lambda x: x["remaining_sec"])
        return results

    def is_in_dumping_schedule(self, check_time: Optional[datetime] = None) -> Tuple[bool, Optional[DumpingScheduleItem]]:
        """
        Checks whether the real Computer OS clock falls inside any enabled dumping schedule window.
        Supports both same-day windows (e.g. 14:00 -> 16:30) and overnight windows (e.g. 22:30 -> 01:30).
        """
        current = check_time or self.now()
        day_name = ALL_WEEKDAYS[current.weekday()]
        prev_day_name = ALL_WEEKDAYS[(current.weekday() - 1) % 7]
        now_mins = current.hour * 60 + current.minute

        with self._lock:
            schedules = list(self._schedules)

        for item in schedules:
            if not item.enabled:
                continue
            sh, sm = map(int, item.start.split(":"))
            eh, em = map(int, item.end.split(":"))
            start_mins = sh * 60 + sm
            end_mins = eh * 60 + em

            if start_mins == end_mins:
                # 24-hour window on enabled days
                if day_name in item.days:
                    return True, item
            elif start_mins < end_mins:
                # Same-day window (e.g. 10:00 -> 12:00)
                if day_name in item.days and start_mins <= now_mins < end_mins:
                    return True, item
            else:
                # Overnight wrap-around window (e.g. 22:00 -> 02:00)
                if day_name in item.days and now_mins >= start_mins:
                    return True, item
                if prev_day_name in item.days and now_mins < end_mins:
                    return True, item

        return False, None

    def get_next_schedule_start(self, check_time: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
        """Finds the soonest upcoming scheduled dumping window start time on the OS clock."""
        current = check_time or self.now()
        with self._lock:
            schedules = [s for s in self._schedules if s.enabled]
        if not schedules:
            return None

        best_dt: Optional[datetime] = None
        best_item: Optional[DumpingScheduleItem] = None

        for day_offset in range(0, 8):
            cand_date = current.date() + timedelta(days=day_offset)
            day_name = ALL_WEEKDAYS[cand_date.weekday()]
            for item in schedules:
                if day_name not in item.days:
                    continue
                sh, sm = map(int, item.start.split(":"))
                cand_dt = datetime(cand_date.year, cand_date.month, cand_date.day, sh, sm, 0)
                if cand_dt <= current:
                    continue
                if best_dt is None or cand_dt < best_dt:
                    best_dt = cand_dt
                    best_item = item

        if best_dt and best_item:
            rem = (best_dt - current).total_seconds()
            return {
                "label": best_item.label,
                "start": best_item.start,
                "end": best_item.end,
                "next_start_iso": best_dt.isoformat(),
                "next_start_display": best_dt.strftime("%a %H:%M"),
                "remaining_sec": rem,
                "remaining_human": format_duration_human(rem),
            }
        return None

    def evaluate_due_pings(self, mark_pinged: bool = True) -> List[Dict[str, Any]]:
        """
        Evaluates all conditions against live Computer OS `datetime.now()`.
        Returns a list of due ping reason dicts.
        """
        current = self.now()
        due: List[Dict[str, Any]] = []

        with self._lock:
            # 1. Check completion of any builder / lab / pet timer against OS wall-clock
            for tid, t in self._timers.items():
                if t.get("pinged"):
                    continue
                try:
                    comp_dt = datetime.fromisoformat(t["complete_at_iso"])
                except Exception:
                    comp_dt = datetime.fromtimestamp(t.get("complete_at_ts", 0))
                trigger_dt = comp_dt + timedelta(seconds=self.completion_buffer_sec)
                if current >= trigger_dt:
                    if mark_pinged:
                        t["pinged"] = True
                    due.append({
                        "type": f"{t.get('category', 'builder').upper()}_COMPLETE",
                        "timer_id": tid,
                        "name": t.get("name", "Upgrade"),
                        "target_lvl": t.get("target_lvl", 0),
                        "completed_at": comp_dt.strftime("%H:%M:%S"),
                    })

            # 2. Check Dumping Schedule window transition
            in_sched, sched_item = self.is_in_dumping_schedule(current)
            if in_sched and not self._was_in_schedule:
                due.append({
                    "type": "SCHEDULE_DUMP_START",
                    "label": sched_item.label if sched_item else "Scheduled Dump",
                    "window": f"{sched_item.start}-{sched_item.end}" if sched_item else "",
                })
            elif not in_sched and self._was_in_schedule:
                due.append({
                    "type": "SCHEDULE_DUMP_END",
                    "label": "Scheduled Dump Window Ended (Refill Storages)",
                })
            if mark_pinged:
                self._was_in_schedule = in_sched

            # 3. Periodic OS clock safety ping
            if self._last_scan_at is not None:
                since_scan = (current - self._last_scan_at).total_seconds()
                if since_scan >= self.ping_interval_minutes * 60:
                    due.append({
                        "type": "PERIODIC_OS_PING",
                        "since_last_scan_sec": int(since_scan),
                    })

        return due

    def get_next_wake_info(self) -> Dict[str, Any]:
        """Returns the exact next OS wall-clock wake time, countdown, and reason."""
        current = self.now()
        candidates: List[Tuple[datetime, str]] = []

        with self._lock:
            for t in self._timers.values():
                if t.get("pinged"):
                    continue
                try:
                    comp_dt = datetime.fromisoformat(t["complete_at_iso"])
                except Exception:
                    comp_dt = datetime.fromtimestamp(t.get("complete_at_ts", 0))
                wake_dt = comp_dt + timedelta(seconds=self.completion_buffer_sec)
                label = f"{t.get('name', 'Upgrade')} ➔ Lvl {t.get('target_lvl', '?')}"
                candidates.append((wake_dt, label))

            if self._last_scan_at is not None:
                periodic_dt = self._last_scan_at + timedelta(minutes=self.ping_interval_minutes)
                candidates.append((periodic_dt, "Periodic OS Clock Builder Ping"))

        next_sched = self.get_next_schedule_start(current)
        if next_sched:
            try:
                candidates.append((
                    datetime.fromisoformat(next_sched["next_start_iso"]),
                    f"Scheduled Dump ({next_sched['label']})"
                ))
            except Exception:
                pass

        if not candidates:
            return {
                "has_next": False,
                "wake_at_display": "--:--:--",
                "remaining_sec": 0,
                "remaining_human": "Waiting for scan",
                "reason": "Initial raw data scan pending",
            }

        candidates.sort(key=lambda pair: pair[0])
        soonest_dt, reason = candidates[0]
        rem = max(0.0, (soonest_dt - current).total_seconds())
        return {
            "has_next": True,
            "wake_at_iso": soonest_dt.isoformat(),
            "wake_at_display": soonest_dt.strftime("%b %d %H:%M:%S"),
            "remaining_sec": rem,
            "remaining_human": format_duration_human(rem),
            "reason": reason,
        }

    # ── Independent Daemon Thread Lifecycle ────────────────────────────

    def start(self):
        """Starts the independent OS clock monitoring thread."""
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._clock_loop, name="IndependentOSClock", daemon=True)
        self._thread.start()
        logger.info(f"🕒 Independent OS Clock started (Current OS Time: {self.now_formatted()})")

    def stop(self):
        """Stops the independent OS clock thread."""
        self._running = False
        self.wake_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _clock_loop(self):
        while self._running:
            try:
                due_events = self.evaluate_due_pings(mark_pinged=True)
                if due_events:
                    self.wake_event.set()
                    if self._on_ping_due:
                        for ev in due_events:
                            try:
                                self._on_ping_due(ev)
                            except Exception as cb_err:
                                logger.debug(f"OSClock callback error: {cb_err}")
            except Exception as ex:
                logger.error(f"OSClock tick error: {ex}")
            time.sleep(1.0)
