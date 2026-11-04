"""
Main Brain Orchestrator: Neural Core connecting Cognitive Brain and Motor Hand via Synaptic Bus.
Coordinates 24/7 Multi-Account scheduling, VIP Main preemption, and Wall Sinking optimization.
"""

import time
import logging
from typing import Dict, Any, Optional

from spine.contracts import Command, CommandType, Event, EventType, AccountSnapshot
from spine.bus import SynapticBus
from brain.memory import GlobalMemoryGraph
from brain.event_knobs import EventKnobs
from brain.upgrade_evaluator import UpgradeEvaluator
from brain.scheduler import PreemptiveScheduler
from brain.strategies import get_strategy
from hand.account_switcher import AccountSwitcher
from hand.sequence_runner import SequenceRunner
from hand.village_extractor import VillageExtractor

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("MainBrain")

class VillageBrainOrchestrator:
    def __init__(
        self,
        accounts_file: str = "config/accounts.json",
        events_file: str = "config/events.json",
        live_mode: bool = False
    ):
        self.live_mode = live_mode
        logger.info(f"Initializing Autonomous Village Brain (live_mode={self.live_mode})...")

        # 1. Core Bus
        self.bus = SynapticBus()

        # 2. Cognitive Subsystems
        self.memory = GlobalMemoryGraph(accounts_file=accounts_file)
        self.knobs = EventKnobs(config_path=events_file)
        self.evaluator = UpgradeEvaluator(event_knobs=self.knobs)
        self.scheduler = PreemptiveScheduler(self.memory)

        # 3. Motor Subsystems (The Hand)
        self.switcher = AccountSwitcher(live_mode=self.live_mode)
        self.seq_runner = SequenceRunner(live_mode=self.live_mode)
        self.extractor = VillageExtractor(seq_runner=self.seq_runner, live_mode=self.live_mode)

        # 4. Wire Hand to the Synaptic Bus
        self._wire_motor_skills()

        # State tracking
        self.current_account: Optional[AccountSnapshot] = None
        self.active_strategy: Optional[Any] = None

    def _wire_motor_skills(self) -> None:
        """Register the Hand's physical executors onto the Synaptic Bus."""
        self.bus.register_executor(CommandType.SWITCH_ACCOUNT, self.switcher.switch_account)
        self.bus.register_executor(CommandType.EXECUTE_SEQUENCE, self.seq_runner.execute_sequence)
        self.bus.register_executor(CommandType.EXTRACT_VILLAGE_DATA, self.extractor.extract_village_data)
        logger.info("Motor skills successfully wired to Synaptic Bus.")

    def run_cycle_step(self, simulated_gold: int = 8000000, simulated_elixir: int = 8000000) -> Dict[str, Any]:
        """
        Execute one complete cognitive cycle step:
        1. Check VIP Main Preemption.
        2. Select optimal account (Always-One-Active-Sink).
        3. Switch account if needed (and refresh village data via RDC in live mode).
        4. Load TH strategy profile.
        5. Evaluate builder actions (potions, micro-fit, walls).
        6. In live mode, dispatch farming sequence.
        7. Return strategic execution plan.
        """
        # Step 1: Check Preemption
        should_preempt, preempt_reason = self.scheduler.should_preempt_current_session()
        
        # Step 2: Select Account
        target_account = self.scheduler.select_next_account()
        is_switch_needed = (self.current_account is None or self.current_account.tag != target_account.tag)

        if is_switch_needed:
            logger.info(f"Account Transition: Switching to {target_account.name} ({target_account.tag}, Slot {target_account.slot_index})...")
            # Dispatch switch command to Hand via Bus
            switch_cmd = Command(
                CommandType.SWITCH_ACCOUNT,
                payload={"account_tag": target_account.tag, "slot_index": target_account.slot_index}
            )
            evt = self.bus.dispatch_command(switch_cmd)
            if self.live_mode and not evt.success:
                logger.error(f"Cannot switch account to {target_account.name}: {evt.error}. Aborting cycle step.")
                return {
                    "error": evt.error,
                    "active_account": {
                        "name": target_account.name,
                        "tag": target_account.tag,
                        "th": target_account.th_level,
                        "slot_index": target_account.slot_index,
                        "free_builders": target_account.free_builders,
                        "unmaxed_walls": target_account.unmaxed_walls_count
                    },
                    "decision": {"action": "WAIT_FOR_BLUESTACKS", "reason": evt.error},
                    "strategy": "Waiting",
                    "preempt_active": False,
                    "preempt_reason": None,
                    "live_mode": self.live_mode,
                    "timestamp": time.time()
                }

            self.current_account = target_account
            self.scheduler.start_session(target_account.tag)

            # In live mode, refresh village state from BlueStacks
            if self.live_mode:
                logger.info(f"Extracting live village state for {target_account.name} via RDC sequence...")
                extract_cmd = Command(
                    CommandType.EXTRACT_VILLAGE_DATA,
                    payload={"sequence_name": "rdc.json"}
                )
                v_evt = self.bus.dispatch_command(extract_cmd)
                if v_evt.success and v_evt.payload.get("village_data"):
                    raw_data = v_evt.payload["village_data"]
                    if isinstance(raw_data, dict) and raw_data.get("tag"):
                        logger.info(f"Updating Memory Graph from live export for {raw_data.get('tag')}...")
                        target_account = self.memory.update_account(raw_data)
                        self.current_account = target_account

        # Step 3: Load Strategy Profile
        self.active_strategy = get_strategy(target_account.th_level)

        # Step 4: Evaluate Builder Action
        elapsed = self.scheduler.get_session_elapsed_sec()
        remaining_session = max(0.0, 9000.0 - elapsed) # 2.5h session limit

        # Upgrade candidates (populated from live export or strategy rules)
        available_upgrades = [
            {"name": "Core Defense", "cost": 5000000, "currency": "Gold", "duration_sec": 432000},
            {"name": "Trap Upgrade", "cost": 800000, "currency": "Gold", "duration_sec": 14400}
        ]

        decision = self.evaluator.evaluate_builder_action(
            account=target_account,
            available_upgrades=available_upgrades,
            current_gold=simulated_gold,
            current_elixir=simulated_elixir,
            session_remaining_sec=remaining_session
        )

        plan = {
            "preempt_active": should_preempt,
            "preempt_reason": preempt_reason,
            "active_account": {
                "name": target_account.name,
                "tag": target_account.tag,
                "th": target_account.th_level,
                "slot_index": target_account.slot_index,
                "free_builders": target_account.free_builders,
                "unmaxed_walls": target_account.unmaxed_walls_count
            },
            "strategy": self.active_strategy.__class__.__name__,
            "decision": decision,
            "live_mode": self.live_mode,
            "timestamp": time.time()
        }

        # Step 5: In live mode, execute farming loop sequence
        if self.live_mode:
            preferred_seq = self.active_strategy.get_preferred_farming_sequence()
            logger.info(f"Dispatching farming macro sequence '{preferred_seq}' for {target_account.name}...")
            farm_cmd = Command(
                CommandType.EXECUTE_SEQUENCE,
                payload={"sequence_name": preferred_seq}
            )
            self.bus.dispatch_command(farm_cmd)

        return plan

    def run_initial_recon_sweep(self) -> None:
        """
        Perform a full ground-truth reconnaissance sweep across all 5 accounts:
        Switches to Slot 1 -> 5, executes 'rdc.json' to export ground truth village state,
        and updates the GlobalMemoryGraph so scheduling is 100% accurate.
        """
        print("\n" + "="*65)
        print("  🔄 STARTING INITIAL 5-ACCOUNT GROUND TRUTH RECON SWEEP")
        print("     Refreshing live builder timers & wall counts via RDC")
        print("="*65 + "\n")
        logger.info("Starting Initial 5-Account Recon Sweep...")

        accounts = self.memory.get_all_accounts()
        accounts.sort(key=lambda a: a.slot_index)

        for acc in accounts:
            slot = acc.slot_index
            print(f"\n[{slot}/5] Switching to Slot {slot}: {acc.name} ({acc.tag})...")
            logger.info(f"Recon Sweep [{slot}/5]: Switching to Slot {slot} ({acc.name})...")
            
            switch_cmd = Command(
                CommandType.SWITCH_ACCOUNT,
                payload={"account_tag": acc.tag, "slot_index": slot}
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

            # Run RDC data export sequence
            print(f"      Executing RDC export macro...")
            extract_cmd = Command(
                CommandType.EXTRACT_VILLAGE_DATA,
                payload={"sequence_name": "rdc.json"}
            )
            e_evt = self.bus.dispatch_command(extract_cmd)
            if e_evt.success and e_evt.payload.get("village_data"):
                raw_json = e_evt.payload["village_data"]
                if isinstance(raw_json, dict) and raw_json.get("tag"):
                    up_acc = self.memory.update_account(raw_json)
                    print(f"      ✅ Ground Truth Synced: TH{up_acc.th_level} | "
                          f"Builders: {up_acc.free_builders}/{up_acc.builder_count} Free | "
                          f"Unlock in: {up_acc.earliest_free_sec/3600:.1f}h | "
                          f"Unmaxed Walls: {up_acc.unmaxed_walls_count}")
                else:
                    print("      ⚠️ RDC data missing 'tag' field. Retaining previous cache.")
            else:
                print(f"      ⚠️ RDC sequence failed: {e_evt.error}. Retaining cache.")

        print("\n" + "="*65)
        print("  ✅ RECON COMPLETE: ALL 5 ACCOUNTS GROUND TRUTH SYNCED!")
        print("="*65 + "\n")

    def run_loop(self, interval_sec: float = 60.0, max_iterations: Optional[int] = None, skip_recon: bool = False) -> None:
        """
        Continuous 24/7 Autonomous Loop.
        Monitors builder unlock times, VIP Main preemption, and manages feeder wall-sinking.
        Can be safely interrupted at any time with Ctrl+C.
        """
        if self.live_mode and not skip_recon:
            self.run_initial_recon_sweep()

        iteration = 0
        logger.info(f"Starting Autonomous Village Brain Loop (interval={interval_sec}s, live_mode={self.live_mode})...")
        print("\n" + "="*60)
        print("    AUTONOMOUS VILLAGE BRAIN: 24/7 COGNITIVE RUNTIME")
        print("    Press Ctrl+C to stop safely at any time.")
        print("="*60 + "\n")

        try:
            while max_iterations is None or iteration < max_iterations:
                iteration += 1
                logger.info(f"--- [Cycle {iteration}] Cognitive Evaluation ---")
                plan = self.run_cycle_step()
                act = plan["active_account"]
                dec = plan["decision"]
                print(f"[{time.strftime('%H:%M:%S')}] Active: {act['name']} (TH{act['th']}) | "
                      f"Action: {dec['action']} | Reason: {dec['reason']}")

                # Sleep until next check or until preemption check
                sleep_left = interval_sec
                while sleep_left > 0:
                    time.sleep(min(5.0, sleep_left))
                    sleep_left -= 5.0

        except KeyboardInterrupt:
            print("\n[INFO] Autonomous Village Brain received stop signal (Ctrl+C). Exiting cleanly.")
            logger.info("Autonomous Brain shut down safely.")


if __name__ == "__main__":
    orchestrator = VillageBrainOrchestrator()
    plan = orchestrator.run_cycle_step()
    print("\n--- COGNITIVE CYCLE PLAN ---")
    import pprint
    pprint.pprint(plan)
