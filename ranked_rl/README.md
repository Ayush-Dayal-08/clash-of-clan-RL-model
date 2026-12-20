# ranked_rl/ -- Standalone Ranked Mode RL AI

Self-contained **Reinforcement Learning + Test-Time Search + Computer Vision** attack
system for Clash of Clans **Ranked Mode** bases (Legend League I-III / Hard Mode
battle modifiers), built strictly inside this package.  The existing root automation
(`autoclicker.py`, `main_brain.py`, `fresh_brain/`, `brain/`, `hand/`, `home_village/`,
`sequences/`, `templates/`) is **never modified** -- the Windows helpers
(`human_mouse.py`, `input_sender.py`, `anomaly_detector.py`, `resource_tracker.py`)
are reused read-only behind lazy, injectable adapters.

Authoritative specification: `docs/RANKED_RL_AI_MASTER_BLUEPRINT.md` (Phases 0-8, gates
G0-G5).  Measured evidence lives in `ranked_rl/RESULTS.md`.

## Pipeline

```text
[BlueStacks screenshot] -> vision/parse_base.py      (44x44 grid + 50x50 native coords)
                          vision/deploy_mask.py     (safe deployable tiles)
                          vision/trap_prior.py      (hidden trap/CC priors, <0.1s)
                          sim/robust_eval.py        (p10 worst-case scoring)
                          brain/{planner_search,neuro_policy,ppo_trainer}.py
                          runner/live_controller.py (scout <8-10s -> closed-loop 2-5 Hz)
                          runner/executor.py        (WindMouse + SendInput, humanized)
```

All combat simulation runs **100% offline** (WSL2/Docker `libg.so` workers or an
offline Android x86-64 VM).  The live client only ever receives screenshots and
humanized mouse input -- **zero live process-memory access**.

## Install (isolated venv -- root `requirements.txt` untouched)

```bash
# Windows (PowerShell)                      # Linux/WSL2/CI
py -3.11 -m venv ranked_rl\.venv             python3 -m venv ranked_rl/.venv
ranked_rl\.venv\Scripts\activate             source ranked_rl/.venv/bin/activate
pip install -r ranked_rl\requirements.txt    pip install -r ranked_rl/requirements.txt
# CPU torch (no CUDA on the i5-1235U host):
pip install torch --index-url https://download.pytorch.org/whl/cpu
```

Copy `ranked_rl/.env.example` -> `ranked_rl/.env` (gitignored) and set
`CLASH_APK_PATH`, `BIONIC_TAR`, `NDK_PATH`, optionally `COC_API_TOKEN`/`COC_PLAYER_TAG`.

External reference clones go under the gitignored `external/` workspace:

```bash
git clone https://github.com/NathanNT/clash-battle-engine        external/clash-battle-engine
git clone https://github.com/DiVitoTommaso/Clash-Of-Clans-Ai     external/Clash-Of-Clans-Ai
git clone https://github.com/JawadAhmadKhan04/COC                 external/COC
git clone https://github.com/Matiky/coc-attack-planner            external/coc-attack-planner
git clone https://github.com/Klaussss27/Computer-Vision-in-Clash-of-Clans external/Computer-Vision-in-Clash-of-Clans
```

Detector weights (gitignored, user-supplied): copy DiVitoTommaso
`ml/weights/rilevatore.pt` + `ml/weights/muri.pt` into
`ranked_rl/data/external_weights/`.

## Module map

| Path | Role |
| :--- | :--- |
| `paths.py`, `constants.py` | Repo-relative path resolution; native engine constants, 55-class taxonomy, 24 landing zones (all ported from verified upstream files) |
| `data/sync_apk_db.py` | APK 19.32.4 LZMA1 CSV -> `data/game_database/` (buildings, traps, units, spells, heroes, pets, equipment, battle modifiers) |
| `data/army_sync.py` | CopyArmy link decoder (NathanNT `armies.py` port) + optional coc.py live level sync; persists the **locked meta army** |
| `data/village_raw_adapter.py` | `config/village_raw_data.json` -> NathanNT replay defender document |
| `vision/calibrate_diamond.py` | 4-corner grass-diamond homography (Matiky port), pixel-tile, verified against the isometric `iso()` basis |
| `vision/id_adapter.py` | 55 Italian detector codes -> canonical English -> verified Supercell GlobalIDs (unresolved IDs stay `null`, resolved dynamically from the APK database) |
| `vision/parse_base.py` | Screenshot -> 44x44 grid layout JSON: constraint enforcement, per-class caps, alternative-class fallback, wall continuity, uncertainty flags |
| `vision/deploy_mask.py` | NathanNT `deployable()` 1-tile halo intersect Klaussss27 red-edge exterior flood-fill = safe deployable tiles |
| `vision/trap_prior.py` | Hungarian+Procrustes skeleton matching (JawadAhmadKhan04 port) + gap-based trap generation under catalog caps + 10 CC presets |
| `vision/live_tracker.py` | 2-5 Hz combat HUD scanner: hero HP bars, CC/Tesla/Tornado triggers, pack centroid, rubble confirmation |
| `sim/engine_client.py` | Pluggable backends: headless `MockEngine` (CI) + `NativeReplayPool` wrapper (WSL2 Docker, lazy) |
| `sim/modifiers.py` | `legend_three/two/one`, `hard_mode` wiring from the APK-derived `battle_modifiers` tables |
| `sim/robust_eval.py` | Python port of DiVitoTommaso `robust.js`: CC presets + trap sampling + wake-delay +/-1 tile/0.2 s jitter -> **p10** score |
| `sim/gym_env.py` | Gymnasium env: Dict obs `grid (C,50,50)` + `global`, factored masked actions, blueprint reward shaping, Stage 1/Stage 2 curriculum |
| `brain/planner_search.py` | Baseline random + hill-climb test-time search scored by p10 |
| `brain/neuro_policy.py` | ~13k-weight sector+wave MLP (neuro.js port), mu+lambda neuroevolution, atomic resumable checkpoints |
| `brain/ppo_trainer.py` | Spatial CNN + factored masked-head PPO (CPU smoke test / Vast.ai CUDA training) + `train_vast.sh` launcher |
| `runner/emergency_stop.py` | Global F12 kill switch + focus/bounds abort guard (injectable, dry-runnable) |
| `runner/executor.py` | Safe humanized executor: normalized buttons, pre-click guards, post-click troop-consumption verify |
| `runner/live_controller.py` | 30 s scout -> plan -> execute -> 2-5 Hz closed-loop combat state machine |
| `eval/bench_vision.py` | parse_base F1 / tile-error vs `config/village_raw_data.json` ground truth |
| `eval/bench_offline.py` | Held-out base evaluation: mean/p10 destruction, 2-star/3-star rates, latency |
| `eval/bench_fc_replay.py` | Offline sim trace vs live Friendly Challenge replay comparison |
| `scripts/check_runtime.py` | Headless runtime report (deps, clones, pinned assets -> `BLOCKED` items listed) |
| `scripts/verify_reference_wrapper.py` | G0 wrapper that refuses to fake a pass without the pinned APK/rootfs |

## Usage

```bash
# 1. Runtime diagnostics (headless, safe everywhere)
python ranked_rl/scripts/check_runtime.py

# 2. Full mock-safe test suite (no Windows, no APK, no weights needed)
python -m pytest ranked_rl/tests -q

# 3. APK database sync (needs CLASH_APK_PATH; BLOCKED without the pinned APK)
python ranked_rl/data/sync_apk_db.py --apk "$CLASH_APK_PATH"

# 4. Vision benchmark on saved BlueStacks screenshots (needs detector weights)
python ranked_rl/eval/bench_vision.py --screenshots shots/ --ground-truth config/village_raw_data.json

# 5. Offline robustness benchmark (mock backend in CI; native backend on WSL2)
python ranked_rl/eval/bench_offline.py --backend mock --stage stage_1_known
python ranked_rl/eval/bench_offline.py --backend native --stage stage_2_ranked_rand

# 6. Neuroevolution training (resumable, atomic checkpoints)
python ranked_rl/brain/neuro_policy.py train --generations 40 --population 24

# 7. PPO (smoke test on CPU; full training via brain/train_vast.sh on a CUDA host)
python ranked_rl/brain/ppo_trainer.py --smoke-test
bash  ranked_rl/brain/train_vast.sh   # Vast.ai instance with NVIDIA GPU

# 8. Live friendly-challenge dry run (no clicks sent), then supervised live
python ranked_rl/runner/live_controller.py --mode dry-run
python ranked_rl/runner/live_controller.py --mode live --gate g4

# 9. G0 native reference verification (WSL2 + Docker + pinned APK + rootfs)
python ranked_rl/scripts/verify_reference_wrapper.py
```

## Verification gates (blueprint section 8)

| Gate | Environment | Pass criteria |
| :---: | :--- | :--- |
| G0 | NathanNT `verify_reference.py` | 3 stars, 100%, `finalTick == 1316` x 3 + TH19 variant check -- **BLOCKED until APK 19.32.4 + NDK r30 + Bionic rootfs are supplied** |
| G1 | `bench_vision.py` vs `config/village_raw_data.json` | Building F1 >= 0.90, Wall F1 >= 0.85, scout->grid < 3 s -- needs `rilevatore.pt`/`muri.pt` + 5 real screenshots |
| G2 | `bench_offline.py` Stage 1 | policy beats random + planner_search baseline |
| G3 | `bench_offline.py` Stage 2 (unseen bases + modifiers + CC/trap jitter) | beats Stage 1 on p10 destruction |
| G4 | Live Friendly Challenges (dry-run -> live) | sim-live score delta small, 0 illegal clicks, troop consumption verified |
| G5 | Live Ranked Mode (supervised) | F12 kill switch verified, scout < 10 s/30 s, every decision logged |

**Never test in Ranked Mode before G0-G4 pass.**  Weekly attack caps and trophies are
not spent on pipeline bugs.

## Safety & policy rules

- `libg.so` simulation runs only offline (WSL2 Docker or offline Android VM over ADB).
- No reading/patching of live BlueStacks or Clash of Clans process memory -- ever.
- No hardcoded unverified GlobalIDs, no fabricated troop stats/modifier numbers: APK
  tables are the single source of truth; missing data is reported as `BLOCKED`.
- No secrets or binaries committed: `.env`, `telegram_config.json`, `*.apk`, `*.so`,
  `*.tar*`, `*.pt`, `*.onnx`, `*.mlmodel`, `external/`, checkpoints are all gitignored.
- One locked meta Ranked army (`configs/locked_army.json`) until all gates pass.
- All live input goes through `human_mouse.py` WindMouse + `input_sender.py` SendInput
  with jittered, Fitts-timed, humanized motion, plus focus/bounds pre-click guards.

## Known BLOCKED items (user-supplied assets)

1. **APK 19.32.4** (versionCode 190032005, SHA-256
   `99b5441d2a85602801d3eedb14f37240641716f6e295c1c8a8dac5809d210bb0`) -- gates the
   game database, battle modifiers, and G0.
2. **Android NDK r30** + **Android 14 API 34 x86-64 Bionic rootfs tar** -- gates the
   native `libg.so` workers.
3. **`rilevatore.pt` (~57 MB) + `muri.pt` (~58 MB)** -- gate real screenshot parsing
   (the synthetic backend covers CI until then).

Until then, every unit test and offline pipeline runs against the deterministic
`MockEngine`/synthetic backends, and `RESULTS.md` marks each result **mock-verified**
vs **BLOCKED (live/native)**.
