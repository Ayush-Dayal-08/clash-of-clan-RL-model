# Master Blueprint: Standalone Ranked Mode RL AI (`ranked_rl/`)

> **Status:** Complete Engineering Specification & Build Plan (Phase 0–8)  
> **Repository:** `https://github.com/Ayush-Dayal-08/clash-of-clan-RL-model` (branch `main`, repo root `.`)  
> **Non-Negotiable Rule:** **`autoclicker.py`, `fresh_brain/`, and existing macro abilities remain 100% untouched.** Everything in this blueprint lives inside a brand-new standalone package (`ranked_rl/`) and only *reuses* the existing Windows hardware/window helpers.  
> **Last Verified Against Live Repos & Local Codebase:** `2026-12-20`

---

## 1. Executive Objective & Scope

Build a standalone, modular **Reinforcement Learning + Test-Time Search + Computer Vision** attack system targeting **Clash of Clans Ranked Mode** bases (including Legend League III / II / I battle modifiers):

1. **Curriculum Training:** Train first on **known layouts with known traps**, then generalize with **Domain Randomization** (randomized Hidden Teslas, Giant Bombs, Seeking Air Mines, Tornado Trap, defending Clan Castle troops, defense wake delays, and click jitter).
2. **Closed-Loop Live Execution:** Perform **1 high-resolution full-base scan** during the clean **30-second Ranked scout window**, compute a robust (`p10` worst-case) opening plan via **Policy Net + Test-Time Search**, then execute **2–5 Hz lightweight mid-battle re-scans** (Hero Portrait HP bars, CC emergence, popped Teslas, Tornado vortex, pack centroid, rubble confirmation) to adapt spells, hero abilities, and backend troops reactively.
3. **Zero Live-Client Memory Reading:** All combat simulation runs **100% offline** in WSL2 Docker (or offline Android x86-64 VM over ADB). The live BlueStacks client receives **screenshots only** and **humanized Win32 mouse input** via the existing `human_mouse.py` (`WindMouse`) and `input_sender.py` (`SendInput`).

### Out of Scope / Explicit Non-Goals
- Do **not** modify, refactor, or break `autoclicker.py`, `main_brain.py`, `fresh_brain/`, or `sequences/`.
- Do **not** read or patch live BlueStacks / CoC process memory or connect private simulation code to Supercell servers.
- Do **not** hardcode unverified `GlobalID`s, fake APK hashes, fabricate trained weights, or guess missing troop stats — resolve them deterministically from the APK tables (Phase 1) or mark the step `BLOCKED`.
- Do **not** start by training across 50 armies simultaneously — **lock 1 single meta Ranked army** until the full pipeline clears Friendly Challenge benchmarks.

---

## 2. Host Hardware & Environment Baseline (Measured)

| Component | Measured Value | Engineering Implication |
| :--- | :--- | :--- |
| **CPU** | `12th Gen Intel(R) Core(TM) i5-1235U` (10 cores / 12 threads) | Good for `2–4` WSL2 Docker sim workers, data prep, ONNX/CPU inference, and small neuroevolution prototypes. |
| **RAM** | `15.7 GB` | `4` resident `libg.so` workers use ~`552 MiB` RSS total (per upstream benchmark); leave headroom for BlueStacks + WSL2. |
| **GPU** | `Intel(R) Iris(R) Xe Graphics` (integrated, no CUDA) | **Not suitable for large-scale deep PPO training locally.** Train full deep RL remotely on rented NVIDIA cloud GPUs/CPUs (e.g., `Vast.ai` / RunPod) and run exported inference locally. |
| **WSL2 / Docker** | Both installed (`True` / `True`) | Ready for `NathanNT/clash-battle-engine` offline Linux x86-64 worker containers. |
| **Python ML libs** | `numpy 2.4.6`, `cv2 4.11.0` installed; `torch`, `stable_baselines3`, `gymnasium` **not yet installed** | Use a dedicated virtualenv/venv (e.g., `ranked_rl/.venv`) to avoid breaking `autoclicker.py` dependencies. |

---

## 3. Existing Codebase Integration Seams (Exact Verified Signatures)

Keep `autoclicker.py` completely untouched. Reuse **only** these verified functions from the root repo:

| File | Verified Function / Class | Role in `ranked_rl/` |
| :--- | :--- | :--- |
| `human_mouse.py` | `wind_mouse_path(start_x, start_y, end_x, end_y, ...)`, `move_human(target_x, target_y, speed=1.0)`, `move_with_overshoot(target_x, target_y, overshoot_chance=0.3, speed=1.0)`, `fitts_law_duration(distance, target_width=10, a=0.1, b=0.15)`, `lognormal_delay(base_seconds, sigma=0.2)`, `gaussian_jitter(x, y, radius)`, `drag_with_curve(start_x, start_y, end_x, end_y, speed=1.0, duration_sec=None)` | Humanized cursor curves, Fitts's Law speed, organic jitter, and drag sweeps for live drop execution. |
| `input_sender.py` | `get_screen_size()`, `get_cursor_pos()`, `set_cursor_pos(x, y)`, `mouse_down(x, y, button="left")`, `mouse_up(x, y, button="left")`, `send_click(x, y, button="left", hold_ms=None)`, `send_double_click(...)`, `send_right_click(...)`, `send_key_esc(...)`, `send_hotkey_ctrl_minus(...)`, `send_hotkey_ctrl_plus(...)`, `send_mouse_wheel(...)`, `send_custom_hotkey(hotkey_str, ...)` | Low-level Win32 `SendInput` events + zoom-out hotkeys. |
| `anomaly_detector.py` | `find_bluestacks_window()`, `get_window_rect(hwnd)`, `get_bluestacks_rect()`, `is_bluestacks_running()`, `check_bluestacks_focus()`, `focus_bluestacks_window()`, `check_screen_bounds(x, y)`, `get_pixel_color(x, y)`, `rgb_to_hsv(r, g, b)`, `sample_patch_dominant_color(x, y, radius=2)`, `beep_warning(...)`, `beep_critical(...)`, `beep_info(...)`, `beep_success(...)` | Window rect discovery, focus/bounds safety guards, pixel probes, audio alerts. |
| `resource_tracker.py` | `capture_screen_rect(x, y, w, h) -> np.ndarray`, `read_resource_numbers(crop_img)` | Fast BlueStacks screen region capture. |
| `hand/capture.py` | `ScreenCapture` | Optional reusable capture wrapper. |
| `home_village/loot_scanner.py` | `RaidLootScanner`, `recognize_digit_patch(...)`, `_resolve_0_9_6_topological(...)` | High-speed digit OCR template recognizer (reusable for HUD troop/timer numbers). |
| `home_village/base_scanner.py` | `BaseLayoutScanner` | Reference ROI bounds & fallback outer-collector density signal. |
| `config/village_raw_data.json` | User's own exported village JSON (`tag`, `timestamp`, `helpers`, `buildings`, `traps`, `units`, `siege_machines`, `heroes`, `spells`, `pets`, `equipment`, `buildings2`, `traps2`, etc.) | **Exact ground-truth base** for verifying the CV screenshot parser (`parse_base.py`) and testing Phase 8 Friendly Challenges! |

### Known Data Gaps in Existing Root Project (Measured `2026-12-20`)
Comparing `config/village_raw_data.json` against `coc_game_data.json` (`199` Fandom-scraped entities):
- Missing Home `buildings`: `['1000106']`
- Missing Home `traps`: `['12000020']`
- Missing `helpers`: `['93000000', '93000001', '93000002', '93000003']`
- Missing `equipment`: `['90000062', '90000063']`
- Missing Builder Base `buildings2`: **32 IDs** (`1000033`–`1000082`)
- Missing Builder Base `traps2`: `['12000010', '12000011', '12000013', '12000014']`
- `brain/upgrade_evaluator.py` `TOWN_HALL_UPGRADES` stops at **TH17**.
- **Fix inside `ranked_rl/data/sync_apk_db.py`:** Parse official APK CSVs directly via `NathanNT/tools/game-data/` instead of Fandom Wiki scraping (do not overwrite root `coc_game_data.json` without approval; write `ranked_rl/data/game_database/` cleanly first).

---

## 4. Complete External Open-Source Catalog (Every Repo & Exact Module to Integrate)

| # | Repository | Verified Key Files | Exact Feature(s) Reused | Caveats / Constraints |
| :---: | :--- | :--- | :--- | :--- |
| 1 | **`NathanNT/clash-battle-engine`** (MIT wrapper code) | `tools/clash-replay/clash_sim.py` (`ReplayPool`, `ReplaySession.live_step()`, `step_to()`), `clash_sim.h`, `prepare_game.py`, `linux_runtime.py`, `export_bionic.py`, `verify_reference.py`, `rl_example.py`; `tools/village-viewer/battle_modifiers.py`, `attack_plan.py`, `studio_planner.py`, `studio_analysis.py`, `armies.py`, `troop_progression.py`, `defense_profile.py`, `web/viewer.js` (`iso()`); `tools/game-data/decode_logic.py`, `export_combat_data.py`, `build_game_database.py`; `tools/share-link-resolver/jcl_layout.py`, `synthetic_village.py`, `wall_progression.py`; `examples/villages/` (15 Home Villages TH7–TH19) | Exact headless `libg.so` combat engine (`16 ms/tick`, `512` units/tile, `MAX_TICKS = 11250`), **Ranked/Legend I–III modifiers** (`legend_one`, `legend_two`, `legend_three`, `hard_mode`), `deployable()` border logic, `studio_planner` + `studio_analysis` signals, `import_army_link()`, APK LZMA1 CSV extractor, wall compartment math, isometric `iso()` formula. | Hard-pinned to universal APK **`19.32.4`** (`versionCode 190032005`, SHA-256 `99b5441d2a85602801d3eedb14f37240641716f6e295c1c8a8dac5809d210bb0`). Does **not** ship `libg.so`, APK tables, trained RL weights, or `windows_combat_init`. Requires WSL2 + Docker (with exported Android 14 API 34 x86-64 Bionic rootfs) or offline Android x86-64 VM via ADB. |
| 2 | **`DiVitoTommaso/Clash-Of-Clans-Ai`** | `ml/weights/rilevatore.pt` (~57.3 MB), `ml/weights/muri.pt` (~58.0 MB), `ml/detect.py`, `ml/model.py`, `ml/wallnet.py`, `ml/catalog.json` (55 classes incl. TH18/19), `ml/calibrate.py`, `ml/synth.py`, `ml/train_v2.py`; `sim/robust.js`, `sim/engine/neuro.js`, `sim/neuro_cli.js`, `sim/rubble.py` | Pre-trained **building + wall detector weights** snapping onto a **`44×44` grid** with unique-building caps & wall continuity; **robustness evaluator (`robust.js`)** scoring **10th percentile (`p10`)** over **10 CC presets + wake-delay + `±1 tile`/`±0.2s` jitter**; compact **`~13k`-weight neuroevolution policy** (`neuro.js`/`neuro_cli.js`) with atomic checkpointing. | Code/comments/class names are in **Italian** (`rilevatore`, `muri`, `villaggio`, `municipio`, `eroe`). Requires `id_adapter.py` translating its 55 short codes into Supercell `GlobalID`s. `sim/` is JS approximate simulator — use **`NathanNT`'s native `libg.so`** as the authoritative judge, porting only `robust.js` logic and `neuro.js` architecture! |
| 3 | **`JawadAhmadKhan04/COC`** | `core/analysis/hungarian_procrustes.py` (`dict_to_point_list`, `match_defenses`, `compute_procrustes_similarity`) | Uses `scipy.optimize.linear_sum_assignment` (Hungarian) + `scipy.spatial.procrustes` to match YOLO-detected defense coordinates against known base skeletons and inherit probable hidden trap spots (BurntBase technique). | Check dependency `scipy` in `ranked_rl/.venv`; returns `(disparity, exp(-k * disparity))`. |
| 4 | **`Matiky/coc-attack-planner`** | `live/calibrate.py`, `live/capture.py`, `live/detect.py`, `coc_sim/planner.py` | Clean 4-corner grass diamond calibration (`TOP, RIGHT, BOTTOM, LEFT`) to produce pixel↔tile homography + simple random-sampling / hill-climb baseline planner. | Its built-in `stats.py` values are placeholders — do **not** use its simulator stats. |
| 5 | **`Klaussss27/Computer-Vision-in-Clash-of-Clans`** | `deployment_map.py`, `boundary_model.py`, `neural_detector.py`, `farmer.py`, `audit_planning.py` | Observed **red-edge + exterior flood-fill** deployable zone verification (`combine_regions`), **rubble confirmation** (missing building alone != destroyed), and post-click **troop consumption verification** patterns. | Experimental live path; borrow its geometry/verification contracts cleanly. |
| 6 | **`anugrhaswi/Coc-Auto-Farm`** | `calibrate.py`, `vision.py`, `bot.py`, `notify.py`, `models/best.pt` (~6.3 MB) | Normalized resolution-independent button calibration (avoids retraining YOLO when UI buttons move), thread-safe queue worker design, retry/self-recovery, optional phone alerts. | Designed for LDPlayer ADB; adapt only the calibration, queue, and verification patterns while keeping Win32 `human_mouse.py` for BlueStacks. |
| 7 | **`BurntBaseTeam/coreml-yolov5-clash-of-clans`** | `models/best.mlmodel` | Optional **26-class CoreML fallback/ensemble detector** (convert to ONNX via `coremltools` if desired). | Older YOLOv5 era — secondary cross-check only; `rilevatore.pt` covers newer TH18/19 structures. |
| 8 | **`neuralrajath/ClashOfClans_YOLOv8_Detection`** & **Roboflow Universe** | `download_dataset.py`, `Clash-of-Clans-4` dataset | Ready 10-class YOLOv8 defense dataset for fine-tuning or validating custom BlueStacks skins/sceneries. | Covers 10 core classes only (AD, BombTower, Canon, Eagle, Inferno, Mortar, etc.) — supplement only. |
| 9 | **`mathsman5133/coc.py`** / **`ClashKingInc/clashy.py`** | Official Supercell REST API wrapper | Read exact player Hero, Troop, Spell, Siege, Pet, and Equipment levels + League tier automatically. | Requires free Supercell Developer Portal API key + IP whitelist (store key in `.env`, **never commit**). |
| 10 | **`jwrightd/clash-rl`** | `PLAN.md`, `scripts/attack.py`, `scripts/solve.py`, `bases/` | Clean end-to-end orchestration blueprint (`screenshot -> parser -> layout.json -> simulator <-> solver -> plan.json + replay`) and synthetic base test ideas. | Simulator covers TH1–13 only; use `NathanNT` for TH7–TH19 native parity. |

---

## 5. Master End-to-End Architecture

```text
                ┌────────────────────────────────────────────────────┐
                │  Offline Data & Account Sync (Phase 1)             │
                │  • NathanNT tools/game-data/ (APK CSV → JSON DB)   │
                │  • NathanNT armies.py (CopyArmy link decoder)      │
                │  • coc.py / clashy.py (live account hero/equip)    │
                └─────────────────────────┬──────────────────────────┘
                                          ▼
[BlueStacks Live Screen] ──► [Phase 2: Vision Parser (30s Scout Window, <2s)]
 (capture_screen_rect)         • DiVitoTommaso rilevatore.pt + muri.pt
                               • Matiky 4-corner diamond homography (px ↔ tile)
                               • Klaussss27 red-edge exterior flood fill
                               • id_adapter.py (55 Italian codes → GlobalIDs)
                               • Optional cross-check: BurntBaseTeam ONNX / YOLOv8
                                          │
                                          ▼
                             [Phase 3: Hidden Info & Trap Priors (<0.1s)]
                               • JawadAhmadKhan04 hungarian_procrustes.py
                                 (match skeleton vs ranked_rl/data/layout_db/)
                               • Gap-based 1×1 / 2×2 interior trap heatmap
                               • 10 meta defending CC presets (from robust.js)
                                          │
                                          ▼
                             [Phase 4: Native Sim + Ranked Modifiers (WSL2 Docker)]
                               • NathanNT ReplayPool / ReplaySession.live_step()
                               • battle_modifiers.py (legend_three/two/one, hard_mode)
                               • robust_eval.py (p10 score across CC + traps + jitter)
                                          │
                                          ▼
                             [Phase 5–6: Hybrid Brain]
                               • Track A: Compact ~13k-weight neuro_policy.py (CPU starter)
                               • Track B: Spatial CNN + Factored PPO (Vast.ai GPU)
                               • Track C: Test-time planner_search.py (studio_planner +
                                 Matiky hill-climb over top policy candidates)
                                          │
                                          ▼
                             [Phase 7: Closed-Loop Live Runner]
                               • Scout Phase: Lock opening + contingency wave (<5–8s total)
                               • Combat Phase (2–5 Hz): Hero HP bar watcher + CC/Tesla/
                                 Tornado trigger detector + pack centroid + rubble check
                               • Action Output: human_mouse.py (WindMouse) + input_sender.py
                                 + normalized calibration + troop-count decrement verify
```

---

## 6. Target Directory Structure (`ranked_rl/`)

```text
ranked_rl/
  .env.example                  # COC_API_TOKEN=, COC_PLAYER_TAG=, CLASH_APK_PATH=, BIONIC_TAR=
  requirements.txt              # Isolated ML/CV dependencies (never alter root requirements.txt)
  configs/
    locked_army.json            # Single locked Ranked meta army (troops, spells, heroes, equip, pets, siege)
    ranked_profile.json         # Active league modifier (none | legend_three | legend_two | legend_one | hard_mode)
    diamond_calibration.json    # Saved 4-corner BlueStacks pixel ↔ 44×44/50×50 tile homography
    button_calibration.json     # Normalized (0..1) UI button coords (army bar cards, hero abilities, end/ok)
  data/
    sync_apk_db.py              # Wraps NathanNT tools/game-data/ (LZMA1 Sig: CSV → game_database JSON)
    army_sync.py                # CopyArmy link parser + coc.py/clashy.py live level fetch
    village_raw_adapter.py      # Converts config/village_raw_data.json → native replay defender doc
    layout_db/                  # Seeded with NathanNT 15 Home Villages + own village + collected layouts
    external_weights/           # Local gitignored weights (rilevatore.pt, muri.pt, optional ONNX)
  vision/
    calibrate_diamond.py        # Adapted from Matiky live/calibrate.py (TOP/RIGHT/BOTTOM/LEFT)
    id_adapter.py               # Maps DiVitoTommaso 55 codes ↔ canonical English ↔ Supercell GlobalID
    parse_base.py               # Wraps DiVitoTommaso ml/detect.py + rilevatore.pt + muri.pt + constraints
    deploy_mask.py              # Klaussss27 red-edge flood fill + NathanNT deployable(scene, x, y)
    trap_prior.py               # JawadAhmadKhan04 Hungarian/Procrustes matcher + gap trap generator
    live_tracker.py             # Fast 2–5 Hz combat HUD & trigger scanner (HP bars, CC, Tesla, Tornado, rubble)
  sim/
    engine_client.py            # Python IPC wrapper over NathanNT ReplayPool (WSL2 Docker / ADB)
    modifiers.py                # Loads Ranked/Legend modifiers from battle_modifiers.py tables
    robust_eval.py              # Python port of DiVitoTommaso sim/robust.js (CC + traps + noise → p10)
    gym_env.py                  # Gymnasium Env (Stage 1 Known → Stage 2 Domain-Randomized Traps/CC)
  brain/
    neuro_policy.py             # Compact ~13k-weight sector+wave MLP (ported from neuro.js/neuro_cli.js)
    ppo_trainer.py              # Spatial CNN + Factored Actor-Critic PPO trainer (CPU test / Vast.ai GPU)
    planner_search.py           # Hybrid test-time search (studio_planner signals + Matiky hill-climb)
    checkpoints/                # Gitignored atomic checkpoints (best.pt, neuro_checkpoint.json)
  runner/
    executor.py                 # Safe Win32 executor delegating to root human_mouse.py / input_sender.py
    live_controller.py          # 30s Scout → Plan → Execute → 2–5 Hz Closed-Loop Combat controller
    emergency_stop.py           # Global hotkey (e.g. F12) + focus/bounds guard abort
  eval/
    bench_vision.py             # Scores parse_base.py F1 / tile-error vs config/village_raw_data.json
    bench_offline.py            # Held-out base eval: mean, p10, 2-star %, 3-star %, avg destruction, latency
    bench_fc_replay.py          # Compares offline sim trace vs live Friendly Challenge replay recording
  tests/
    test_id_adapter.py
    test_homography_and_mask.py
    test_trap_prior.py
    test_robust_eval.py
    test_gym_env_smoke.py
    test_executor_dry_run.py
```

---

## 7. Verified 55-Class Vision Taxonomy & `GlobalID` Adapter Spec

From `DiVitoTommaso/Clash-Of-Clans-Ai/ml/catalog.json` (verified `2026-12-20`). **Important:** Do **not** hardcode unverified `GlobalID`s in `id_adapter.py` — load them programmatically from `ranked_rl/data/game_database/` generated in Phase 1 (the few IDs verified directly from inspected repo files are listed below as sanity assertions).

| Code | Italian Name | Canonical Name | Size | Cap | Flags | Verified `GlobalID` Reference |
| :--- | :--- | :--- | :---: | :---: | :--- | :--- |
| `TH` | Municipio | Town Hall | 4×4 | 1 | UNIQUE | `1000001` *(verified)* |
| `CC` | Castello del clan | Clan Castle | 3×3 | 1 | UNIQUE | `1000014` *(verified)* |
| `W` | Muro | Wall | 1×1 | 350 | — | Resolve from APK `buildings.csv` |
| `CN` | Cannone | Cannon | 3×3 | 7 | — | Resolve from APK |
| `AT` | Torre arciere | Archer Tower | 3×3 | 9 | — | Resolve from APK |
| `MO` | Mortaio | Mortar | 3×3 | 4 | — | Resolve from APK |
| `AD` | Difesa aerea | Air Defense | 3×3 | 5 | — | Resolve from APK |
| `WZ` | Torre stregone | Wizard Tower | 3×3 | 6 | — | Resolve from APK |
| `TE` | Tesla nascosta | Hidden Tesla | 2×2 | 5 | Hidden in combat until popped | Resolve from APK |
| `BT` | Torre bombe | Bomb Tower | 3×3 | 2 | — | Resolve from APK |
| `XB` | Arco X | X-Bow | 3×3 | 4 | Configurable (`ground`/`air_ground`) | `1000021` *(verified)* |
| `IT` | Torre infernale | Inferno Tower | 2×2 | 3 | Configurable (`single`/`multi`) | `1000027` *(verified)* |
| `AS` | Soffiatore | Air Sweeper | 2×2 | 2 | Rotating (`aim_angle`) | `1000028` *(verified)* |
| `EA` | Artiglieria aquila | Eagle Artillery | 4×4 | 1 | UNIQUE | `1000031` *(verified)* |
| `SS` | Scagliaschegge | Scattershot | 3×3 | 2 | — | `1000067` *(verified)* |
| `ST` | Torre incantesimi | Spell Tower | 2×2 | 2 | Rage/Poison/Invis/EQ | `1000072` *(verified)* |
| `MN` | Monolito | Monolith | 3×3 | 1 | UNIQUE | Resolve from APK |
| `MA` | Torre multi-arciere | Multi-Archer Tower | 3×3 | 3 | — | Resolve from APK |
| `RI` | Cannone a rimbalzo | Ricochet Cannon | 3×3 | 3 | — | Resolve from APK |
| `FS` | Sputafuoco | Firespitter | 3×3 | 2 | Rotating (`aim_angle`) | `1000089` *(verified)* |
| `MG` | Torre multi-ingranaggio | Multi-Gear Tower | 3×3 | 1 | UNIQUE | `1000079` *(verified)* |
| `SW` | Super torre stregone | Super Wizard Tower | 3×3 | 2 | — | Resolve from APK |
| `RT` | Torre della vendetta | Revenge Tower | 3×3 | 1 | UNIQUE | Resolve from APK |
| `CS` | Difesa creata | Crafted Defense | 3×3 | 1 | UNIQUE | `1000097` *(verified in local raw)* |
| `GM` | Miniera oro | Gold Mine | 3×3 | 7 | — | Resolve from APK |
| `GS` | Deposito oro | Gold Storage | 3×3 | 4 | — | Resolve from APK |
| `EC` | Estrattore elisir | Elixir Collector | 3×3 | 7 | — | Resolve from APK |
| `ES` | Deposito elisir | Elixir Storage | 3×3 | 4 | — | Resolve from APK |
| `DD` | Trivella nero | Dark Elixir Drill | 3×3 | 3 | — | Resolve from APK |
| `DS` | Deposito nero | Dark Elixir Storage | 3×3 | 1 | UNIQUE | Resolve from APK |
| `AC` | Accampamento | Army Camp | 4×4 | 4 | — | Resolve from APK |
| `BK` | Caserma | Barracks | 3×3 | 1 | UNIQUE | `1000006` *(verified)* |
| `DB` | Caserma nera | Dark Barracks | 3×3 | 1 | UNIQUE | `1000026` *(verified)* |
| `LB` | Laboratorio | Laboratory | 3×3 | 1 | UNIQUE | `1000007` *(verified)* |
| `SF` | Fabbrica incantesimi | Spell Factory | 3×3 | 1 | UNIQUE | `1000020` *(verified)* |
| `DF` | Fabbrica incantesimi oscuri | Dark Spell Factory | 3×3 | 1 | UNIQUE | `1000029` *(verified)* |
| `WS` | Officina | Siege Workshop | 4×4 | 1 | UNIQUE | `1000059` *(verified)* |
| `PH` | Casa dei famigli | Pet House | 3×3 | 1 | UNIQUE | `1000068` *(verified)* |
| `BS` | Fabbro | Blacksmith | 3×3 | 1 | UNIQUE | `1000070` *(verified)* |
| `HH` | Sala degli eroi | Hero Hall | 4×4 | 1 | UNIQUE | `1000071` *(verified)* |
| `HB` | Stendardo eroe | Hero Banner / Flag | 2×2 | 4 | — | `94000000` *(verified)* |
| `BH` | Capanna costruttore | Builder's Hut | 2×2 | 5 | — | `1000015` *(verified)* |
| `HU` | Capanna aiutanti | Helper Hut | 2×2 | 2 | — | Resolve from APK |
| `BM` | Bomba | Bomb | 1×1 | 9 | **HIDDEN** | Resolve from APK `traps.csv` |
| `SP` | Trappola a molla | Spring Trap | 1×1 | 10 | **HIDDEN** | Resolve from APK |
| `GB` | Bomba gigante | Giant Bomb | 2×2 | 9 | **HIDDEN** | Resolve from APK |
| `AB` | Bomba aerea | Air Bomb | 1×1 | 9 | **HIDDEN** | Resolve from APK |
| `SM` | Mina cercatrice | Seeking Air Mine | 1×1 | 10 | **HIDDEN** | Resolve from APK |
| `SK` | Trappola scheletrica | Skeleton Trap | 1×1 | 5 | **HIDDEN** | `12000008` *(verified)* |
| `TN` | Trappola tornado | Tornado Trap | 1×1 | 1 | **HIDDEN, UNIQUE** | Resolve from APK |
| `GG` | Giga bomba | Giga Bomb | 2×2 | 1 | UNIQUE (**Visible on attack!**) | Resolve from APK |
| `FC` | Torre petardo | Firecracker Tower | 3×3 | 2 | — | Resolve from APK |
| `PK` | Torre spinata | Spiky Tower | 3×3 | 2 | — | Resolve from APK |
| `GU` | Santuario del guardiano | Guardian Shrine | 3×3 | 1 | UNIQUE | `1000105` *(verified)* |
| `SB` | Caserma delle squadre | Squad Barracks | 4×4 | 1 | UNIQUE | Resolve from APK |

*Note:* TH19 Archer Town Hall variant requires per-layout dict format `"building_variant": {"0": 119000001}` (plus qualifying defender Lab lvl 17 index `16` and Archer lvl 15 index `14`) per `NathanNT/tools/clash-replay/README.md`.

---

## 8. Detailed Phase-by-Phase Build Specification

### Phase 0 — Environment & Native Simulation Gate
1. Create isolated Python 3.11+ venv `ranked_rl/.venv` (install `numpy`, `opencv-python`, `scipy`, `pillow`, `jsonschema==4.25.1`, `gymnasium`, `torch` CPU, `ultralytics` or `onnxruntime`).
2. Clone external reference repos into a separate workspace folder outside git (e.g., `external/` added to `.gitignore`).
3. Supply the pinned universal Clash of Clans **`19.32.4` (`190032005`)** APK (SHA-256 `99b5441d2a85602801d3eedb14f37240641716f6e295c1c8a8dac5809d210bb0`) and Android NDK `r30`.
4. Inside **WSL2 (Ubuntu)**, export Android 14 (API 34) x86-64 Bionic userland via `tools/clash-replay/export_bionic.py`, prepare runtime via `prepare_game.py`, and run:
   ```bash
   python3 -B tools/clash-replay/verify_reference.py \
     --apk /path/to/Clash-19.32.4.apk \
     --ndk /path/to/android-ndk-r30 \
     --resident-runtime /path/to/android-api34-x86_64.tar
   ```
5. **Phase 0 Pass Gate:** Three consecutive reference runs return **`3 stars`, `100% destruction`, `finalTick == 1316`**, plus TH19 Archer Town Hall variant check passes. Record measured sims/sec with `benchmark.py --workers 1 2 4`. *(If APK `19.32.4` or Bionic tar is missing, report `BLOCKED` and continue Phases 1–3 only where independent.)*

### Phase 1 — Official APK Data Pipeline & Army Sync
1. Port `NathanNT/tools/game-data/` (`decode_logic.py`, `export_combat_data.py`, `build_game_database.py`) into `ranked_rl/data/sync_apk_db.py` (stdlib `lzma` handles `Sig:` + 64-byte signature + 5-byte LZMA1 properties + explicit decoded length).
2. Generate `ranked_rl/data/game_database/` covering Home Village, Builder Base, Helpers, Hero Equipment, Pets, Guardians, Supercharges, Crafted Defenses, and `battle_modifiers`.
3. Build `ranked_rl/data/army_sync.py`:
   - `import_army_link(url)` ported from `NathanNT/tools/village-viewer/armies.py`.
   - Optional `coc.py` / `clashy.py` live lookup to override unit/hero/equipment/pet levels with your real account stats.
   - Persist **one locked meta army** to `ranked_rl/configs/locked_army.json` (e.g., Root Riders or Dragons + Loons).
4. Build `ranked_rl/data/village_raw_adapter.py` translating `config/village_raw_data.json` into a valid `NathanNT` replay defender document (`examples/reference-19.32.4/attack.json` schema).
5. **Phase 1 Pass Gate:** `id_adapter.py` resolves all 55 classes cleanly (or explicitly flags any missing table entry); `village_raw_adapter.py` loads cleanly in `ReplayPool` with 0 schema errors.

### Phase 2 — Vision Parser (`Screenshot → 44×44 Grid`)
1. Implement `ranked_rl/vision/calibrate_diamond.py` (from `Matiky/live/calibrate.py`): user zooms BlueStacks all the way out, clicks `TOP`, `RIGHT`, `BOTTOM`, `LEFT` corners of the playable grass diamond, computes exact 3×3 OpenCV perspective homography `H` (`pixel ↔ tile`) and saves `ranked_rl/configs/diamond_calibration.json`. Verify against `viewer.js` `iso(x, y) = ((x - y) * halfTile.x, (x + y) * halfTile.y)`.
2. Download/place `DiVitoTommaso` `ml/weights/rilevatore.pt` and `ml/weights/muri.pt` in `ranked_rl/data/external_weights/`.
3. Implement `ranked_rl/vision/parse_base.py` porting `DiVitoTommaso/ml/detect.py`:
   - Auto-scale & mirror-TTA inference capped to GPU/RAM limit (`MAX_PIXELS`).
   - Game-constraint enforcement (unique caps, per-class limits, alternative-class fallback `ALTERNATIVE = 0.12`).
   - Wall continuity filtering (`WEAK_WALL = 0.06`, `SURE_WALL = 0.45`, `ASK_WALL = 0.06`).
   - Snap detections onto integer `44×44` (padded to native `50×50` battle coordinates) using `diamond_calibration.json`.
   - Flag uncertain/low-confidence cells (`score < 0.45`) with uncertainty weights instead of silently hallucinating.
   - *(Optional fallback ensemble)*: Support `BurntBaseTeam/coreml-yolov5-clash-of-clans` ONNX export or Roboflow YOLOv8 checkpoint to cross-check high-value defenses (TH, Monolith, Scattershot, Eagle, Spell Tower, Inferno).
4. Implement `ranked_rl/vision/deploy_mask.py`: combine `NathanNT`'s `deployable(scene, x, y)` (1-tile exclusion halo around blocking structures) with `Klaussss27/deployment_map.py` (observed red-edge exterior flood fill). Intersection = **safe deployable tiles**.
5. **Phase 2 Pass Gate:** `bench_vision.py` runs on **5 saved BlueStacks screenshots** of your own village (and 10 varied skins/sceneries) with latency **< 2–3s**, zero illegal red-zone deployable tiles, and precision/recall logged honestly vs `config/village_raw_data.json`.

### Phase 3 — Hidden Trap & Clan Castle Prior Engine
1. Implement `ranked_rl/vision/trap_prior.py` using `JawadAhmadKhan04/COC/core/analysis/hungarian_procrustes.py` (`linear_sum_assignment` + `procrustes`):
   - Maintain `ranked_rl/data/layout_db/` (seed with `NathanNT/examples/villages/` + own village + any imported war/ranked JSONs).
   - Run Hungarian per-label matching + Procrustes disparity; if similarity `exp(-k * disparity)` exceeds threshold (tune `k=10.0`), inherit likely Hidden Tesla, Giant Bomb, Seeking Air Mine, and Tornado Trap coordinates.
   - **Fallback / No Match:** Scan interior `1×1` and `2×2` empty gaps surrounded by walls/defenses, scoring priority:
     - `Tornado Trap` (`1×1`): near Town Hall or core chokepoints.
     - `Seeking Air Mine` (`1×1`): near Air Defenses, Inferno Towers, Monolith, and likely outer air entries.
     - `Giant Bomb` (`2×2`) & `Hidden Tesla` (`2×2`): between core defenses and funnel lanes.
     - `Bomb` / `Spring Trap` / `Air Bomb` / `Skeleton Trap`: remaining interior slots up to TH cap.
2. Default **10 Meta Defensive CC Presets** (ported from `DiVitoTommaso/sim/robust.js`):
   - `[]` (empty), `2x E-Drag`, `3x Dragon`, `1x Super Dragon + 1x Dragon`, `4x Inferno Dragon`, `1x Lava Hound + 5x Headhunter`, `2x Ice Golem + 5x Headhunter`, `5x Super Minion`, `4x Super Wizard + 3x Headhunter + 2x Archer`, `3x Rocket Balloon + 3x Super Minion` *(update with current Ranked CC meta like Furnace once verified from APK CSVs)*.
3. **Phase 3 Pass Gate:** Unit tests verify exact known-skeleton match returns similarity `> 0.90`, and generated traps never overlap buildings/walls or exceed TH trap caps.

### Phase 4 — Simulation Client, Ranked Modifiers & Robust `p10` Evaluator
1. Build `ranked_rl/sim/engine_client.py` wrapping `NathanNT/tools/clash-replay/clash_sim.py` (`ReplayPool`, `ReplaySession.live_step()`, `step_to()`). Native constants:
   - `TICK_MS = 16`, `TILE_UNITS = 512`, `MAX_TICKS = 11250` (`180s`), action codes from `attack_plan.py`:
     - `PLACE_ATTACKER = 0x1F1A`, `PLACE_HERO = 0x1E33`, `CAST_SPELL = 0x1D47`, `HERO_ABILITY = 0x1B94`, `SIEGE_RELEASE = 0x1EAF`, `REDEPLOY_RECALL = 0x1E50`, `CASTLE_PORTAL = 0x1EA0` (`CASTLE_DATA = 16000000`).
2. Build `ranked_rl/sim/modifiers.py` reading exact multiplier rows from `game_database/battle_modifiers/*.json` (matching `NathanNT/tools/village-viewer/battle_modifiers.py`):
   - `hard_mode`, `legend_one` (`Minus One`), `legend_two` (`Minus Two`), `legend_three` (`Minus Three`).
   - Verify multipliers (`defenseDamage`, `attackingHeroes`, `defendingHeroes`, `guardians`, `commonEquipmentPenalty`, `epicEquipmentPenalty`) are passed on every Ranked training & evaluation run.
3. Build `ranked_rl/sim/robust_eval.py` (Python port of `DiVitoTommaso/sim/robust.js`):
   - Evaluates a candidate attack plan across `N` scenarios (`N=16–32` during live prep, `N=100` offline benchmark), varying:
     - CC composition (cycling presets)
     - Hidden trap positions (sampled from `trap_prior.py`)
     - Defense wake-delay jitter
     - Drop coordinate jitter (`±1 tile`) and timing jitter (`±0.2s` ≈ `±12 ticks`)
   - Outputs `mean_destruction`, **`p10_destruction` (10th percentile — primary score!)**, `rate_2star`, and `rate_3star`.

### Phase 5 — `Gymnasium` RL Environment (`gym_env.py`)
- **Decision Cadence:** Do **not** step every 16 ms tick — step every `15–25 ticks` (`240–400 ms`) during active deployment (`0–60s`), and `30–60 ticks` (`0.5–1.0s`) during cleanup / spell / ability phase, drastically cutting episode horizon (`~150–250` steps vs `11,250`).
- **Observation Space (Hybrid Dict):**
  - **`grid` `(C, 50, 50)` float32 tensor** (using `44×44` playfield embedded in `50×50` border):
    1. Deployable mask (`0/1` from `deploy_mask.py`)
    2. Wall presence & normalized HP
    3. Total defense DPS map (ground) & DPS map (air)
    4. Key-target flags (TH, Eagle, Monolith, Scattershot, Inferno, Spell Tower, Firespitter, Revenge Tower, Guardian Shrine)
    5. Building normalized HP remaining
    6. Friendly unit density & normalized HP (`actorFrames` + `actorVisualFrames`)
    7. Enemy CC / Hero / triggered-Tesla threat density
    8. Active spell zone channels (Rage, Freeze, Poison, Invis, Jump/EQ, Heal, Overgrowth)
    9. **Trap Prior Heatmap** (from `trap_prior.py` — **revealed live once triggered during combat!**)
    10. Fog-of-war / known-status channel (`0 = hidden/estimated`, `1 = confirmed visible`)
  - **`global` vector (float32):** current tick ratio, destruction %, stars, remaining count per card in `locked_army.json`, hero alive/HP/ability-available flags, siege alive/release-available flag, recall-ready groups, active Ranked modifier ID one-hot.
- **Factored Action Space (with Strict Illegal-Action Masking):**
  - `action_type`: `WAIT | DEPLOY_CARD | HERO_ABILITY | SIEGE_RELEASE | REDEPLOY_RECALL`
  - `card_idx`: masked to cards with `remaining > 0`
  - `tile_idx`: flattened `(x, y)` in `50×50`, masked strictly to `deployable` for troops/heroes/siege (full map for spells/recall)
- **Reward Shaping (Grounded in `rl_example.py` + `studio_analysis.py`):**
  - Dense step reward: `+1.0 * (Δ building_hp_destroyed / total_initial_hp)`
  - Key-defense bonus: small bonus (`+0.05`–`+0.15`) for TH, Monolith, Scattershot, Spell Tower, Eagle
  - Terminal bonus: `+0.33 * stars + 0.50 * (destruction == 100%) + 0.10 * time_margin_bonus_if_3star`
  - Clean tactical penalties (ported from `studio_analysis.py`):
    - Overlapping identical spell within `1s` and `≤ 1 tile` (`-0.03`)
    - Early Revive spell with all deployed heroes still alive (`-0.05`)
    - Hero dying while unused ability remained available (`-0.08`)
    - Invalid/blocked command rejected by engine (`-0.05`)
- **Curriculum Switch (`env_mode`):**
  - `stage_1_known`: Exact known traps + exact CC (or empty CC first), exact drops, nominal modifier.
  - `stage_2_ranked_rand`: Active `legend_three/two/one` modifier + randomized traps from `trap_prior.py` + random CC preset + `±1 tile`/`±0.2s` execution noise + **partially masked observation** (hidden traps remain in Fog-of-War channel until triggered!).

### Phase 6 — Hybrid Brain (3 Complementary Layers)
Build **in this exact order** so you get measurable results fast before spending cloud money:

1. **Track C First — Baseline Search (`planner_search.py`):**
   - Combine `Matiky/coc_sim/planner.py` (angle/spread/wave random search + hill-climbing) with `NathanNT/tools/village-viewer/studio_planner.py` (`repair`, `continue_attack`, `trim_win`).
   - Score candidates with `robust_eval.py` (`p10`). This immediately verifies the simulator + Ranked modifiers + `layout_db` pipeline end-to-end with zero neural training.
2. **Track A Next — Compact Neuroevolution Policy (`neuro_policy.py`):**
   - Port `DiVitoTommaso/sim/engine/neuro.js` + `sim/neuro_cli.js` to Python (`numpy`/`torch`):
     - Input: per-group features (`count`, `isHero`, `isSpell`, `isSiege`, `level`, `order`) + per-sector features (`defenseThreat`, `wallDensity`, `distToTH`, `trapRisk`) + global features.
     - Hidden layers: `SECTOR_HIDDEN = [128, 64]`, `WAVE_HIDDEN = [64, 32]` (`~13k` weights total).
     - `μ + λ` evolution with **atomic resumable checkpoints** (`tmp -> os.replace`) scored on random `(base, trap_sample, cc_sample)` batches using `p10` fitness.
     - Runs comfortably on your **i5-1235U** (overnight runs using `2–4` WSL2 Docker workers).
3. **Track B Scale-Up — Spatial CNN + Factored PPO (`ppo_trainer.py`):**
   - When Track A plateaus and you want `u/Zeqtx`-style generalist 3-starring across `1,000+` diverse bases:
     - Encoder: Lightweight ResNet / ConvNet over `(C, 50, 50)` grid + MLP over `global` vector → fused latent.
     - Heads: Masked `action_type` head → masked `card_idx` head → spatial `50×50` deconvolutional/1×1-conv tile logits head (plus Value head for PPO).
     - **Compute Target:** Package WSL2 rootfs + `ranked_rl/` and run on rented **Vast.ai / RunPod** instance (e.g., 16–32 CPU cores running `ReplayPool` + 1 NVIDIA GPU learner, mirroring `NathanNT`'s own `clash-rl/vast` workflow).
     - **Test-Time Planning Wrapper (`planner_search.py`):** At inference time during the `30s` scout phase, sample top `K` opening rollouts from the trained policy, run local refinement against `robust_eval.py` within a strict **`4s`–`8s` wall-clock budget**, and pick the highest-`p10` plan!

### Phase 7 — Closed-Loop Live Combat Tracker (`2–5 Hz`) & Safe Executor
**Timing Budget:**
- **Ranked Scout Window (`30s` total; target `< 8s` before first drop):**
  - Capture screenshot (`<0.1s`) → `parse_base.py` (`~0.3–1.5s`) → `deploy_mask.py` (`~0.1s`) → `trap_prior.py` (`~0.05s`) → `planner_search.py` (`~2–5s` in WSL2 Docker) → lock opening + reserve spells/abilities.
- **Combat Window (`180s`, polled every `200–500 ms`):**
  - **Do NOT re-run full 100-building YOLO every tick** (spell glow/troop clutter causes false boxes).
  - Track **4 clean high-SNR signals** in `live_tracker.py`:
    1. **Hero Portrait HP Bars** (fixed normalized bottom-bar crops!) → trigger Hero Abilities immediately when HP drops below learned/configured threshold or before lethal burst.
    2. **CC Emergence / Popped Teslas / Tornado Swirl** → inject confirmed threat coordinates into `ReplaySession` / policy and reactively fire **Poison / Freeze / Warden Eternal Tome**.
    3. **Main Troop Pack Centroid** (color/motion/YOLO lightweight pass) → steer backend troops, Siege release, and cleanup drops if funnel drifted.
    4. **Rubble Confirmation** (`Klaussss27` rule) → verify TH/key defense truly became rubble before assuming it's dead.
- **Safe Executor (`runner/executor.py`):**
  - Normalized `(0..1)` button coordinates (`anugrhaswi/calibrate.py` pattern) for troop/spell/hero bar slots so updates don't break card clicking.
  - Pre-click guards: `check_bluestacks_focus()`, `check_screen_bounds(x, y)`, emergency stop hotkey (`F12` via `emergency_stop.py`).
  - Humanized execution: `move_with_overshoot()` / `move_human()` + `gaussian_jitter()` + `lognormal_delay()` from root `human_mouse.py` + `send_click()` from `input_sender.py`.
  - Post-click check: OCR/diff troop badge count (`anugrhaswi` / `Klaussss27` pattern) to confirm the drop registered before updating remaining inventory.

### Phase 8 — Progressive Validation & Rollout Gates

| Gate | Environment | Pass Criteria |
| :---: | :--- | :--- |
| **G0** | `NathanNT/verify_reference.py` | `3 stars, 100%, tick 1316` × 3 runs + TH19 variant test passes |
| **G1** | `bench_vision.py` vs `config/village_raw_data.json` | Building F1 ≥ `0.90`, Wall F1 ≥ `0.85`, Scout-to-Grid `< 3s` |
| **G2** | `bench_offline.py` Stage 1 (Known bases + known traps) | Track A/B clearly beats random baseline & `planner_search` alone |
| **G3** | `bench_offline.py` Stage 2 (Unseen held-out bases + Ranked modifiers + random CC/traps + jitter) | Beats Stage 1 nominal policy on **`p10` destruction** and 2-star consistency |
| **G4** | **Live Friendly Challenges** (own village, dry-run → live) | Sim vs live score delta within reasonable margin; 0 illegal clicks; troop consumption verified |
| **G5** | **Live Ranked Mode** (supervised first!) | `F12` kill switch verified; scout latency `< 10s` out of `30s`; logs every attack decision + post-battle stars/% for continual improvement |

---

## 9. Realistic Expected Success Targets *(Engineering Estimates — Must Measure After Training)*

| Scenario | Expected 2-Star Floor | Expected 3-Star Rate | Key Limiting Factor |
| :--- | :---: | :---: | :--- |
| Known Layout + Known Traps (FC, 1 meta army + search) | ~90%–98%+ | ~75%–90%+ | Match parity & timing jitter |
| Blind Ranked Base — Single Pre-Planned Shot | ~80%–92% | ~40%–65% | Unseen Tornado/SAM/CC + Ranked mods |
| Blind Ranked Base — Domain-Randomized + `2–5 Hz` Closed-Loop | ~85%–96%+ | ~55%–75%+ *(lower in Legend I +25%)* | CV skin misreads, instant trap bursts before trigger, Legend I–III defense buffs |

---

## 10. Risk Register & Mandatory Safety Rules

| Risk | Impact | Mitigation |
| :--- | :--- | :--- |
| **APK patch past `19.32.4`** | Hardcoded `libg.so` offsets break | Keep `ranked_rl/sim/` version-pinned behind an interface; `sync_apk_db.py` continues working on newer APKs via LZMA1 CSVs. |
| **`CLASH_WINDOWS` unshipped shim** | Native Windows `libg.so` fails to compile | Always use **WSL2 + Docker** or offline Android x86-64 VM over ADB (do not expect native Windows `.exe`). |
| **Custom sceneries / hero skins confuse CV** | Wrong building class or missed wall | Confidence thresholding (`<0.45` flagged uncertain), Hungarian/Procrustes skeleton fallback, fine-tune `rilevatore.pt` / YOLOv8 on own BlueStacks captures. |
| **Combat VFX blind live tracker** | Missed target state mid-fight | Restrict `2–5 Hz` tracker to clean HUD Hero HP bars, CC trigger circle, popped Teslas, Tornado swirl, and rubble checks. |
| **Weekly Ranked attack cap wasted** | Lost placement/trophies | **Never** test directly in Ranked Mode — gate strictly behind G0→G4 (Friendly Challenges first, supervised first week). |
| **Account ban / ToS risk** | Account loss | Keep `libg.so` 100% offline in WSL2 Docker, never inspect live game memory, humanize every input with `human_mouse.py` WindMouse + jitter. |
| **GitHub Secret / Bloat Leak** | Exposed bot tokens or huge repo | Never commit `telegram_config.json`, `.env`, API tokens, `config/accounts.json`, `logs/`, `_snapshots/`, APKs, `libg.so`, `rootfs.tar`, or `*.pt` weights >50 MB without LFS/release assets. |

---

## 11. Git / GitHub Upload Safety Checklist (Root Repo Pre-Flight)

Before pushing this repository to GitHub:
1. Ensure `.gitignore` excludes: `telegram_config.json`, `.env`, `*.env`, `config/accounts.json`, `_last_clipboard_dump.json`, `logs/`, `_snapshots/`, `snapshots/`, `rdp_dual_session/`, `ranked_rl/data/external_weights/`, `ranked_rl/brain/checkpoints/`, `*.apk`, `*.tar`, `*.tar.gz`, `*.so`, `*.pt`, `*.onnx`, `external/`.
2. Rotate your Telegram bot token immediately if `telegram_config.json` was ever pushed anywhere previously.
3. Configure a GitHub remote (`git remote add origin https://github.com/<USER>/<REPO>.git`) — note: this workspace currently has **no remote configured** and `gh` CLI is not installed.
4. Keep `ranked_rl/` cleanly isolated in git history so `autoclicker.py` diffs stay zero.
