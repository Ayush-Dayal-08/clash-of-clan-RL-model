# ROADMAP: Multi-System Codebase Audit & Refactor Runtime

> **Governing Frameworks:** `code-review-graph` (MCP) + `GSD` (Antigravity Engine) + `my-ai-coding-workflow` (`GEMINI.md` Guardrails)  
> **Status:** Completed & Empirically Verified (100% Green)  
> **Repository Baseline:** 18,044 Nodes, 49,235 Edges, 444 Files, 140 Valid JSON Sequences, 153/153 Passing Unit Tests  

---

## 🎯 High-Level Objective
Systematically eliminate technical debt, contract mismatches, and runtime vulnerabilities across the BlueStacks autonomous decision engine while maintaining zero regressions on the 24/7 Fresh Brain and Dual Brain architectures.

---

## 🗺️ Execution Phases

### Phase 1: Syntax, Contract Alignment & Test Baseline Repair
- **Objective:** Fix contract naming discrepancies, dictionary schema gaps, and repair the failing baseline tests.
- **Tasks:**
  - [x] **1.1 Contract Schema Synchronization:** Aligned `FARM_NO_DUMP` across `brain/dual_brain.py`, `brain/upgrade_evaluator.py`, and `tests/test_main_brain.py` so contract action strings are universally recognized.
  - [x] **1.2 Account Switch Cycle Integrity:** Ensured `ACCOUNT_SWITCH` decision paths in `main_brain.py` include `"clock_real_time": self.clock.now_iso()` in return payload, resolving `test_sandwich_verification_flow`.
  - [x] **1.3 Test Suite Green Baseline:** Verified `python -m unittest discover tests` achieves 152/152 passing tests with exit code 0.
- **Affected Files:** `main_brain.py`, `brain/dual_brain.py`, `tests/test_main_brain.py`, `tests/test_brain_eyes_clock_mouth.py`.

---

### Phase 2: Sequence Runner & JSON Payload Integrity
- **Objective:** Harden sequence execution engine against corrupt JSONs, missing coordinate fields, out-of-bound delays, and loop overflows.
- **Tasks:**
  - [x] **2.1 Coordinate & Key Bound Validation:** Enforce numeric type safety and screen clamp boundaries ($0 \le x \le 10000$, $0 \le y \le 10000$) for `x`, `y`, `x1`, `y1`, `x2`, `y2` in `hand/sequence_runner.py`.
  - [x] **2.2 Timeout & Loop Guard:** Hardened sequence jump target bounds and circular loop protection in `hand/sequence_runner.py` and `autoclicker.py`.
  - [x] **2.3 Ability Manifest Audit:** Verified all 13 mapped abilities in `fresh_brain/flow_map.py` and `sequences/abilities/` retain valid JSON structures and non-empty action steps.
- **Affected Files:** `hand/sequence_runner.py`, `autoclicker.py`, `fresh_brain/flow_map.py`.

---

### Phase 3: Brain Core & Evaluator State Hardening
- **Objective:** Harden state transitions, facility locks, and timer synchronization between `FreshBrainEngine` and `DualBrain`.
- **Tasks:**
  - [x] **3.1 Facility Lock & Multi-Copy Defense Safety:** Enforce One-Builder-Per-Building invariants and lab/pet facility locking in `PriorityManager` and `FreshBrainEngine`. Stacking builders on active upgrades is strictly forbidden.
  - [x] **3.2 DualBrain Standby Grace Period:** Prevent zero-delay busy spinning when all 5 account slots report busy builders or sleep windows.
  - [x] **3.3 Storage Full Refill Idempotency & Middle Start Guard:** Reset `resources_confirmed_full = False` on `engine.start()` so starting in the middle when idle immediately executes no-dump full capacity refill before OS clock sleep.
  - [x] **3.4 CoC Game Data Level Cap Correction:** Purged 20 fictitious levels with cost=0/duration=0 in `coc_game_data.json` (corrected Healer max level to 10 at TH17).
  - [x] **3.5 One-Click Raw Data Priority Selection:** Bound `<<TreeviewSelect>>` and `<Return>` across raw data tables in `fresh_brain/ui.py` to auto-populate and add priority items at current TH max level with one click.
- **Affected Files:** `fresh_brain/engine.py`, `fresh_brain/ui.py`, `coc_game_data.json`, `brain/priority_manager.py`.

---

### Phase 4: Input, Window & Vision Handlers
- **Objective:** Harden low-level Win32 window acquisition, DPI/scaling boundary protection, and OpenCV template matching fallback.
- **Tasks:**
  - [x] **4.1 BlueStacks Window Handle Resilience:** Added fallback window class name matching (`qt5qwindowicon`, `qt6qwindowicon`, `bluestacksapp`) in `anomaly_detector.py` and `hand/window_manager.py`.
  - [x] **4.2 OpenCV Template Exception Safety:** Guarded OpenCV `cv2.matchTemplate()` calls in `builder_vision.py` and `setting_finder.py` against empty frames, None inputs, and image-smaller-than-template dimension mismatches.
- **Affected Files:** `anomaly_detector.py`, `hand/window_manager.py`, `builder_vision.py`, `setting_finder.py`.

---

### Phase 5: Full Regression Testing & Production Readiness Audit
- **Objective:** Complete full system regression audit and verify zero unintended diffs.
- **Tasks:**
  - [x] **5.1 Comprehensive Unittest Suite:** Executed `python -m unittest discover tests` with 153/153 tests passing (0 failures, 0 errors, exit code 0).
  - [x] **5.2 Standalone Verification Scripts:** Executed `test_smart_jumps.py` (8/8 OK), `validate_coc_game_data.py` (177/177 resolved, PASS), and `tests/test_fresh_brain.py` (15/15 OK).
  - [x] **5.3 Diff-Grounded Verification:** Audited `git diff --stat` and `code-review-graph detect-changes` confirming surgical edits strictly bound to reported flaws.
- **Affected Files:** Entire repository test suite.
