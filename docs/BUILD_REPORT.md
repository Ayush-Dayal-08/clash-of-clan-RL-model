# ranked_rl/ Build Report — Clash of Clans Ranked-Mode Attack AI

> **Engineering record of an autonomous AI build session** — `Ayush-Dayal-08/clash-of-clan-RL-model`, branch `main`, 2026-12-19 → 2026-12-21.
> Author: Z.ai build agent. All numbers below are copied from actual command output, re-verified fresh on **2026-12-21** (`141 passed in 23.24s`, exit code 0).

---

## 1. Executive Summary

This session delivered the complete, self-contained **`ranked_rl/` package (Phases 0–8)** implementing the Ranked Mode attack AI specified in `docs/RANKED_RL_AI_MASTER_BLUEPRINT.md`: ranked-base screenshot parsing into a 50x50 grid (55 building classes), hidden trap and clan-castle prior inference, a hybrid decision brain (test-time planner search + ~13k-weight neuroevolution policy + masked PPO), a Gymnasium training environment, 2–5 Hz live battle tracking, and humanized execution routed strictly through the existing root `human_mouse.py` / `input_sender.py` (WindMouse).

**State at delivery:**

| Dimension | Verdict |
| :--- | :--- |
| Implementation | 53 tracked files, 9,626 LOC, 8 module groups (all of Phases 0–8) |
| Verification | **141 / 141 pytest green** on headless Linux (mock-safe; no Windows, APK, or weights needed) |
| GitHub `main` | Complete **Phase 0** (12 files, byte-verified), head `5322d60` |
| Remaining 42 files | Delivered as a verified git bundle + patch series (9 commits, base `19bf99a`); merge confirmed conflict-free |
| Root files modified | **Zero** (constraint 1 held) |
| Fabricated data | **Zero** — every missing external asset is explicitly `BLOCKED`, never invented |

The evidence discipline required by the directive was maintained end to end: `RESULTS.md` separates **mock-verified** numbers (plumbing proven against deterministic mock backends) from **BLOCKED** items (gated on user-supplied assets). No win-rate or three-star claims were made anywhere without native `libg.so` evidence, and no such evidence exists yet.

## 2. Directive and Hard Constraints

The build directive required a **repo-scoped, independent package** with eight hard constraints. Each was honored:

1. **No modification of root files** (`autoclicker.py`, `main_brain.py`, `fresh_brain/`, `brain/`, `hand/`, `home_village/`, `sequences/`, `templates/`, root `requirements.txt`) — root modules are imported only through the read-only lazy seam `ranked_rl/_root_seams.py`. Verified: zero root diffs in every commit.
2. **New code confined to `ranked_rl/` (+ `docs/`)**; external reference clones live in gitignored `external/`.
3. **Repository-relative paths only** — `paths.py` anchors every lookup to the repo root; no absolute paths anywhere.
4. **Windows GUI imports lazy/injectable** — every Win32/GUI dependency sits behind import seams so the whole package runs headless on Linux (proven by CI).
5. **No reading, injecting, or patching of BlueStacks or CoC process memory** — `libg.so` native parity is exercised strictly offline (WSL2/Docker/Android x86-64 VM) via the NathanNT replay engine.
6. **No hardcoding or fabricating missing data** — GlobalIDs, APK hashes, unit stats, and model weights are either resolved from verified sources or flagged `BLOCKED` with exact user instructions. The vision catalog resolves **49/55 classes from verified sources only**; the 6 unresolved classes (`SW` Super Wizard Tower, `RT` Revenge Tower, `FC` Firecracker Tower, `PK` Spiky Tower, `SB` Squad Barracks, `GG` Giga Bomb) stay explicitly `UNRESOLVED` until the APK sync runs.
7. **No secrets or oversized binaries committed** — `.env.example` documents keys; weights/APK/rootfs paths go in gitignored `.env`.
8. **`configs/locked_army.json` locked before gates** — the army was built only from verified IDs plus the player's real levels extracted from `config/village_raw_data.json` (Root Rider 3, Yeti 3, Healer 10, …).

**Runtime split** (as directed): build on a headless Linux cloud sandbox; execution on the user's Windows host (i5-1235U, no CUDA) against BlueStacks; heavy training delegated to Vast.ai/RunPod CUDA hosts via `brain/train_vast.sh`.

## 3. System Architecture

The package is layered in eight module groups; data flows top to bottom:

```
Phase 0  Shared Foundation      paths.py, constants.py, _root_seams.py, configs/
   |
Phase 1  Data Pipeline          sync_apk_db.py, army_sync.py, village_raw_adapter.py
   |
Phase 2  Vision Parser          calibrate_diamond.py, id_adapter.py, parse_base.py, deploy_mask.py
   |
Phase 3  Trap / CC Priors       trap_prior.py
   |
Phase 4-5 Simulation + RL Env   engine_client.py, modifiers.py, robust_eval.py, gym_env.py
   |
Phase 6  Hybrid Brain           planner_search.py, neuro_policy.py, ppo_trainer.py, train_vast.sh
   |
Phase 7  Safe Live Runner       emergency_stop.py, executor.py, live_controller.py
   |                             (-> root human_mouse.py / input_sender.py, read-only seam)
   v
Phase 8  Evaluation & Evidence  bench_vision.py, bench_offline.py, bench_fc_replay.py, RESULTS.md
```

Two design decisions made the whole package testable headlessly:

- **Mock-vs-native backend split.** `sim/engine_client.py` exposes a deterministic `MockEngine`/`MockBattle` (stepwise, 16 ms ticks) and a native backend that shells out to the NathanNT replay engine. Every consumer (gym env, robust eval, benches, controller tests) is backend-agnostic, so the full pipeline runs without any blocked asset.
- **Root seams.** `_root_seams.py` lazily imports the root human-input modules and allows injection of test doubles; Phase 7's dry-run executor tests use injected fakes, so no mouse is ever moved in CI.

## 4. Phase-by-Phase Build Record

| Phase | Scope delivered | Gate result |
| :--- | :--- | :--- |
| **0** | Package scaffold, repo-relative `paths.py`, shared constants (native engine protocol, tile conversion, 55-class catalog, 24 landing zones), runtime check scripts, README/RESULTS | 8/8 tests |
| **1** | LZMA1 CSV decoder (exact port of NathanNT `decode_logic.py`), `sync_apk_db.py` game-DB builder, CopyArmy link decoder, `village_raw_adapter.py`, locked army + ranked profile configs | 20/20 cumulative |
| **2** | Diamond homography calibration, 55-class `id_adapter.py`, `parse_base.py` (lazy torch + synthetic backends, constraint enforcement, uncertainty flags), deploy mask (halo rule + red-edge exterior flood fill) | 48/48 cumulative |
| **3** | `trap_prior.py`: defense-only Procrustes matching (similarity **0.9095** under ±1-tile jitter, above the 0.90 gate), 10 CC presets, gap-candidate optimizer | 59/59 cumulative |
| **4** | Pluggable mock/native `engine_client.py` (stepwise `MockBattle` core), NathanNT-exact `modifiers.py` (ranked/Legend multipliers), `robust_eval.py` p10 robustness (robust.js LCG/percentile port) | 80/80 cumulative |
| **5** | Gymnasium env: Dict observation `(11, 50, 50)` + global features, strict action masking, reward shaping with 4 penalties, Stage 1/2 curriculum; passes `gymnasium.utils.env_checker.check_env` | 99/99 cumulative |
| **6** | `planner_search.py` (24 landing zones, wave fan-out), 12,965-weight neuroevolution policy with atomic checkpoints (exact neuro.js port), masked PPO trainer (5,162,412 params) + Vast.ai launcher | 115/115 cumulative |
| **7** | F12 emergency stop, safe executor (normalized buttons, pre-click focus/bounds guards, post-click verification), 2–5 Hz HUD tracker, closed-loop scout → plan → execute controller with `--mode/--gate` CLI | 135/135 cumulative |
| **8** | Vision benchmark (synthetic G1 loop, weights-independent CI mode), offline G2/G3 harness, FC-replay G4 harness, RESULTS.md evidence contract | **141/141** |

Notable defects caught and fixed during the build (all covered by regression tests): the LZMA1 property byte in the test compressor never flushed; `by_name` lookups are lowercase; `locked_army.json` stored `siege` as an object rather than a list; raw village rows use `cnt` aggregation (52 rows → 121 buildings, 20 rows → 47 traps, ~325 walls) requiring per-instance position queues and an occupancy-grid first-fit packer; a double-division-by-44 bug in the iso-affine basis plus a transposed matmul in `calibrate_diamond.py`; trap blocking inverted and RGB-vs-BGR in mask tests; defense-only Procrustes matching (walls amplified the disparity metric); the robust.js p10 index is `floor(p*len)` = 1 for 10 values; inverted fan-out direction in `to_orders`; masked-entropy `0 * -inf` NaN; stride-2 conv producing 25x25 tile logits needing an upsample to 50x50; a closure import bug and a hardcoded 3-minute combat loop in the controller; and a trailing-comma bug that made a layout dict a tuple in the Phase 8 test.

## 5. Test Evidence (executed commands, exit codes)

Fresh full-suite run for this report (2026-12-21): `python -m pytest ranked_rl -q --tb=no` → **`141 passed in 23.24s`**, exit code **0**.

Per-test-file breakdown (each command actually run for this report):

| Command | Result |
| :--- | :--- |
| `pytest ranked_rl/tests/test_phase0_scaffold.py -q` | 8 passed in 3.31s |
| `pytest ranked_rl/tests/test_data_pipeline.py -q` | 12 passed in 1.80s |
| `pytest ranked_rl/tests/test_id_adapter.py -q` | 10 passed in 1.43s |
| `pytest ranked_rl/tests/test_homography_and_mask.py -q` | 18 passed in 0.45s |
| `pytest ranked_rl/tests/test_trap_prior.py -q` | 11 passed in 1.43s |
| `pytest ranked_rl/tests/test_robust_eval.py -q` | 21 passed in 1.49s |
| `pytest ranked_rl/tests/test_gym_env_smoke.py -q` | 19 passed in 2.19s |
| `pytest ranked_rl/tests/test_phase6_brain.py -q` | 16 passed in 12.15s |
| `pytest ranked_rl/tests/test_executor_dry_run.py -q` | 20 passed in 4.50s |
| `pytest ranked_rl/tests/test_phase8_eval.py -q` | 6 passed in 0.82s |

The nine evidence commands recorded in `ranked_rl/RESULTS.md` (also on GitHub main), with their recorded exit codes: full pytest suite (exit 0, 141 passed); `check_runtime.py` (exit 0, correctly reports overall `BLOCKED` while confirming all Python deps, all 6 root seams, and all 5 external clones present); `verify_reference_wrapper.py` (exit **3** — `G0 BLOCKED`, refuses to fake a pass without APK + NDK r30 + Bionic rootfs); `sync_apk_db.py` (exit **3** — `BLOCKED: no APK supplied`); `army_sync.py --levels-from-raw` (exit 0 — locked army updated with real player levels); `bench_offline.py --stage stage_1_known --backend mock --runs 12` (exit 0 — planner_search p10 **74.29** > neuro_policy 67.86 > random 59.11, `g2_gate: true`); `ppo_trainer.py --smoke-test` (exit 0 — masked PPO forward/backward/step, loss −0.568, entropy 9.43, 5,162,412 params); `bench_vision.py` synthetic mode (exit 0 — building F1 1.00, wall F1 1.00, tile error 0.0, `g1_pass: true`); `neuro_policy.py train --generations 2 --population 4 --runs 2` (exit 0 — atomic checkpoint saved and resumed, genome = 12,965 weights).

**These are mock-verified plumbing numbers, not game performance.** Native parity requires G0.

### Gate status (G0–G5)

| Gate | Meaning | Status |
| :--- | :--- | :--- |
| G0 | Native `libg.so` reference parity (3 stars / 100% / `finalTick == 1316` x3) | **BLOCKED** — needs APK 19.32.4 + NDK r30 + Bionic rootfs |
| G1 | Real screenshot parsing | **BLOCKED (real)** / mock-verified (synthetic CI mode, F1 = 1.00/1.00) — needs `rilevatore.pt` + `muri.pt` + calibration + ≥5 BlueStacks screenshots |
| G2 | Offline Stage-1 planning | **mock-verified** (planner_search p10 74.29 vs random 59.11) — native confirmation pending G0 |
| G3 | Offline Stage-2 curriculum | **mock-verified harness** (random CC presets, trap randomization, ±1 tile / ±0.2 s noise, fog-of-war) |
| G4 | Live Friendly Challenges | **BLOCKED** — needs Windows host; dry-run → supervised live; `bench_fc_replay.py` harness ready |
| G5 | Live Ranked Mode | **BLOCKED by design** — refuses to arm without `--gate g5` + a verified F12 kill switch |

## 6. Incident Log — Remote Transmission Corruption

During the Phase 0 push to GitHub (via the MCP file API), a real corruption was caught:

1. **Detection.** Byte-level comparison of the pushed tree against the local build showed that `ranked_rl/scripts/verify_reference_wrapper.py` line 85 had been rewritten in transit into **syntactically invalid tuple unpacking** — remote `main` carried broken code, and the Phase 0 subprocess test failed against it (exactly what that test was designed to catch).
2. **First fix attempt still bad.** The fix commit `c1d6b5e` was intended to restore list unpacking, but its JSON payload again carried the tuple form on line 85. The corruption was re-introduced by the transport encoding of the payload, not by the source file.
3. **Real fix.** Commit `5322d60` restructured the code to avoid the fragile star-unpacking pattern entirely (conditional resident-runtime args hoisted into a plain list). Remote verified valid.
4. **Convergence.** The local tree was synced to the remote variant, the full suite re-run (**141/141**), and all 12 overlapping Phase 0 files verified **byte-identical** (`cmp`) between the bundle head and remote `main` — which is what guarantees the conflict-free merge below.

A second, smaller divergence was caught the same way: the pushed `README.md` had been ASCII-normalized (em-dashes → hyphens; 10,195 vs 10,223 bytes), which would have caused an add/add conflict when applying the bundle. Local docs were re-normalized to match and the handoff bundle regenerated (7 → 9 commits).

**Lesson applied:** every remote push is now verified by byte-diff against the local tree, and no file is considered "pushed" until identical.

## 7. Delivery State and Merge Guide

- **On GitHub `main` now:** complete Phase 0 — `ranked_rl/{__init__,paths,constants}.py`, `_root_seams.py`, `requirements.txt`, `.env.example`, `README.md`, `RESULTS.md`, `scripts/{check_runtime,verify_reference_wrapper}.py`, `tests/{__init__,conftest,test_phase0_scaffold}.py` (12 files, head `5322d60`).
- **In the verified handoff** (paths relative to the delivered `download/` folder): `ranked_rl_full.bundle` — a git bundle of the 9 build commits (base = repo main @ `19bf99a`) — plus `0001..0009-*.patch` format-patch equivalents and a README with the merge guide.

Merge locally (~30 seconds, repo root):

```bash
git fetch /path/to/ranked_rl_full.bundle main:ranked-rl-build
git merge ranked-rl-build -m "ranked_rl: Phase 0-8 build (mock-safe, 141/141 tests)"
python -m pytest ranked_rl/tests -q        # expect: 141 passed
git push origin main
```

The merge is **conflict-free**: every Phase 0 file already on `main` was verified byte-identical to the bundle branch, so the add/add pairs auto-resolve. Alternatively, reply **"continue"** in the build session and the remaining phases are pushed to `main` in batches with the same byte-exact content.

## 8. BLOCKED Items — What You Must Supply

The code deliberately refuses to fabricate values for these (scripts exit 3 with the exact missing asset):

1. **APK 19.32.4** (versionCode 190032005, SHA-256 `99b5441d2a85602801d3eedb14f37240641716f6e295c1c8a8dac5809d210bb0`) → set `CLASH_APK_PATH` in `ranked_rl/.env`, then `python ranked_rl/data/sync_apk_db.py`. Unlocks: real game database + battle modifiers, the 6 `UNRESOLVED` vision classes, and the documented root-DB gaps (buildings `1000106`, traps `12000020`, helpers `93000000-93000003`, equipment `90000062-90000063`, 32 `buildings2`, 4 `traps2`) — the root `coc_game_data.json` itself stays untouched.
2. **Android NDK r30 + Android 14 API 34 x86-64 Bionic rootfs tar** → in WSL2 run NathanNT `tools/clash-replay/export_bionic.py`, set `BIONIC_TAR`, then `python ranked_rl/scripts/verify_reference_wrapper.py` for G0 (native parity: 3 stars / 100% / `finalTick == 1316` x3 + TH19 Archer variant).
3. **Detector weights** `rilevatore.pt` (~57 MB) + `muri.pt` (~58 MB) → copy into `ranked_rl/data/external_weights/` (gitignored), run `calibrate_diamond.py --interactive`, then `bench_vision.py --backend divito` for G1.
4. **Windows BlueStacks host** (with the `keyboard` package for F12) → run the Phase 7 dry-run pipeline first, then supervised Friendly Challenges (G4); only then supervised Ranked (G5).

Safety invariants re-verified before any live run: F12 kill switch armed, focus/bounds guards active, `libg.so` strictly offline in WSL2/Docker, no live process-memory access anywhere, all input humanized through root `human_mouse.py`/`input_sender.py`, weekly Ranked attack cap never spent on pipeline tests.

## 9. Commit History

Local build commits (in the bundle; full SHAs):

| SHA | Subject |
| :--- | :--- |
| `12e7fea4dc5ced343f23c16b43a269ff9a08506d` | Phase 0 — package scaffold, shared constants, runtime checks, README/RESULTS |
| `cf024490321c4e9bf2f09f4f819a7f788e714ee2` | Phase 1 + Phase 8 — APK data pipeline, army sync, village adapter, eval harnesses |
| `47fa320f2ec134eb6e1196b6dea14fb8c0a079d8` | Phase 2 + Phase 3 — vision parser, id adapter, deploy mask, trap priors |
| `1d1a5fc385f742714a66118894f6f03f454476a6` | Phase 4 + Phase 5 — sim client, ranked modifiers, robust p10 eval, gymnasium env |
| `049ae23a9872e45abd7a978ebbd46c45bdf7128a` | Phase 6 — planner search, 13k-weight neuro policy, masked PPO, vast launcher |
| `6ff5dd7f5df72594df5392132d0d2ff7a73aa1d6` | Phase 7 — safe executor, emergency stop, 2–5 Hz live tracker, closed-loop controller |
| `d21ff5d3e0ea6231a39b47c41db2caf9164c206d` | live_controller CLI entry point (`--mode/--gate`) + doc corrections |
| `8594b4e7d7bfb68fe43c83ea0559643b70839d88` | sync docs to pushed remote variants (ASCII-safe typography) |
| `bd289d8e282f52212b491b5bd7278745fe7f2e41` | sync verify_reference_wrapper to remote hoisted-variable variant |

Remote `main` commits pushed via MCP during the session: `0e420c3` (Phase 0 first batch), `7d1daf0` (Phase 0 second batch), `dd79ad3` (evidence docs), `5eda1df` (runtime scripts + Phase 0 test — closed Phase 0 on main), `c1d6b5e` (first wrapper fix — still carried the corruption), `5322d60` (final wrapper fix — valid, verified).

## 10. Next Steps (strict order — never skip to Ranked)

1. Supply the APK → run `sync_apk_db.py` → re-run the suite (stays green) → G0 wrapper in WSL2.
2. Supply detector weights → calibrate → `bench_vision.py --backend divito` (G1).
3. Offline training on mock judge for plumbing; switch `train_vast.sh --backend native` after G0 (G2/G3 headline numbers).
4. Windows host: `live_controller.py --mode dry-run` → supervised Friendly Challenges with `bench_fc_replay.py` (G4).
5. Only after G0–G4: `live_controller.py --mode live --gate g5` (F12 kill switch verified first).

Full hand-off checklist with exact commands lives in `ranked_rl/RESULTS.md` § 6 (also on GitHub main).
