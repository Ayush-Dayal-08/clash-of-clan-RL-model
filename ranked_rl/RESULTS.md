# ranked_rl/ -- Results & Verification Evidence

> Generated `2026-12-21` on the headless Linux build sandbox (Python 3.12.16,
> numpy 2.1.3, OpenCV 4.13.0-headless, scipy 1.14.1, gymnasium 1.4.0, torch 2.16.0+cpu,
> pytest 9.0.2).  Every number below is copied from the *actual command output*
> run for this file; nothing is estimated.  All commands were executed from the
> repository root (`clash-of-clan-RL-model`, branch `main`).

Two evidence classes, kept strictly separate:

* **mock-verified** -- code paths exercised end-to-end against the deterministic
  `MockEngine`/synthetic backends.  These numbers prove the *plumbing* works;
  they are **not** game performance and must never be quoted as a win rate.
* **BLOCKED (live/native)** -- gated on user-supplied assets (pinned APK, Bionic
  rootfs, detector weights, BlueStacks host).  No value is fabricated for them.

---

## 1. Executed test evidence

| # | Command | Exit code | Result summary |
| :--- | :--- | :---: | :--- |
| 1 | `python -m pytest ranked_rl/tests -q` | **0** | **141 passed** in ~23 s (Phase 0 scaffold, data pipeline, id_adapter, homography+mask, trap prior, robust eval, gym env smoke, Phase 6 brain, executor dry-run, Phase 8 eval) |
| 2 | `python ranked_rl/scripts/check_runtime.py` | 0 | overall `BLOCKED` (correct): all Python deps OK, all 6 root seams present, all 5 external clones present; APK + Bionic tar + detector weights `BLOCKED`, docker `MISSING` |
| 3 | `python ranked_rl/scripts/verify_reference_wrapper.py` | **3** | `G0 BLOCKED -- native runtime assets missing` (APK 19.32.4 + NDK r30 + Bionic rootfs) -- refuses to fake a pass |
| 4 | `python ranked_rl/data/sync_apk_db.py` | **3** | `BLOCKED: no APK supplied` + exact setup steps |
| 5 | `python ranked_rl/data/army_sync.py --levels-from-raw` | 0 | locked army updated with the player's real levels (Root Rider 3, Yeti 3, Healer 10, ...) from `config/village_raw_data.json` |
| 6 | `python ranked_rl/eval/bench_offline.py --stage stage_1_known --backend mock --runs 12` | 0 | **mock-verified** G2 harness: planner_search p10 **74.29** > neuro_policy 67.86 > random 59.11 (`g2_gate: true`); mean 92.17 / 85.83 / 83.51 |
| 7 | `python ranked_rl/brain/ppo_trainer.py --smoke-test` | 0 | masked PPO forward/backward/step OK: loss -0.568, policy -0.803, value 0.658, entropy 9.43; gradients present in every head; 5,162,412 params |
| 8 | `python ranked_rl/eval/bench_vision.py --layout <synthetic fixture> --backend synthetic` | 0 | synthetic G1 loop: building F1 1.00, wall F1 1.00, tile error 0.0, latency 0.0002 s, `g1_pass: true` (weights-independent CI mode) |
| 9 | `python ranked_rl/brain/neuro_policy.py train --generations 2 --population 4 --runs 2` | 0 | neuroevolution runs, atomic checkpoint saved + resumed (generation counter advanced, no `.tmp` leftovers); genome = 12,965 weights |

Per-phase gates covered by command #1 (each phase re-run fresh after implementation):

| Phase | Gate | Test file | Status |
| :--- | :--- | :--- | :--- |
| 0 | scaffold compiles headlessly, no Win32 imports | `test_phase0_scaffold.py` | PASS |
| 1 | LZMA1 CSV parsing, CopyArmy decoding, village_raw_adapter conversion, id_adapter resolution | `test_data_pipeline.py` | PASS |
| 2 | 55-class id_adapter, homography round-trip + iso(), halo rule, red-edge flood fill, zero illegal deployable tiles, parse_base constraints | `test_id_adapter.py`, `test_homography_and_mask.py` | PASS |
| 3 | exact-skeleton Procrustes > 0.90, traps never overlap/exceed caps, 10 CC presets | `test_trap_prior.py` | PASS |
| 4 | robust p10 math (robust.js LCG/percentile), castle cycling, wake-delay sampling, modifier wiring, mock/native backend split | `test_robust_eval.py` | PASS |
| 5 | Dict obs `(11, 50, 50)` + global, strict action masking, reward shaping + 4 penalties, Stage 1/2 curriculum, gymnasium `check_env` | `test_gym_env_smoke.py` | PASS |
| 6 | planner_search baseline + G2, 12,965-weight policy, atomic checkpoints, masked PPO | `test_phase6_brain.py` | PASS |
| 7 | dry-run executor: injectable adapter calls, HP-bar triggers, CC/Tesla/Tornado reactions, rubble confirmation, badge verification, F12 stop, < 8 s scout | `test_executor_dry_run.py` | PASS |
| 8 | FC-replay G4 harness, synthetic G1 CLI, RESULTS.md contract | `test_phase8_eval.py` | PASS |

## 2. Gate status (G0-G5)

| Gate | Environment | Status | Evidence |
| :---: | :--- | :--- | :--- |
| **G0** | NathanNT `verify_reference.py` | **BLOCKED** | wrapper exits 3 with the exact missing assets; requires user-supplied APK 19.32.4 (versionCode 190032005, SHA-256 `99b5...10bb0`), NDK r30, Android 14 x86-64 Bionic rootfs |
| **G1** | `bench_vision.py` on real screenshots | **BLOCKED (real mode)** / **mock-verified (CI mode)** | synthetic loop passes (F1 1.0/1.0); real mode needs `rilevatore.pt` + `muri.pt` in `data/external_weights/`, a `diamond_calibration.json`, and >= 5 saved BlueStacks screenshots |
| **G2** | `bench_offline.py` Stage 1 | **mock-verified** | planner_search p10 74.29 beats random 59.11 on the synthetic judge; native confirmation pending G0 |
| **G3** | `bench_offline.py` Stage 2 | **mock-verified harness** | Stage-2 curriculum runs (random CC presets + trap randomization + +/-1 tile/+/-0.2 s noise + fog-of-war); headline numbers pending G0 |
| **G4** | Live Friendly Challenges (dry-run -> live) | **BLOCKED (needs Windows host)** | `bench_fc_replay.py` harness ready (G4 report: illegal clicks, troop consumption, aborts); requires a live FC decision log from `live_controller.py --mode dry-run/live` |
| **G5** | Live Ranked Mode (supervised) | **BLOCKED (by design)** | gate refuses to arm without `--gate g5` + a verified F12 kill switch; do not enable before G0-G4 |

## 3. Vision resolution status (mock-verified)

`id_adapter.py` resolves **49/55** classes from verified sources only
(blueprint-listed GlobalIDs + the root `coc_game_data.json`); **6/55 stay
explicitly `UNRESOLVED`** (no invented IDs): `SW` Super Wizard Tower, `RT`
Revenge Tower, `FC` Firecracker Tower, `PK` Spiky Tower, `SB` Squad Barracks,
`GG` Giga Bomb.  They resolve automatically from the APK tables once
`sync_apk_db.py` runs.  The documented root-DB gaps (buildings `1000106`, traps
`12000020`, helpers `93000000-93000003`, equipment `90000062-90000063`, 32
`buildings2`, 4 `traps2`) are addressed by the same sync step -- the root
`coc_game_data.json` itself is left untouched.

## 4. Mock vs native -- what the numbers above prove

The `MockEngine` is a deterministic *engineering harness* (synthetic HP/DPS
constants, labelled in code and in every JSON it emits via
`MOCK_STATS_DISCLAIMER`).  Consequences:

- Passing tests prove: container/header parsing, homography maths, mask logic,
  constraint enforcement, reward shaping, masking, planner/evolution/PPO
  mechanics, executor timing/guards, and closed-loop control flow.
- They prove **nothing** about real win rates: native `libg.so` parity requires
  G0.  `RESULTS.md` will cite real numbers only from
  `bench_offline.py --backend native` after the runtime is supplied.

## 5. BLOCKED items and exact user setup steps

1. **APK 19.32.4** (versionCode 190032005, SHA-256
   `99b5441d2a85602801d3eedb14f37240641716f6e295c1c8a8dac5809d210bb0`)
   -> set `CLASH_APK_PATH` in `ranked_rl/.env`, then
   `python ranked_rl/data/sync_apk_db.py` (game database + battle modifiers).
2. **Android NDK r30** + **Android 14 API 34 x86-64 Bionic rootfs tar**
   -> in WSL2 (Ubuntu) run NathanNT `tools/clash-replay/export_bionic.py`;
   set `BIONIC_TAR` in `.env`; then
   `python ranked_rl/scripts/verify_reference_wrapper.py` (G0: 3 stars / 100% /
   `finalTick == 1316` x 3 + TH19 Archer variant check).
3. **Detector weights** `rilevatore.pt` (~57 MB) + `muri.pt` (~58 MB)
   -> copy from the DiVitoTommaso clone into `ranked_rl/data/external_weights/`
   (gitignored); then calibrate:
   `python ranked_rl/vision/calibrate_diamond.py --interactive <screenshot.png>`
   and re-run `bench_vision.py --backend divito` (G1).
4. **BlueStacks host** (Windows + `keyboard` package for F12) -> run the Phase 7
   dry-run pipeline first, then supervised Friendly Challenges (G4).

## 6. Hand-off checklist (do these in order, never skip to Ranked)

```powershell
# 0. Environment sanity (headless, safe)
python ranked_rl/scripts/check_runtime.py

# 1. Full mock-safe test suite (must stay green)
python -m pytest ranked_rl/tests -q

# 2. Player levels into the locked army
python ranked_rl/data/army_sync.py --levels-from-raw

# 3. WSL2 (Ubuntu): G0 native reference -- BLOCKED until APK/rootfs supplied
#    (run inside the external/clash-battle-engine clone)
python3 -B tools/clash-replay/verify_reference.py \
  --apk /path/to/Clash-19.32.4.apk \
  --ndk  /path/to/android-ndk-r30 \
  --resident-runtime /path/to/android-api34-x86_64.tar
python3 ranked_rl/scripts/verify_reference_wrapper.py

# 4. Game database + battle modifiers (after APK)
python ranked_rl/data/sync_apk_db.py --apk /path/to/Clash-19.32.4.apk
python ranked_rl/sim/modifiers.py --profile legend_three   # real multipliers now load

# 5. Real screenshot parsing (G1) -- weights + calibration first
python ranked_rl/vision/calibrate_diamond.py --interactive shots/scout1.png
python ranked_rl/eval/bench_vision.py --screenshots shots/ `
  --ground-truth config/village_raw_data.json --backend divito

# 6. Offline training (mock judge for plumbing, native once G0 passes)
python ranked_rl/brain/neuro_policy.py train --generations 40 --population 24
bash  ranked_rl/brain/train_vast.sh --backend native --workers 8   # Vast.ai GPU host

# 7. Friendly Challenges: dry-run first, then supervised live (G4)
python ranked_rl/runner/live_controller.py --mode dry-run
python ranked_rl/runner/live_controller.py --mode live --gate g4
python ranked_rl/eval/bench_fc_replay.py --sim-trace logs/sim.json --live-log logs/fc.json

# 8. Only after G0-G4 pass: supervised Ranked Mode (G5) -- F12 verified first
python ranked_rl/runner/live_controller.py --mode live --gate g5
```

**Safety invariants re-checked before any live run:** F12 kill switch armed and
verified; focus/bounds guards active; `libg.so` strictly offline in WSL2/Docker;
no live process-memory access anywhere in the codebase; all input humanized
through the root `human_mouse.py`/`input_sender.py`; weekly Ranked attack cap
never spent on pipeline tests.
