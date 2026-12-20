"""
analytics_manager.py — Multi-Day Persistent Farm Telemetry & Analytics Engine
=============================================================================
Manages persistent multi-session analytics for Clash of Clans Builder Base farming:
- Live session event streaming (Loot vs Time, Loot vs Attacks, Loops vs Attacks)
- Multi-day historical run tracking (compares runs across days and sessions)
- Thread-safe atomic JSON persistence to 'loot_analytics.json'
- Comprehensive lifetime stats and milestone calculations
"""

import os
import json
import time
import threading
from datetime import datetime
from typing import Dict, List, Optional, Any


class AnalyticsManager:
    """Manages persistent farming sessions, telemetry logging, and historical comparisons."""

    def __init__(self, storage_path: str = "loot_analytics.json"):
        # Resolve absolute path relative to current script directory if relative
        if not os.path.isabs(storage_path):
            base_dir = os.path.dirname(os.path.abspath(__file__))
            self.storage_path = os.path.join(base_dir, storage_path)
        else:
            self.storage_path = storage_path

        self._lock = threading.RLock()
        self._data: Dict[str, Any] = {
            "version": "1.0",
            "active_session_id": None,
            "sessions": []
        }
        self._load_from_disk()

    # ─────────────────────────────────────────────────────────────────────────
    #  FILE I/O WITH ATOMIC WRITE
    # ─────────────────────────────────────────────────────────────────────────

    def _load_from_disk(self):
        with self._lock:
            if not os.path.exists(self.storage_path):
                self._save_to_disk()
                return

            try:
                with open(self.storage_path, "r", encoding="utf-8") as f:
                    content = f.read().strip()
                    if content:
                        self._data = json.loads(content)
                        if "sessions" not in self._data:
                            self._data["sessions"] = []
                    else:
                        self._data = {"version": "1.0", "active_session_id": None, "sessions": []}
            except Exception:
                # If reading fails, keep current in-memory data
                pass

    def _save_to_disk(self):
        with self._lock:
            try:
                dir_name = os.path.dirname(self.storage_path)
                if dir_name and not os.path.exists(dir_name):
                    os.makedirs(dir_name, exist_ok=True)

                temp_path = self.storage_path + f".tmp_{os.getpid()}_{threading.get_ident()}"
                with open(temp_path, "w", encoding="utf-8") as f:
                    json.dump(self._data, f, indent=2, ensure_ascii=False)
                # Atomic replace on Windows
                os.replace(temp_path, self.storage_path)
            except Exception:
                pass

    # ─────────────────────────────────────────────────────────────────────────
    #  SESSION LIFECYCLE MANAGEMENT
    # ─────────────────────────────────────────────────────────────────────────

    def start_session(self, initial_gold: Optional[int] = None, initial_elixir: Optional[int] = None) -> str:
        """Starts a new farming session and initializes its persistent record."""
        with self._lock:
            self._load_from_disk()

            now_dt = datetime.now()
            session_id = f"Run_{now_dt.strftime('%Y-%m-%d_%H-%M-%S')}"
            date_label = now_dt.strftime("%b %d, %Y (%I:%M %p)")

            # If there was a previous active session that wasn't cleanly stopped, close it
            active_id = self._data.get("active_session_id")
            if active_id:
                for s in self._data.get("sessions", []):
                    if s.get("session_id") == active_id and s.get("is_active"):
                        s["is_active"] = False
                        s["end_time"] = time.time()

            new_session = {
                "session_id": session_id,
                "date_label": date_label,
                "start_time": time.time(),
                "end_time": None,
                "is_active": True,
                "start_gold": initial_gold,
                "start_elixir": initial_elixir,
                "final_gold": initial_gold,
                "final_elixir": initial_elixir,
                "total_gold_gained": 0,
                "total_elixir_gained": 0,
                "total_loot_gained": 0,
                "duration_sec": 0.0,
                "runs_completed": 0,
                "loops_completed": 0,
                "peak_rate_hr": 0.0,
                "avg_rate_hr": 0.0,
                "history": []  # List of {t, elapsed, gold, elixir, g_gain, e_gain, tot_gain, runs, loop, speed}
            }

            self._data.setdefault("sessions", []).append(new_session)
            self._data["active_session_id"] = session_id
            self._save_to_disk()
            return session_id

    def record_event(
        self,
        elapsed_sec: float,
        gold: Optional[int],
        elixir: Optional[int],
        gold_gain: int,
        elixir_gain: int,
        runs_completed: int,
        loop_num: Optional[int] = None,
        total_rate_hr: float = 0.0,
        gold_rate_hr: float = 0.0,
        elixir_rate_hr: float = 0.0,
    ):
        """Records a real-time event (loot change or run completion) in the active session."""
        with self._lock:
            self._load_from_disk()

            active_id = self._data.get("active_session_id")
            session = None
            if active_id:
                for s in self._data.get("sessions", []):
                    if s.get("session_id") == active_id:
                        session = s
                        break

            # If no session active, auto-start one
            if session is None:
                self.start_session(gold, elixir)
                session = self._data["sessions"][-1]

            tot_gain = gold_gain + elixir_gain

            # Update session summary metrics
            session["is_active"] = True
            session["duration_sec"] = float(elapsed_sec)
            session["runs_completed"] = int(runs_completed)
            if loop_num is not None:
                session["loops_completed"] = int(loop_num)
            else:
                session["loops_completed"] = max(session.get("loops_completed", 0), runs_completed)

            if gold is not None:
                session["final_gold"] = int(gold)
            if elixir is not None:
                session["final_elixir"] = int(elixir)

            session["total_gold_gained"] = int(gold_gain)
            session["total_elixir_gained"] = int(elixir_gain)
            session["total_loot_gained"] = int(tot_gain)

            if total_rate_hr > session.get("peak_rate_hr", 0.0):
                session["peak_rate_hr"] = float(total_rate_hr)

            if elapsed_sec > 10:
                session["avg_rate_hr"] = float((tot_gain / elapsed_sec) * 3600.0)

            now_t = time.time()
            data_point = {
                "t": round(now_t, 1),
                "elapsed": round(float(elapsed_sec), 1),
                "gold": gold,
                "elixir": elixir,
                "g_gain": int(gold_gain),
                "e_gain": int(elixir_gain),
                "tot_gain": int(tot_gain),
                "runs": int(runs_completed),
                "loop": int(loop_num) if loop_num is not None else int(runs_completed),
                "speed": round(float(total_rate_hr), 1)
            }
            session.setdefault("history", []).append(data_point)

            # Track discrete attack yields when runs_completed increments
            if runs_completed > 0:
                attacks_list = session.setdefault("attacks", [])
                while len(attacks_list) < runs_completed:
                    attack_idx = len(attacks_list) + 1
                    prev_g = sum(a.get("gold", 0) for a in attacks_list)
                    prev_e = sum(a.get("elixir", 0) for a in attacks_list)
                    a_gold = max(0, gold_gain - prev_g)
                    a_elixir = max(0, elixir_gain - prev_e)
                    attacks_list.append({
                        "attack_num": attack_idx,
                        "gold": int(a_gold),
                        "elixir": int(a_elixir),
                        "total": int(a_gold + a_elixir),
                        "elapsed_sec": round(float(elapsed_sec), 1),
                        "timestamp": round(now_t, 2)
                    })

            self._save_to_disk()

    def stop_session(self):
        """Finalizes and closes the active farming session."""
        with self._lock:
            self._load_from_disk()
            active_id = self._data.get("active_session_id")
            if active_id:
                for s in self._data.get("sessions", []):
                    if s.get("session_id") == active_id:
                        s["is_active"] = False
                        s["end_time"] = time.time()
                        break
            self._data["active_session_id"] = None
            self._save_to_disk()

    # ─────────────────────────────────────────────────────────────────────────
    #  QUERY & ANALYTICS EXTRACTION
    # ─────────────────────────────────────────────────────────────────────────

    def get_all_sessions(self, include_empty: bool = False) -> List[Dict[str, Any]]:
        """Returns all recorded sessions sorted by start time (newest last)."""
        with self._lock:
            self._load_from_disk()
            sessions = self._data.get("sessions", [])
            if not include_empty:
                sessions = [s for s in sessions if s.get("total_loot_gained", 0) > 0 or s.get("is_active") or len(s.get("history", [])) > 0]
            return sorted(sessions, key=lambda s: s.get("start_time", 0))

    def get_active_session(self) -> Optional[Dict[str, Any]]:
        """Returns the currently active session if one is running."""
        with self._lock:
            self._load_from_disk()
            active_id = self._data.get("active_session_id")
            if not active_id:
                # Check if any session is marked active
                for s in self._data.get("sessions", []):
                    if s.get("is_active"):
                        return s
                return None
            for s in self._data.get("sessions", []):
                if s.get("session_id") == active_id:
                    return s
            return None

    def get_session_by_id(self, session_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            self._load_from_disk()
            for s in self._data.get("sessions", []):
                if s.get("session_id") == session_id:
                    return s
            return None

    def get_lifetime_stats(self) -> Dict[str, Any]:
        """Calculates cumulative statistics across all sessions and days."""
        with self._lock:
            self._load_from_disk()
            sessions = self._data.get("sessions", [])

            total_sessions = len(sessions)
            total_gold = sum(s.get("total_gold_gained", 0) for s in sessions)
            total_elixir = sum(s.get("total_elixir_gained", 0) for s in sessions)
            total_loot = total_gold + total_elixir
            total_duration_sec = sum(s.get("duration_sec", 0.0) for s in sessions)
            total_runs = sum(s.get("runs_completed", 0) for s in sessions)
            total_loops = sum(s.get("loops_completed", 0) for s in sessions)

            total_hours = total_duration_sec / 3600.0 if total_duration_sec > 0 else 0.0
            overall_speed = (total_loot / total_duration_sec * 3600.0) if total_duration_sec > 30 else 0.0
            avg_loot_per_run = (total_loot / total_runs) if total_runs > 0 else 0.0

            best_session_loot = max((s.get("total_loot_gained", 0) for s in sessions), default=0)
            best_session_speed = max((s.get("peak_rate_hr", 0.0) for s in sessions), default=0.0)

            return {
                "total_sessions": total_sessions,
                "total_gold": total_gold,
                "total_elixir": total_elixir,
                "total_loot": total_loot,
                "total_duration_sec": total_duration_sec,
                "total_hours": total_hours,
                "total_runs": total_runs,
                "total_loops": total_loops,
                "overall_speed": overall_speed,
                "avg_loot_per_run": avg_loot_per_run,
                "best_session_loot": best_session_loot,
                "best_session_speed": best_session_speed,
            }

    def get_multi_run_comparison(self) -> Dict[str, Any]:
        """
        Structures multi-session run data for comparative bar charts and timeline graphs:
        - Compares: Run 1 (Today) vs Run 2 (Day after tomorrow) vs Run 3 (2 days later).
        """
        with self._lock:
            self._load_from_disk()
            sessions = self.get_all_sessions()

            labels = []
            short_labels = []
            gold_gains = []
            elixir_gains = []
            total_gains = []
            durations_hr = []
            speeds_hr = []
            runs_list = []
            cumulative_loot = []

            running_total = 0
            for idx, s in enumerate(sessions):
                raw_label = s.get("date_label", f"Session #{idx + 1}")
                # Create a concise label, e.g. "Run #1 (Oct 18)"
                date_part = raw_label.split(" (")[0] if " (" in raw_label else raw_label
                label = f"#{idx + 1}: {date_part}"
                short_label = f"Run #{idx + 1}"

                g = s.get("total_gold_gained", 0)
                e = s.get("total_elixir_gained", 0)
                tot = s.get("total_loot_gained", g + e)
                dur = s.get("duration_sec", 0.0) / 3600.0
                spd = s.get("avg_rate_hr", 0.0)
                r = s.get("runs_completed", 0)

                running_total += tot

                labels.append(label)
                short_labels.append(short_label)
                gold_gains.append(g)
                elixir_gains.append(e)
                total_gains.append(tot)
                durations_hr.append(round(dur, 2))
                speeds_hr.append(round(spd, 0))
                runs_list.append(r)
                cumulative_loot.append(running_total)

            return {
                "count": len(sessions),
                "labels": labels,
                "short_labels": short_labels,
                "gold_gains": gold_gains,
                "elixir_gains": elixir_gains,
                "total_gains": total_gains,
                "durations_hr": durations_hr,
                "speeds_hr": speeds_hr,
                "runs_list": runs_list,
                "cumulative_loot": cumulative_loot,
            }

    def get_attack_breakdown(self, session: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Extracts discrete per-attack loot yields (Gold, Elixir, Total) for every attack in a session.
        Returns:
            {
                "count": int,
                "attack_nums": List[int],
                "labels": List[str],       # e.g. ["Atk #1", "Atk #2", ...]
                "gold": List[int],         # Loot won in each specific attack
                "elixir": List[int],
                "total": List[int],
                "elapsed": List[float]
            }
        """
        with self._lock:
            if session is None:
                session = self.get_active_session()
                if session is None:
                    sessions = self.get_all_sessions()
                    if sessions:
                        session = sessions[-1]

            if not session:
                return {
                    "count": 0,
                    "attack_nums": [],
                    "labels": [],
                    "gold": [],
                    "elixir": [],
                    "total": [],
                    "elapsed": [],
                    "timestamps": [],
                    "times_ist": []
                }

            from datetime import timezone, timedelta
            IST = timezone(timedelta(hours=5, minutes=30))

            # Check explicit attacks list first
            raw_attacks = session.get("attacks", [])
            if raw_attacks:
                attack_nums = [a.get("attack_num", idx + 1) for idx, a in enumerate(raw_attacks)]
                labels = [f"Atk #{n}" for n in attack_nums]
                gold = [int(a.get("gold", 0)) for a in raw_attacks]
                elixir = [int(a.get("elixir", 0)) for a in raw_attacks]
                total = [int(a.get("total", g + e)) for g, e, a in zip(gold, elixir, raw_attacks)]
                elapsed = [float(a.get("elapsed_sec", 0.0)) for a in raw_attacks]
                timestamps = [float(a.get("timestamp", session.get("start_time", 0) + e_sec)) for a, e_sec in zip(raw_attacks, elapsed)]
                times_ist = [datetime.fromtimestamp(ts, tz=IST).strftime("%I:%M:%S %p") if ts > 0 else "" for ts in timestamps]
                return {
                    "count": len(raw_attacks),
                    "attack_nums": attack_nums,
                    "labels": labels,
                    "gold": gold,
                    "elixir": elixir,
                    "total": total,
                    "elapsed": elapsed,
                    "timestamps": timestamps,
                    "times_ist": times_ist
                }

            # Fallback: compute discrete deltas from history where runs incremented
            history = session.get("history", [])
            attack_nums = []
            labels = []
            gold = []
            elixir = []
            total = []
            elapsed = []
            timestamps = []
            times_ist = []

            last_r = 0
            last_g = 0
            last_e = 0
            base_start = session.get("start_time", 0)

            for h in history:
                curr_r = h.get("runs", 0)
                if curr_r > last_r:
                    g_gain = h.get("g_gain", 0)
                    e_gain = h.get("e_gain", 0)
                    d_g = max(0, g_gain - last_g)
                    d_e = max(0, e_gain - last_e)
                    h_t = h.get("t") or (base_start + h.get("elapsed", 0.0))
                    for r_idx in range(last_r + 1, curr_r + 1):
                        attack_nums.append(r_idx)
                        labels.append(f"Atk #{r_idx}")
                        if r_idx == curr_r:
                            gold.append(d_g)
                            elixir.append(d_e)
                            total.append(d_g + d_e)
                        else:
                            gold.append(0)
                            elixir.append(0)
                            total.append(0)
                        elapsed.append(h.get("elapsed", 0.0))
                        timestamps.append(float(h_t))
                        times_ist.append(datetime.fromtimestamp(float(h_t), tz=IST).strftime("%I:%M:%S %p") if float(h_t) > 0 else "")
                    last_r = curr_r
                    last_g = g_gain
                    last_e = e_gain

            return {
                "count": len(attack_nums),
                "attack_nums": attack_nums,
                "labels": labels,
                "gold": gold,
                "elixir": elixir,
                "total": total,
                "elapsed": elapsed,
                "timestamps": timestamps,
                "times_ist": times_ist
            }


