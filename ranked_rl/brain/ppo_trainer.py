"""Phase 6 / Track B: spatial CNN + factored masked-head PPO (real `libg.so`).

Supports:
* `--smoke-test`: fast CPU forward/backward/step verification (unchanged gate);
* `train-bc`: Behavioral Cloning warm-start from `v2_best.json` rollouts on real
  `libg.so` `live_step()` battles across `TH14-TH19` (+ optional `hard_layouts/`);
* `train-ppo`: clipped PPO + GAE fine-tuning on real `libg.so` `live_step()`,
  prioritizing harvested `<2 star` bases (`hard_layouts/`), with atomic
  resumable checkpoints and periodic fixed-suite evaluation against `v2_best.json`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

try:
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
except ImportError as _error:  # pragma: no cover - torch optional in CI
    torch = None
    _TORCH_ERROR = _error

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants, paths  # noqa: E402

N_ACTION_TYPES = 5            # WAIT / DEPLOY_CARD / HERO_ABILITY / SIEGE_RELEASE / RECALL
WAIT, DEPLOY_CARD, HERO_ABILITY, SIEGE_RELEASE, REDEPLOY_RECALL = range(5)


class MaskedFactoredActorCritic(nn.Module):
    """Grid encoder + global MLP -> factored masked heads + value."""

    def __init__(self, grid_channels: int = 11, global_size: int = 18,
                 n_cards: int = 5, map_size: int = 50, width: int = 32,
                 hidden: int = 256):
        if torch is None:  # pragma: no cover
            raise ImportError("torch is required for the PPO trainer "
                              f"({_TORCH_ERROR}); pip install torch --index-url "
                              "https://download.pytorch.org/whl/cpu")
        super().__init__()
        self.grid_channels = grid_channels
        self.global_size = global_size
        self.n_cards = n_cards
        self.map_size = map_size
        self.width = width
        self.hidden = hidden
        self.conv = nn.Sequential(
            nn.Conv2d(grid_channels, width, 3, padding=1), nn.ReLU(),
            nn.Conv2d(width, width, 3, padding=1), nn.ReLU(),
            nn.Conv2d(width, width, 3, stride=2, padding=1), nn.ReLU(),   # 50 -> 25
        )
        self.global_mlp = nn.Sequential(nn.Linear(global_size, 64), nn.ReLU())
        fused = width * (map_size // 2) * (map_size // 2) + 64
        self.trunk = nn.Sequential(nn.Linear(fused, hidden), nn.ReLU())
        self.action_type_head = nn.Linear(hidden, N_ACTION_TYPES)
        self.card_head = nn.Linear(hidden, n_cards)
        self.tile_head = nn.Sequential(nn.Conv2d(width, 1, 1))            # spatial logits
        self.value_head = nn.Linear(hidden, 1)

    def forward(self, grid, global_vec, masks=None):
        """Return per-head logits + value; masks apply -inf before softmax."""
        conv_out = self.conv(grid)
        fused_grid = conv_out.flatten(1)
        fused = torch.cat([fused_grid, self.global_mlp(global_vec)], dim=1)
        trunk = self.trunk(fused)
        action_logits = self.action_type_head(trunk)
        card_logits = self.card_head(trunk)
        tile_map = F.interpolate(conv_out, scale_factor=2, mode="nearest")
        tile_logits = self.tile_head(tile_map).flatten(1)                  # (B, map^2)
        value = self.value_head(trunk).squeeze(-1)
        if masks is not None:
            # Finite -1e9 gives exact 0.0 softmax prob in fp32 without -inf backward NaNs.
            mask_val = -1e9
            action_logits = action_logits.masked_fill(~masks["action_type"], mask_val)
            card_logits = card_logits.masked_fill(~masks["card_idx"], mask_val)
            tile_logits = tile_logits.masked_fill(~masks["tile_idx"], mask_val)
        return {"action_type": action_logits, "card_idx": card_logits,
                "tile_idx": tile_logits, "value": value}


def _safe_log_prob(logits: torch.Tensor, chosen: torch.Tensor) -> torch.Tensor:
    # Avoid NaN if a masked row had all -inf (never happens when env keeps >=1 legal bit).
    lp = F.log_softmax(logits, dim=-1)
    picked = lp.gather(1, chosen.view(-1, 1)).squeeze(1)
    return torch.where(torch.isfinite(picked), picked, torch.zeros_like(picked))


def masked_log_prob(logits_by_head: dict, action: dict,
                    conditional: bool = False) -> torch.Tensor:
    """Factored log-probability.

    When `conditional=True`, ignores unused heads: `card_idx` is skipped on WAIT
    and `tile_idx` is only scored on DEPLOY_CARD so gradients stay clean.
    """
    at = action["action_type"]
    total = _safe_log_prob(logits_by_head["action_type"], at)
    card_lp = _safe_log_prob(logits_by_head["card_idx"], action["card_idx"])
    tile_lp = _safe_log_prob(logits_by_head["tile_idx"], action["tile_idx"])
    if conditional:
        card_lp = torch.where(at != WAIT, card_lp, torch.zeros_like(card_lp))
        tile_lp = torch.where(at == DEPLOY_CARD, tile_lp, torch.zeros_like(tile_lp))
    return total + card_lp + tile_lp


def entropy_bonus(logits_by_head: dict,
                  action_type: Optional[torch.Tensor] = None) -> torch.Tensor:
    """Sum of per-head masked entropies (0 * -inf guarded in forward & backward).

    When `action_type` is supplied, skips unused heads (`card_idx` on WAIT,
    `tile_idx` on non-DEPLOY_CARD) so tile entropy never floods non-deploy steps.
    """
    total = torch.zeros_like(logits_by_head["action_type"][:, 0])
    for key in ("action_type", "card_idx", "tile_idx"):
        log_probs = F.log_softmax(logits_by_head[key], dim=-1)
        probs = log_probs.exp()
        safe_lp = torch.where(probs > 0, log_probs, torch.zeros_like(log_probs))
        head_ent = -(probs * safe_lp).sum(-1)
        if action_type is not None:
            if key == "card_idx":
                head_ent = torch.where(action_type != WAIT, head_ent, torch.zeros_like(head_ent))
            elif key == "tile_idx":
                head_ent = torch.where(action_type == DEPLOY_CARD, head_ent, torch.zeros_like(head_ent))
        total = total + head_ent
    return total


def compute_gae(rewards: np.ndarray, values: np.ndarray, dones: np.ndarray,
                gamma: float = 0.99, gae_lambda: float = 0.95) -> Tuple[np.ndarray, np.ndarray]:
    """Exact Generalized Advantage Estimation over a flat sequence of episodes."""
    rewards = np.asarray(rewards, dtype=np.float32)
    values = np.asarray(values, dtype=np.float32)
    dones = np.asarray(dones, dtype=np.float32)
    n = len(rewards)
    advantages = np.zeros(n, dtype=np.float32)
    last_adv = 0.0
    for t in range(n - 1, -1, -1):
        not_done = 1.0 - dones[t]
        next_v = values[t + 1] if (t + 1 < n) else 0.0
        delta = rewards[t] + gamma * next_v * not_done - values[t]
        last_adv = delta + gamma * gae_lambda * not_done * last_adv
        advantages[t] = last_adv
    returns = advantages + values
    return advantages, returns


def save_ppo_checkpoint(path: Path, model: MaskedFactoredActorCritic,
                        optimizer=None, meta: dict | None = None) -> Path:
    """Atomically persist model config, weights, optional optimizer, and metadata."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    payload = {
        "schema": "ranked_rl/ppo_checkpoint/1",
        "config": {
            "grid_channels": model.grid_channels,
            "global_size": model.global_size,
            "n_cards": model.n_cards,
            "map_size": model.map_size,
            "width": model.width,
            "hidden": model.hidden,
        },
        "model": model.state_dict(),
        "optimizer": optimizer.state_dict() if optimizer is not None else None,
        "meta": meta or {},
        "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    torch.save(payload, tmp)
    os.replace(tmp, path)
    return path


def load_ppo_checkpoint(path: Path, map_location: str = "cpu") -> Tuple[MaskedFactoredActorCritic, dict]:
    """Load model + full checkpoint dict saved by `save_ppo_checkpoint`."""
    payload = torch.load(Path(path), map_location=map_location, weights_only=False)
    cfg = payload["config"]
    model = MaskedFactoredActorCritic(
        grid_channels=int(cfg["grid_channels"]),
        global_size=int(cfg["global_size"]),
        n_cards=int(cfg["n_cards"]),
        map_size=int(cfg["map_size"]),
        width=int(cfg.get("width", 32)),
        hidden=int(cfg.get("hidden", 256)),
    )
    model.load_state_dict(payload["model"])
    return model, payload


class PPO:
    """Clipped PPO over the factored masked heads (joint per-head gradients)."""

    def __init__(self, model: MaskedFactoredActorCritic, lr: float = 1e-4,
                 gamma: float = 0.99, clip: float = 0.2, entropy_coef: float = 0.0005,
                 value_coef: float = 0.5):
        self.model = model
        self.optimizer = torch.optim.Adam(model.parameters(), lr=lr)
        self.gamma, self.clip = gamma, clip
        self.entropy_coef, self.value_coef = entropy_coef, value_coef

    def update(self, batch: dict, conditional: bool = False) -> dict:
        """One PPO step from a rollout batch (already masked at collection)."""
        logits = self.model(batch["grid"], batch["global"], batch["masks"])
        new_log_prob = masked_log_prob(logits, batch["actions"], conditional=conditional)
        entropy = entropy_bonus(
            logits, action_type=batch["actions"]["action_type"] if conditional else None)
        values = logits["value"]

        ratio = torch.exp(torch.clamp(new_log_prob - batch["old_log_prob"], -10.0, 10.0))
        adv = batch["advantages"]
        surr1 = ratio * adv
        surr2 = torch.clamp(ratio, 1.0 - self.clip, 1.0 + self.clip) * adv
        policy_loss = -torch.min(surr1, surr2).mean()
        value_loss = F.mse_loss(values, batch["returns"])
        loss = policy_loss + self.value_coef * value_loss - self.entropy_coef * entropy.mean()

        self.optimizer.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(self.model.parameters(), 1.0)
        self.optimizer.step()
        return {"loss": float(loss.detach()), "policy_loss": float(policy_loss.detach()),
                "value_loss": float(value_loss.detach()),
                "entropy": float(entropy.mean().detach())}


def bc_step(model: MaskedFactoredActorCritic, optimizer, batch: dict) -> dict:
    """One supervised Behavioral Cloning step minimizing conditional expert NLL."""
    logits = model(batch["grid"], batch["global"], batch["masks"])
    log_p = masked_log_prob(logits, batch["actions"], conditional=True)
    loss = -log_p.mean()
    optimizer.zero_grad()
    loss.backward()
    torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
    optimizer.step()
    return {"bc_loss": float(loss.detach())}


# -------------------------------------------------------------------------------------
# Rollout helpers (real libg.so ReplayPool workers)
# -------------------------------------------------------------------------------------
def _make_scenario(rng: np.random.Generator, layout: dict) -> object:
    from ranked_rl.sim import engine_client
    from ranked_rl.vision import trap_prior
    prior = trap_prior.infer_traps(layout, layout_db=[])
    keep = ([dict(t) for t in prior.traps if rng.random() < 0.7]
            if prior.traps else [])
    return engine_client.RobustScenario(
        castle=[], traps=keep, wake_delay={},
        drop_jitter_tiles=0.0, timing_jitter_seconds=0.0,
        rng_seed=int(rng.integers(0, 2**31)))


def _select_action(model: MaskedFactoredActorCritic, obs: dict, env,
                   rng_torch: torch.Generator, deterministic: bool = False) -> Tuple[int, int, int, float, dict]:
    """Sample (or argmax) a legal factored action with exact conditional masks."""
    grid_t = torch.from_numpy(obs["grid"]).unsqueeze(0)
    glob_t = torch.from_numpy(obs["global"]).unsqueeze(0)
    base_masks = env.action_masks()
    at_mask = torch.from_numpy(base_masks["action_type"]).unsqueeze(0)
    dummy_c = torch.ones(1, env.n_cards, dtype=torch.bool)
    dummy_t = torch.ones(1, constants.BATTLE_MAP * constants.BATTLE_MAP, dtype=torch.bool)
    with torch.no_grad():
        logits = model(grid_t, glob_t, {"action_type": at_mask, "card_idx": dummy_c, "tile_idx": dummy_t})
        at_probs = F.softmax(logits["action_type"], dim=-1)
        at = int(torch.argmax(at_probs, dim=-1)) if deterministic else int(
            torch.multinomial(at_probs, 1, generator=rng_torch))

        c_mask_np = env.card_mask_for(at)
        c_mask = torch.from_numpy(c_mask_np).unsqueeze(0)
        c_logits = logits["card_idx"].masked_fill(~c_mask, -1e9)
        c_probs = F.softmax(c_logits, dim=-1)
        ci = int(torch.argmax(c_probs, dim=-1)) if deterministic else int(
            torch.multinomial(c_probs, 1, generator=rng_torch))

        t_mask_np = env.tile_mask_for(at, ci)
        t_mask = torch.from_numpy(t_mask_np).unsqueeze(0)
        t_logits = logits["tile_idx"].masked_fill(~t_mask, -1e9)
        t_probs = F.softmax(t_logits, dim=-1)
        ti = int(torch.argmax(t_probs, dim=-1)) if deterministic else int(
            torch.multinomial(t_probs, 1, generator=rng_torch))

        step_masks = {"action_type": base_masks["action_type"], "card_idx": c_mask_np, "tile_idx": t_mask_np}
        lp = float(masked_log_prob(
            {"action_type": logits["action_type"], "card_idx": c_logits, "tile_idx": t_logits},
            {"action_type": torch.tensor([at]), "card_idx": torch.tensor([ci]), "tile_idx": torch.tensor([ti])},
            conditional=True,
        )[0])
        val = float(logits["value"][0])
    return at, ci, ti, lp, {"masks": step_masks, "value": val}


def _collect_bc_episode(pool, layout: dict, army: dict, apk_meta: dict, genome: np.ndarray,
                        mod_name: Optional[str], seed: int) -> Tuple[List[dict], float, int]:
    from ranked_rl.brain import train_overnight, v2_strategy
    from ranked_rl.sim import native_gym_env

    rng = np.random.default_rng(seed)
    orient = int(rng.integers(0, 8))
    prep = train_overnight.prepare_layout(layout, orient=orient, defense_scale=1.0, apk_meta=apk_meta)
    scenario = _make_scenario(rng, prep)
    th = int(prep.get("town_hall_level", 17))
    orders = v2_strategy.compile_plan(genome, prep, army, town_hall_level=th)
    env = native_gym_env.NativeAttackEnv(army, apk_meta=apk_meta)
    steps: List[dict] = []
    try:
        obs, _ = env.reset_episode(pool, prep, scenario, modifier_name=mod_name, town_hall_level=th)
        expert = env.expert_actions_from_orders(orders)
        ei = 0
        while not env.done and env.tick < constants.MAX_TICKS:
            if ei < len(expert) and expert[ei][0] <= env.tick:
                _, at, ci, ti = expert[ei]
                ei += 1
            else:
                at, ci, ti = WAIT, 0, 0
            at_mask = env.action_masks()["action_type"]
            if not at_mask[at]:
                at, ci, ti = WAIT, 0, 0
            c_mask = env.card_mask_for(at)
            t_mask = env.tile_mask_for(at, ci)
            if not c_mask[ci]:
                at, ci, ti = WAIT, 0, 0
                c_mask = env.card_mask_for(at)
                t_mask = env.tile_mask_for(at, ci)
            if not t_mask[ti]:
                # Snap to nearest legal deployable tile if expert tile hits a building edge.
                legal = np.flatnonzero(t_mask)
                if len(legal) > 0:
                    ti = int(legal[0])
                else:
                    at, ci, ti = WAIT, 0, 0
            steps.append({
                "grid": obs["grid"], "global": obs["global"],
                "action": (at, ci, ti),
                "masks": {"action_type": at_mask, "card_idx": c_mask, "tile_idx": t_mask},
            })
            obs, _, _, _ = env.step(at, ci, ti)
        return steps, env.destruction, env.stars
    finally:
        env.close_session()


def _collect_ppo_episode(pool, model: MaskedFactoredActorCritic, layout: dict, army: dict,
                         apk_meta: dict, mod_name: Optional[str], seed: int,
                         deterministic: bool = False, orient: Optional[int] = None) -> Tuple[List[dict], float, int]:
    from ranked_rl.brain import train_overnight
    from ranked_rl.sim import native_gym_env

    rng = np.random.default_rng(seed)
    chosen_orient = int(rng.integers(0, 8)) if orient is None else int(orient)
    prep = train_overnight.prepare_layout(layout, orient=chosen_orient, defense_scale=1.0, apk_meta=apk_meta)
    scenario = _make_scenario(rng, prep)
    th = int(prep.get("town_hall_level", 17))
    env = native_gym_env.NativeAttackEnv(army, apk_meta=apk_meta)
    g_torch = torch.Generator().manual_seed(seed)
    steps: List[dict] = []
    try:
        obs, _ = env.reset_episode(pool, prep, scenario, modifier_name=mod_name, town_hall_level=th)
        while not env.done and env.tick < constants.MAX_TICKS:
            at, ci, ti, lp, extra = _select_action(model, obs, env, g_torch, deterministic=deterministic)
            next_obs, rew, done, _ = env.step(at, ci, ti)
            steps.append({
                "grid": obs["grid"], "global": obs["global"],
                "action": (at, ci, ti), "log_prob": lp,
                "value": extra["value"], "reward": rew, "done": float(done),
                "masks": extra["masks"],
            })
            obs = next_obs
        return steps, env.destruction, env.stars
    finally:
        env.close_session()


def _stack_batch(samples: List[dict], include_ppo: bool = False) -> dict:
    batch = {
        "grid": torch.from_numpy(np.stack([s["grid"] for s in samples])),
        "global": torch.from_numpy(np.stack([s["global"] for s in samples])),
        "actions": {
            "action_type": torch.tensor([s["action"][0] for s in samples], dtype=torch.long),
            "card_idx": torch.tensor([s["action"][1] for s in samples], dtype=torch.long),
            "tile_idx": torch.tensor([s["action"][2] for s in samples], dtype=torch.long),
        },
        "masks": {
            "action_type": torch.from_numpy(np.stack([s["masks"]["action_type"] for s in samples])),
            "card_idx": torch.from_numpy(np.stack([s["masks"]["card_idx"] for s in samples])),
            "tile_idx": torch.from_numpy(np.stack([s["masks"]["tile_idx"] for s in samples])),
        },
    }
    if include_ppo:
        adv = np.asarray([s["advantage"] for s in samples], dtype=np.float32)
        adv = (adv - adv.mean()) / (adv.std() + 1e-6)
        batch["advantages"] = torch.from_numpy(adv)
        batch["returns"] = torch.from_numpy(np.asarray([s["return"] for s in samples], dtype=np.float32))
        batch["old_log_prob"] = torch.from_numpy(np.asarray([s["log_prob"] for s in samples], dtype=np.float32))
    return batch


def _eval_suite(villages: List[dict]) -> List[Tuple[dict, int, str]]:
    """Fixed balanced validation suite across TH17-TH19 (up to 24 games)."""
    picked: List[Tuple[dict, int, str]] = []
    for th_target in (17, 18, 19):
        tier = [v for v in villages if int(v.get("town_hall_level", 0)) == th_target]
        if not tier:
            continue
        if len(tier) >= 4:
            for v in tier[:4]:
                picked.append((v, 0, "legend_three"))
                picked.append((v, 3, "hard_mode"))
        else:
            for v in tier[:2]:
                for orient, mod in ((0, "legend_three"), (3, "hard_mode"),
                                    (5, "legend_three"), (7, "hard_mode")):
                    picked.append((v, orient, mod))
    if not picked:
        for v in villages[:3]:
            picked.append((v, 0, "hard_mode"))
    return picked


def _evaluate_model(pool, model: MaskedFactoredActorCritic, suite: List[Tuple[dict, int, str]],
                    army: dict, apk_meta: dict, workers: int) -> dict:
    model.eval()
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = [ex.submit(_collect_ppo_episode, pool, model, v, army, apk_meta, mod, 1000 + i, True, orient)
                for i, (v, orient, mod) in enumerate(suite)]
        res = [f.result() for f in futs]
    dests = [r[1] for r in res]
    stars = [r[2] for r in res]
    return {
        "mean": round(float(np.mean(dests)), 2),
        "rate_2star": round(float(np.mean([s >= 2 for s in stars])), 3),
        "rate_3star": round(float(np.mean([s >= 3 for s in stars])), 3),
        "n": len(dests),
    }


def _open_native_pool(workers: int):
    from ranked_rl.sim import engine_client
    cmd = engine_client.windows_docker_worker_command()
    for attempt in range(2):
        backend = engine_client.NativeReplayPoolBackend(workers=workers, worker_command=cmd)
        try:
            pool = backend._import_pool()
            return backend, pool
        except Exception as err:
            backend.close()
            if attempt == 1:
                raise
            print(f"[ppo] retrying cold native worker ({err})", file=sys.stderr)


# -------------------------------------------------------------------------------------
# CLI entry points
# -------------------------------------------------------------------------------------
def run_train_bc(args) -> int:
    from ranked_rl.brain import train_overnight, v2_strategy
    from ranked_rl.sim import native_gym_env

    army = train_overnight.load_training_army(include_loadout=True)
    apk_meta = train_overnight.load_apk_building_meta()
    normal_pool = [v for v in train_overnight.load_village_pool() if int(v.get("town_hall_level", 0)) >= 14]
    hard_pool = native_gym_env.load_hard_layouts()
    ckpt = v2_strategy.load_checkpoint(Path(args.v2_checkpoint))
    genome = ckpt["best"]["genome"] if (ckpt and ckpt.get("best")) else v2_strategy.default_genome()
    n_cards = len(native_gym_env.build_army_cards(army))
    g_size = native_gym_env.global_obs_size(army)
    model = MaskedFactoredActorCritic(11, g_size, n_cards, constants.BATTLE_MAP,
                                      width=args.width, hidden=args.hidden)
    opt = torch.optim.Adam(model.parameters(), lr=args.lr)
    rng = np.random.default_rng(args.seed)
    mods = (None, "legend_three", "hard_mode")

    print(f"[bc] episodes={args.episodes} workers={args.workers} normal={len(normal_pool)} "
          f"hard={len(hard_pool)} cards={n_cards} global={g_size} params={sum(p.numel() for p in model.parameters())}")
    backend, pool = _open_native_pool(args.workers)
    try:
        samples: List[dict] = []
        dests, stars = [], []
        t0 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = []
            for i in range(args.episodes):
                v = native_gym_env.sample_village(normal_pool, hard_pool, rng)
                futs.append(ex.submit(_collect_bc_episode, pool, v, army, apk_meta,
                                      genome, mods[i % len(mods)], args.seed + i))
            for i, f in enumerate(futs, 1):
                st, d, s = f.result()
                samples.extend(st)
                dests.append(d)
                stars.append(s)
                if i % max(1, min(20, args.episodes)) == 0 or i == args.episodes:
                    print(f"[bc] collected {i}/{args.episodes} eps ({len(samples)} steps) "
                          f"expert_mean={np.mean(dests):.1f}% 3*={np.mean([x>=3 for x in stars]):.2f} "
                          f"dt={time.perf_counter()-t0:.1f}s")
        # Train BC epochs
        model.train()
        for ep in range(1, args.epochs + 1):
            order = rng.permutation(len(samples))
            losses = []
            for start in range(0, len(order), args.batch_size):
                idx = order[start:start + args.batch_size]
                stat = bc_step(model, opt, _stack_batch([samples[int(k)] for k in idx]))
                losses.append(stat["bc_loss"])
            print(f"[bc] epoch {ep}/{args.epochs} loss={np.mean(losses):.4f}")
        suite = _eval_suite(normal_pool)
        ev = _evaluate_model(pool, model, suite, army, apk_meta, args.workers)
        print(f"[bc] held-out eval: {ev}")
        out_path = save_ppo_checkpoint(Path(args.out), model, opt,
                                       {"stage": "bc", "episodes": args.episodes,
                                        "expert_mean": float(np.mean(dests)), "eval": ev})
        print(f"[bc] saved -> {out_path}")
    finally:
        backend.close()
    return 0


def run_train_ppo(args) -> int:
    from ranked_rl.brain import train_overnight
    from ranked_rl.sim import native_gym_env

    army = train_overnight.load_training_army(include_loadout=True)
    apk_meta = train_overnight.load_apk_building_meta()
    normal_pool = [v for v in train_overnight.load_village_pool() if int(v.get("town_hall_level", 0)) >= 14]
    hard_pool = native_gym_env.load_hard_layouts()
    ckpt_path = Path(args.checkpoint)
    if ckpt_path.is_file():
        model, payload = load_ppo_checkpoint(ckpt_path)
        start_iter = int(payload.get("meta", {}).get("iteration", 0))
        best_mean = float(payload.get("meta", {}).get("best_mean", -1.0))
        print(f"[ppo] resumed {ckpt_path} iter={start_iter} best_mean={best_mean:.2f}")
    elif args.init and Path(args.init).is_file():
        model, _ = load_ppo_checkpoint(Path(args.init))
        start_iter, best_mean = 0, -1.0
        print(f"[ppo] warm-started from {args.init}")
    else:
        n_cards = len(native_gym_env.build_army_cards(army))
        g_size = native_gym_env.global_obs_size(army)
        model = MaskedFactoredActorCritic(11, g_size, n_cards, constants.BATTLE_MAP,
                                          width=args.width, hidden=args.hidden)
        start_iter, best_mean = 0, -1.0
        print(f"[ppo] starting fresh (no --init / checkpoint)")

    ppo = PPO(model, lr=args.lr, entropy_coef=args.entropy_coef)
    rng = np.random.default_rng(args.seed + start_iter)
    suite = _eval_suite(normal_pool)
    mods = (None, "legend_one", "legend_two", "legend_three", "hard_mode")
    deadline = time.perf_counter() + args.hours * 3600.0 if args.hours > 0 else float("inf")
    max_iters = args.iterations if args.iterations > 0 else (1_000_000 if args.hours > 0 else 200)
    metrics_path = paths.LOGS / "ppo_metrics.jsonl"
    metrics_path.parent.mkdir(parents=True, exist_ok=True)

    backend, pool = _open_native_pool(args.workers)
    try:
        it = start_iter
        while it < start_iter + max_iters and time.perf_counter() < deadline:
            it += 1
            t0 = time.perf_counter()
            model.eval()
            rollout: List[dict] = []
            dests, stars = [], []
            with ThreadPoolExecutor(max_workers=args.workers) as ex:
                futs = []
                for i in range(args.episodes_per_iter):
                    v = native_gym_env.sample_village(normal_pool, hard_pool, rng, hard_weight=args.hard_weight)
                    mod = mods[int(rng.integers(0, len(mods)))]
                    futs.append(ex.submit(_collect_ppo_episode, pool, model, v, army, apk_meta, mod,
                                          args.seed + it * 1000 + i, False, None))
                for f in futs:
                    ep_steps, d, s = f.result()
                    if ep_steps:
                        adv, ret = compute_gae(
                            np.array([x["reward"] for x in ep_steps], dtype=np.float32),
                            np.array([x["value"] for x in ep_steps], dtype=np.float32),
                            np.array([x["done"] for x in ep_steps], dtype=np.float32),
                        )
                        for x, a, r in zip(ep_steps, adv, ret):
                            x["advantage"] = float(a)
                            x["return"] = float(r)
                        rollout.extend(ep_steps)
                    dests.append(d)
                    stars.append(s)

            model.train()
            p_stats = []
            for _ in range(args.epochs):
                order = rng.permutation(len(rollout))
                for start in range(0, len(order), args.batch_size):
                    idx = order[start:start + args.batch_size]
                    p_stats.append(ppo.update(_stack_batch([rollout[int(k)] for k in idx], include_ppo=True),
                                              conditional=True))
            mean_loss = float(np.mean([x["loss"] for x in p_stats])) if p_stats else 0.0
            mean_ent = float(np.mean([x["entropy"] for x in p_stats])) if p_stats else 0.0
            train_mean = float(np.mean(dests))
            r2 = float(np.mean([x >= 2 for x in stars]))
            r3 = float(np.mean([x >= 3 for x in stars]))
            dt = time.perf_counter() - t0
            record = {"iter": it, "eps": len(dests), "steps": len(rollout),
                      "train_mean": round(train_mean, 2), "train_2star": round(r2, 3),
                      "train_3star": round(r3, 3), "loss": round(mean_loss, 4),
                      "entropy": round(mean_ent, 3), "entropy_coef": args.entropy_coef,
                      "hard_pool": len(hard_pool), "dt": round(dt, 1),
                      "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}
            msg = (f"[ppo iter {it:3d}] eps={len(dests)} steps={len(rollout)} "
                   f"mean={train_mean:.1f}% 2*={r2:.2f} 3*={r3:.2f} loss={mean_loss:.3f} "
                   f"ent={mean_ent:.3f} hard_pool={len(hard_pool)} dt={dt:.1f}s")
            if it % args.eval_every == 0 or it == start_iter + max_iters:
                ev = _evaluate_model(pool, model, suite, army, apk_meta, args.workers)
                record["eval"] = ev
                msg += f" | val={ev['mean']:.1f}% 2*={ev['rate_2star']:.2f} 3*={ev['rate_3star']:.2f}"
                if ev["mean"] > best_mean:
                    best_mean = ev["mean"]
                    save_ppo_checkpoint(ckpt_path, model, ppo.optimizer,
                                        {"stage": "ppo", "iteration": it, "best_mean": best_mean, "eval": ev})
                    record["new_best"] = True
                    msg += " *NEW BEST*"
            with metrics_path.open("a", encoding="utf-8") as mf:
                mf.write(json.dumps(record) + "\n")
            print(msg, flush=True)
    finally:
        backend.close()
    return 0


def smoke_test(seed: int = 0, n_cards: int = 5, grid_channels: int = 11,
               global_size: int = 18, map_size: int = 50) -> dict:
    """Forward + backward + masked PPO step on CPU; verifies gradient flow."""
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
    masks["tile_idx"][:, :500] = True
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
             "returns": returns, "advantages": advantages, "old_log_prob": old_log_prob}

    stats = ppo.update(batch)
    grads = {name: float(param.grad.abs().sum())
             for name, param in model.named_parameters() if param.grad is not None}
    return {"stats": stats, "head_gradients_present": bool(grads),
            "n_parameters": sum(p.numel() for p in model.parameters())}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke-test", action="store_true",
                        help="one masked PPO forward/backward/step on CPU")
    sub = parser.add_subparsers(dest="cmd")

    p_bc = sub.add_parser("train-bc", help="warm-start PPO from v2_best.json on real libg.so")
    p_bc.add_argument("--episodes", type=int, default=64)
    p_bc.add_argument("--epochs", type=int, default=4)
    p_bc.add_argument("--batch-size", type=int, default=64)
    p_bc.add_argument("--workers", type=int, default=4)
    p_bc.add_argument("--width", type=int, default=24)
    p_bc.add_argument("--hidden", type=int, default=192)
    p_bc.add_argument("--lr", type=float, default=1e-3)
    p_bc.add_argument("--seed", type=int, default=0)
    p_bc.add_argument("--v2-checkpoint", type=str, default=str(paths.CHECKPOINTS / "v2_best.json"))
    p_bc.add_argument("--out", type=str, default=str(paths.CHECKPOINTS / "ppo_bc.pt"))

    p_ppo = sub.add_parser("train-ppo", help="fine-tune closed-loop PPO on real libg.so")
    p_ppo.add_argument("--init", type=str, default=str(paths.CHECKPOINTS / "ppo_bc.pt"))
    p_ppo.add_argument("--checkpoint", type=str, default=str(paths.CHECKPOINTS / "ppo_best.pt"))
    p_ppo.add_argument("--iterations", type=int, default=0,
                       help="0 = unbounded when --hours > 0 (else 200)")
    p_ppo.add_argument("--hours", type=float, default=0.0, help="0 = no wall-clock cap")
    p_ppo.add_argument("--episodes-per-iter", type=int, default=16)
    p_ppo.add_argument("--epochs", type=int, default=3)
    p_ppo.add_argument("--batch-size", type=int, default=64)
    p_ppo.add_argument("--workers", type=int, default=4)
    p_ppo.add_argument("--width", type=int, default=24)
    p_ppo.add_argument("--hidden", type=int, default=192)
    p_ppo.add_argument("--lr", type=float, default=1e-4)
    p_ppo.add_argument("--entropy-coef", type=float, default=0.0005)
    p_ppo.add_argument("--eval-every", type=int, default=10)
    p_ppo.add_argument("--hard-weight", type=float, default=0.65)
    p_ppo.add_argument("--seed", type=int, default=0)

    args = parser.parse_args(argv)
    if args.smoke_test:
        print(json.dumps(smoke_test(), indent=2))
        return 0
    if args.cmd == "train-bc":
        return run_train_bc(args)
    if args.cmd == "train-ppo":
        return run_train_ppo(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
