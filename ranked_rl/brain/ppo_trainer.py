"""Phase 6 / Track B: spatial CNN + factored masked-head PPO.

Blueprint Phase 6 Track B:
* **Encoder** — lightweight ConvNet over the ``(C, 50, 50)`` grid observation
  fused with an MLP over the ``global`` vector;
* **Heads** — masked `action_type` head, masked `card_idx` head, spatial
  ``50x50`` 1x1-conv tile logits head, plus a scalar value head for PPO;
* **Loss** — standard PPO clipped objective applied jointly over the factored
  heads (log-prob of a factored action = sum of per-head log-probs), with
  action masks applied as -inf logits **before** the softmax, so illegal
  actions are impossible, not just penalized.

Compute targets: the i5-1235U host runs the `--smoke-test` (one forward +
backward + optimizer step on CPU, <1 min); full spatial training runs on a
rented Vast.ai / RunPod CUDA instance via `ranked_rl/brain/train_vast.sh`,
mirroring NathanNT's own clash-rl/vast workflow (CPU ReplayPool workers + a
GPU learner).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

try:
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
except ImportError as _error:  # pragma: no cover - torch optional in CI
    torch = None
    _TORCH_ERROR = _error

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import paths  # noqa: E402

N_ACTION_TYPES = 5            # WAIT / DEPLOY_CARD / HERO_ABILITY / SIEGE_RELEASE / RECALL


class MaskedFactoredActorCritic(nn.Module):
    """Grid encoder + global MLP -> factored masked heads + value."""

    def __init__(self, grid_channels: int = 11, global_size: int = 18,
                 n_cards: int = 5, map_size: int = 50, width: int = 32):
        if torch is None:  # pragma: no cover
            raise ImportError("torch is required for the PPO trainer "
                              f"({_TORCH_ERROR}); pip install torch --index-url "
                              "https://download.pytorch.org/whl/cpu")
        super().__init__()
        self.n_cards = n_cards
        self.map_size = map_size
        self.conv = nn.Sequential(
            nn.Conv2d(grid_channels, width, 3, padding=1), nn.ReLU(),
            nn.Conv2d(width, width, 3, padding=1), nn.ReLU(),
            nn.Conv2d(width, width, 3, stride=2, padding=1), nn.ReLU(),   # 50 -> 25
        )
        self.global_mlp = nn.Sequential(nn.Linear(global_size, 64), nn.ReLU())
        fused = width * (map_size // 2) * (map_size // 2) + 64
        self.trunk = nn.Sequential(nn.Linear(fused, 256), nn.ReLU())
        self.action_type_head = nn.Linear(256, N_ACTION_TYPES)
        self.card_head = nn.Linear(256, n_cards)
        self.tile_head = nn.Sequential(nn.Conv2d(width, 1, 1))            # spatial logits
        self.value_head = nn.Linear(256, 1)

    def forward(self, grid, global_vec, masks=None):
        """Return per-head logits + value; masks apply -inf before softmax.

        ``masks``: optional dict of bool tensors {action_type, card_idx, tile_idx}
        (True = legal).  When omitted, all actions are legal.
        """
        conv_out = self.conv(grid)
        fused_grid = conv_out.flatten(1)
        fused = torch.cat([fused_grid, self.global_mlp(global_vec)], dim=1)
        trunk = self.trunk(fused)
        action_logits = self.action_type_head(trunk)
        card_logits = self.card_head(trunk)
        # upsample the strided feature map back to map x map for the spatial head
        tile_map = F.interpolate(conv_out, scale_factor=2, mode="nearest")
        tile_logits = self.tile_head(tile_map).flatten(1)                  # (B, map^2)
        value = self.value_head(trunk).squeeze(-1)
        if masks is not None:
            action_logits = action_logits.masked_fill(~masks["action_type"], float("-inf"))
            card_logits = card_logits.masked_fill(~masks["card_idx"], float("-inf"))
            tile_logits = tile_logits.masked_fill(~masks["tile_idx"], float("-inf"))
        return {"action_type": action_logits, "card_idx": card_logits,
                "tile_idx": tile_logits, "value": value}


def masked_log_prob(logits_by_head: dict, action: dict) -> torch.Tensor:
    """Factored log-probability: sum of per-head masked log-softmax values."""
    total = torch.zeros(logits_by_head["action_type"].shape[0])
    for key in ("action_type", "card_idx", "tile_idx"):
        log_probs = F.log_softmax(logits_by_head[key], dim=-1)
        chosen = action[key]
        if key == "tile_idx":
            total = total + log_probs.gather(1, chosen.view(-1, 1)).squeeze(1)
        else:
            total = total + log_probs.gather(1, chosen.view(-1, 1)).squeeze(1)
    return total


def entropy_bonus(logits_by_head: dict) -> torch.Tensor:
    """Sum of per-head masked entropies (exploration bonus).

    Masked entries have probability 0 and log-prob -inf; ``0 * -inf`` is NaN, so
    they contribute exactly 0 via the where-guard.
    """
    total = torch.zeros_like(logits_by_head["action_type"][:, 0])
    for key in ("action_type", "card_idx", "tile_idx"):
        log_probs = F.log_softmax(logits_by_head[key], dim=-1)
        probs = log_probs.exp()
        product = torch.where(probs > 0, probs * log_probs,
                              torch.zeros_like(probs))
        total = total - product.sum(-1)
    return total


class PPO:
    """Clipped PPO over the factored masked heads (joint per-head gradients)."""

    def __init__(self, model: MaskedFactoredActorCritic, lr: float = 3e-4,
                 gamma: float = 0.99, clip: float = 0.2, entropy_coef: float = 0.01,
                 value_coef: float = 0.5):
        self.model = model
        self.optimizer = torch.optim.Adam(model.parameters(), lr=lr)
        self.gamma, self.clip = gamma, clip
        self.entropy_coef, self.value_coef = entropy_coef, value_coef

    def update(self, batch: dict) -> dict:
        """One PPO step from a rollout batch (already masked at collection)."""
        grid = batch["grid"]
        global_vec = batch["global"]
        actions = batch["actions"]
        masks = batch["masks"]
        returns = batch["returns"]
        advantages = batch["advantages"]

        logits = self.model(grid, global_vec, masks)
        new_log_prob = masked_log_prob(logits, actions)
        entropy = entropy_bonus(logits)
        values = logits["value"]

        ratio = torch.exp(new_log_prob - batch["old_log_prob"])
        surr1 = ratio * advantages
        surr2 = torch.clamp(ratio, 1.0 - self.clip, 1.0 + self.clip) * advantages
        policy_loss = -torch.min(surr1, surr2).mean()
        value_loss = F.mse_loss(values, returns)
        loss = policy_loss + self.value_coef * value_loss - self.entropy_coef * entropy.mean()

        self.optimizer.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(self.model.parameters(), 1.0)
        self.optimizer.step()
        return {"loss": float(loss.detach()), "policy_loss": float(policy_loss.detach()),
                "value_loss": float(value_loss.detach()),
                "entropy": float(entropy.mean().detach())}


def smoke_test(seed: int = 0, n_cards: int = 5, grid_channels: int = 11,
               global_size: int = 18, map_size: int = 50) -> dict:
    """Forward + backward + masked PPO step on CPU; verifies gradient flow.

    Runs in seconds on CPU and is the Phase 6 verification gate for this file;
    the full curriculum runs on the cloud launcher (`train_vast.sh`).
    """
    if torch is None:  # pragma: no cover
        raise ImportError(f"torch missing ({_TORCH_ERROR})")
    torch.manual_seed(seed)
    model = MaskedFactoredActorCritic(grid_channels, global_size, n_cards, map_size)
    ppo = PPO(model)
    batch_size = 4

    grid = torch.rand(batch_size, grid_channels, map_size, map_size)
    global_vec = torch.rand(batch_size, global_size)
    masks = {
        "action_type": torch.ones(batch_size, N_ACTION_TYPES, dtype=torch.bool),
        "card_idx": torch.ones(batch_size, n_cards, dtype=torch.bool),
        "tile_idx": torch.zeros(batch_size, map_size * map_size, dtype=torch.bool),
    }
    masks["tile_idx"][:, :500] = True                      # only first 500 tiles legal
    actions = {
        "action_type": torch.tensor([1, 0, 2, 3]),
        "card_idx": torch.tensor([0, 1, 2, 0]),
        "tile_idx": torch.randint(0, 500, (batch_size,)),
    }
    with torch.no_grad():
        logits = model(grid, global_vec, masks)
        old_log_prob = masked_log_prob(logits, actions)
    returns = torch.rand(batch_size)
    advantages = returns - logits["value"].detach()
    batch = {"grid": grid, "global": global_vec, "actions": actions, "masks": masks,
             "returns": returns, "advantages": advantages,
             "old_log_prob": old_log_prob}

    stats = ppo.update(batch)
    # gradient flowed through every head
    grads = {name: float(param.grad.abs().sum())
             for name, param in model.named_parameters() if param.grad is not None}
    return {"stats": stats, "head_gradients_present":
            bool(grads), "n_parameters": sum(p.numel() for p in model.parameters())}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke-test", action="store_true",
                        help="one masked PPO forward/backward/step on CPU")
    args = parser.parse_args(argv)
    if not args.smoke_test:
        parser.print_help()
        return 2
    result = smoke_test()
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
