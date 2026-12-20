import json
import sys

sys.stdout.reconfigure(encoding='utf-8')

print("=== Gravitas Validator: Clash of Clans Game Data & Village Integration ===")

# 1. Load harvested database
db_path = "c:/Users/91980/Desktop/bluestacks/coc_game_data.json"
try:
    with open(db_path, "r", encoding="utf-8") as f:
        db = json.load(f)
    print(f"✅ Loaded database: {len(db['by_id'])} entities by ID, {len(db['by_name'])} by name.")
except Exception as e:
    print(f"❌ Failed to load database: {e}")
    print("VERDICT: FAIL -- Database file could not be loaded")
    sys.exit(1)

# 2. Check category counts
expected_cats = ["defense", "resource", "army", "trap", "troop", "siege", "spell", "hero", "pet", "equipment"]
missing_cats = [c for c in expected_cats if c not in db["categories"] or len(db["categories"][c]) == 0]
if missing_cats:
    print(f"❌ Missing categories: {missing_cats}")
    print("VERDICT: FAIL -- Missing expected categories")
    sys.exit(1)

print("✅ All 10 entity categories verified present:")
for c in expected_cats:
    print(f"   • {c.capitalize():<12}: {len(db['categories'][c])} items")

# 3. Test with the user's actual exported village JSON
user_json_str = '''{"tag":"#L80L2C2YQ","timestamp":1793509771,"helpers":[{"data":93000000,"lvl":5,"helper_cooldown":29013},{"data":93000001,"lvl":1,"helper_cooldown":29013},{"data":93000002,"lvl":3}],"buildings":[{"data":1000001,"lvl":17,"weapon":1},{"data":1000008,"lvl":21,"gear_up":1},{"data":1000013,"lvl":16,"gear_up":1},{"data":1000003,"lvl":16,"timer":23519},{"data":1000023,"lvl":5,"timer":48454},{"data":1000023,"lvl":5,"timer":48442},{"data":1000009,"lvl":21,"gear_up":1},{"data":1000011,"lvl":16,"timer":64041,"helper_recurrent":true},{"data":1000097,"types":[{"data":103000011,"modules":[{"data":102000033,"lvl":1},{"data":102000034,"lvl":2},{"data":102000035,"lvl":1}]},{"data":103000012,"modules":[{"data":102000036,"lvl":7},{"data":102000037,"lvl":7},{"data":102000038,"lvl":6}]},{"data":103000013,"modules":[{"data":102000039,"lvl":1},{"data":102000040,"lvl":1},{"data":102000041,"lvl":2}]}]},{"data":1000000,"lvl":12,"cnt":4},{"data":1000002,"lvl":16,"cnt":7},{"data":1000003,"lvl":16,"cnt":1},{"data":1000003,"lvl":17,"cnt":2},{"data":1000004,"lvl":16,"cnt":2},{"data":1000004,"lvl":17,"cnt":5},{"data":1000005,"lvl":16,"cnt":1},{"data":1000005,"lvl":17,"cnt":3},{"data":1000006,"lvl":18,"cnt":1},{"data":1000007,"lvl":14,"cnt":1},{"data":1000008,"lvl":20,"cnt":1},{"data":1000008,"lvl":21,"cnt":1},{"data":1000009,"lvl":21,"cnt":3},{"data":1000010,"lvl":14,"cnt":236},{"data":1000010,"lvl":15,"cnt":88},{"data":1000010,"lvl":17,"cnt":1},{"data":1000011,"lvl":17,"cnt":4},{"data":1000012,"lvl":14,"cnt":4},{"data":1000013,"lvl":14,"cnt":3},{"data":1000014,"lvl":12,"cnt":1},{"data":1000015,"lvl":5,"cnt":4},{"data":1000015,"lvl":6,"cnt":1},{"data":1000019,"lvl":13,"cnt":5},{"data":1000020,"lvl":9,"cnt":1},{"data":1000021,"lvl":11,"cnt":4},{"data":1000023,"lvl":6,"cnt":1},{"data":1000024,"lvl":10,"cnt":1},{"data":1000026,"lvl":6,"cnt":1},{"data":1000027,"lvl":10,"cnt":3},{"data":1000028,"lvl":7,"cnt":2},{"data":1000029,"lvl":8,"cnt":1},{"data":1000032,"lvl":7,"cnt":1},{"data":1000032,"lvl":8,"cnt":1},{"data":1000059,"lvl":8,"cnt":1},{"data":1000064,"lvl":1,"cnt":1},{"data":1000067,"lvl":5,"cnt":2},{"data":1000068,"lvl":10,"cnt":1},{"data":1000070,"lvl":7,"cnt":1},{"data":1000071,"lvl":10,"cnt":1},{"data":1000072,"lvl":1,"cnt":2},{"data":1000077,"lvl":3,"cnt":1},{"data":1000084,"lvl":2,"cnt":2},{"data":1000085,"lvl":2,"cnt":2},{"data":1000093,"lvl":1,"cnt":1}],"traps":[{"data":12000000,"lvl":1,"cnt":6},{"data":12000000,"lvl":2,"cnt":1},{"data":12000000,"lvl":4,"cnt":1},{"data":12000001,"lvl":2,"cnt":8},{"data":12000001,"lvl":3,"cnt":1},{"data":12000002,"lvl":2,"cnt":1},{"data":12000002,"lvl":6,"cnt":3},{"data":12000002,"lvl":7,"cnt":2},{"data":12000002,"lvl":9,"cnt":1},{"data":12000005,"lvl":1,"cnt":2},{"data":12000005,"lvl":2,"cnt":2},{"data":12000005,"lvl":4,"cnt":3},{"data":12000006,"lvl":1,"cnt":1},{"data":12000006,"lvl":3,"cnt":4},{"data":12000006,"lvl":4,"cnt":2},{"data":12000006,"lvl":5,"cnt":1},{"data":12000008,"lvl":1,"cnt":4},{"data":12000016,"lvl":3,"cnt":1}],"units":[{"data":4000000,"lvl":4},{"data":4000001,"lvl":8},{"data":4000002,"lvl":9},{"data":4000003,"lvl":8},{"data":4000004,"lvl":7},{"data":4000005,"lvl":9},{"data":4000006,"lvl":7},{"data":4000007,"lvl":9},{"data":4000008,"lvl":11},{"data":4000009,"lvl":7},{"data":4000010,"lvl":4},{"data":4000011,"lvl":7},{"data":4000012,"lvl":5},{"data":4000013,"lvl":6},{"data":4000015,"lvl":1},{"data":4000017,"lvl":5},{"data":4000023,"lvl":2},{"data":4000024,"lvl":4},{"data":4000053,"lvl":3},{"data":4000059,"lvl":5,"timer":558761,"helper_recurrent":true},{"data":4000065,"lvl":2},{"data":4000095,"lvl":1},{"data":4000110,"lvl":3},{"data":4000132,"lvl":2}],"siege_machines":[{"data":4000051,"lvl":4},{"data":4000052,"lvl":1},{"data":4000062,"lvl":3},{"data":4000075,"lvl":2},{"data":4000087,"lvl":5},{"data":4000091,"lvl":2},{"data":4000092,"lvl":1},{"data":4000135,"lvl":1}],"heroes":[{"data":28000000,"lvl":41},{"data":28000001,"lvl":54},{"data":28000002,"lvl":42},{"data":28000004,"lvl":30},{"data":28000006,"lvl":27},{"data":28000007,"lvl":15}],"spells":[{"data":26000000,"lvl":11},{"data":26000001,"lvl":7},{"data":26000002,"lvl":5},{"data":26000003,"lvl":3},{"data":26000005,"lvl":6},{"data":26000009,"lvl":3},{"data":26000010,"lvl":5},{"data":26000011,"lvl":1},{"data":26000016,"lvl":3},{"data":26000017,"lvl":2},{"data":26000028,"lvl":5},{"data":26000035,"lvl":4},{"data":26000053,"lvl":1},{"data":26000070,"lvl":3},{"data":26000098,"lvl":1},{"data":26000109,"lvl":1},{"data":26000120,"lvl":1},{"data":26000123,"lvl":1}],"pets":[{"data":73000000,"lvl":2},{"data":73000001,"lvl":2},{"data":73000002,"lvl":2},{"data":73000003,"lvl":10},{"data":73000004,"lvl":8},{"data":73000007,"lvl":1},{"data":73000008,"lvl":1},{"data":73000009,"lvl":4},{"data":73000010,"lvl":8,"timer":433567},{"data":73000011,"lvl":5}],"equipment":[{"data":90000000,"lvl":9},{"data":90000001,"lvl":4},{"data":90000002,"lvl":4},{"data":90000003,"lvl":10},{"data":90000004,"lvl":7},{"data":90000005,"lvl":18},{"data":90000006,"lvl":6},{"data":90000007,"lvl":1},{"data":90000008,"lvl":3},{"data":90000009,"lvl":1},{"data":90000010,"lvl":17},{"data":90000011,"lvl":15},{"data":90000013,"lvl":19},{"data":90000014,"lvl":15},{"data":90000015,"lvl":20},{"data":90000016,"lvl":1},{"data":90000017,"lvl":17},{"data":90000019,"lvl":1},{"data":90000020,"lvl":1},{"data":90000022,"lvl":20},{"data":90000024,"lvl":12},{"data":90000032,"lvl":1},{"data":90000034,"lvl":1},{"data":90000035,"lvl":15},{"data":90000039,"lvl":15},{"data":90000040,"lvl":21},{"data":90000041,"lvl":1},{"data":90000042,"lvl":5},{"data":90000043,"lvl":4},{"data":90000044,"lvl":10},{"data":90000047,"lvl":10},{"data":90000048,"lvl":21},{"data":90000049,"lvl":15},{"data":90000050,"lvl":1},{"data":90000051,"lvl":1},{"data":90000052,"lvl":15},{"data":90000053,"lvl":1},{"data":90000057,"lvl":12},{"data":90000060,"lvl":20},{"data":90000061,"lvl":1}]}'''

user_data = json.loads(user_json_str)

resolved_count = 0
unresolved_ids = []

sections = [
    ("buildings", user_data.get("buildings", [])),
    ("traps", user_data.get("traps", [])),
    ("units", user_data.get("units", [])),
    ("siege_machines", user_data.get("siege_machines", [])),
    ("heroes", user_data.get("heroes", [])),
    ("spells", user_data.get("spells", [])),
    ("pets", user_data.get("pets", [])),
    ("equipment", user_data.get("equipment", []))
]

print("\n--- Validating Resolution of Village Export Entities ---")
sample_upgrades = []

for sec_name, items in sections:
    sec_resolved = 0
    for it in items:
        did = str(it.get("data"))
        lvl = it.get("lvl", 1)
        ent = db["by_id"].get(did)
        if ent:
            sec_resolved += 1
            resolved_count += 1
            # Check next level upgrade
            next_lvl = str(lvl + 1)
            next_info = ent["levels"].get(next_lvl)
            if next_info and len(sample_upgrades) < 12:
                sample_upgrades.append({
                    "name": ent["name"],
                    "category": ent["category"],
                    "current_lvl": lvl,
                    "next_lvl": lvl + 1,
                    "cost": next_info.get("cost"),
                    "currency": next_info.get("currency"),
                    "time": next_info.get("duration_str")
                })
        else:
            unresolved_ids.append((sec_name, did))
    print(f"  • {sec_name:<16}: {sec_resolved}/{len(items)} resolved")

print(f"\nTotal Exported Items Tested: {resolved_count + len(unresolved_ids)}")
print(f"Successfully Resolved: {resolved_count}")
if unresolved_ids:
    print(f"Unresolved ({len(unresolved_ids)}): {unresolved_ids[:5]}")

print("\n--- Sample Next-Level Upgrade Calculations ---")
for u in sample_upgrades:
    cost_str = f"{u['cost']:,} {u['currency']}" if u['cost'] else f"Free / Ores"
    print(f"  • {u['name']} (Lvl {u['current_lvl']} ➔ {u['next_lvl']}): Cost = {cost_str:<22} | Time = {u['time']}")

# Gravitas Verdict
if resolved_count >= 100 and len(unresolved_ids) <= 2:
    print("\nVERDICT: PASS")
else:
    print(f"\nVERDICT: FAIL -- Too many unresolved items ({len(unresolved_ids)})")
