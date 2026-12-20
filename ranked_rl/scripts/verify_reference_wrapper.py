#!/usr/bin/env python3
"""Wrapper for NathanNT `tools/clash-replay/verify_reference.py` (Phase 0 / G0).

The pinned native runtime check must run inside WSL2 (Ubuntu) or Linux Docker:

    python3 -B tools/clash-replay/verify_reference.py \
      --apk /path/to/Clash-19.32.4.apk \
      --ndk  /path/to/android-ndk-r30 \
      --resident-runtime /path/to/android-api34-x86_64.tar

This wrapper refuses to fake a pass: it shells out to the real upstream script when
the external clone and the pinned assets exist, and otherwise prints the exact
BLOCKED setup instructions (exit code 3) so nothing silently pretends G0 passed.

Usage (WSL2, repo root)::

    python3 ranked_rl/scripts/verify_reference_wrapper.py
    python3 ranked_rl/scripts/verify_reference_wrapper.py --runs 3

G0 pass gate (blueprint Phase 0): three consecutive reference runs return
``3 stars, 100% destruction, finalTick == 1316`` plus the TH19 Archer Town Hall
variant check.  Record measured sims/sec separately with NathanNT ``benchmark.py``.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import paths  # noqa: E402


BLOCKED_EXIT = 3


def _missing_assets() -> list[str]:
    missing = []
    script = paths.NATHANNT_DIR / "tools" / "clash-replay" / "verify_reference.py"
    if not script.is_file():
        missing.append(f"NathanNT clone missing ({script}); "
                       "git clone https://github.com/NathanNT/clash-battle-engine external/clash-battle-engine")
    if paths.apk_path() is None:
        missing.append(f"CLASH_APK_PATH not configured in ranked_rl/.env "
                       f"(pinned universal APK {paths.PINNED_APK_VERSION}, "
                       f"SHA-256 {paths.PINNED_APK_SHA256})")
    if paths.bionic_tar_path() is None:
        missing.append("BIONIC_TAR not configured in ranked_rl/.env "
                       "(export Android 14 API 34 x86-64 Bionic rootfs via "
                       "external/clash-battle-engine/tools/clash-replay/export_bionic.py)")
    return missing


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=3, help="upstream defaults to 3 consecutive checks")
    parser.add_argument("--json", action="store_true", help="print result summary as JSON")
    args, upstream_args = parser.parse_known_args()

    missing = _missing_assets()
    if missing:
        message = {
            "status": "BLOCKED",
            "gate": "G0",
            "missing": missing,
            "instructions": [
                "1. In WSL2 (Ubuntu): git clone the NathanNT repo into <repo>/external/ (gitignored).",
                "2. Supply the pinned universal APK 19.32.4 (versionCode 190032005) and Android NDK r30.",
                "3. Export the Android 14 API 34 x86-64 Bionic userland tar (export_bionic.py).",
                "4. Set CLASH_APK_PATH / BIONIC_TAR in ranked_rl/.env, then re-run this wrapper.",
                "5. G0 passes only when the upstream script itself reports 3 stars / 100% / tick 1316.",
            ],
        }
        print(json.dumps(message, indent=2) if args.json else
              "G0 BLOCKED -- native runtime assets missing:\n  - " + "\n  - ".join(missing))
        return BLOCKED_EXIT

    script = paths.NATHANNT_DIR / "tools" / "clash-replay" / "verify_reference.py"
    resident_runtime = ["--resident-runtime", str(paths.bionic_tar_path())] if paths.bionic_tar_path() else []
    command = [sys.executable, "-B", str(script),
               "--apk", str(paths.apk_path()),
               *resident_runtime,
               *upstream_args]
    print("[verify_reference_wrapper] running:", " ".join(command))
    completed = subprocess.run(command)
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
