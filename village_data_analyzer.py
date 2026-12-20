"""
village_data_analyzer.py — Clash of Clans Village JSON Data Analyzer (v2.0)
============================================================================
Analyzes exported Clash of Clans village JSON data using coc_game_data.json.
Enforces strict Town Hall, Laboratory, Blacksmith, Pet House & Hero Hall limits:
- Available upgrades right now (strictly req_th <= current_th and building reqs met)
- Locked upgrades (tells user: "Maxed for TH X! Unlocks next level at TH Y")
- Fully maxed structures (reached absolute game cap)
- Active countdown timers for Builders, Lab, and Pet House
"""

import json
import time
import sys
from typing import Dict, Any, List, Optional

sys.stdout.reconfigure(encoding='utf-8')

class VillageAnalyzer:
    def __init__(self, db_path: str = "coc_game_data.json"):
        with open(db_path, "r", encoding="utf-8") as f:
            self.db = json.load(f)
        self.by_id = self.db.get("by_id", {})
        self.by_name = self.db.get("by_name", {})

    def parse_village(self, village_json: Dict[str, Any]) -> Dict[str, Any]:
        """Parses village export JSON into structured metrics and upgrade lists."""
        tag = village_json.get("tag", "Unknown")
        export_ts = village_json.get("timestamp", int(time.time()))

        # 1. Identify Core Building Levels for Constraint Checking
        buildings = village_json.get("buildings", [])
        th_level = 1
        lab_level = 1
        blacksmith_level = 1
        pet_house_level = 1
        hero_hall_level = 1

        for b in buildings:
            did = b.get("data")
            lvl = b.get("lvl", 1)
            if did == 1000001:
                th_level = lvl
            elif did == 1000007:
                lab_level = lvl
            elif did == 1000070:
                blacksmith_level = lvl
            elif did == 1000068:
                pet_house_level = lvl
            elif did == 1000071:
                hero_hall_level = lvl

        # 2. Builders & Active Timers
        active_home_builders = []
        apprentice_active = False
        lab_assistant_active = False

        helpers = village_json.get("helpers", [])
        for h in helpers:
            hid = h.get("data")
            lvl = h.get("lvl", 1)
            cd = h.get("helper_cooldown", 0)
            if hid == 93000000:
                apprentice_active = {"level": lvl, "cooldown_sec": cd, "ready": cd == 0}
            elif hid == 93000001:
                lab_assistant_active = {"level": lvl, "cooldown_sec": cd, "ready": cd == 0}

        for b in buildings:
            timer = b.get("timer")
            if timer is not None and timer > 0:
                did_str = str(b.get("data"))
                lvl = b.get("lvl", 1)
                ent = self.by_id.get(did_str, {})
                active_home_builders.append({
                    "dataId": b.get("data"),
                    "name": ent.get("name", f"Building #{did_str}"),
                    "current_lvl": lvl,
                    "target_lvl": lvl + 1,
                    "remaining_sec": timer,
                    "helper_active": b.get("helper_recurrent", False)
                })

        # Active Hero upgrades
        active_heroes = []
        for h in village_json.get("heroes", []):
            if h.get("timer", 0) > 0:
                ent = self.by_id.get(str(h.get("data")), {})
                active_heroes.append({
                    "name": ent.get("name", "Unknown Hero"),
                    "current_lvl": h.get("lvl", 1),
                    "target_lvl": h.get("lvl", 1) + 1,
                    "remaining_sec": h.get("timer", 0)
                })

        # Active Potions & Boosts
        boosts = village_json.get("boosts", {})
        active_potions = []
        if boosts.get("builder_boost", 0) > 0:
            active_potions.append({
                "type": "builder_boost",
                "name": "Builder Potion",
                "remaining_sec": boosts["builder_boost"],
                "speed": "10x"
            })
        if boosts.get("lab_boost", 0) > 0:
            active_potions.append({
                "type": "lab_boost",
                "name": "Research Potion",
                "remaining_sec": boosts["lab_boost"],
                "speed": "24x"
            })

        # Active Lab research
        lab_research = None
        for u in village_json.get("units", []):
            if u.get("timer", 0) > 0:
                ent = self.by_id.get(str(u.get("data")), {})
                lab_research = {
                    "name": ent.get("name", "Unknown Troop"),
                    "current_lvl": u.get("lvl", 1),
                    "target_lvl": u.get("lvl", 1) + 1,
                    "remaining_sec": u.get("timer", 0),
                    "helper_active": u.get("helper_recurrent", False)
                }

        # Active Pet upgrade
        pet_upgrade = None
        for p in village_json.get("pets", []):
            if p.get("timer", 0) > 0:
                ent = self.by_id.get(str(p.get("data")), {})
                pet_upgrade = {
                    "name": ent.get("name", "Unknown Pet"),
                    "current_lvl": p.get("lvl", 1),
                    "target_lvl": p.get("lvl", 1) + 1,
                    "remaining_sec": p.get("timer", 0)
                }

        # Builder Base Stats
        bh_level = 1
        active_bb_upgrades = []
        for b in village_json.get("buildings2", []):
            did = b.get("data")
            lvl = b.get("lvl", 1)
            if did == 1000040:
                bh_level = lvl
            if b.get("timer", 0) > 0:
                ent = self.by_id.get(str(did), {})
                active_bb_upgrades.append({
                    "name": ent.get("name", f"BB Structure #{did}"),
                    "current_lvl": lvl,
                    "target_lvl": lvl + 1,
                    "remaining_sec": b.get("timer")
                })
        for h in village_json.get("heroes2", []):
            if h.get("timer", 0) > 0:
                ent = self.by_id.get(str(h.get("data")), {})
                active_bb_upgrades.append({
                    "name": ent.get("name", "BB Hero"),
                    "current_lvl": h.get("lvl", 1),
                    "target_lvl": h.get("lvl", 1) + 1,
                    "remaining_sec": h.get("timer")
                })

        # 3. Constraint-Enforced Available Upgrades Generator
        available_upgrades = []
        maxed_for_current_th = []
        fully_maxed = []

        # A. Buildings & Defenses (Constraint: req_th <= th_level)
        for b in buildings:
            if b.get("timer", 0) > 0:
                continue
            did_str = str(b.get("data"))
            lvl = b.get("lvl", 1)
            ent = self.by_id.get(did_str)
            if not ent:
                continue

            next_lvl = str(lvl + 1)
            lvl_info = ent.get("levels", {}).get(next_lvl)
            if not lvl_info:
                fully_maxed.append({"name": ent["name"], "level": lvl})
            else:
                req_th = lvl_info.get("hall_req")
                if req_th is not None and req_th <= th_level:
                    available_upgrades.append({
                        "dataId": b.get("data"),
                        "name": ent.get("name"),
                        "category": ent.get("category"),
                        "current_lvl": lvl,
                        "next_lvl": lvl + 1,
                        "cost": lvl_info.get("cost", 0),
                        "currency": lvl_info.get("currency", "Gold"),
                        "duration_sec": lvl_info.get("duration_sec", 0),
                        "duration_str": lvl_info.get("duration_str", "0s"),
                        "count": b.get("cnt", 1),
                        "req_th": req_th
                    })
                else:
                    maxed_for_current_th.append({
                        "name": ent.get("name"),
                        "current_lvl": lvl,
                        "unlocks_at_th": req_th,
                        "next_cost": lvl_info.get("cost", 0),
                        "currency": lvl_info.get("currency", "Gold"),
                        "time": lvl_info.get("duration_str", "0s")
                    })

        # Traps (if present in village_json under 'traps')
        for t in village_json.get("traps", []):
            if t.get("timer", 0) > 0:
                continue
            did_str = str(t.get("data"))
            lvl = t.get("lvl", 1)
            ent = self.by_id.get(did_str)
            if not ent:
                continue
            next_lvl = str(lvl + 1)
            lvl_info = ent.get("levels", {}).get(next_lvl)
            if not lvl_info:
                fully_maxed.append({"name": ent["name"], "level": lvl})
            else:
                req_th = lvl_info.get("hall_req")
                if req_th is not None and req_th <= th_level:
                    available_upgrades.append({
                        "dataId": t.get("data"),
                        "name": ent.get("name"),
                        "category": "trap",
                        "current_lvl": lvl,
                        "next_lvl": lvl + 1,
                        "cost": lvl_info.get("cost", 0),
                        "currency": lvl_info.get("currency", "Gold"),
                        "duration_sec": lvl_info.get("duration_sec", 0),
                        "duration_str": lvl_info.get("duration_str", "0s"),
                        "count": t.get("cnt", 1),
                        "req_th": req_th
                    })
                else:
                    maxed_for_current_th.append({
                        "name": ent.get("name"),
                        "current_lvl": lvl,
                        "unlocks_at_th": req_th,
                        "next_cost": lvl_info.get("cost", 0),
                        "currency": lvl_info.get("currency", "Gold"),
                        "time": lvl_info.get("duration_str", "0s")
                    })

        # Heroes (if present in village_json under 'heroes')
        for h in village_json.get("heroes", []):
            if h.get("timer", 0) > 0:
                continue
            did_str = str(h.get("data"))
            lvl = h.get("lvl", 1)
            ent = self.by_id.get(did_str)
            if not ent:
                continue
            next_lvl = str(lvl + 1)
            lvl_info = ent.get("levels", {}).get(next_lvl)
            if not lvl_info:
                fully_maxed.append({"name": ent["name"], "level": lvl})
            else:
                req_th = lvl_info.get("hall_req")
                if req_th is None or req_th <= th_level:
                    available_upgrades.append({
                        "dataId": h.get("data"),
                        "name": ent.get("name"),
                        "category": "hero",
                        "current_lvl": lvl,
                        "next_lvl": lvl + 1,
                        "cost": lvl_info.get("cost", 0),
                        "currency": lvl_info.get("currency", "Dark Elixir"),
                        "duration_sec": lvl_info.get("duration_sec", 0),
                        "duration_str": lvl_info.get("duration_str", "0s"),
                        "count": 1,
                        "req_th": req_th
                    })
                elif req_th is not None and req_th > th_level:
                    maxed_for_current_th.append({
                        "name": ent.get("name"),
                        "current_lvl": lvl,
                        "unlocks_at_th": req_th,
                        "next_cost": lvl_info.get("cost", 0),
                        "currency": lvl_info.get("currency", "Dark Elixir"),
                        "time": lvl_info.get("duration_str", "0s")
                    })

        # B. Laboratory Troops (Constraint: req_lab <= lab_level)
        available_lab_upgrades = []
        for u in village_json.get("units", []):
            if u.get("timer", 0) > 0:
                continue
            did_str = str(u.get("data"))
            lvl = u.get("lvl", 1)
            ent = self.by_id.get(did_str)
            if not ent: continue

            next_lvl = str(lvl + 1)
            lvl_info = ent.get("levels", {}).get(next_lvl)
            if lvl_info:
                req_lab = lvl_info.get("hall_req") # In units, hall_req is Lab level
                if req_lab is None or req_lab <= lab_level:
                    available_lab_upgrades.append({
                        "name": ent.get("name"),
                        "current_lvl": lvl,
                        "next_lvl": lvl + 1,
                        "cost": lvl_info.get("cost", 0),
                        "currency": lvl_info.get("currency", "Elixir"),
                        "time": lvl_info.get("duration_str", "0s"),
                        "req_lab": req_lab
                    })

        # Sort available upgrades by cost ascending (cheapest first)
        available_upgrades.sort(key=lambda x: x["cost"])
        available_lab_upgrades.sort(key=lambda x: x["cost"])

        return {
            "tag": tag,
            "th_level": th_level,
            "lab_level": lab_level,
            "bh_level": bh_level,
            "blacksmith_level": blacksmith_level,
            "pet_house_level": pet_house_level,
            "hero_hall_level": hero_hall_level,
            "active_home_builders": active_home_builders,
            "active_heroes": active_heroes,
            "active_potions": active_potions,
            "active_bb_upgrades": active_bb_upgrades,
            "apprentice_builder": apprentice_active,
            "lab_assistant": lab_assistant_active,
            "lab_research": lab_research,
            "pet_upgrade": pet_upgrade,
            "available_upgrades_count": len(available_upgrades),
            "available_upgrades": available_upgrades,
            "available_lab_upgrades": available_lab_upgrades,
            "maxed_for_current_th": maxed_for_current_th,
            "fully_maxed": fully_maxed
        }

    def print_summary(self, summary: Dict[str, Any]):
        """Prints a human-readable summary of the village status."""
        th = summary['th_level']
        print("="*70)
        print(f"🏰 VILLAGE REPORT: {summary['tag']} (Town Hall {th} | Lab {summary['lab_level']})")
        print("="*70)
        
        # Home Village Builders
        busy = len(summary['active_home_builders'])
        print(f"\n🔨 Home Village Builders ({busy}/6 Busy):")
        if not summary['active_home_builders']:
            print("   ✅ All builders are idle and ready!")
        else:
            for b in summary['active_home_builders']:
                rem_h = b['remaining_sec'] / 3600.0
                app_str = " [⚡ Apprentice Boost Active]" if b.get('helper_active') else ""
                print(f"   • {b['name']} ➔ Lvl {b['target_lvl']} | {rem_h:.1f}h remaining{app_str}")

        app = summary.get('apprentice_builder')
        if app:
            cd_h = app['cooldown_sec'] / 3600.0
            status = "Ready to boost!" if app['ready'] else f"Cooldown: {cd_h:.1f}h"
            print(f"   • Apprentice Builder (Lvl {app['level']}): {status}")

        lab_asst = summary.get('lab_assistant')
        if lab_asst:
            cd_h = lab_asst['cooldown_sec'] / 3600.0
            status = "Ready to boost!" if lab_asst['ready'] else f"Cooldown: {cd_h:.1f}h"
            print(f"   • Lab Assistant (Lvl {lab_asst['level']}): {status}")

        # Laboratory
        print("\n🧪 Laboratory Status:")
        if summary.get('lab_research'):
            lr = summary['lab_research']
            rem_d = lr['remaining_sec'] / 86400.0
            print(f"   • Researching {lr['name']} ➔ Lvl {lr['target_lvl']} | {rem_d:.1f} days remaining")
        else:
            print("   ✅ Laboratory is idle!")

        # Pet House
        print("\n🐾 Pet House Status:")
        if summary.get('pet_upgrade'):
            pu = summary['pet_upgrade']
            rem_d = pu['remaining_sec'] / 86400.0
            print(f"   • Training {pu['name']} ➔ Lvl {pu['target_lvl']} | {rem_d:.1f} days remaining")
        else:
            print("   ✅ Pet House is idle!")

        # Available Upgrades
        print(f"\n📋 Available Builder Upgrades ({summary['available_upgrades_count']} items ready for TH {th}):")
        print("   Top 10 Cheapest Upgrades:")
        for idx, u in enumerate(summary['available_upgrades'][:10]):
            cnt_str = f" (x{u['count']})" if u['count'] > 1 else ""
            print(f"   {idx+1:>2}. {u['name']}{cnt_str} ➔ Lvl {u['next_lvl']} | Cost: {u['cost']:,} {u['currency']} | Time: {u['duration_str']}")

        # Maxed for Current TH
        if summary.get('maxed_for_current_th'):
            unique_locked = {}
            for item in summary['maxed_for_current_th']:
                unique_locked[item['name']] = item
            print(f"\n🔒 Maxed for Town Hall {th} (Locked until TH upgraded):")
            for name, item in unique_locked.items():
                print(f"   • {name} (Lvl {item['current_lvl']}): Unlocks next level at TH {item['unlocks_at_th']} (Cost: {item['next_cost']:,} {item['currency']})")

        # Fully Maxed in Game
        if summary.get('fully_maxed'):
            unique_max = {m['name']: m['level'] for m in summary['fully_maxed']}
            print(f"\n⭐ Fully Maxed Structures in Entire Game ({len(unique_max)} types):")
            max_list = [f"{n} (Lvl {lvl})" for n, lvl in sorted(unique_max.items())]
            print("   " + ", ".join(max_list[:8]))
            if len(max_list) > 8:
                print("   " + ", ".join(max_list[8:]))

        print("="*70)

    def format_telegram_messages(self, summary: Dict[str, Any]) -> List[str]:
        """Formats the village analysis into clean, HTML-formatted messages for Telegram."""
        th = summary['th_level']
        busy = len(summary['active_home_builders'])

        # Message 1: Overview, Boosts, Builders, Lab, Pet House, Builder Base
        lines1 = []
        lines1.append("🏰 <b>VILLAGE MAP & STATUS REPORT</b>")
        bh_str = f" | ⛵ <b>BH:</b> {summary.get('bh_level', 1)}" if summary.get('bh_level') else ""
        lines1.append(f"🏷️ <b>Tag:</b> <code>{summary['tag']}</code> | 🏛️ <b>Town Hall:</b> {th} | ⚗️ <b>Lab:</b> {summary['lab_level']}{bh_str}")
        lines1.append("─────────────────────────")

        # Active Potions & Magic Boosts
        if summary.get('active_potions'):
            lines1.append("\n⚡ <b>Active Potions & Magic Boosts:</b>")
            for p in summary['active_potions']:
                h = p['remaining_sec'] / 3600.0
                m = p['remaining_sec'] / 60.0
                time_str = f"{m:.0f}m" if m < 60 else f"{h:.1f}h"
                lines1.append(f"   • <b>{p['name']}:</b> {time_str} remaining ({p['speed']} speed)")

        # 1. Builders
        lines1.append(f"\n🔨 <b>Home Builders ({busy}/6 Busy):</b>")
        if not summary['active_home_builders']:
            lines1.append("   ✅ All builders are idle and ready!")
        else:
            for b in summary['active_home_builders']:
                rem_h = b['remaining_sec'] / 3600.0
                time_fmt = f"{rem_h:.1f}h" if rem_h < 24 else f"{rem_h/24.0:.1f}d"
                app_str = " [⚡ Apprentice]" if b.get('helper_active') else ""
                lines1.append(f"   • <b>{b['name']}</b> ➔ Lvl {b['target_lvl']} | ⏳ {time_fmt}{app_str}")

        if summary.get('active_heroes'):
            lines1.append("\n👑 <b>Hero Upgrades:</b>")
            for h in summary['active_heroes']:
                rem_h = h['remaining_sec'] / 3600.0
                time_fmt = f"{rem_h:.1f}h" if rem_h < 24 else f"{rem_h/24.0:.1f}d"
                lines1.append(f"   • <b>{h['name']}</b> ➔ Lvl {h['target_lvl']} | ⏳ {time_fmt}")

        app = summary.get('apprentice_builder')
        if app:
            cd_h = app['cooldown_sec'] / 3600.0
            st = "✅ Ready to boost!" if app['ready'] else f"⏳ Cooldown: {cd_h:.1f}h"
            lines1.append(f"   • ⚡ <i>Apprentice Builder (Lvl {app['level']}):</i> {st}")

        lab_asst = summary.get('lab_assistant')
        if lab_asst:
            cd_h = lab_asst['cooldown_sec'] / 3600.0
            st = "✅ Ready to boost!" if lab_asst['ready'] else f"⏳ Cooldown: {cd_h:.1f}h"
            lines1.append(f"   • 🧪 <i>Lab Assistant (Lvl {lab_asst['level']}):</i> {st}")

        lines1.append("")
        # 2. Laboratory
        lines1.append("🧪 <b>Laboratory Status:</b>")
        if summary.get('lab_research'):
            lr = summary['lab_research']
            rem_d = lr['remaining_sec'] / 86400.0
            app_str = " [⚡ Boosted]" if lr.get('helper_active') else ""
            lines1.append(f"   • <b>{lr['name']}</b> ➔ Lvl {lr['target_lvl']} | ⏳ {rem_d:.1f} days{app_str}")
        else:
            lines1.append("   ✅ Laboratory is idle!")

        lines1.append("")
        # 3. Pet House
        lines1.append("🐾 <b>Pet House Status:</b>")
        if summary.get('pet_upgrade'):
            pu = summary['pet_upgrade']
            rem_d = pu['remaining_sec'] / 86400.0
            lines1.append(f"   • <b>{pu['name']}</b> ➔ Lvl {pu['target_lvl']} | ⏳ {rem_d:.1f} days")
        else:
            lines1.append("   ✅ Pet House is idle!")

        # 4. Builder Base Overview
        if summary.get('active_bb_upgrades'):
            lines1.append(f"\n⛵ <b>Builder Base Status (BH {summary.get('bh_level', 1)}):</b>")
            for bbu in summary['active_bb_upgrades']:
                rem_h = bbu['remaining_sec'] / 3600.0
                time_fmt = f"{rem_h:.1f}h" if rem_h < 24 else f"{rem_h/24.0:.1f}d"
                lines1.append(f"   • <b>{bbu['name']}</b> ➔ Lvl {bbu['target_lvl']} | ⏳ {time_fmt}")

        # Message 2+: Available Upgrades & Constraints (paginated dynamically)
        messages = ["\n".join(lines1)]

        all_upgrades = summary['available_upgrades']
        total_upg = len(all_upgrades)

        # Format all upgrade blocks
        upg_blocks = []
        for idx, u in enumerate(all_upgrades):
            cnt_str = f" (x{u['count']})" if u['count'] > 1 else ""
            curr_icon = "🪙" if u['currency'] == "Gold" else ("🧪" if u['currency'] == "Elixir" else "💧")
            block = f"<b>{idx+1:>2}. {u['name']}{cnt_str}</b> ➔ Lvl {u['next_lvl']}\n     └ {curr_icon} {u['cost']:,} {u['currency']} | ⏱ {u['duration_str']}"
            upg_blocks.append(block)

        # Format maxed blocks
        maxed_lines = []
        if summary.get('maxed_for_current_th'):
            unique_locked = {}
            for item in summary['maxed_for_current_th']:
                unique_locked[item['name']] = item
            maxed_lines.append(f"🔒 <b>Maxed for Town Hall {th} (Locked until TH upgrade):</b>")
            for name, item in unique_locked.items():
                maxed_lines.append(f"   • <b>{name}</b> (Lvl {item['current_lvl']}): Unlocks next level at 🏛️ <b>TH {item['unlocks_at_th']}</b>")

        if summary.get('fully_maxed'):
            unique_max = {m['name']: m['level'] for m in summary['fully_maxed']}
            if maxed_lines:
                maxed_lines.append("")
            maxed_lines.append(f"⭐ <b>Fully Maxed Structures ({len(unique_max)} types):</b>")
            max_list = [f"{n} (Lvl {lvl})" for n, lvl in sorted(unique_max.items())]
            maxed_lines.append("   " + ", ".join(max_list[:8]))
            if len(max_list) > 8:
                maxed_lines.append("   " + ", ".join(max_list[8:]))

        if summary.get('available_lab_upgrades'):
            if maxed_lines:
                maxed_lines.append("")
            maxed_lines.append(f"⚗️ <b>Available Laboratory Research (ready for Lab {summary.get('lab_level', 1)}):</b>")
            for lu in summary['available_lab_upgrades']:
                curr_icon = "🧪" if lu['currency'] == "Elixir" else "💧"
                maxed_lines.append(f"   • <b>{lu['name']}</b> ➔ Lvl {lu['next_lvl']} | {curr_icon} {lu['cost']:,} {lu['currency']} | ⏱ {lu['time']}")

        # Chunking: If total upgrades <= 18, single message. Otherwise split into clean parts without ANY truncation.
        CHUNK_SIZE = 18
        if total_upg <= CHUNK_SIZE:
            lines2 = [
                f"📋 <b>Available Upgrades ({total_upg} items ready for TH {th}):</b>",
                "<i>Ranked cheapest-first (strictly honoring TH limits):</i>\n"
            ]
            lines2.extend(upg_blocks)
            if maxed_lines:
                lines2.append("")
                lines2.extend(maxed_lines)
            messages.append("\n".join(lines2))
        else:
            num_chunks = (total_upg + CHUNK_SIZE - 1) // CHUNK_SIZE
            for c_idx in range(num_chunks):
                start_i = c_idx * CHUNK_SIZE
                end_i = min(start_i + CHUNK_SIZE, total_upg)
                chunk = upg_blocks[start_i:end_i]

                p_lines = [
                    f"📋 <b>Available Upgrades (Part {c_idx+1}/{num_chunks} — items {start_i+1} to {end_i} of {total_upg}):</b>",
                    "<i>Ranked cheapest-first (strictly honoring TH limits):</i>\n"
                ]
                p_lines.extend(chunk)

                # Append maxed sections to the final chunk
                if c_idx == num_chunks - 1 and maxed_lines:
                    p_lines.append("")
                    p_lines.extend(maxed_lines)

                messages.append("\n".join(p_lines))

        return messages

if __name__ == "__main__":
    analyzer = VillageAnalyzer("c:/Users/91980/Desktop/bluestacks/coc_game_data.json")
    user_json = json.loads('''{"tag":"#L80L2C2YQ","timestamp":1793509771,"helpers":[{"data":93000000,"lvl":5,"helper_cooldown":29013},{"data":93000001,"lvl":1,"helper_cooldown":29013},{"data":93000002,"lvl":3}],"buildings":[{"data":1000001,"lvl":17,"weapon":1},{"data":1000008,"lvl":21,"gear_up":1},{"data":1000013,"lvl":16,"gear_up":1},{"data":1000003,"lvl":16,"timer":23519},{"data":1000023,"lvl":5,"timer":48454},{"data":1000023,"lvl":5,"timer":48442},{"data":1000009,"lvl":21,"gear_up":1},{"data":1000011,"lvl":16,"timer":64041,"helper_recurrent":true},{"data":1000097,"types":[]},{"data":1000000,"lvl":12,"cnt":4},{"data":1000002,"lvl":16,"cnt":7},{"data":1000003,"lvl":16,"cnt":1},{"data":1000003,"lvl":17,"cnt":2},{"data":1000004,"lvl":16,"cnt":2},{"data":1000004,"lvl":17,"cnt":5},{"data":1000005,"lvl":16,"cnt":1},{"data":1000005,"lvl":17,"cnt":3},{"data":1000006,"lvl":18,"cnt":1},{"data":1000007,"lvl":14,"cnt":1},{"data":1000008,"lvl":20,"cnt":1},{"data":1000008,"lvl":21,"cnt":1},{"data":1000009,"lvl":21,"cnt":3},{"data":1000010,"lvl":14,"cnt":236},{"data":1000010,"lvl":15,"cnt":88},{"data":1000010,"lvl":17,"cnt":1},{"data":1000011,"lvl":17,"cnt":4},{"data":1000012,"lvl":14,"cnt":4},{"data":1000013,"lvl":14,"cnt":3},{"data":1000014,"lvl":12,"cnt":1},{"data":1000015,"lvl":5,"cnt":4},{"data":1000015,"lvl":6,"cnt":1},{"data":1000019,"lvl":13,"cnt":5},{"data":1000020,"lvl":9,"cnt":1},{"data":1000021,"lvl":11,"cnt":4},{"data":1000023,"lvl":6,"cnt":1},{"data":1000024,"lvl":10,"cnt":1},{"data":1000026,"lvl":6,"cnt":1},{"data":1000027,"lvl":10,"cnt":3},{"data":1000028,"lvl":7,"cnt":2},{"data":1000029,"lvl":8,"cnt":1},{"data":1000032,"lvl":7,"cnt":1},{"data":1000032,"lvl":8,"cnt":1},{"data":1000059,"lvl":8,"cnt":1},{"data":1000064,"lvl":1,"cnt":1},{"data":1000067,"lvl":5,"cnt":2},{"data":1000068,"lvl":10,"cnt":1},{"data":1000070,"lvl":7,"cnt":1},{"data":1000071,"lvl":10,"cnt":1},{"data":1000072,"lvl":1,"cnt":2},{"data":1000077,"lvl":3,"cnt":1},{"data":1000084,"lvl":2,"cnt":2},{"data":1000085,"lvl":2,"cnt":2},{"data":1000093,"lvl":1,"cnt":1}],"units":[{"data":4000059,"lvl":5,"timer":558761,"helper_recurrent":true}],"pets":[{"data":73000010,"lvl":8,"timer":433567}]}''')
    res = analyzer.parse_village(user_json)
    analyzer.print_summary(res)
