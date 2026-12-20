#!/usr/bin/env bash
# Vast.ai / RunPod launcher for full spatial PPO training (blueprint Phase 6 Track B).
#
# Mirrors NathanNT's clash-rl/vast workflow: many CPU cores driving the native
# ReplayPool workers + one NVIDIA GPU learner.  The mock backend trains without
# the native runtime, but real game parity REQUIRES the pinned APK 19.32.4
# runtime bundle (see ranked_rl/RESULTS.md "BLOCKED" items).
#
# Local dry run (mock judge, CPU only):
#   bash ranked_rl/brain/train_vast.sh --backend mock --generations 20
#
# Vast.ai instance (native judge):
#   1. Pick an instance template with CUDA + Docker (e.g. pytorch/pytorch:2.x-cuda12).
#   2. Upload the repo (without external/), plus:
#        - external/clash-battle-engine           (clone)
#        - the prepared runtime bundle + APK tables (see NathanNT tools/clash-replay README)
#   3. bash ranked_rl/brain/train_vast.sh --backend native --workers 8
set -euo pipefail

BACKEND="${BACKEND:-mock}"
GENERATIONS="${GENERATIONS:-20}"
POPULATION="${POPULATION:-24}"
PPO_EPOCHS="${PPO_EPOCHS:-100}"
WORKERS="${WORKERS:-4}"

while [ $# -gt 0 ]; do
  case "$1" in
    --backend) BACKEND="$2"; shift 2 ;;
    --generations) GENERATIONS="$2"; shift 2 ;;
    --population) POPULATION="$2"; shift 2 ;;
    --ppo-epochs) PPO_EPOCHS="$2"; shift 2 ;;
    --workers) WORKERS="$2"; shift 2 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

echo "[train_vast] backend=$BACKEND generations=$GENERATIONS workers=$WORKERS"
echo "[train_vast] python=$(python3 --version)"

if [ "$BACKEND" = "native" ]; then
  if [ ! -d external/clash-battle-engine ]; then
    echo "BLOCKED: external/clash-battle-engine missing (native backend)." >&2
    exit 3
  fi
  if [ ! -f ranked_rl/data/game_database/manifest.json ]; then
    echo "BLOCKED: APK game database missing; run ranked_rl/data/sync_apk_db.py first." >&2
    exit 3
  fi
fi

# 1) Track A: neuroevolution (CPU friendly, resumable atomic checkpoints)
python3 -m ranked_rl.brain.neuro_policy train \
  --generations "$GENERATIONS" --population "$POPULATION" --runs 4 \
  --checkpoint ranked_rl/brain/checkpoints/neuro_checkpoint.json

# 2) Track B: spatial PPO (needs torch; CUDA used automatically when present)
python3 - <<'PY'
import torch
print(f"[train_vast] torch {torch.__version__} cuda={torch.cuda.is_available()}")
PY
python3 -m ranked_rl.brain.ppo_trainer --smoke-test

# Full PPO curriculum (GPU): activate once the smoke test passes on the instance.
# python3 -m ranked_rl.brain.ppo_curriculum --epochs "$PPO_EPOCHS" --workers "$WORKERS"

echo "[train_vast] done. Checkpoints under ranked_rl/brain/checkpoints/ (gitignored)."
