import urllib.request
import urllib.parse
import json
import re
import sys
import os
import time
from bs4 import BeautifulSoup

sys.stdout.reconfigure(encoding='utf-8')

def parse_time_str(time_str: str) -> int:
    if not time_str or time_str in ["N/A", "-", "None", "Instant", ""]:
        return 0
    t = str(time_str).strip()
    total = 0
    d = re.search(r'(\d+)\s*d', t)
    h = re.search(r'(\d+)\s*h', t)
    m = re.search(r'(\d+)\s*m', t)
    s = re.search(r'(\d+)\s*s', t)
    if d: total += int(d.group(1)) * 86400
    if h: total += int(h.group(1)) * 3600
    if m: total += int(m.group(1)) * 60
    if s: total += int(s.group(1))
    return total

def format_seconds(sec: int) -> str:
    if sec <= 0: return "Instant"
    parts = []
    d = sec // 86400
    sec %= 86400
    h = sec // 3600
    sec %= 3600
    m = sec // 60
    s = sec % 60
    if d > 0: parts.append(f"{d}d")
    if h > 0: parts.append(f"{h}h")
    if m > 0: parts.append(f"{m}m")
    if s > 0 and d == 0 and h == 0: parts.append(f"{s}s")
    return " ".join(parts) if parts else "0s"

def parse_cost_val(cost_str: str) -> int:
    if not cost_str or str(cost_str).strip() in ["N/A", "-", "None", "Free", "0", ""]:
        return 0
    clean = re.sub(r'[^\d]', '', str(cost_str))
    return int(clean) if clean else 0

def fetch_fandom_soup(page_name: str):
    url = f"https://clashofclans.fandom.com/api.php?action=parse&page={urllib.parse.quote(page_name)}&prop=text&format=json"
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'})
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            html = data.get('parse', {}).get('text', {}).get('*', '')
            return BeautifulSoup(html, 'html.parser')
    except Exception as e:
        print(f"  [Fandom Error] {page_name}: {e}")
        return None

def get_building_indices(page_name: str, table):
    if page_name in ['Inferno_Tower', 'Blacksmith']:
        return 8, 9, 11
    r0 = table.find_all('tr')[0]
    th_list = [th.text.strip().replace('\n', ' ').lower() for th in r0.find_all('th')]
    cost_idx = -1
    time_idx = -1
    th_idx = -1
    for idx, h in enumerate(th_list):
        if ('build cost' in h or h == 'cost' or 'upgrade cost' in h or 'research cost' in h) and 'boost' not in h and 'cumulative' not in h:
            cost_idx = idx
        elif ('build time' in h or h == 'time' or 'upgrade time' in h or 'research time' in h) and 'fill' not in h and 'between' not in h and 'catch' not in h:
            time_idx = idx
        elif ('town hall' in h or 'th level' in h or 'builder hall' in h):
            th_idx = idx
    return cost_idx, time_idx, th_idx

def scrape_fandom_building_table(page_name: str, currency: str, default_cat: str):
    soup = fetch_fandom_soup(page_name)
    if not soup:
        return None
    tables = soup.find_all('table', class_='wikitable')
    if not tables:
        return None

    t = tables[0]
    cost_idx, time_idx, th_idx = get_building_indices(page_name, t)
    if cost_idx == -1 or time_idx == -1:
        return None

    levels_dict = {}
    for tr in t.find_all('tr'):
        cols = [td.text.strip().replace('\n', ' ') for td in tr.find_all(['td', 'th'])]
        if cols and cols[0].isdigit():
            lvl = int(cols[0])
            c_str = cols[cost_idx] if 0 <= cost_idx < len(cols) else "0"
            t_str = cols[time_idx] if 0 <= time_idx < len(cols) else "Instant"
            th_val = None
            if 0 <= th_idx < len(cols):
                clean_th = cols[th_idx].replace('*', '').strip()
                if clean_th.isdigit():
                    th_val = int(clean_th)

            levels_dict[str(lvl)] = {
                "level": lvl,
                "cost": parse_cost_val(c_str),
                "currency": currency,
                "duration_sec": parse_time_str(t_str),
                "duration_str": t_str,
                "hall_req": th_val
            }

    if levels_dict:
        clean_name = page_name.replace('_', ' ')
        return {
            "name": clean_name,
            "category": default_cat,
            "village": "home",
            "max_level": max([int(k) for k in levels_dict.keys()]),
            "levels": levels_dict
        }
    return None

print("=== Clash of Clans Complete Game Data Harvester (v1.2.0) ===")

master_db = {
    "version": "1.2.0",
    "last_updated": "2026-11-01",
    "by_id": {},
    "by_name": {},
    "categories": {}
}

def add_entry(entry: dict):
    did = entry.get("dataId")
    name = entry.get("name")
    cat = entry.get("category", "building")
    norm_name = name.lower()

    if did:
        master_db["by_id"][str(did)] = entry
    master_db["by_name"][norm_name] = entry
    master_db["categories"].setdefault(cat, []).append(entry["name"])

# 1. Fetch Statscell troopUpgradeStats dataset (Base Units)
statscell_url = "https://raw.githubusercontent.com/Statscell/clash-of-clans-data/main/output/troopUpgradeStats.json"
print("Downloading base units from Statscell...")
req = urllib.request.Request(statscell_url, headers={'User-Agent': 'Mozilla/5.0'})
with urllib.request.urlopen(req, timeout=10) as r:
    statscell_units = json.loads(r.read().decode('utf-8'))

for item in statscell_units:
    raw_cat = item.get("subCategory") or item.get("category")
    n = item.get("name")
    v = item.get("village", "home")
    uid = item.get("id", 0)
    
    if raw_cat == "equipment":
        did = 90000000 + uid
        cat = "equipment"
    elif raw_cat == "hero":
        did = 28000000 + uid
        cat = "hero"
    elif raw_cat == "pet":
        did = 73000000 + uid
        cat = "pet"
    elif raw_cat == "siege":
        did = 4000000 + uid
        cat = "siege"
    elif raw_cat == "spell":
        did = 26000000 + uid
        cat = "spell"
    elif raw_cat == "troop":
        did = 4000000 + uid
        cat = "troop"
    else:
        did = None
        cat = raw_cat

    up = item.get("upgrade", {})
    costs = up.get("cost", [])
    times = up.get("time", [])
    primary_res = up.get("resource", "Elixir")
    res_list = up.get("resources", [])
    levels_req = item.get("levels", [])

    levels_dict = {}
    min_lvl = item.get("minLevel", 1)
    unlock = item.get("unlock", {})
    levels_dict[str(min_lvl)] = {
        "level": min_lvl,
        "cost": unlock.get("cost", 0),
        "currency": unlock.get("resource", primary_res),
        "duration_sec": unlock.get("time", 0),
        "duration_str": format_seconds(unlock.get("time", 0)),
        "hall_req": unlock.get("hall", 1)
    }

    for idx, c in enumerate(costs):
        lvl = min_lvl + idx + 1
        dur = times[idx] if idx < len(times) else 0
        h_req = levels_req[idx] if idx < len(levels_req) else None
        
        detail = {
            "level": lvl,
            "cost": c,
            "currency": primary_res,
            "duration_sec": dur,
            "duration_str": format_seconds(dur),
            "hall_req": h_req
        }
        if res_list and idx < len(res_list):
            detail["costs"] = res_list[idx]
        levels_dict[str(lvl)] = detail

    entry = {
        "dataId": did,
        "name": n,
        "category": cat,
        "village": v,
        "max_level": max([int(k) for k in levels_dict.keys()]) if levels_dict else min_lvl,
        "levels": levels_dict
    }
    add_entry(entry)

print(f"Loaded {len(master_db['by_name'])} units and equipment.")

# 2. Scrape Complete Live Building & Trap Tables from Fandom (with TH17/TH18 updates)
print("Scraping live up-to-date Home Village buildings and defenses from Fandom...")

HOME_BUILDINGS_CONFIG = [
    # Defenses
    ("Cannon", 1000008, "Gold", "defense"),
    ("Archer_Tower", 1000009, "Gold", "defense"),
    ("Mortar", 1000013, "Gold", "defense"),
    ("Air_Defense", 1000012, "Gold", "defense"),
    ("Wizard_Tower", 1000011, "Gold", "defense"),
    ("Air_Sweeper", 1000028, "Gold", "defense"),
    ("Hidden_Tesla", 1000019, "Gold", "defense"),
    ("Bomb_Tower", 1000032, "Gold", "defense"),
    ("X-Bow", 1000021, "Gold", "defense"),
    ("Inferno_Tower", 1000027, "Gold", "defense"),
    ("Eagle_Artillery", 1000031, "Gold", "defense"),
    ("Scattershot", 1000067, "Gold", "defense"),
    ("Spell_Tower", 1000072, "Gold", "defense"),
    ("Monolith", 1000077, "Dark Elixir", "defense"),
    # Traps
    ("Bomb", 12000000, "Gold", "trap"),
    ("Spring_Trap", 12000001, "Gold", "trap"),
    ("Giant_Bomb", 12000002, "Gold", "trap"),
    ("Air_Bomb", 12000005, "Gold", "trap"),
    ("Seeking_Air_Mine", 12000006, "Gold", "trap"),
    ("Skeleton_Trap", 12000008, "Gold", "trap"),
    ("Tornado_Trap", 12000016, "Gold", "trap"),
    # Resources
    ("Gold_Mine", 1000004, "Elixir", "resource"),
    ("Elixir_Collector", 1000002, "Gold", "resource"),
    ("Dark_Elixir_Drill", 1000023, "Elixir", "resource"),
    ("Gold_Storage", 1000005, "Elixir", "resource"),
    ("Elixir_Storage", 1000003, "Gold", "resource"),
    ("Dark_Elixir_Storage", 1000024, "Elixir", "resource"),
    ("Clan_Castle", 1000014, "Gold", "resource"),
    # Army Buildings
    ("Army_Camp", 1000000, "Elixir", "army"),
    ("Barracks", 1000006, "Elixir", "army"),
    ("Dark_Barracks", 1000026, "Elixir", "army"),
    ("Laboratory", 1000007, "Elixir", "army"),
    ("Spell_Factory", 1000020, "Elixir", "army"),
    ("Dark_Spell_Factory", 1000029, "Elixir", "army"),
    ("Blacksmith", 1000070, "Gold", "army"),
    ("Workshop", 1000059, "Elixir", "army"),
    ("Pet_House", 1000068, "Elixir", "army"),
    ("Hero_Hall", 1000071, "Elixir", "army"),
]

for p_name, did, curr, cat in HOME_BUILDINGS_CONFIG:
    ent = scrape_fandom_building_table(p_name, curr, cat)
    if ent:
        ent["dataId"] = did
        add_entry(ent)
        print(f"  • {ent['name']:<20}: {ent['max_level']} levels (TH {ent['levels'][str(ent['max_level'])].get('hall_req')})")
    else:
        print(f"  ❌ Failed to parse {p_name}")

# Special Case: B.O.B's Hut (1000064) - 6th Builder in Home Village, non-upgradeable
bob_entry = {
    "dataId": 1000064,
    "name": "B.O.B's Hut",
    "category": "army",
    "village": "home",
    "max_level": 1,
    "levels": {
        "1": {
            "level": 1,
            "cost": 0,
            "currency": "Gold",
            "duration_sec": 0,
            "duration_str": "Instant",
            "hall_req": 9
        }
    }
}
add_entry(bob_entry)

# Builder's Hut (1000015)
add_entry({
    "dataId": 1000015,
    "name": "Builder's Hut",
    "category": "defense",
    "village": "home",
    "max_level": 6,
    "levels": {
        "1": {"level": 1, "cost": 500, "currency": "Gems", "duration_sec": 0, "duration_str": "Instant", "hall_req": 1},
        "2": {"level": 2, "cost": 7500000, "currency": "Gold", "duration_sec": 432000, "duration_str": "5d", "hall_req": 14},
        "3": {"level": 3, "cost": 10000000, "currency": "Gold", "duration_sec": 604800, "duration_str": "7d", "hall_req": 14},
        "4": {"level": 4, "cost": 12500000, "currency": "Gold", "duration_sec": 691200, "duration_str": "8d", "hall_req": 14},
        "5": {"level": 5, "cost": 14500000, "currency": "Gold", "duration_sec": 734400, "duration_str": "8d 12h", "hall_req": 15},
        "6": {"level": 6, "cost": 17000000, "currency": "Gold", "duration_sec": 864000, "duration_str": "10d", "hall_req": 16}
    }
})

# Town Hall (1000001)
th_soup = fetch_fandom_soup("Town_Hall")
if th_soup:
    th_tbl = th_soup.find_all("table", class_="wikitable")[1]
    levels_dict = {}
    for r in th_tbl.find_all("tr")[1:]:
        cols = [td.text.strip().replace('\n', ' ') for td in r.find_all(['td', 'th'])]
        if len(cols) >= 4 and cols[0].isdigit():
            lvl = int(cols[0])
            cost = parse_cost_val(cols[2])
            dur = parse_time_str(cols[3])
            levels_dict[str(lvl)] = {
                "level": lvl,
                "cost": cost,
                "currency": "Gold",
                "duration_sec": dur,
                "duration_str": cols[3],
                "hall_req": lvl
            }
    if levels_dict:
        add_entry({
            "dataId": 1000001,
            "name": "Town Hall",
            "category": "resource",
            "village": "home",
            "max_level": max([int(k) for k in levels_dict.keys()]),
            "levels": levels_dict
        })
        print(f"  • Town Hall           : {max([int(k) for k in levels_dict.keys()])} levels (up to TH18)")

# Wall (1000010)
wall_soup = fetch_fandom_soup("Wall")
if wall_soup:
    w_tbl = wall_soup.find_all("table", class_="wikitable")[0]
    levels_dict = {}
    for r in w_tbl.find_all("tr")[1:]:
        cols = [td.text.strip().replace('\n', ' ') for td in r.find_all(['td', 'th'])]
        if len(cols) >= 3 and cols[0].isdigit():
            lvl = int(cols[0])
            cost = parse_cost_val(cols[2])
            th = parse_cost_val(cols[-1]) if cols[-1].isdigit() else None
            curr = "Gold or Elixir" if lvl >= 5 else "Gold"
            levels_dict[str(lvl)] = {
                "level": lvl,
                "cost": cost,
                "currency": curr,
                "duration_sec": 0,
                "duration_str": "Instant",
                "hall_req": th
            }
    if levels_dict:
        add_entry({
            "dataId": 1000010,
            "name": "Wall",
            "category": "defense",
            "village": "home",
            "max_level": max([int(k) for k in levels_dict.keys()]),
            "levels": levels_dict
        })
        print(f"  • Wall                : {max([int(k) for k in levels_dict.keys()])} levels (up to Lvl 19)")

# Merged & Crafted Defenses
merged_targets = [
    ("Multi-Archer_Tower", "Multi-Archer Tower", 1000084, "Gold"),
    ("Ricochet_Cannon", "Ricochet Cannon", 1000085, "Gold"),
    ("Multi-Gear_Tower", "Multi-Gear Tower", 1000079, "Gold"),
    ("Firespitter", "Firespitter", 1000089, "Gold")
]

for p_url, p_name, p_did, p_res in merged_targets:
    soup = fetch_fandom_soup(p_url)
    if soup:
        t1 = soup.find_all("table", class_="wikitable")[0]
        levels_dict = {}
        for r in t1.find_all("tr")[1:]:
            cols = [td.text.strip().replace('\n', ' ') for td in r.find_all(['td', 'th'])]
            if cols and cols[0].isdigit():
                lvl = int(cols[0])
                cost = 0
                dur_sec = 0
                dur_str = "0s"
                for c_txt in cols[1:]:
                    if any(x in c_txt for x in ['d', 'h', 'm', 's']) and any(ch.isdigit() for ch in c_txt) and not c_txt.replace(',', '').replace('.', '').isdigit():
                        dur_sec = parse_time_str(c_txt)
                        dur_str = c_txt
                    elif c_txt.replace(',', '').isdigit() and int(c_txt.replace(',', '')) >= 1000000:
                        cost = int(c_txt.replace(',', ''))
                levels_dict[str(lvl)] = {
                    "level": lvl,
                    "cost": cost,
                    "currency": p_res,
                    "duration_sec": dur_sec,
                    "duration_str": dur_str,
                    "hall_req": 16 if lvl == 1 else 17
                }
        if levels_dict:
            add_entry({
                "dataId": p_did,
                "name": p_name,
                "category": "defense",
                "village": "home",
                "max_level": max([int(k) for k in levels_dict.keys()]),
                "levels": levels_dict
            })
            print(f"  • {p_name:<20}: {len(levels_dict)} levels")

# Crafted Defense (1000097, 1000093)
crafted_entry = {
    "dataId": 1000097,
    "name": "Crafted Defense",
    "category": "defense",
    "village": "home",
    "max_level": 1,
    "levels": {
        "1": {
            "level": 1,
            "cost": 0,
            "currency": "Gold",
            "duration_sec": 0,
            "duration_str": "Instant",
            "hall_req": 17
        }
    }
}
add_entry(crafted_entry)
master_db["by_id"]["1000093"] = dict(crafted_entry)
master_db["by_id"]["1000093"]["dataId"] = 1000093

# 3. Newest Troops & Dark Spells (Meteor Golem, Ruin Witch, Sky Wagon, Greedy Raven, Angry Spell)
# A. Meteor Golem (Troop ID: 177 -> 4000177)
mg_soup = fetch_fandom_soup("Meteor_Golem")
if mg_soup:
    mg_tbl = mg_soup.find_all("table", class_="wikitable")[1]
    levels_dict = {}
    for r in mg_tbl.find_all("tr")[1:]:
        cols = [td.text.strip().replace('\n', ' ') for td in r.find_all(['td', 'th'])]
        if cols and cols[0].isdigit():
            lvl = int(cols[0])
            cost = parse_cost_val(cols[3])
            dur = parse_time_str(cols[4])
            levels_dict[str(lvl)] = {
                "level": lvl,
                "cost": cost,
                "currency": "Elixir",
                "duration_sec": dur,
                "duration_str": cols[4],
                "hall_req": 17
            }
    if levels_dict:
        add_entry({
            "dataId": 4000177,
            "name": "Meteor Golem",
            "category": "troop",
            "village": "home",
            "max_level": max([int(k) for k in levels_dict.keys()]),
            "levels": levels_dict
        })
        print(f"  • Meteor Golem        : {len(levels_dict)} levels (unlocks at Barracks 19)")

# B. Ruin Witch (Troop ID: 195 -> 4000195)
rw_soup = fetch_fandom_soup("Ruin_Witch")
if rw_soup:
    rw_tbl = rw_soup.find_all("table", class_="wikitable")[1]
    levels_dict = {}
    for r in rw_tbl.find_all("tr")[1:]:
        cols = [td.text.strip().replace('\n', ' ') for td in r.find_all(['td', 'th'])]
        if cols and cols[0].isdigit():
            lvl = int(cols[0])
            levels_dict[str(lvl)] = {
                "level": lvl,
                "cost": 0 if lvl == 1 else 320000,
                "currency": "Dark Elixir",
                "duration_sec": 0 if lvl == 1 else 1382400,
                "duration_str": "Instant" if lvl == 1 else "16d",
                "hall_req": 16
            }
    if levels_dict:
        add_entry({
            "dataId": 4000195,
            "name": "Ruin Witch",
            "category": "troop",
            "village": "home",
            "max_level": max([int(k) for k in levels_dict.keys()]),
            "levels": levels_dict
        })
        print(f"  • Ruin Witch          : {len(levels_dict)} levels (unlocks at Dark Barracks 13)")

# C. Sky Wagon (Siege ID: 188 -> 4000188)
sw_soup = fetch_fandom_soup("Sky_Wagon")
if sw_soup:
    sw_tbl = sw_soup.find_all("table", class_="wikitable")[1]
    levels_dict = {}
    for r in sw_tbl.find_all("tr")[1:]:
        cols = [td.text.strip().replace('\n', ' ') for td in r.find_all(['td', 'th'])]
        if cols and cols[0].isdigit():
            lvl = int(cols[0])
            cost = parse_cost_val(cols[5]) if len(cols) > 5 else 0
            dur = parse_time_str(cols[6]) if len(cols) > 6 else 0
            levels_dict[str(lvl)] = {
                "level": lvl,
                "cost": cost,
                "currency": "Elixir",
                "duration_sec": dur,
                "duration_str": cols[6] if len(cols) > 6 else "Instant",
                "hall_req": 17
            }
    if levels_dict:
        add_entry({
            "dataId": 4000188,
            "name": "Sky Wagon",
            "category": "siege",
            "village": "home",
            "max_level": max([int(k) for k in levels_dict.keys()]),
            "levels": levels_dict
        })
        print(f"  • Sky Wagon           : {len(levels_dict)} levels (unlocks at Workshop 9)")

# D. Greedy Raven (Pet ID: 17 -> 73000017)
gr_soup = fetch_fandom_soup("Greedy_Raven")
if gr_soup:
    gr_tbl = gr_soup.find_all("table", class_="wikitable")[1]
    levels_dict = {}
    for r in gr_tbl.find_all("tr")[1:]:
        cols = [td.text.strip().replace('\n', ' ') for td in r.find_all(['td', 'th'])]
        if cols and cols[0].isdigit():
            lvl = int(cols[0])
            cost = parse_cost_val(cols[5]) if len(cols) > 5 else 0
            dur = parse_time_str(cols[6]) if len(cols) > 6 else 0
            levels_dict[str(lvl)] = {
                "level": lvl,
                "cost": cost,
                "currency": "Dark Elixir",
                "duration_sec": dur,
                "duration_str": cols[6] if len(cols) > 6 else "Instant",
                "hall_req": 17
            }
    if levels_dict:
        add_entry({
            "dataId": 73000017,
            "name": "Greedy Raven",
            "category": "pet",
            "village": "home",
            "max_level": max([int(k) for k in levels_dict.keys()]),
            "levels": levels_dict
        })
        print(f"  • Greedy Raven        : {len(levels_dict)} levels (unlocks at Pet House 12)")

# E. Angry Spell (Spell ID: 123 -> 26000123)
as_soup = fetch_fandom_soup("Angry_Spell")
if as_soup:
    as_tbl = as_soup.find_all("table", class_="wikitable")[1]
    levels_dict = {}
    for r in as_tbl.find_all("tr")[1:]:
        cols = [td.text.strip().replace('\n', ' ') for td in r.find_all(['td', 'th'])]
        if cols and cols[0].isdigit():
            lvl = int(cols[0])
            cost = parse_cost_val(cols[3])
            dur = parse_time_str(cols[4])
            levels_dict[str(lvl)] = {
                "level": lvl,
                "cost": cost,
                "currency": "Dark Elixir",
                "duration_sec": dur,
                "duration_str": cols[4],
                "hall_req": 16
            }
    if levels_dict:
        add_entry({
            "dataId": 26000123,
            "name": "Angry Spell",
            "category": "spell",
            "village": "home",
            "max_level": max([int(k) for k in levels_dict.keys()]),
            "levels": levels_dict
        })
        print(f"  • Angry Spell         : {len(levels_dict)} levels (unlocks at Dark Spell Factory 8)")

# F. Revenge Deck (90000060) & Portal Pendant (90000061)
new_equip = [
    ("Revenge_Deck", "Revenge Deck", 90000060, "Dragon Duke"),
    ("Portal_Pendant", "Portal Pendant", 90000061, "Minion Prince")
]

for p_url, p_name, p_did, p_hero in new_equip:
    soup = fetch_fandom_soup(p_url)
    if soup:
        tbls = soup.find_all("table", class_="wikitable")
        if len(tbls) >= 2:
            t2 = tbls[1]
            levels_dict = {}
            for r in t2.find_all("tr")[1:]:
                cols = [td.text.strip().replace('\n', ' ') for td in r.find_all(['td', 'th'])]
                if cols and cols[0].isdigit():
                    lvl = int(cols[0])
                    ores = []
                    for c_txt in cols[1:]:
                        val = parse_cost_val(c_txt)
                        if val > 0 and len(ores) < 3:
                            ores.append(val)
                    shiny = ores[0] if len(ores) > 0 else 120
                    levels_dict[str(lvl)] = {
                        "level": lvl,
                        "cost": shiny,
                        "currency": "Shiny Ore",
                        "duration_sec": 0,
                        "duration_str": "Instant",
                        "hero": p_hero
                    }
            if levels_dict:
                add_entry({
                    "dataId": p_did,
                    "name": p_name,
                    "category": "equipment",
                    "village": "home",
                    "max_level": max([int(k) for k in levels_dict.keys()]),
                    "levels": levels_dict
                })
                print(f"  • {p_name:<20}: {len(levels_dict)} levels")

# Save finalized database
out_json_path = "c:/Users/91980/Desktop/bluestacks/coc_game_data.json"
with open(out_json_path, "w", encoding="utf-8") as f:
    json.dump(master_db, f, indent=2, ensure_ascii=False)

print("\n" + "="*60)
print(f"SUCCESS: Upgraded database to v1.2.0 with latest TH17/TH18 updates: {out_json_path}")
print(f"Total Unique Entities by Name: {len(master_db['by_name'])}")
print(f"Total Mapped by dataId: {len(master_db['by_id'])}")
print("="*60)
