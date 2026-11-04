"""
Main Entry Point: Master Orchestrator for the Autonomous Village Brain.
Integrates 24/7 Cognitive Scheduling with Physical BlueStacks Motor Execution.
"""

import sys
import pprint
from main_brain import VillageBrainOrchestrator

HELP_TEXT = """
========================================================================
             CLASH OF CLANS AUTONOMOUS VILLAGE BRAIN
========================================================================
USAGE:
   python main.py [OPTIONS]

MODES & OPTIONS:
   --status            View real-time status of all 5 accounts (builders,
                       unlock timers, unmaxed walls, potion speeds).
   --sync / --recon    Cycle through all 5 accounts on BlueStacks, execute
                       RDC data export, and refresh all accounts in memory.
   --dry-run           Simulate one cognitive cycle step without touching
                       BlueStacks or moving the mouse (Default).
   --live              Start live autonomous control: runs initial 5-account
                       recon sweep, switches Supercell ID accounts, and farms.
   --no-recon          Skip the initial 5-account recon sweep in --live mode.
   --loop              Run continuously in a loop (press Ctrl+C to stop).
   --interval <sec>    Sleep interval between cycle checks in loop mode
                       (default: 60 seconds).
   --help              Display this help message.

EXAMPLES:
   python main.py --status           # Check cached account status
   python main.py --sync             # Re-collect live data from all 5 accounts
   python main.py                    # Dry-run cognitive evaluation
   python main.py --live             # Full live autonomous run (recon + loop)
========================================================================
"""

def main():
    if "--help" in sys.argv or "-h" in sys.argv:
        print(HELP_TEXT)
        return

    # Check for live mode flag
    live_mode = "--live" in sys.argv or "--sync" in sys.argv or "--recon" in sys.argv

    orchestrator = VillageBrainOrchestrator(live_mode=live_mode)

    # 1. Status mode
    if "--status" in sys.argv:
        print("\n=======================================================")
        print("          AUTONOMOUS VILLAGE BRAIN: LIVE STATUS        ")
        print("=======================================================")
        for acc in orchestrator.memory.get_all_accounts():
            print(f"[{acc.name}] Tag: {acc.tag} | TH: {acc.th_level} | Priority: P{acc.priority} | Slot: {acc.slot_index}")
            print(f"   Builders: {acc.free_builders}/{acc.builder_count} Free | Earliest Unlock: {acc.earliest_free_sec/3600:.1f}h")
            print(f"   Unmaxed Walls: {acc.unmaxed_walls_count} | Potion: {acc.potion_speed}x")
        print("=======================================================\n")
        return

    # 2. Standalone Recon Sweep mode
    if "--sync" in sys.argv or "--recon" in sys.argv:
        orchestrator.run_initial_recon_sweep()
        return

    # 3. Continuous loop mode (either --loop or --live)
    is_loop = "--loop" in sys.argv or live_mode
    skip_recon = "--no-recon" in sys.argv

    interval_sec = 60.0
    if "--interval" in sys.argv:
        try:
            idx = sys.argv.index("--interval")
            interval_sec = float(sys.argv[idx + 1])
        except (IndexError, ValueError):
            interval_sec = 60.0

    if is_loop:
        orchestrator.run_loop(interval_sec=interval_sec, skip_recon=skip_recon)
    else:
        # Single cycle step (dry-run)
        print("\n[INFO] Running single cognitive evaluation step (dry-run)...")
        plan = orchestrator.run_cycle_step()
        print("\n=======================================================")
        print("             COGNITIVE CYCLE DECISION PLAN             ")
        print("=======================================================")
        act = plan["active_account"]
        dec = plan["decision"]
        print(f"Target Account: {act['name']} ({act['tag']}) [Town Hall {act['th']}]")
        print(f"Strategy:       {plan['strategy']}")
        print(f"Preempt Status: Active={plan['preempt_active']} (Reason: {plan['preempt_reason'] or 'None'})")
        print(f"Builder Action: {dec['action']}")
        print(f"Reason:         {dec['reason']}")
        if "wall_dump_budget_gold" in dec:
            print(f"Wall Budget:    Gold: {dec['wall_dump_budget_gold']:,} | Elixir: {dec.get('wall_dump_budget_elixir', 0):,}")
        print("=======================================================\n")
        print("Full Plan Details:")
        pprint.pprint(plan)

if __name__ == "__main__":
    main()
