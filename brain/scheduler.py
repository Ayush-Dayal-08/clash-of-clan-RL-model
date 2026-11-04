"""
Preemptive Priority Scheduler: Manages VIP priority queue and prevents Global System Deadlock.
Enforces Priority-0 Main TH17 preemption and 'Always-One-Active-Sink' candidate selection.
"""

from typing import List, Optional, Tuple, Dict, Any
import time
from brain.memory import GlobalMemoryGraph
from spine.contracts import AccountSnapshot

MIN_SESSION_SEC = 9000.0  # 2.5 hours minimum session length

class PreemptiveScheduler:
    def __init__(self, memory_graph: GlobalMemoryGraph):
        self.mem = memory_graph
        self.session_start_time: float = time.time()
        self.current_tag: Optional[str] = None

    def start_session(self, account_tag: str) -> None:
        """Mark the start of an active playing session for an account."""
        self.current_tag = account_tag
        self.session_start_time = time.time()

    def get_session_elapsed_sec(self) -> float:
        return time.time() - self.session_start_time

    def should_preempt_current_session(self) -> Tuple[bool, str]:
        """
        Check if the VIP Main account (Priority 0) needs immediate attention.
        Returns (should_preempt, reason).
        """
        main_acc = self.mem.get_main_account()
        if not main_acc:
            return False, "No main account configured"

        # If currently playing the main account, no preemption needed
        if self.current_tag == main_acc.tag:
            return False, "Currently playing Main account"

        # PREEMPTION CONDITION 1: Main account has a free builder!
        if main_acc.free_builders > 0:
            return True, f"VIP Preemption: Main TH17 has {main_acc.free_builders} free builder(s) waiting!"

        # PREEMPTION CONDITION 2: Main account's earliest builder finishes in <= 5 minutes
        if main_acc.earliest_free_sec > 0 and main_acc.earliest_free_sec <= 300.0:
            return True, f"VIP Preemption: Main TH17 builder unlocking in {main_acc.earliest_free_sec/60:.1f} minutes!"

        return False, "Main account still in safe break window"

    def select_next_account(self) -> AccountSnapshot:
        """
        Select the optimal next account to switch to.
        Honors VIP preemption first, then applies 'Always-One-Active-Sink' scoring.
        """
        # 1. Check VIP Main Preemption First
        main_acc = self.mem.get_main_account()
        if main_acc:
            preempt, reason = self.should_preempt_current_session()
            if preempt or (self.current_tag != main_acc.tag and main_acc.free_builders > 0):
                return main_acc

        all_accs = self.mem.get_all_accounts()
        if not all_accs:
            raise RuntimeError("No accounts available in Global Memory Graph!")

        # 2. Filter available feeder candidates (exclude current if multiple exist)
        candidates = [a for a in all_accs if a.tag != self.current_tag]
        if not candidates:
            candidates = all_accs

        # 3. Apply "Always-One-Active-Sink" Scoring:
        # Score = (Free Builders * 100) + (Unmaxed Walls * 2) - (0 Walls Penalty)
        def score_candidate(acc: AccountSnapshot) -> float:
            score = 0.0
            # Higher free builders = more immediate action
            score += acc.free_builders * 100.0
            
            # Massive bonus for having unmaxed walls (can absorb 2.5h farming loot!)
            if acc.unmaxed_walls_count > 0:
                score += min(150.0, acc.unmaxed_walls_count * 2.0)
            else:
                # Penalty: Loot-locked (e.g. Acc 3 with 0 unmaxed walls)
                score -= 200.0

            # Favor accounts with higher TH if wall deficit is equal
            score += acc.th_level * 5.0
            return score

        best_candidate = max(candidates, key=score_candidate)
        return best_candidate
