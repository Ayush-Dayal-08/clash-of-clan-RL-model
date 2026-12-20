"""
run_fresh_brain.py — Entrypoint for the Brand-New 24/7 Single-Account Fresh Brain
=================================================================================
Usage:
  python run_fresh_brain.py                   # Launch GUI Control Center (uses saved config)
  python run_fresh_brain.py --live            # Launch GUI in LIVE BlueStacks mode
  python run_fresh_brain.py --headless --live # Run 24/7 headless terminal runtime
"""

import argparse
import logging
import os
import sys
import time

os.makedirs("logs", exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.FileHandler(os.path.join("logs", "fresh_brain.log"), encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)


def main():
    parser = argparse.ArgumentParser(description="Fresh Brain — 24/7 Single-Account Village Manager")
    parser.add_argument("--live", action="store_true", help="Enable LIVE BlueStacks execution mode")
    parser.add_argument("--dry-run", action="store_true", help="Force DRY-RUN simulation mode")
    parser.add_argument("--headless", action="store_true", help="Run 24/7 in terminal without Tkinter GUI")
    parser.add_argument("--autostart", action="store_true", help="Automatically start 24/7 loop on GUI launch")
    args = parser.parse_args()

    live_override = True if args.live else (False if args.dry_run else None)

    from fresh_brain.engine import FreshBrainEngine
    engine = FreshBrainEngine(live_mode=live_override)

    if args.headless:
        print("=" * 64)
        print("   FRESH BRAIN — 24/7 SINGLE-ACCOUNT AUTONOMOUS RUNTIME")
        print(f"   Independent Computer OS Clock: {engine.os_clock.now_formatted()}")
        print(f"   Mode: {'LIVE BlueStacks' if engine.config.live_mode else 'DRY-RUN'}")
        print("   Press Ctrl+C to stop cleanly.")
        print("=" * 64)
        engine.start()
        try:
            while engine.is_running:
                time.sleep(1.0)
        except KeyboardInterrupt:
            print("\nStopping Fresh Brain cleanly...")
        finally:
            engine.stop()
    else:
        from fresh_brain.ui import FreshBrainUI
        ui = FreshBrainUI(engine=engine)
        if args.autostart:
            ui.root.after(400, engine.start)
        ui.run()


if __name__ == "__main__":
    main()
