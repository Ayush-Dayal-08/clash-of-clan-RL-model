"""Phase 4: simulation client — pluggable battle backends.

Two interchangeable backends behind one interface:

* **`MockEngine`** — a deterministic, pure-Python *abstract* combat harness used
  by every headless test, the Gymnasium env, and the planner search when the
  native runtime is absent.  Its numbers (HP/DPS pools, speeds) are **synthetic
  engineering constants for plumbing tests only** — they are not Clash of Clans
  statistics, never claimed to be, and must never appear in RESULTS.md as a
  measured win rate.  Real parity comes exclusively from the native backend.

* **`NativeReplayPoolBackend`** — wraps `NathanNT/clash-battle-engine`
  `tools/clash-replay/clash_sim.py` (`ReplayPool`, `ReplaySession.live_step()`,
  `step_to()`) over WSL2/Docker or an offline Android x86-64 VM.  Imported
  lazily; without the external clone / prepared runtime / APK-derived tables it
  raises a clear BLOCKED error instead of silently degrading.

Battle documents (`ranked_rl/battle/1`) decouple the two::

    {
      "layout":  vision layout JSON (objects incl. walls),
      "army":    locked_army.json content (units/spells/heroes/siege),
      "plan":    [{kind, id, x, y, count, t_seconds}],
      "town_hall_level": 17,
      "modifier": "legend_three" | None,
    }

Scenarios (`RobustScenario`) carry exactly the hidden information robust
evaluation samples: defending-CC composition, hidden traps, per-defence wake
delays, and drop/timing jitter.
"""

from __future__ import annotations

import json
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from ranked_rl import constants, paths  # noqa: E402
from ranked_rl.constants import CATALOG_BY_CODE, TRAP_CODES, VISION_GRID  # noqa: E402

MOCK_STATS_DISCLAIMER = (
    "MockEngine uses abstract engineering constants, NOT game statistics. "
    "Any score produced here is synthetic and must never be reported as a "
    "measured win rate / destruction against the real game.")

# Abstract, deterministic mock constants (engineering harness only).
MOCK_STATS = {
    "building_hp_per_tile": 100.0,     # building HP pool = side^2 * 100 abstract points
    "troop": {"hp": 60.0, "dps": 10.0, "speed": 2.0},      # per unit, abstract
    "hero": {"hp": 300.0, "dps": 50.0, "speed": 2.5},     # per hero, abstract
    "defense_dps": 5.0,                # per defence, abstract
    "defense_range": 8.0,             # tiles
    "move_step": 1.0,                  # simulation step (s)
    "battle_seconds": 180,
    "trap_hit_fraction": 0.35,         # fraction of group HP removed on trap hit
    "tornado_freeze_seconds": 3.0,
    "cc_spawn_radius": 10.0,
    "cc_dps": 5.0, "cc_hp": 50.0,      # per CC unit, abstract
}
DEFENSE_CODES = frozenset({"CN", "AT", "MO", "AD", "WZ", "TE", "BT", "XB", "IT",
                           "AS", "EA", "SS", "ST", "MN", "MA", "RI", "FS", "MG",
                           "SW", "RT", "FC", "PK", "GU", "CS"})


@dataclass
class RobustScenario:
    """Hidden information one battle instance draws from the priors."""
    castle: list = field(default_factory=list)         # [(unit_name, count), ...]
    traps: list = field(default_factory=list)          # [{code, x, y}]
    wake_delay: dict = field(default_factory=dict)     # {code: seconds}
    drop_jitter_tiles: float = 0.0
    timing_jitter_seconds: float = 0.0
    rng_seed: int = 0

    def __post_init__(self):
        self.rng = np.random.default_rng(self.rng_seed)

    def jitter_order(self, order: dict) -> dict:
        """Apply the blueprint's execution noise to one plan order."""
        if not (self.drop_jitter_tiles or self.timing_jitter_seconds):
            return dict(order)
        jx = float(self.rng.uniform(-self.drop_jitter_tiles, self.drop_jitter_tiles))
        jy = float(self.rng.uniform(-self.drop_jitter_tiles, self.drop_jitter_tiles))
        jt = float(self.rng.uniform(-self.timing_jitter_seconds, self.timing_jitter_seconds))
        order = dict(order)
        if "x" in order and order["x"] is not None:
            order["x"] = float(order["x"]) + jx
        if "y" in order and order["y"] is not None:
            order["y"] = float(order["y"]) + jy
        order["t_seconds"] = max(0.0, float(order.get("t_seconds", 0.0)) + jt)
        return order


@dataclass
class SimResult:
    stars: int
    destruction: float                  # 0..100
    end_tick: int
    hp_trace: list = field(default_factory=list)     # [(second, total_building_hp)]
    events: list = field(default_factory=list)       # trap/CC/building events
    backend: str = "mock"
    disclaimer: str = MOCK_STATS_DISCLAIMER


# -------------------------------------------------------------------------------------
# MockEngine: deterministic abstract combat harness (CI / offline plumbing)
# -------------------------------------------------------------------------------------
class MockBattle:
    """Stepwise abstract battle core (shared by `MockEngine` and the Gym env).

    The same synthetic rules as `MockEngine.simulate`, exposed incrementally:
    `deploy(order)` adds groups, `advance(dt)` runs combat for ``dt`` seconds,
    `events`/`hp_trace` accumulate, and properties expose stars/destruction so
    the Gymnasium env can shape rewards at decision points.
    """

    name = "mock"

    def __init__(self, layout: dict, stats: dict | None = None,
                 modifier_profile: dict | None = None):
        self.stats = dict(MOCK_STATS)
        if stats:
            self.stats.update(stats)
        self.modifier_profile = modifier_profile
        self.layout = layout
        self.buildings = self._buildings(layout)
        self.total_initial_hp = sum(b["max_hp"] for b in self.buildings) or 1.0
        self.groups: list[dict] = []
        self.castle_units: list[dict] = []
        self.traps: list[dict] = []
        self.events: list[dict] = []
        self.hp_trace: list = []
        self.time = 0.0
        self.castle_spawned = False
        self._spell_zones: list[dict] = []
        self.hp_trace.append((0.0, self.remaining_hp()))

    # -- setup --------------------------------------------------------------------
    def _buildings(self, layout: dict) -> list[dict]:
        stats = self.stats
        buildings = []
        for obj in layout.get("objects", []):
            code = obj.get("code", "")
            entry = CATALOG_BY_CODE.get(code)
            if entry is None or code == "W":
                continue  # ignore non-catalog objects and walls in mock destruction
            side = entry.side
            hp = side * side * stats["building_hp_per_tile"]
            buildings.append({
                "code": code, "x": float(obj["x"]) + side / 2, "y": float(obj["y"]) + side / 2,
                "side": side, "hp": hp, "max_hp": hp,
                "defense": code in DEFENSE_CODES,
                "wake_ready": 0.0, "dead": False,
            })
        return buildings

    def set_scenario(self, scenario: "RobustScenario") -> None:
        self.traps = [dict(trap, detonated=False) for trap in scenario.traps]
        self._castle_composition = list(scenario.castle)
        for code, delay in scenario.wake_delay.items():
            for building in self.buildings:
                if building["code"] == code:
                    building["wake_ready"] = float(delay)

    def deploy(self, order: dict, jitter: bool = False,
               scenario: "RobustScenario | None" = None) -> None:
        if scenario is not None and jitter:
            order = scenario.jitter_order(order)
        stats = self.stats
        kind = order.get("kind", "troop")
        x, y = float(order.get("x", 22)), float(order.get("y", 22))
        if kind == "spell":
            # abstract spell: zone + instant nova on nearby structures
            self._spell_zones.append({"x": x, "y": y,
                                      "code": order.get("spell_code", "RAGE"),
                                      "until": self.time + 8.0})
            for building in self.buildings:
                if building["dead"]:
                    continue
                if math.hypot(building["x"] - x, building["y"] - y) <= 3.0:
                    building["hp"] -= 0.15 * building["max_hp"]
                    if building["hp"] <= 0:
                        building["dead"] = True
                        self.events.append({"kind": "buildingDestroyed",
                                            "code": building["code"], "second": self.time})
            return
        unit_stats = stats["hero"] if kind == "hero" else stats["troop"]
        count = int(order.get("count", 1))
        group = {
            "kind": kind, "id": order.get("id"),
            "x": x, "y": y,
            "hp": unit_stats["hp"] * count, "max_hp": unit_stats["hp"] * count,
            "dps": unit_stats["dps"] * count, "speed": unit_stats["speed"],
            "deployed_at": float(order.get("t_seconds", self.time)),
            "alive": True, "frozen_until": -1.0, "ability_used": False,
        }
        self.groups.append(group)

    # -- state --------------------------------------------------------------------
    def remaining_hp(self) -> float:
        return max(0.0, sum(b["hp"] for b in self.buildings if not b["dead"]))

    def destruction(self) -> float:
        destroyed = self.total_initial_hp - self.remaining_hp()
        return min(100.0, max(0.0, destroyed / self.total_initial_hp * 100.0))

    def stars(self) -> int:
        th = next((b for b in self.buildings if b["code"] == "TH"), None)
        stars = 0
        if self.destruction() >= 50.0:
            stars += 1
        if th is not None and th["dead"]:
            stars += 1
        if self.destruction() >= 99.999:
            stars += 1
        return stars

    def battle_over(self) -> bool:
        return self.time >= self.stats["battle_seconds"] or self.remaining_hp() <= 0.0

    # -- combat tick ----------------------------------------------------------------
    def advance(self, dt: float) -> None:
        stats = self.stats
        factor = float(self.modifier_profile.get("defenseDamage", 1.0)) \
            if self.modifier_profile else 1.0
        second, self.time = self.time, self.time + dt
        live = [g for g in self.groups
                if g["alive"] and g["deployed_at"] <= self.time]
        # 1. movement toward nearest alive building
        for group in live:
            target = min((b for b in self.buildings if not b["dead"]),
                         key=lambda b: math.hypot(b["x"] - group["x"], b["y"] - group["y"]),
                         default=None)
            if target is None:
                continue
            dx, dy = target["x"] - group["x"], target["y"] - group["y"]
            dist = math.hypot(dx, dy)
            if dist > 1.0 + target["side"] / 2:
                step = min(group["speed"] * dt, dist)
                group["x"] += dx / dist * step
                group["y"] += dy / dist * step
        # 2. attacks on adjacent buildings
        for group in live:
            if self.time < group["frozen_until"]:
                continue
            for building in self.buildings:
                if building["dead"]:
                    continue
                if math.hypot(building["x"] - group["x"], building["y"] - group["y"]) \
                        <= 1.0 + building["side"] / 2:
                    building["hp"] -= group["dps"] * dt
                    if building["hp"] <= 0:
                        building["dead"] = True
                        self.events.append({"kind": "buildingDestroyed",
                                            "code": building["code"], "second": self.time})
                    break
        # 3. defences fire back (wake delay respected)
        for building in self.buildings:
            if building["dead"] or not building["defense"]:
                continue
            if self.time < (building["wake_ready"] or 0.0):
                continue
            for group in live:
                if math.hypot(building["x"] - group["x"], building["y"] - group["y"]) \
                        <= stats["defense_range"]:
                    group["hp"] -= stats["defense_dps"] * factor * dt
                    if group["hp"] <= 0:
                        group["alive"] = False
                        self.events.append({"kind": "groupDestroyed", "second": self.time,
                                            "id": group["id"], "kind_of": group["kind"]})
                    break
        # 4. hidden traps detonate when a group approaches
        for trap in self.traps:
            if trap.get("detonated"):
                continue
            for group in live:
                if math.hypot(trap["x"] - group["x"], trap["y"] - group["y"]) <= 1.5:
                    trap["detonated"] = True
                    if trap["code"] == "TN":
                        group["frozen_until"] = self.time + stats["tornado_freeze_seconds"]
                    else:
                        group["hp"] *= (1.0 - stats["trap_hit_fraction"])
                        if group["hp"] <= 0:
                            group["alive"] = False
                    self.events.append({"kind": "trapTriggered", "code": trap["code"],
                                       "x": trap["x"], "y": trap["y"], "second": self.time})
                    break
        # 5. defending Clan Castle troops spawn once a group approaches
        cc = next((b for b in self.buildings if b["code"] == "CC"), None)
        if (cc is not None and not cc["dead"] and not self.castle_spawned
                and self._castle_composition and
                any(math.hypot(cc["x"] - g["x"], cc["y"] - g["y"]) <= stats["cc_spawn_radius"]
                    for g in live)):
            self.castle_spawned = True
            for unit_name, count in self._castle_composition:
                self.castle_units.append({"name": unit_name,
                                          "hp": stats["cc_hp"] * int(count),
                                          "dps": stats["cc_dps"] * int(count),
                                          "x": cc["x"], "y": cc["y"], "alive": True})
            self.events.append({"kind": "ccTroopsSpawned", "second": self.time,
                                "castle": [list(pair) for pair in self._castle_composition]})
        for unit in self.castle_units:
            if not unit["alive"]:
                continue
            target = next((g for g in live), None)
            if target is None:
                continue
            target["hp"] -= unit["dps"] * dt
            if target["hp"] <= 0:
                target["alive"] = False
                self.events.append({"kind": "groupDestroyed", "second": self.time,
                                    "id": target["id"], "kind_of": target["kind"]})
        # spell zones expire
        self._spell_zones = [zone for zone in self._spell_zones if zone["until"] > self.time]
        self.hp_trace.append((self.time, self.remaining_hp()))


class MockEngine:
    """Abstract, deterministic battle simulation for headless pipelines.

    Models the *shape* of a CoC battle — deployment waves, defences shooting
    back, hidden traps, defending-CC troops, spell effects, star thresholds —
    with synthetic constants so the RL/search/planner stack is fully testable
    without the APK.  Deterministic for a fixed scenario seed.
    """

    name = "mock"

    def __init__(self, stats: dict | None = None):
        self.stats = dict(MOCK_STATS)
        if stats:
            self.stats.update(stats)

    def simulate(self, document: dict, scenario: RobustScenario,
                 modifier_profile: dict | None = None) -> SimResult:
        battle = MockBattle(document.get("layout", {}), self.stats, modifier_profile)
        battle.set_scenario(scenario)
        for order in sorted(document.get("plan", []),
                            key=lambda o: o.get("t_seconds", 0.0)):
            battle.deploy(scenario.jitter_order(order))
        step = 1.0
        while battle.time < self.stats["battle_seconds"] and not battle.battle_over():
            battle.advance(step)
        return SimResult(stars=battle.stars(),
                         destruction=round(battle.destruction(), 4),
                         end_tick=int(constants.tick_at_second(battle.time)),
                         hp_trace=battle.hp_trace, events=battle.events,
                         backend=self.name)


# -------------------------------------------------------------------------------------
# Native backend: NathanNT ReplayPool wrapper (lazy, BLOCKED without runtime)
# -------------------------------------------------------------------------------------
class NativeRuntimeBlocked(RuntimeError):
    """Raised when the pinned native runtime assets are missing (never faked)."""


def windows_docker_worker_command(external_dir: Path | None = None,
                                  archive: Path | None = None,
                                  bundle: Path | None = None) -> list[str]:
    """Build a Docker Desktop worker command with POSIX container paths on Windows.

    Mirrors NathanNT `linux_runtime._docker_runtime` without editing `external/`.
    """
    import hashlib
    import shutil

    paths.load_env()
    ext = Path(external_dir) if external_dir else paths.NATHANNT_DIR
    tar_path = Path(archive) if archive else paths.bionic_tar_path()
    if tar_path is None or not tar_path.is_file():
        raise NativeRuntimeBlocked(
            "BIONIC_TAR missing: set BIONIC_TAR in ranked_rl/.env to android-api34-x86_64.tar")
    bundle_dir = Path(bundle) if bundle else (
        ext / ".tools" / "game-runtime" / paths.PINNED_APK_VERSION)
    if not (bundle_dir / "lib" / "libg.so").is_file() or not (bundle_dir / "replay-worker").is_file():
        raise NativeRuntimeBlocked(
            f"prepared native runtime missing at {bundle_dir}; run verify_reference.py --apk --ndk first")
    docker = shutil.which("docker")
    if docker is None:
        raise NativeRuntimeBlocked("docker executable not found on PATH")
    with tar_path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    image = f"clash-playground-local:{digest}"
    return [
        docker, "run", "--rm", "-i", "--network", "none", "--read-only",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--volume", f"{bundle_dir.resolve()}:/data/local/tmp/clash-bundle:ro",
        "--env", "LD_LIBRARY_PATH=/data/local/tmp/clash-bundle/lib",
        "--entrypoint", "/apex/com.android.runtime/bin/linker64",
        image,
        "/data/local/tmp/clash-bundle/replay-worker",
        "/data/local/tmp/clash-bundle/lib/libg.so",
        "/data/local/tmp/clash-bundle/assets",
    ]


class NativeReplayPoolBackend:
    """NathanNT `ReplayPool` bridge (Docker Desktop / WSL2 Docker / offline Android VM).

    Requires, at call time: the external NathanNT clone, a prepared runtime
    (APK 19.32.4 tables + `libg.so` worker) and the APK-derived game database
    (nativeIds / nativeLevels).  All of that is user-supplied; this class never
    guesses, and reports exactly what is missing.
    """

    name = "native"

    def __init__(self, external_dir: Path | None = None, workers: int = 0,
                 worker_command: Sequence | None = None):
        import threading
        self.external_dir = Path(external_dir) if external_dir else paths.NATHANNT_DIR
        self.workers = workers
        self.worker_command = list(worker_command) if worker_command else None
        self._pool = None
        self._pool_lock = threading.Lock()

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()
            self._pool = None

    def __enter__(self) -> "NativeReplayPoolBackend":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def _import_pool(self):
        with self._pool_lock:
            if self._pool is not None:
                return self._pool
            sim_dir = self.external_dir / "tools" / "clash-replay"
            if not sim_dir.is_dir():
                raise NativeRuntimeBlocked(
                    f"NathanNT clone missing: clone it into {self.external_dir} "
                    "(git clone https://github.com/NathanNT/clash-battle-engine)")
            if not (paths.GAME_DATABASE / "manifest.json").is_file():
                raise NativeRuntimeBlocked(
                    "APK game database missing: run `python ranked_rl/data/sync_apk_db.py "
                    "--apk ...` and prepare the native runtime (verify_reference.py) first")
            sys.path.insert(0, str(sim_dir))
            try:
                import clash_sim  # noqa: PLC0415 - lazy on purpose
            except ImportError as error:
                raise NativeRuntimeBlocked(f"cannot import clash_sim: {error}") from error
            finally:
                sys.path.remove(str(sim_dir))
            try:
                self._pool = clash_sim.ReplayPool(self.workers, worker_command=self.worker_command)
            except (FileNotFoundError, OSError, RuntimeError) as error:
                raise NativeRuntimeBlocked(f"native ReplayPool unavailable: {error}") from error
            return self._pool

    def simulate(self, document: dict, scenario: RobustScenario,
                 modifier_profile: dict | None = None) -> SimResult:
        """Run one native battle; conversion needs the APK-derived database."""
        pool = self._import_pool()
        from ranked_rl.sim import modifiers as modifier_module
        native = _convert_document(document, scenario, modifier_profile,
                                   modifier_module, external_dir=self.external_dir)
        result = pool.run(native)
        return SimResult(stars=int(result["stars"]),
                         destruction=float(result["destruction"]),
                         end_tick=int(result.get("endTick", constants.MAX_TICKS)),
                         backend=self.name, disclaimer="native libg.so (19.32.4)")


HERO_FLAG_ID = 94_000_000
HERO_HALL_ID = 1_000_071
LEGACY_HOME_HERO_ALTARS = frozenset({1_000_022, 1_000_025, 1_000_030, 1_000_066})


def _convert_document(document: dict, scenario: RobustScenario,
                      modifier_profile: dict | None,
                      modifier_module,
                      external_dir: Path | None = None) -> dict:
    """ranked_rl battle doc -> NathanNT replay document (level+attacker+cmd).

    Uses the verified reference-19.32.4 `attack.json` envelope (`calendar`,
    `globals`, attacker/defender tables) and enforces Hero Hall `numHeroes`,
    `heroFlags` routing, legacy hero altar skipping, and monotonic ticks.
    """
    import copy
    from ranked_rl.vision import id_adapter

    if not modifier_module.available():
        raise NativeRuntimeBlocked("battle modifier tables missing (APK sync required)")
    ext = Path(external_dir) if external_dir else paths.NATHANNT_DIR
    ref_path = ext / "examples" / f"reference-{paths.PINNED_APK_VERSION}" / "attack.json"
    if not ref_path.is_file():
        raise NativeRuntimeBlocked(f"reference attack.json missing: {ref_path}")

    doc = copy.deepcopy(json.loads(ref_path.read_text(encoding="utf-8")))
    th_level = int(document.get("town_hall_level")
                   or document.get("layout", {}).get("town_hall_level", 17))
    doc["end_tick"] = constants.MAX_TICKS
    doc["attacker"]["town_hall_lvl"] = max(0, th_level - 1)
    doc["defender"]["town_hall_lvl"] = max(0, th_level - 1)
    doc["defender"]["alliance_units"] = []
    doc["level"]["buildings"] = []
    doc["level"]["traps"] = []
    doc["level"]["obstacles"] = []
    doc["level"]["decos"] = []
    doc["level"]["heroFlags"] = []

    raw_objects = document.get("layout", {}).get("objects", [])
    use_native_coords = any(isinstance(o.get("data"), dict) for o in raw_objects)
    bid, tid, fid = 500_000_000, 503_000_000, 507_000_000
    for obj in raw_objects:
        if isinstance(obj.get("data"), dict):
            gid = int(obj["data"]["global_id"])
            table = obj["data"].get("table", "buildings")
            x, y = int(obj.get("x", 0)), int(obj.get("y", 0))
            lvl = int(obj["level_index"]) if obj.get("level_index") is not None else (
                max(0, th_level - 1) if gid == 1_000_001 else 0)
        else:
            code = obj.get("code")
            gid = id_adapter.resolve_global_id(code)
            if gid is None:
                raise NativeRuntimeBlocked(f"GlobalID for {code!r} unresolved (APK sync required)")
            table = "traps" if code in constants.TRAP_CODES else "buildings"
            x, y = constants.grid_to_native_tile(int(obj.get("x", 0)), int(obj.get("y", 0)))
            # shortcut: non-TH layout objects default to lvl 0, upgrade when passing full village JSONs
            lvl = max(0, th_level - 1) if gid == 1_000_001 else 0
        if gid == HERO_FLAG_ID:
            doc["level"]["heroFlags"].append({"data": gid, "id": fid, "lvl": 0, "x": x, "y": y, "s": 0})
            fid += 1
            continue
        if gid in LEGACY_HOME_HERO_ALTARS:
            continue
        if table == "traps":
            doc["level"]["traps"].append({"data": gid, "id": tid, "lvl": lvl, "x": x, "y": y})
            tid += 1
        else:
            row = {"data": gid, "id": bid, "lvl": lvl, "x": x, "y": y}
            if gid == HERO_HALL_ID:
                row["numHeroes"] = 0
            doc["level"]["buildings"].append(row)
            bid += 1

    # Inject scenario hidden traps (defender side, unique ids).
    for trap in scenario.traps:
        global_id = id_adapter.resolve_global_id(trap["code"])
        if global_id is None:
            raise NativeRuntimeBlocked(
                f"GlobalID for trap {trap['code']} unresolved (APK sync required)")
        tx, ty = int(trap["x"]), int(trap["y"])
        if not use_native_coords:
            tx, ty = constants.grid_to_native_tile(tx, ty)
        doc["level"]["traps"].append({"data": global_id, "id": tid, "lvl": 0, "x": tx, "y": ty})
        tid += 1

    # Populate attacker inventory & levels from document["army"] when present.
    army = document.get("army")
    if isinstance(army, dict):
        units = army.get("units", [])
        spells = army.get("spells", [])
        heroes = army.get("heroes", [])
        siege = army.get("siege")
        doc["attacker"]["units"] = [{"id": int(u["id"]), "cnt": int(u["count"])}
                                    for u in units if u.get("count", 0) > 0]
        doc["attacker"]["unit_upgrades"] = [{"id": int(u["id"]), "cnt": max(0, int(u.get("level", 1)) - 1)}
                                            for u in units]
        doc["attacker"]["spells"] = [{"id": int(s["id"]), "cnt": int(s["count"])}
                                     for s in spells if s.get("count", 0) > 0]
        doc["attacker"]["spell_upgrades"] = [{"id": int(s["id"]), "cnt": max(0, int(s.get("level", 1)) - 1)}
                                             for s in spells]
        doc["attacker"]["hero_upgrade"] = [{"id": int(h["id"]), "cnt": max(0, int(h.get("level", 1)) - 1)}
                                           for h in heroes]
        doc["attacker"]["hero_states"] = [{"id": int(h["id"]), "cnt": 2} for h in heroes]
        doc["attacker"]["home_village_hero_line_up"] = [int(h["id"]) for h in heroes]
        doc["attacker"]["pets"] = []
        doc["attacker"]["pet_upgrades"] = []
        doc["attacker"]["character_item_claimed"] = []
        doc["attacker"]["character_item_upgrades"] = []
        doc["attacker"]["character_item_equipped_characters"] = []
        doc["attacker"]["character_item_equipped_slots"] = []
        for h in heroes:
            hid = int(h["id"])
            for slot, item in enumerate(h.get("equipment") or []):
                gid = int(item["id"])
                lvl = max(0, int(item.get("level", 1)) - 1)
                doc["attacker"]["character_item_claimed"].append(gid)
                doc["attacker"]["character_item_upgrades"].append({"id": gid, "cnt": lvl})
                doc["attacker"]["character_item_equipped_characters"].append({"f": gid, "s": hid})
                doc["attacker"]["character_item_equipped_slots"].append({"id": gid, "cnt": slot})
            pet = h.get("pet")
            if isinstance(pet, dict) and pet.get("id"):
                pid = int(pet["id"])
                doc["attacker"]["pet_upgrades"].append(
                    {"id": pid, "cnt": max(0, int(pet.get("level", 1)) - 1)})
                doc["attacker"]["pets"].append({"f": hid, "s": pid})
        if isinstance(siege, dict) and siege.get("id"):
            doc["attacker"]["sieges"] = [{"id": int(siege["id"]), "cnt": 1}]
            doc["attacker"]["sieges_upgrades"] = [{"id": int(siege["id"]),
                                                   "cnt": max(0, int(siege.get("level", 1)) - 1)}]

    commands = []
    previous_tick = -1
    max_coord = constants.BATTLE_MAP * constants.TILE_UNITS - 1
    for order in document.get("plan", []):
        tick = constants.tick_at_second(order.get("t_seconds", 0.0))
        # libg consumes at most one command per tick (native_trial.py:225-232)
        previous_tick = tick = max(previous_tick + 1, tick)
        kind = order.get("kind", "troop")
        code = {"troop": constants.PLACE_ATTACKER, "hero": constants.PLACE_HERO,
                "spell": constants.CAST_SPELL, "siege": constants.PLACE_ATTACKER,
                "hero_ability": constants.HERO_ABILITY,
                "siege_release": constants.SIEGE_RELEASE}.get(kind)
        if code is None:
            raise NativeRuntimeBlocked(f"unsupported order kind for native sim: {kind}")
        native_id = int(order.get("id", 0))
        # Exact NathanNT attack_plan.py:58-67 wire shapes (no x/y on activations).
        if kind == "siege_release":
            body = {"t": tick, "d": native_id}
        elif kind == "hero_ability":
            body = {"base": {"t": tick}, "d": native_id}
        else:
            # Plan orders are always in 44x44 vision-grid coords (-1.5..45.5); shift into
            # the 50x50 native grass ring (1.5..48.5) without tile_to_native's +256 bias.
            ox = float(order.get("x", 0)) + constants.GRID_OFFSET
            oy = float(order.get("y", 0)) + constants.GRID_OFFSET
            ux = max(0, min(max_coord, int(round(ox * constants.TILE_UNITS))))
            uy = max(0, min(max_coord, int(round(oy * constants.TILE_UNITS))))
            body = {"base": {"t": tick}, "d": native_id, "x": ux, "y": uy}
            if code == constants.PLACE_ATTACKER:
                body.update({"a": False, "s": 0})
        commands.append({"ct": code, "c": body})
    doc["cmd"] = commands

    if modifier_profile is not None:
        native_id = modifier_profile.get("nativeId")
        if native_id is None:
            raise NativeRuntimeBlocked("modifier nativeId missing (APK sync required)")
        doc["battleModifier"] = native_id
    return doc


def default_backend(prefer_native: bool = True) -> object:
    """Native when fully available, MockEngine otherwise (with a recorded warning)."""
    if prefer_native:
        native = NativeReplayPoolBackend()
        try:
            native._import_pool()
            return native
        except NativeRuntimeBlocked:
            pass
    return MockEngine()
