"""Shared constants for `ranked_rl/`.

Sources (verified `2026-12-20` against the pinned upstream repos):
- Native battle constants and action codes: `NathanNT/clash-battle-engine`
  `tools/village-viewer/attack_plan.py` + `tools/clash-replay/clash_sim.py`.
- 55-class vision taxonomy: `DiVitoTommaso/Clash-Of-Clans-Ai` `ml/catalog.json`
  (Italian codes/sizes/caps) cross-checked against the blueprint table.
- 24 landing zones and wave pacing: `DiVitoTommaso` `sim/engine/plan.js`
  (`buildZones`, `WAVE_GAP`, `GROUP_SPREAD`, `CELL_SPREAD`).

Nothing here is invented: every value traces back to an inspected upstream file
or to `docs/RANKED_RL_AI_MASTER_BLUEPRINT.md`.
"""

from __future__ import annotations

from typing import Dict, List, NamedTuple, Optional

# --- native engine constants (NathanNT attack_plan.py / clash_sim.py) --------------
TICK_MS = 16                       # 16 ms per native tick
TILE_UNITS = 512                   # 512 native units per tile
MAX_TICKS = 11_250                 # 180 s battle horizon
BATTLE_SECONDS = 180
MAX_UNITS = 400                    # NathanNT armies.MAX_UNITS

PLACE_ATTACKER = 0x1F1A            # deploy a troop
PLACE_HERO = 0x1E33                # deploy a hero
CAST_SPELL = 0x1D47                 # cast a spell
HERO_ABILITY = 0x1B94               # trigger hero ability
SIEGE_RELEASE = 0x1EAF              # release troops from the siege machine
REDEPLOY_RECALL = 0x1E50            # recall/redeploy a group (Recall spell)
CASTLE_PORTAL = 0x1EA0              # place the Clan Castle card
CASTLE_DATA = 16_000_000            # payload marker for CASTLE_PORTAL
RECALL_SPELL = 26_000_053            # Recall spell GlobalID

DEPLOYMENTS = {
    "troop": ("units", PLACE_ATTACKER),
    "hero": ("heroes", PLACE_HERO),
    "spell": ("spells", CAST_SPELL),
    "siege": ("sieges", PLACE_ATTACKER),
}
ACTIVATIONS = {
    "hero_ability": ("hero", "heroes", HERO_ABILITY),
    "siege_release": ("siege", "sieges", SIEGE_RELEASE),
}
KINDS = tuple(DEPLOYMENTS) + tuple(ACTIVATIONS) + ("recall", "castle")

# --- grid geometry ------------------------------------------------------------------
VISION_GRID = 44                    # DiVitoTommaso detector grid: 44x44
BATTLE_MAP = 50                     # native battle map: 50x50 tiles (0..49 coords)
# The playable 44x44 diamond is centred in the 50x50 native map, leaving a 3-tile
# border.  Calibration (`vision/calibrate_diamond.py`) owns the exact pixel mapping;
# this integer offset only converts vision-grid tiles to native tile coordinates.
GRID_OFFSET = 3

# Ranked battle modifier profile ids (NathanNT battle_modifiers.PROFILE_IDS).
MODIFIER_PROFILES = ("hard_mode", "legend_one", "legend_two", "legend_three")


def tick_at_second(second: float) -> int:
    """Native tick of a wall-clock second (ceil), exactly as NathanNT attack_plan."""
    return int((second * 1000 + TICK_MS - 1) // TICK_MS)


def tile_to_native(x: float, y: float) -> tuple[int, int]:
    """Vision-grid tile -> native unit coordinates (tile centre, TILE_UNITS per tile)."""
    return int(x * TILE_UNITS + TILE_UNITS // 2), int(y * TILE_UNITS + TILE_UNITS // 2)


def native_to_tile(ux: int, uy: int) -> tuple[float, float]:
    """Native units -> vision-grid tile (float)."""
    return ux / TILE_UNITS, uy / TILE_UNITS


def grid_to_native_tile(x: int, y: int) -> tuple[int, int]:
    """Vision-grid integer tile -> integer native battle-map tile (adds border)."""
    return x + GRID_OFFSET, y + GRID_OFFSET


def native_tile_to_grid(x: int, y: int) -> tuple[int, int]:
    """Integer native battle-map tile -> vision-grid tile (clamped into 0..43)."""
    return max(0, min(VISION_GRID - 1, x - GRID_OFFSET)), max(0, min(VISION_GRID - 1, y - GRID_OFFSET))


# --- 55-class vision taxonomy (DiVitoTommaso catalog.json, verified 2026-12-20) ------
class CatalogEntry(NamedTuple):
    code: str                 # DiVitoTommaso short code, e.g. "TH"
    italian: str              # original catalog name, e.g. "Municipio"
    canonical: str            # English canonical name, e.g. "Town Hall"
    side: int                 # footprint side in tiles (lato)
    cap: int                  # maximum instances per village (limite)
    unique: bool              # at most one instance (unico)
    hidden: bool              # invisible to the attacker until triggered (nascosta)
    flags: Dict[str, str]     # extra blueprint flags (targeting modes, etc.)

    @property
    def size(self) -> int:
        return self.side


CATALOG: List[CatalogEntry] = [
    # code  italian                       canonical                 side cap  unique hidden flags
    CatalogEntry("TH", "Municipio", "Town Hall", 4, 1, True, False, {"key_target": "True"}),
    CatalogEntry("CC", "Castello del clan", "Clan Castle", 3, 1, True, False, {"cc": "True"}),
    CatalogEntry("W", "Muro", "Wall", 1, 350, False, False, {"wall": "True"}),
    CatalogEntry("CN", "Cannone", "Cannon", 3, 7, False, False, {"targets": "ground"}),
    CatalogEntry("AT", "Torre arciere", "Archer Tower", 3, 9, False, False, {"targets": "air_ground"}),
    CatalogEntry("MO", "Mortaio", "Mortar", 3, 4, False, False, {"targets": "ground"}),
    CatalogEntry("AD", "Difesa aerea", "Air Defense", 3, 5, False, False, {"targets": "air"}),
    CatalogEntry("WZ", "Torre stregone", "Wizard Tower", 3, 6, False, False, {"targets": "air_ground"}),
    CatalogEntry("TE", "Tesla nascosta", "Hidden Tesla", 2, 5, False, True, {"targets": "air_ground"}),
    CatalogEntry("BT", "Torre bombe", "Bomb Tower", 3, 2, False, False, {"targets": "ground"}),
    CatalogEntry("XB", "Arco X", "X-Bow", 3, 4, False, False, {"targets": "ground|air_ground"}),
    CatalogEntry("IT", "Torre infernale", "Inferno Tower", 2, 3, False, False, {"targets": "single|multi"}),
    CatalogEntry("AS", "Soffiatore", "Air Sweeper", 2, 2, False, False, {"rotating": "aim_angle"}),
    CatalogEntry("EA", "Artiglieria aquila", "Eagle Artillery", 4, 1, True, False, {"key_target": "True"}),
    CatalogEntry("SS", "Scagliaschegge", "Scattershot", 3, 2, False, False, {"targets": "air_ground"}),
    CatalogEntry("ST", "Torre incantesimi", "Spell Tower", 2, 2, False, False, {"modes": "rage|poison|invisibility|earthquake"}),
    CatalogEntry("MN", "Monolito", "Monolith", 3, 1, True, False, {"key_target": "True"}),
    CatalogEntry("MA", "Torre multi-arciere", "Multi-Archer Tower", 3, 3, False, False, {"targets": "air_ground"}),
    CatalogEntry("RI", "Cannone a rimbalzo", "Ricochet Cannon", 3, 3, False, False, {"targets": "ground"}),
    CatalogEntry("FS", "Sputafuoco", "Firespitter", 3, 2, False, False, {"rotating": "aim_angle"}),
    CatalogEntry("MG", "Torre multi-ingranaggio", "Multi-Gear Tower", 3, 1, True, False, {"targets": "air_ground"}),
    CatalogEntry("SW", "Super torre stregone", "Super Wizard Tower", 3, 2, False, False, {"targets": "air_ground"}),
    CatalogEntry("RT", "Torre della vendetta", "Revenge Tower", 3, 1, True, False, {"targets": "air_ground"}),
    CatalogEntry("CS", "Difesa creata", "Crafted Defense", 3, 1, True, False, {}),
    CatalogEntry("GM", "Miniera oro", "Gold Mine", 3, 7, False, False, {}),
    CatalogEntry("GS", "Deposito oro", "Gold Storage", 3, 4, False, False, {}),
    CatalogEntry("EC", "Estrattore elisir", "Elixir Collector", 3, 7, False, False, {}),
    CatalogEntry("ES", "Deposito elisir", "Elixir Storage", 3, 4, False, False, {}),
    CatalogEntry("DD", "Trivella nero", "Dark Elixir Drill", 3, 3, False, False, {}),
    CatalogEntry("DS", "Deposito nero", "Dark Elixir Storage", 3, 1, True, False, {}),
    CatalogEntry("AC", "Accampamento", "Army Camp", 4, 4, False, False, {}),
    CatalogEntry("BK", "Caserma", "Barracks", 3, 1, True, False, {}),
    CatalogEntry("DB", "Caserma nera", "Dark Barracks", 3, 1, True, False, {}),
    CatalogEntry("LB", "Laboratorio", "Laboratory", 3, 1, True, False, {}),
    CatalogEntry("SF", "Fabbrica incantesimi", "Spell Factory", 3, 1, True, False, {}),
    CatalogEntry("DF", "Fabbrica incantesimi oscuri", "Dark Spell Factory", 3, 1, True, False, {}),
    CatalogEntry("WS", "Officina", "Siege Workshop", 4, 1, True, False, {}),
    CatalogEntry("PH", "Casa dei famigli", "Pet House", 3, 1, True, False, {}),
    CatalogEntry("BS", "Fabbro", "Blacksmith", 3, 1, True, False, {}),
    CatalogEntry("HH", "Sala degli eroi", "Hero Hall", 4, 1, True, False, {}),
    CatalogEntry("HB", "Stendardo eroe", "Hero Banner", 2, 4, False, False, {}),
    CatalogEntry("BH", "Capanna costruttore", "Builder's Hut", 2, 5, False, False, {}),
    CatalogEntry("HU", "Capanna aiutanti", "Helper Hut", 2, 2, False, False, {}),
    CatalogEntry("BM", "Bomba", "Bomb", 1, 9, False, True, {}),
    CatalogEntry("SP", "Trappola a molla", "Spring Trap", 1, 10, False, True, {}),
    CatalogEntry("GB", "Bomba gigante", "Giant Bomb", 2, 9, False, True, {}),
    CatalogEntry("AB", "Bomba aerea", "Air Bomb", 1, 9, False, True, {}),
    CatalogEntry("SM", "Mina cercatrice", "Seeking Air Mine", 1, 10, False, True, {}),
    CatalogEntry("SK", "Trappola scheletrica", "Skeleton Trap", 1, 5, False, True, {}),
    CatalogEntry("TN", "Trappola tornado", "Tornado Trap", 1, 1, True, True, {}),
    CatalogEntry("GG", "Giga bomba", "Giga Bomb", 2, 1, True, False, {"visible_on_attack": "True"}),
    CatalogEntry("FC", "Torre petardo", "Firecracker Tower", 3, 2, False, False, {}),
    CatalogEntry("PK", "Torre spinata", "Spiky Tower", 3, 2, False, False, {}),
    CatalogEntry("GU", "Santuario del guardiano", "Guardian Shrine", 3, 1, True, False, {}),
    CatalogEntry("SB", "Caserma delle squadre", "Squad Barracks", 4, 1, True, False, {}),
]
assert len(CATALOG) == 55, "the DiVitoTommaso taxonomy must have exactly 55 classes"

CATALOG_BY_CODE: Dict[str, CatalogEntry] = {entry.code: entry for entry in CATALOG}
CAPS: Dict[str, int] = {entry.code: entry.cap for entry in CATALOG}
UNIQUE: frozenset = frozenset(e.code for e in CATALOG if e.unique)
HIDDEN_TRAPS: frozenset = frozenset(e.code for e in CATALOG if e.hidden)
# Trap codes eligible for hidden-position inference (Giga Bomb is visible on attack).
TRAP_CODES: tuple = ("BM", "SP", "GB", "AB", "SM", "SK", "TN")
# Codes that are hidden defences revealed only during combat (fog-of-war channel).
HIDDEN_DEFENSES: tuple = ("TE",)
# Defences whose wake-delay is jittered in robust evaluation (DiVitoTommaso robust.js).
WAKE_JITTER_CODES: tuple = ("CN", "AT", "MO", "AD", "WZ", "TE", "XB", "IT", "SS", "MN",
                            "MA", "RI", "FS", "MG", "SW", "FC", "RT", "BH", "CS", "EA")
# Blueprint key-target defences used for reward shaping / priority planning.
KEY_TARGET_CODES: tuple = ("TH", "EA", "MN", "SS", "ST", "IT", "FS", "RT", "GU")

# Vision parser thresholds (DiVitoTommaso ml/detect.py, verified 2026-12-20).
SAME = 0.25                        # duplicate-merge radius in cells
ALTERNATIVE = 0.12                 # min score to fall back to the 2nd class at cap
SURE_OBJECT = 0.45                  # default accept threshold (buildings/traps)
WEAK_WALL = 0.06                    # weak wall only kept when it continues a row
SURE_WALL = 0.45                    # below this a kept wall is flagged uncertain
ASK_WALL = 0.06                     # free-cell wall hint worth asking about
EVIDENCE = 0.02                     # minimal detection score that counts as wall hint
MAX_PIXELS = 3_600_000              # auto-scale cap for GPU/RAM limited inference
WALL_AWARE_THRESHOLDS = {"W": 0.12}  # lowered accept threshold for walls
TRAP_THRESHOLDS = {"W": 0.12, "BM": 0.18, "SP": 0.18, "GB": 0.18, "AB": 0.18,
                   "SM": 0.18, "SK": 0.18, "TN": 0.18, "GG": 0.18}
UNCERTAIN_SCORE = SURE_OBJECT       # detections below this get uncertainty flags


# --- 24 landing zones (DiVitoTommaso sim/engine/plan.js buildZones(6)) --------------
class Zone(NamedTuple):
    x: float
    y: float
    nx: int                     # inward normal x
    ny: int                     # inward normal y


def build_zones(per_side: int = 6) -> List[Zone]:
    """24 border zones: 6 evenly-spaced slots per map side, 2 tiles outside the 44x44 grid.

    Exact port of ``buildZones`` from DiVitoTommaso `sim/engine/plan.js`
    (``lo = -2``, ``hi = 46``, inward-pointing normals).
    """
    lo, hi = -2.0, 46.0
    zones: List[Zone] = []

    def side(axis_fixed: str, fixed: float, start: float, end: float, normal: tuple) -> None:
        for k in range(per_side):
            a = start + (end - start) * (k + 0.5) / per_side
            if axis_fixed == "y":
                zones.append(Zone(a, fixed, normal[0], normal[1]))
            else:
                zones.append(Zone(fixed, a, normal[0], normal[1]))

    side("y", lo, lo, hi, (0, 1))     # top edge,    marching right, normal points down
    side("x", hi, lo, hi, (-1, 0))    # right edge,  marching down,  normal points left
    side("y", hi, hi, lo, (0, -1))    # bottom edge, marching left,  normal points up
    side("x", lo, hi, lo, (1, 0))     # left edge,   marching up,    normal points right
    return zones


ZONES: List[Zone] = build_zones()
WAVE_COUNT = 4                      # plan waves 0..3 (neuro.js WAVE_COUNT)
WAVE_GAP = 4                        # seconds between wave starts (plan.js WAVE_GAP)
GROUP_SPREAD = 0.15                 # seconds between troops of one group
CELL_SPREAD = 2                     # tile spread jitter of a group fan-out


def zone_anchor(zone: Zone) -> tuple[float, float]:
    """Landing point one half-tile inside the zone border (plan.js toActions)."""
    return zone.x + zone.nx * 0.5, zone.y + zone.ny * 0.5


# --- Robust evaluation defaults (DiVitoTommaso sim/robust.js) -----------------------
ROBUST_RUNS_OFFLINE = 100           # full benchmark
ROBUST_RUNS_LIVE = 24               # 16-32 during the live scout window
ROBUST_SEED = 11                     # robust.js default seed
DROP_JITTER_TILES = 1.0             # +/- 1 tile drop coordinate jitter
TIMING_JITTER_SECONDS = 0.2         # +/- 0.2s command timing jitter


def percentile(values, p: float) -> float:
    """Ascending percentile with robust.js indexing: ``min(len-1, floor(p*len))``."""
    ordered = sorted(values)
    if not ordered:
        raise ValueError("percentile of empty sequence")
    index = min(len(ordered) - 1, int(p * len(ordered)))
    return float(ordered[index])


# --- Trap prior constants -----------------------------------------------------------
PROCRUSTES_K = 10.0                 # exp(-k * disparity) similarity (JawadAhmadKhan04/COC)
PROCRUSTES_MATCH_THRESHOLD = 0.90   # blueprint Phase 3 gate for a known-skeleton match


def missing_globalids_note() -> str:
    """Data gaps measured 2026-12-20 vs root `coc_game_data.json` (199 entities)."""
    return ("Known missing from the Fandom-scraped root DB: buildings ['1000106'], "
            "traps ['12000020'], helpers ['93000000'..'93000003'], equipment "
            "['90000062','90000063'], 32 Builder Base buildings2 (1000033-1000082), "
            "4 Builder Base traps2 (['12000010','12000011','12000013','12000014']). "
            "Resolvable deterministically via ranked_rl/data/sync_apk_db.py from the "
            "pinned APK 19.32.4.")
