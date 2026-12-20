import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from fresh_brain.config import FreshBrainConfig, ConfigStore, DumpingScheduleItem
from fresh_brain.os_clock import IndependentOSClock
from fresh_brain.raw_collector import parse_full_village_raw_data, RawVillageCollector
from fresh_brain.flow_map import AbilitiesFlowMap, FlowState, ABILITY_FILES
from fresh_brain.engine import FreshBrainEngine


def _make_sample_village_json(busy_buildings=5, lab_busy=True, pet_busy=True):
    """Creates a realistic Clash of Clans exported JSON payload."""
    buildings = [
        {"data": 1000001, "lvl": 16},                 # Town Hall 16
        {"data": 1000007, "lvl": 14},                 # Laboratory 14
        {"data": 1000068, "lvl": 10},                 # Pet House 10
        {"data": 1000015, "lvl": 6, "cnt": 5},        # 5 Builder's Huts
        {"data": 1000064, "lvl": 1, "cnt": 1},        # B.O.B's Hut (6th builder!)
        {"data": 1000010, "lvl": 15, "cnt": 100},     # 100 unmaxed walls
        {"data": 1000010, "lvl": 17, "cnt": 225},     # 225 maxed walls
    ]
    # Add busy buildings with real timers
    sample_ids = [1000008, 1000009, 1000011, 1000012, 1000013, 1000014]
    for i in range(busy_buildings):
        buildings.append({
            "data": sample_ids[i % len(sample_ids)],
            "lvl": 10,
            "timer": 3600 * (i + 1),  # 1h, 2h, 3h...
        })

    units = [
        {"data": 4000000, "lvl": 11, "timer": 7200 if lab_busy else 0},  # Barbarian
        {"data": 4000001, "lvl": 10, "timer": 0},                        # Archer (upgradable!)
    ]
    pets = [
        {"data": 73000000, "lvl": 9, "timer": 5400 if pet_busy else 0},  # L.A.S.S.I
        {"data": 73000001, "lvl": 5, "timer": 0},                        # Electro Owl (upgradable!)
    ]
    heroes = [
        {"data": 28000000, "lvl": 90, "timer": 0},  # Barbarian King
    ]

    return {
        "tag": "#SINGLE1",
        "buildings": buildings,
        "traps": [
            {"data": 12000000, "lvl": 11, "cnt": 6},  # Bomb
            {"data": 12000001, "lvl": 5, "cnt": 6},   # Spring Trap
        ],
        "equipment": [
            {"data": 90000000, "lvl": 18},            # Barbarian Puppet
        ],
        "helpers": [
            {"data": 93000000, "lvl": 8, "helper_cooldown": 0},  # Apprentice Builder
        ],
        "heroes": heroes,
        "units": units,
        "spells": [],
        "siege_machines": [],
        "pets": pets,
    }


class TestFreshBrain(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.store = ConfigStore(
            config_path=os.path.join(self.tmp_dir.name, "cfg.json"),
            state_path=os.path.join(self.tmp_dir.name, "state.json"),
        )
        self.fake_now = datetime(2026, 11, 18, 21, 0, 0)  # Wed 21:00:00

    def tearDown(self):
        self.tmp_dir.cleanup()

    def _clock_now(self):
        return self.fake_now

    def test_all_registered_abilities_exist_on_disk(self):
        """Verifies every single ability mapped in ABILITY_FILES exists in sequences/abilities/."""
        fm = AbilitiesFlowMap(sequences_dir="sequences", live_mode=False)
        audit = fm.audit_abilities()
        self.assertEqual(len(audit), len(ABILITY_FILES))
        for item in audit:
            self.assertTrue(item["exists"], f"Missing ability on disk: {item['filename']}")

    def test_parse_full_village_raw_data(self):
        """Verifies deep parser extracts builders (with B.O.B), upgrading buildings, troops, pets, walls."""
        raw = _make_sample_village_json(busy_buildings=4, lab_busy=True, pet_busy=False)
        snap = parse_full_village_raw_data(raw, captured_at=self.fake_now)

        self.assertEqual(snap["tag"], "#SINGLE1")
        self.assertEqual(snap["th_level"], 16)
        self.assertEqual(snap["total_builders"], 6)
        self.assertEqual(snap["busy_builders"], 4)
        self.assertEqual(snap["free_builders"], 2)
        self.assertEqual(len(snap["upgrading_buildings"]), 4)
        self.assertFalse(snap["lab_idle"])
        self.assertTrue(snap["pet_idle"])
        self.assertEqual(len(snap["troops"]), 2)
        self.assertEqual(len(snap["pets"]), 2)
        self.assertGreater(len(snap["defenses"]), 0)
        self.assertGreater(len(snap["buildings_other"]), 0)
        self.assertEqual(len(snap["traps"]), 2)
        self.assertEqual(len(snap["equipment"]), 1)
        self.assertEqual(len(snap["misc"]), 1)
        self.assertEqual(snap["walls"]["total"], 325)
        self.assertGreater(snap["walls"]["unmaxed"], 0)

    def test_independent_os_clock_wall_time_and_sleep_jump(self):
        """Verifies IndependentOSClock uses live computer OS time (not start-relative) even across jumps."""
        clock = IndependentOSClock(
            time_provider=self._clock_now,
            completion_buffer_sec=15,
            ping_interval_minutes=120,
        )
        snap = parse_full_village_raw_data(_make_sample_village_json(busy_buildings=1), captured_at=self.fake_now)
        clock.sync_from_village_snapshot(snap)

        # Builder finishes at 21:00 + 3600s = 22:00:00, ping due at 22:00:15
        self.assertEqual(clock.evaluate_due_pings(mark_pinged=True), [])

        # Jump OS clock forward to 22:00:10 (still 5s before completion buffer)
        self.fake_now = datetime(2026, 11, 18, 22, 0, 10)
        self.assertEqual(clock.evaluate_due_pings(mark_pinged=True), [])

        # Jump OS clock forward to 22:00:20 (past completion + 15s buffer!)
        self.fake_now = datetime(2026, 11, 18, 22, 0, 20)
        due = clock.evaluate_due_pings(mark_pinged=True)
        types = [d["type"] for d in due]
        self.assertIn("BUILDER_COMPLETE", types)

        # Persisted timers survive restart & immediately fire if OS clock passed them offline
        exported = clock.export_timers()
        clock2 = IndependentOSClock(time_provider=self._clock_now, completion_buffer_sec=15, ping_interval_minutes=120)
        clock2.load_persisted_timers(exported["timers"], exported["last_scan_iso"])
        # Move past Lab completion (2 hours -> 23:00:00) AND 120m periodic OS ping
        self.fake_now = datetime(2026, 11, 18, 23, 5, 0)
        due2 = clock2.evaluate_due_pings(mark_pinged=True)
        types2 = [d["type"] for d in due2]
        self.assertIn("LAB_COMPLETE", types2)
        self.assertIn("PERIODIC_OS_PING", types2)

    def test_os_clock_overnight_dumping_schedule(self):
        """Verifies both same-day and overnight (22:30 -> 01:30) dumping schedule matching."""
        clock = IndependentOSClock(time_provider=self._clock_now)
        sched = DumpingScheduleItem(label="Overnight Dump", start="22:30", end="01:30", days=["Wed"])
        clock.set_schedules([sched])

        # Wed 22:00 -> outside
        in_w, _ = clock.is_in_dumping_schedule(datetime(2026, 11, 18, 22, 0, 0))
        self.assertFalse(in_w)
        # Wed 22:45 -> inside
        in_w, item = clock.is_in_dumping_schedule(datetime(2026, 11, 18, 22, 45, 0))
        self.assertTrue(in_w)
        self.assertEqual(item.label, "Overnight Dump")
        # Thu 01:15 (overnight continuation from Wed!) -> inside
        in_w, _ = clock.is_in_dumping_schedule(datetime(2026, 11, 19, 1, 15, 0))
        self.assertTrue(in_w)
        # Thu 01:45 -> outside
        in_w, _ = clock.is_in_dumping_schedule(datetime(2026, 11, 19, 1, 45, 0))
        self.assertFalse(in_w)

    def _build_mock_engine(self, village_provider):
        fm = AbilitiesFlowMap(sequences_dir="sequences", live_mode=False)
        executed = []

        def fake_run_ability(aid):
            executed.append(aid)
            return True, f"Simulated {aid}"

        fm.run_ability = fake_run_ability

        collector = RawVillageCollector(
            flow_map=fm,
            live_mode=False,
            clipboard_reader=lambda: json.dumps(village_provider()),
        )
        engine = FreshBrainEngine(
            config_store=self.store,
            flow_map=fm,
            collector=collector,
            time_provider=self._clock_now,
            live_mode=False,
        )
        return engine, executed

    def test_keep_free_builder_toggle_on_vs_off(self):
        """
        Verifies:
        - Keep 1 Free Builder ON + 5/6 busy (1 free) -> leaves 1 builder IDLE, does NOT upgrade, refills resources -> IDLE
        - Keep 1 Free Builder OFF + 5/6 busy (1 free) -> upgrades 6th builder, refills resources after upgrade!
        """
        state = {"busy": 5}

        def provider():
            return _make_sample_village_json(busy_buildings=state["busy"], lab_busy=True, pet_busy=True)

        engine, executed = self._build_mock_engine(provider)

        # Case A: Keep 1 Free Builder = ON -> 1 free builder must remain NOT WORKING!
        engine.set_keep_free_builder(True)
        outcome1 = engine.run_single_cycle()
        self.assertNotIn("upgrade_building", executed)
        # Before leaving/idling, must run no-dump full capacity refill!
        self.assertEqual(outcome1, "refilled_before_idle")
        self.assertIn("refill_resources", executed)

        # Next cycle -> storages already full, enters IDLE_OS_CLOCK_WAIT cleanly
        executed.clear()
        outcome2 = engine.run_single_cycle()
        self.assertEqual(outcome2, "idle_os_clock_wait")
        self.assertEqual(engine.current_state, FlowState.IDLE_OS_CLOCK_WAIT)

        # Case B: Turn Keep 1 Free Builder = OFF -> all 6 builders work 24/7!
        executed.clear()
        orig_run = engine.flow_map.run_ability

        def run_with_progression(aid):
            res = orig_run(aid)
            if aid == "upgrade_building":
                state["busy"] = 6  # Simulate 6th builder now working!
            return res

        engine.flow_map.run_ability = run_with_progression
        engine.set_keep_free_builder(False)

        outcome3 = engine.run_single_cycle()
        self.assertEqual(outcome3, "upgraded_building")
        self.assertIn("upgrade_building", executed)
        # Must immediately refill resources (no dumping) AFTER the upgrade!
        self.assertIn("refill_resources", executed)
        self.assertTrue(engine.resources_confirmed_full)

    def test_dumping_farming_on_demand_toggle_and_schedule(self):
        """Verifies all 3 dumping farming triggers: On-Demand, Toggle, and OS Clock Schedule."""
        engine, executed = self._build_mock_engine(
            lambda: _make_sample_village_json(busy_buildings=6, lab_busy=True, pet_busy=True)
        )

        # 1. On-Demand Dumping Farming -> runs dumping_farming AND refills storages after!
        engine.trigger_dumping_farming_now()
        out = engine.run_single_cycle()
        self.assertEqual(out, "on_demand_dumping")
        self.assertEqual(executed[0], "dumping_farming")
        self.assertIn("refill_resources", executed)

        # 2. Continuous Toggle ON -> runs dumping_farming automatically
        executed.clear()
        engine.set_dumping_farming_toggle(True)
        out2 = engine.run_single_cycle()
        self.assertEqual(out2, "dumping_farming")
        self.assertIn("dumping_farming", executed)

        # Turn toggle OFF -> must refill storages before idling!
        executed.clear()
        engine.set_dumping_farming_toggle(False)
        out3 = engine.run_single_cycle()
        self.assertEqual(out3, "refilled_before_idle")
        self.assertIn("refill_resources", executed)

        # 3. OS Clock Schedule -> inactive at 21:00, active at 22:15, refills after 23:30!
        engine.add_dumping_schedule(start="22:00", end="23:30", label="Night Walls")
        executed.clear()
        self.fake_now = datetime(2026, 11, 18, 21, 30, 0)
        self.assertEqual(engine.run_single_cycle(), "idle_os_clock_wait")
        self.assertNotIn("dumping_farming", executed)

        executed.clear()
        self.fake_now = datetime(2026, 11, 18, 22, 15, 0)
        self.assertEqual(engine.run_single_cycle(), "dumping_farming")
        self.assertIn("dumping_farming", executed)

        # After schedule ends at 23:40 -> refills storages to 100% full!
        executed.clear()
        self.fake_now = datetime(2026, 11, 18, 23, 40, 0)
        self.assertEqual(engine.run_single_cycle(), "refilled_before_idle")
        self.assertIn("refill_resources", executed)

    def test_recovery_ability_triggered_on_double_scan_failure(self):
        """Verifies Flow Map routes to recovery_reload ('error game exite and reload.json') on scan failures."""
        calls = {"n": 0}

        def flaky_clipboard():
            calls["n"] += 1
            if calls["n"] <= 2:
                return ""  # Fail first 2 reads
            return json.dumps(_make_sample_village_json(busy_buildings=6, lab_busy=True, pet_busy=True))

        fm = AbilitiesFlowMap(sequences_dir="sequences", live_mode=False)
        executed = []
        fm.run_ability = lambda aid: (executed.append(aid) or (True, "ok"))

        collector = RawVillageCollector(flow_map=fm, live_mode=False, clipboard_reader=flaky_clipboard)
        engine = FreshBrainEngine(
            config_store=self.store,
            flow_map=fm,
            collector=collector,
            time_provider=self._clock_now,
            live_mode=False,
        )

        out = engine.run_single_cycle()
        self.assertIn("recovery_reload", executed)
        self.assertEqual(out, "refilled_before_idle")

    def test_start_in_middle_with_busy_builders_triggers_refill_before_idle(self):
        """Verifies starting 24/7 in middle (6/6 busy, lab busy, pets busy) triggers refill if storages not full."""
        fm = AbilitiesFlowMap(sequences_dir="sequences", live_mode=False)
        executed = []
        fm.run_ability = lambda aid: (executed.append(aid) or (True, "ok"))

        # Village with 6/6 builders busy, lab busy, pets busy
        raw = _make_sample_village_json(busy_buildings=6, lab_busy=True, pet_busy=True)
        collector = RawVillageCollector(flow_map=fm, live_mode=False, clipboard_reader=lambda: json.dumps(raw))
        engine = FreshBrainEngine(
            config_store=self.store,
            flow_map=fm,
            collector=collector,
            time_provider=self._clock_now,
            live_mode=False,
        )
        self.assertFalse(engine.resources_confirmed_full)

        # Cycle 1: Started in the middle -> All busy -> MUST trigger REFILL 100% (NO DUMPING)!
        out1 = engine.run_single_cycle()
        self.assertEqual(out1, "refilled_before_idle")
        self.assertIn("refill_resources", executed)
        self.assertTrue(engine.resources_confirmed_full)

        # Cycle 2: Storages confirmed full -> enters OS Clock Idle wait
        executed.clear()
        out2 = engine.run_single_cycle()
        self.assertEqual(out2, "idle_os_clock_wait")
        self.assertEqual(engine.current_state, FlowState.IDLE_OS_CLOCK_WAIT)
        self.assertNotIn("refill_resources", executed)

    def test_engine_start_resets_resources_confirmed_full(self):
        """Verifies starting engine resets resources_confirmed_full so starting in middle guarantees refill check."""
        fm = AbilitiesFlowMap(sequences_dir="sequences", live_mode=False)
        engine = FreshBrainEngine(
            config_store=self.store,
            flow_map=fm,
            collector=RawVillageCollector(flow_map=fm, live_mode=False, clipboard_reader=lambda: "{}"),
            time_provider=self._clock_now,
            live_mode=False,
        )
        engine.resources_confirmed_full = True
        engine._main_loop = lambda: None
        engine.start()
        try:
            self.assertFalse(engine.resources_confirmed_full)
        finally:
            engine.stop()

    def test_healer_max_level_at_th17_lab15_is_10_and_marked_maxed(self):
        """Verifies Healer level 10 at Lab 15 / TH17 is recognized as MAXED and not upgradable."""
        from fresh_brain.raw_collector import _load_game_db, _max_lvl_for_hall
        db = _load_game_db("coc_game_data.json")
        healer = db.get("by_name", {}).get("healer")
        self.assertIsNotNone(healer)

        # For Lab 15 (TH17 max lab): max level for Healer is 10!
        max_15 = _max_lvl_for_hall(healer, 15)
        self.assertEqual(max_15, 10, "Healer max level at Lab 15 must be exactly 10!")

        # For Lab 16: max level for Healer remains 10 (absolute game cap)!
        max_16 = _max_lvl_for_hall(healer, 16)
        self.assertEqual(max_16, 10, "Healer absolute max level is 10!")

        # Test snapshot parsing with Healer at lvl 10 and Lab 15
        raw = _make_sample_village_json(busy_buildings=6)
        raw["buildings"][1]["lvl"] = 15  # Lab 15
        raw["units"].append({"data": 4000007, "lvl": 10, "timer": 0})  # Healer lvl 10
        snap = parse_full_village_raw_data(raw, captured_at=self.fake_now)

        healer_snap = next(t for t in snap["troops"] if t["name"] == "Healer")
        self.assertEqual(healer_snap["lvl"], 10)
        self.assertEqual(healer_snap["max_for_lab"], 10)
        self.assertFalse(healer_snap["upgrading"])
        # In UI logic, lvl >= max_for_lab means ✅ Maxed!
        self.assertGreaterEqual(healer_snap["lvl"], healer_snap["max_for_lab"])

    def test_on_demand_refill_in_idle_clears_flag_and_executes(self):
        """Verifies trigger_refill_resources_now() clears confirmed full flag and queues refill."""
        fm = AbilitiesFlowMap(sequences_dir="sequences", live_mode=False)
        executed = []
        fm.run_ability = lambda aid: (executed.append(aid) or (True, "ok"))

        raw = _make_sample_village_json(busy_buildings=6, lab_busy=True, pet_busy=True)
        collector = RawVillageCollector(flow_map=fm, live_mode=False, clipboard_reader=lambda: json.dumps(raw))
        engine = FreshBrainEngine(
            config_store=self.store,
            flow_map=fm,
            collector=collector,
            time_provider=self._clock_now,
            live_mode=False,
        )
        engine._running = True  # Running 24/7 engine loop
        engine.resources_confirmed_full = True  # Was previously full

        # User clicks Refill Storages (No Dump) while in idle
        engine.trigger_refill_resources_now()
        self.assertFalse(engine.resources_confirmed_full)

        out = engine.run_single_cycle()
        self.assertIn(out, ("refilled_before_idle", "on_demand_refill"))
        self.assertIn("refill_resources", executed)
        self.assertTrue(engine.resources_confirmed_full)

    def test_fresh_brain_ui_smoke(self):
        """Verifies FreshBrainUI initializes cleanly with all 7 tabs (incl. Brain Sequencer & Builder), Flow Map canvas, and OS clock."""
        from fresh_brain.ui import FreshBrainUI
        engine = FreshBrainEngine(config_store=self.store, time_provider=self._clock_now, live_mode=False)
        ui = FreshBrainUI(engine=engine)
        try:
            ui.root.update_idletasks()
            self.assertEqual(ui.notebook.index("end"), 7)
            self.assertEqual(ui.raw_sub_nb.index("end"), 5)
            snap = parse_full_village_raw_data(_make_sample_village_json(busy_buildings=2), captured_at=self.fake_now)
            ui._render_raw_inspector(snap)
            self.assertGreater(len(ui.tree_buildings.get_children()), 0)
            self.assertGreater(len(ui.tree_misc.get_children()), 0)
            self.assertGreater(len(ui._flow_node_items), 0)
            self.assertGreater(len(ui._coc_catalog["buildings"]), 0)
            self.assertGreater(len(ui._coc_catalog["troops"]), 0)
        finally:
            ui.root.destroy()

    def test_maxed_and_completed_priorities_automatically_removed(self):
        """
        Verifies that buildings, defenses, traps, troops, spells, and heroes that are
        already MAXED for the current Town Hall / Lab level (or have completed their target)
        are AUTOMATICALLY removed from the priority list so they never block or fail upgrades.
        """
        from brain.priority_manager import PriorityManager
        pm = PriorityManager()

        # Build sample raw village snapshot with TH17, Lab 15, Healer Lvl 10 (max for Lab 15),
        # Laboratory Lvl 15 (max for TH17), Invisibility Spell Lvl 4 (max for Lab 15),
        # Minion Lvl 4 (max for Lab 15 is 13), Archer Queen Lvl 65 (max for TH17 is 100).
        snap = parse_full_village_raw_data({
            "tag": "#L80L2C2YQ",
            "buildings": [
                {"data": 1000001, "lvl": 17},  # TH17
                {"data": 1000007, "lvl": 15},  # Laboratory Lvl 15 (Max for TH17 is 15)
                {"data": 1000015, "lvl": 7, "cnt": 5},
                {"data": 1000064, "lvl": 1, "cnt": 1},
            ],
            "units": [
                {"data": 4000007, "lvl": 10},  # Healer Lvl 10 (Max for Lab 15 is 10)
                {"data": 4000010, "lvl": 4},   # Minion Lvl 4 (Upgradable to 13)
            ],
            "spells": [
                {"data": 26000035, "lvl": 4},  # Invisibility Spell Lvl 4 (Max for Lab 15 is 4)
            ],
            "heroes": [
                {"data": 28000001, "lvl": 65, "timer": 88872},  # AQ Lvl 65 -> 66 (Max for TH17 is 100)
            ],
        }, captured_at=self.fake_now)

        # Set up items in Slot 1
        pm.data.setdefault("accounts", {}).setdefault("1", {"buildings": [], "troops": [], "pets": []})
        pm.data["accounts"]["1"]["buildings"] = [
            {"name": "Archer Queen", "target_level": 70, "status": "pending"},
            {"name": "Laboratory", "target_level": 16, "status": "pending"},  # Already maxed!
        ]
        pm.data["accounts"]["1"]["troops"] = [
            {"name": "Minion", "target_level": 8, "status": "pending"},
            {"name": "Healer", "target_level": 11, "status": "pending"},  # Already maxed!
            {"name": "Invisibility Spell", "target_level": 5, "status": "pending"},  # Already maxed!
        ]
        pm.save()

        # Run clean_maxed_priorities
        removed = pm.clean_maxed_priorities("1", snap)
        self.assertTrue(any("Laboratory" in r and "MAXED" in r for r in removed))
        self.assertTrue(any("Healer" in r and "MAXED" in r for r in removed))
        self.assertTrue(any("Invisibility Spell" in r and "MAXED" in r for r in removed))

        # Check remaining queues in Slot 1
        b_q = pm.get_account_queue("1", "buildings")
        t_q = pm.get_account_queue("1", "troops")

        # Maxed items must be completely removed from the priority list
        self.assertEqual([x["name"] for x in b_q], ["Archer Queen"])
        self.assertEqual([x["name"] for x in t_q], ["Minion"])

        # Also verify that when an upgrade capability runs, Minion is selected first
        target_troop = pm.get_next_priority_target("1", "troops", fallback_to_brain=True, raw_data=snap)
        self.assertEqual(target_troop["name"], "Minion")
        self.assertEqual(target_troop["target_level"], 8)

    def test_direct_add_from_raw_inspector_to_priority_list(self):
        """
        Verifies that clicking or selecting any building, defense, trap, troop, spell,
        hero, or pet directly from the Village Raw Data Inspector automatically adds
        it into the priority list up to its max allowed level for the current TH/Lab/PH.
        """
        from unittest.mock import patch
        from fresh_brain.ui import FreshBrainUI

        engine = FreshBrainEngine(config_store=self.store, time_provider=self._clock_now, live_mode=False)
        ui = FreshBrainUI(engine=engine)
        try:
            sample_data = {
                "tag": "#L80L2C2YQ",
                "buildings": [
                    {"data": 1000001, "lvl": 17},
                    {"data": 1000007, "lvl": 15},
                    {"data": 1000068, "lvl": 11},
                    {"data": 1000021, "lvl": 11, "cnt": 1},  # X-Bow Lvl 11 (Max 12)
                ],
                "traps": [
                    {"data": 12000002, "lvl": 9, "cnt": 1},  # Air Bomb Lvl 9 (Max 12)
                ],
                "units": [
                    {"data": 4000010, "lvl": 4},   # Minion Lvl 4 (Max for Lab 15 is 13)
                    {"data": 4000007, "lvl": 10},  # Healer Lvl 10 (Max for Lab 15 is 10 - already maxed!)
                ],
                "heroes": [
                    {"data": 28000001, "lvl": 65, "timer": 88872},  # Archer Queen (Max for TH17 is 100)
                ],
                "pets": [
                    {"data": 73000011, "lvl": 5},  # Angry Jelly Lvl 5 (Max for Pet House 11 is 10)
                ],
            }
            snap = parse_full_village_raw_data(sample_data, captured_at=self.fake_now)
            ui._render_raw_inspector(snap)

            with patch("tkinter.messagebox.showinfo"), patch("tkinter.messagebox.showwarning"):
                # 1. Add Archer Queen from Heroes & Pets (Target: 100)
                for item_id in ui.tree_heroes.get_children():
                    val = ui.tree_heroes.item(item_id, "values")
                    if val[1] == "Archer Queen":
                        ui.tree_heroes.selection_set(item_id)
                        ui._add_raw_item_to_priority("heroes_pets", ui.tree_heroes, ask_custom_lvl=False)
                        break

                # 2. Add Angry Jelly from Heroes & Pets (Target: 10)
                for item_id in ui.tree_heroes.get_children():
                    val = ui.tree_heroes.item(item_id, "values")
                    if val[1] == "Angry Jelly":
                        ui.tree_heroes.selection_set(item_id)
                        ui._add_raw_item_to_priority("heroes_pets", ui.tree_heroes, ask_custom_lvl=False)
                        break

                # 3. Add Minion from Troops (Target: 13)
                for item_id in ui.tree_troops.get_children():
                    val = ui.tree_troops.item(item_id, "values")
                    if val[1] == "Minion":
                        ui.tree_troops.selection_set(item_id)
                        ui._add_raw_item_to_priority("troops", ui.tree_troops, ask_custom_lvl=False)
                        break

                # 4. Add X-Bow from Buildings (Target: 12)
                for item_id in ui.tree_buildings.get_children():
                    val = ui.tree_buildings.item(item_id, "values")
                    if val[1] == "X-Bow":
                        ui.tree_buildings.selection_set(item_id)
                        ui._add_raw_item_to_priority("buildings", ui.tree_buildings, ask_custom_lvl=False)
                        break

                # 5. Try adding Healer (already maxed)
                for item_id in ui.tree_troops.get_children():
                    val = ui.tree_troops.item(item_id, "values")
                    if val[1] == "Healer":
                        ui.tree_troops.selection_set(item_id)
                        ui._add_raw_item_to_priority("troops", ui.tree_troops, ask_custom_lvl=False)
                        break

            # Verify queues
            b_q = ui.priority_mgr.get_account_queue("1", "buildings")
            t_q = ui.priority_mgr.get_account_queue("1", "troops")
            p_q = ui.priority_mgr.get_account_queue("1", "pets")

            # Archer Queen and X-Bow are in buildings queue up to max
            self.assertTrue(any(x["name"] == "Archer Queen" and x["target_level"] == 100 for x in b_q))
            self.assertTrue(any(x["name"] == "X-Bow" and x["target_level"] == 12 for x in b_q))

            # Minion is in troops queue up to max (13)
            self.assertTrue(any(x["name"] == "Minion" and x["target_level"] == 13 for x in t_q))

            # Healer was already maxed and was NOT added to troops queue
            self.assertFalse(any(x["name"] == "Healer" for x in t_q))

            # Angry Jelly is in pets queue up to max (10)
            self.assertTrue(any(x["name"] == "Angry Jelly" and x["target_level"] == 10 for x in p_q))
        finally:
            ui.root.destroy()

    def test_one_builder_per_building_no_stacking_and_reselection(self):
        """
        Comprehensive Verification of the One-Builder-Per-Building & No Stacking Rule:
        1. When a building/hero is actively upgrading (e.g. Archer Queen 65->66 with target 70),
           a free builder MUST NOT stack an upgrade on her or throw an error.
        2. The free builder must instead pick the next available non-busy target (e.g. Cannon Lvl 20->21).
        3. Multi-copy defenses with mixed levels (1 Cannon at Lvl 21 maxed, 1 Cannon at Lvl 20 unmaxed)
           must NOT be prematurely marked completed; the Lvl 20 copy is selected!
        4. When Archer Queen finishes her upgrade on the Independent OS Clock (65->66 done),
           she is automatically re-selected for the next level (66->67) until target 70 is reached!
        5. When Lab or Pet House facility is busy, queued items are not dispatched.
        """
        from brain.priority_manager import PriorityManager
        import copy

        snap = parse_full_village_raw_data({
            "tag": "#L80L2C2YQ",
            "buildings": [
                {"data": 1000001, "lvl": 17},          # TH17
                {"data": 1000007, "lvl": 15},          # Lab 15
                {"data": 1000068, "lvl": 11},          # Pet House 11
                {"data": 1000015, "lvl": 7, "cnt": 5}, # 5 Builder's Huts
                {"data": 1000064, "lvl": 1, "cnt": 1}, # B.O.B's Hut
                {"data": 1000008, "lvl": 21, "cnt": 1},# Cannon Lvl 21 (Maxed)
                {"data": 1000008, "lvl": 20, "cnt": 1},# Cannon Lvl 20 (Unmaxed, Idle!)
                {"data": 1000013, "lvl": 16, "timer": 5000}, # Mortar 1 upgrading
                {"data": 1000013, "lvl": 14, "cnt": 3},      # Mortar 3 idle!
            ],
            "heroes": [
                {"data": 28000001, "lvl": 65, "timer": 80000}, # Archer Queen upgrading 65->66!
                {"data": 28000000, "lvl": 42, "timer": 0},     # Barbarian King idle
            ],
            "units": [
                {"data": 4000000, "lvl": 6, "timer": 30000},  # Barbarian researching in Lab!
                {"data": 4000010, "lvl": 4, "timer": 0},      # Minion idle
            ],
            "pets": [
                {"data": 73000016, "lvl": 1, "timer": 90000}, # Sneezy upgrading in Pet House!
                {"data": 73000010, "lvl": 10, "timer": 0},    # Spirit Fox (Maxed)
            ]
        }, captured_at=self.fake_now)

        pm = PriorityManager(priority_file=os.path.join(self.tmp_dir.name, "test_stacking_pri.json"))
        pm.data.setdefault("accounts", {}).setdefault("1", {"buildings": [], "troops": [], "pets": []})

        # 1. Test status inspection for busy vs ready items
        aq_stat = pm.get_item_rd_status("Archer Queen", "buildings", snap)
        self.assertTrue(aq_stat["is_upgrading"])
        self.assertTrue(aq_stat["all_copies_busy"])
        self.assertFalse(aq_stat["can_start_upgrade_now"])
        self.assertEqual(aq_stat["current_lvl"], 65)

        # Multi-copy Cannon: 1 maxed (21), 1 unmaxed (20)
        cannon_stat = pm.get_item_rd_status("Cannon", "buildings", snap)
        self.assertFalse(cannon_stat["is_maxed"])
        self.assertFalse(cannon_stat["all_copies_busy"])
        self.assertTrue(cannon_stat["can_start_upgrade_now"])
        self.assertEqual(cannon_stat["current_lvl"], 20)
        self.assertEqual(cannon_stat["highest_lvl"], 21)

        # Lab & Pet House Facility Locking
        minion_stat = pm.get_item_rd_status("Minion", "troops", snap)
        self.assertFalse(minion_stat["can_start_upgrade_now"])
        self.assertTrue(minion_stat["all_copies_busy"])

        spirit_fox_stat = pm.get_item_rd_status("Spirit Fox", "pets", snap)
        self.assertTrue(spirit_fox_stat["is_maxed"])

        # 2. Add Archer Queen (target 70) and Cannon (target 21) to queue
        pm.data["accounts"]["1"]["buildings"] = [
            {"name": "Archer Queen", "target_level": 70, "status": "pending"},
            {"name": "Cannon", "target_level": 21, "status": "pending"},
        ]
        pm.save()

        # Free builder evaluates queue: AQ is busy upgrading -> bot skips AQ and selects Cannon!
        target1 = pm.get_next_priority_target("1", "buildings", fallback_to_brain=False, raw_data=snap)
        self.assertIsNotNone(target1)
        self.assertEqual(target1["name"], "Cannon")
        self.assertEqual(target1["current_level"], 20)
        self.assertEqual(target1["target_level"], 21)

        # 3. Simulate Archer Queen's upgrade finishing on the Independent OS Clock
        snap_finished = copy.deepcopy(snap)
        for h in snap_finished["heroes"]:
            if h["name"] == "Archer Queen":
                h["lvl"] = 66
                h["upgrading"] = False
                h["remaining_sec"] = 0
        snap_finished["upgrading_heroes"] = []

        aq_finished_stat = pm.get_item_rd_status("Archer Queen", "buildings", snap_finished)
        self.assertFalse(aq_finished_stat["is_upgrading"])
        self.assertFalse(aq_finished_stat["all_copies_busy"])
        self.assertTrue(aq_finished_stat["can_start_upgrade_now"])
        self.assertEqual(aq_finished_stat["current_lvl"], 66)

        # 4. Immediate Re-selection: Once finished, AQ is immediately chosen again to upgrade to 67!
        target2 = pm.get_next_priority_target("1", "buildings", fallback_to_brain=False, raw_data=snap_finished)
        self.assertIsNotNone(target2)
        self.assertEqual(target2["name"], "Archer Queen")
        self.assertEqual(target2["current_level"], 66)
        self.assertEqual(target2["target_level"], 70)

    def test_custom_ability_sequence_mapping_and_execution(self):
        """Verifies custom ability sequence mapping overrides defaults and executes cleanly."""
        fm = AbilitiesFlowMap(sequences_dir="sequences", live_mode=False)

        # Default paths
        self.assertEqual(
            fm.get_ability_relpath("refill_resources"),
            "abilities/home village farming without dumping fix full capacity resources.json"
        )

        # Remap to another sequence
        fm.set_custom_mapping("refill_resources", "FAST FARMING.json")
        self.assertEqual(fm.get_ability_relpath("refill_resources"), "FAST FARMING.json")

        # Verify audit report reflects custom status
        report = {item["id"]: item for item in fm.audit_abilities()}
        self.assertTrue(report["refill_resources"]["is_custom"])
        self.assertEqual(report["refill_resources"]["relpath"], "FAST FARMING.json")
        self.assertFalse(report["upgrade_building"]["is_custom"])

        # Execute remapped ability
        executed_cmds = []
        fm.seq_runner.execute_sequence = lambda cmd: (
            executed_cmds.append(cmd.payload["sequence_name"]) or
            type("Event", (), {"success": True, "error": None})()
        )
        ok, msg = fm.run_ability("refill_resources")
        self.assertTrue(ok)
        self.assertEqual(executed_cmds, ["FAST FARMING.json"])

        # Reset back to default
        fm.set_custom_mapping("refill_resources", None)
        self.assertEqual(
            fm.get_ability_relpath("refill_resources"),
            "abilities/home village farming without dumping fix full capacity resources.json"
        )

    def test_custom_ability_sequence_engine_api(self):
        """Verifies engine API for setting, persisting, and resetting custom ability sequences."""
        engine = FreshBrainEngine(
            config_store=self.store,
            time_provider=self._clock_now,
            live_mode=False,
        )

        # 1. Available files discovery
        files = engine.get_available_sequence_files()
        self.assertIsInstance(files, list)
        self.assertGreater(len(files), 0)

        # 2. Set ability sequence via engine
        engine.set_ability_sequence("upgrade_building", "building.json")
        self.assertEqual(engine.config.get_ability_sequence("upgrade_building"), "building.json")
        self.assertEqual(engine.flow_map.get_ability_relpath("upgrade_building"), "building.json")

        # Check persisted config on disk
        loaded_cfg = self.store.load_config()
        self.assertEqual(loaded_cfg.get_ability_sequence("upgrade_building"), "building.json")

        # 3. Reset single ability
        engine.reset_ability_sequence("upgrade_building")
        self.assertIsNone(engine.config.get_ability_sequence("upgrade_building"))
        self.assertEqual(
            engine.flow_map.get_ability_relpath("upgrade_building"),
            "abilities/priority building upgrades home village.json"
        )

        # 4. Reset all abilities
        engine.set_ability_sequence("upgrade_troop", "custom_troop.json")
        engine.set_ability_sequence("wall_dump_only", "custom_wall.json")
        self.assertEqual(len(engine.config.ability_sequences), 2)
        engine.reset_all_ability_sequences()
        self.assertEqual(len(engine.config.ability_sequences), 0)
        self.assertEqual(len(engine.flow_map.custom_mappings), 0)

    def test_ui_tab_abilities_config_initialization(self):
        """Verifies UI builds the dedicated Ability Sequences Selector tab cleanly."""
        engine = FreshBrainEngine(
            config_store=self.store,
            time_provider=self._clock_now,
            live_mode=False,
        )
        from fresh_brain.ui import FreshBrainUI
        ui = FreshBrainUI(engine=engine)
        try:
            # Check tab exists
            tab_texts = [ui.notebook.tab(i, "text") for i in range(ui.notebook.index("end"))]
            self.assertIn("⚙️ Choose Ability Sequences", tab_texts)

            # Check all 10 abilities have comboboxes and variables created
            self.assertEqual(len(ui._ability_combos), 10)
            self.assertEqual(len(ui._ability_combo_vars), 10)
            self.assertEqual(len(ui._ability_status_labels), 10)
            self.assertIn("refill_resources", ui._ability_combos)
            self.assertIn("upgrade_building", ui._ability_combos)
        finally:
            ui.root.destroy()

    def test_brain_sequencer_lifecycle_and_crud(self):
        """Verifies BrainSequencer step CRUD, moving up/down, duplicating, and persistence."""
        from fresh_brain.brain_sequencer import BrainSequencer, BrainStep

        seq_file = os.path.join(self.tmp_dir.name, "custom_brain.json")
        bs = BrainSequencer(sequence_file=seq_file)

        # 1. Defaults
        self.assertEqual(len(bs.steps), 8)
        self.assertEqual(bs.steps[0].target, "collect_raw_data")

        # 2. Add step
        new_step_data = {
            "name": "Custom Test Step",
            "enabled": True,
            "step_type": "LOG_MESSAGE",
            "target": "Hello World from Custom Sequencer",
            "comment": "Testing step addition",
        }
        added = bs.add_step(new_step_data)
        self.assertEqual(len(bs.steps), 9)
        self.assertEqual(added.id, 9)
        self.assertEqual(added.name, "Custom Test Step")

        # 3. Duplicate step
        cloned = bs.duplicate_step(added.id)
        self.assertIsNotNone(cloned)
        self.assertEqual(len(bs.steps), 10)
        self.assertIn("(Copy)", cloned.name)

        # 4. Move step up
        orig_pos = next(i for i, s in enumerate(bs.steps) if s.name == "Custom Test Step")
        ok = bs.move_step(added.id, "up")
        self.assertTrue(ok)
        new_pos = next(i for i, s in enumerate(bs.steps) if s.name == "Custom Test Step")
        self.assertEqual(new_pos, orig_pos - 1)

        # 5. Update step
        bs.update_step(added.id, {
            "name": "Updated Step Name",
            "enabled": False,
            "step_type": "DELAY",
            "target": "2.5",
        })
        updated = next(s for s in bs.steps if s.id == added.id)
        self.assertEqual(updated.name, "Updated Step Name")
        self.assertFalse(updated.enabled)
        self.assertEqual(updated.target, "2.5")

        # 6. Delete step
        del_ok = bs.delete_step(cloned.id)
        self.assertTrue(del_ok)
        self.assertEqual(len(bs.steps), 9)

        # 7. Persistence verification
        bs_loaded = BrainSequencer(sequence_file=seq_file)
        self.assertEqual(len(bs_loaded.steps), 9)

    def test_brain_sequencer_condition_branching(self):
        """Verifies condition evaluation with multi-variable logical expressions and type conversions."""
        from fresh_brain.brain_sequencer import BrainSequencer, BrainStep

        bs = BrainSequencer(sequence_file=os.path.join(self.tmp_dir.name, "cond_test.json"))

        ctx = {
            "workable_free_builders": 2,
            "free_builders": 3,
            "busy_builders": 3,
            "lab_idle": True,
            "pet_idle": False,
            "has_actionable_building": True,
            "storages_confirmed_full": False,
            "dumping_active": False,
            "unmaxed_walls_count": 45,
            "th_level": 17,
        }

        # Test single condition: workable_free_builders > 0 -> True
        step1 = BrainStep(
            id=1, step_type="CONDITION_BRANCH",
            condition={"variable": "workable_free_builders", "operator": ">", "value": 0}
        )
        self.assertTrue(bs.evaluate_condition(step1, ctx))

        # Test single condition: workable_free_builders > 5 -> False
        step2 = BrainStep(
            id=2, step_type="CONDITION_BRANCH",
            condition={"variable": "workable_free_builders", "operator": ">", "value": 5}
        )
        self.assertFalse(bs.evaluate_condition(step2, ctx))

        # Test boolean condition: lab_idle is_true -> True
        step3 = BrainStep(
            id=3, step_type="CONDITION_BRANCH",
            condition={"variable": "lab_idle", "operator": "is_true", "value": True}
        )
        self.assertTrue(bs.evaluate_condition(step3, ctx))

        # Test boolean condition: pet_idle is_true -> False
        step4 = BrainStep(
            id=4, step_type="CONDITION_BRANCH",
            condition={"variable": "pet_idle", "operator": "is_true", "value": True}
        )
        self.assertFalse(bs.evaluate_condition(step4, ctx))

        # Test composite condition: workable_free_builders > 0 AND has_actionable_building is_true -> True
        step5 = BrainStep(
            id=5, step_type="CONDITION_BRANCH",
            condition={
                "variable": "workable_free_builders", "operator": ">", "value": 0,
                "logic": "AND",
                "variable2": "has_actionable_building", "operator2": "is_true", "value2": True,
            }
        )
        self.assertTrue(bs.evaluate_condition(step5, ctx))

        # Test composite condition: dumping_active is_true OR unmaxed_walls_count > 0 -> True
        step6 = BrainStep(
            id=6, step_type="CONDITION_BRANCH",
            condition={
                "variable": "dumping_active", "operator": "is_true", "value": True,
                "logic": "OR",
                "variable2": "unmaxed_walls_count", "operator2": ">", "value2": 0,
            }
        )
        self.assertTrue(bs.evaluate_condition(step6, ctx))

    def test_ui_tab_brain_builder_initialization_and_operations(self):
        """Verifies UI builds the dedicated Brain Sequencer & Builder tab and connects to engine."""
        engine = FreshBrainEngine(
            config_store=self.store,
            time_provider=self._clock_now,
            live_mode=False,
        )
        from fresh_brain.ui import FreshBrainUI
        ui = FreshBrainUI(engine=engine)
        try:
            # 1. Verify 7th tab exists
            tab_texts = [ui.notebook.tab(i, "text") for i in range(ui.notebook.index("end"))]
            self.assertIn("🧠 Brain Sequencer & Builder", tab_texts)

            # 2. Verify steps treeview populated with default steps
            self.assertEqual(len(ui.tree_brain_steps.get_children()), 8)

            # 3. Test step selection in UI
            ui.tree_brain_steps.selection_set("1")
            ui._on_brain_step_select()
            self.assertEqual(ui.var_step_target.get(), "collect_raw_data")

            # 4. Test editor apply update
            ui.var_step_comment.set("Automated test comment")
            with patch("tkinter.messagebox.showinfo"):
                ui._on_brain_apply_step()
            self.assertEqual(engine.brain_sequencer.steps[0].comment, "Automated test comment")

            # 5. Test factory default reset in UI
            with patch("tkinter.messagebox.askyesno", return_value=True), patch("tkinter.messagebox.showinfo"):
                ui._on_brain_reset_default()
            self.assertEqual(len(ui.tree_brain_steps.get_children()), 8)
        finally:
            ui.root.destroy()

    def test_python_sandbox_syntax_validation_and_execution(self):
        """Verifies AST syntax validation and safe sandboxed Python script execution."""
        from fresh_brain.brain_sequencer import (
            validate_python_syntax,
            PythonSandboxExecutor,
            BrainStep,
        )

        # 1. AST Validation
        ok, msg = validate_python_syntax("if gold_resource >= 5000000:\n    jump(1)\n")
        self.assertTrue(ok)
        self.assertIn("Syntax Valid", msg)

        # Invalid syntax: missing colon
        bad, err = validate_python_syntax("if gold_resource >= 5000000\n    jump(1)")
        self.assertFalse(bad)
        self.assertIn("Line 1", err)

        # 2. Sandbox Execution
        sandbox = PythonSandboxExecutor()
        ctx = {
            "gold_resource": 12_000_000,
            "elixir_resource": 8_500_000,
            "workable_free_builders": 2,
            "lab_idle": True,
        }

        # Script A: Conditional jump
        code_a = """
if gold_resource >= 10000000 and workable_free_builders > 0:
    set_var("decision", "upgrade_now")
    jump(4)
else:
    wait_os_clock()
"""
        res_a = sandbox.execute(code_a, context=ctx)
        self.assertTrue(res_a["success"])
        self.assertEqual(res_a["jump_target"], 4)
        self.assertFalse(res_a["wait_os_clock"])
        self.assertEqual(res_a["variables_modified"].get("decision"), "upgrade_now")

        # Script B: Delay and stop
        code_b = """
delay(2.5)
stop_engine()
"""
        res_b = sandbox.execute(code_b, context=ctx)
        self.assertTrue(res_b["success"])
        self.assertEqual(res_b["delay_seconds"], 2.5)
        self.assertTrue(res_b["stop_engine"])

        # Script C: Safe builtins vs Blocked imports
        code_c = """
x = min(10, max(2, abs(-5)))
y = len([1, 2, 3])
z = round(3.14159, 2)
set_var("math_check", x + y + z)
"""
        res_c = sandbox.execute(code_c, context=ctx)
        self.assertTrue(res_c["success"])
        self.assertEqual(res_c["variables_modified"].get("math_check"), 11.14)

        # Script D: Blocked import / harmful operation fails cleanly without crash
        code_d = "import os; os.system('echo dangerous')"
        res_d = sandbox.execute(code_d, context=ctx)
        self.assertFalse(res_d["success"])
        self.assertIn("error", res_d)

    def test_catalog1_and_catalog2_step_execution_and_context(self):
        """Verifies dispatching Catalog 1 atomic actions and computing Catalog 2 variables."""
        from fresh_brain.brain_sequencer import (
            BrainSequencer,
            BrainStep,
            AVAILABLE_STEP_TYPES,
            AVAILABLE_VARIABLES,
        )

        # Catalog 1 size check (at least 34 atomic action types)
        self.assertGreaterEqual(len(AVAILABLE_STEP_TYPES), 34)
        self.assertIn("PYTHON_SCRIPT", AVAILABLE_STEP_TYPES)
        self.assertIn("CLICK", AVAILABLE_STEP_TYPES)
        self.assertIn("DOUBLE_CLICK", AVAILABLE_STEP_TYPES)
        self.assertIn("DRAG", AVAILABLE_STEP_TYPES)
        self.assertIn("HOTKEY", AVAILABLE_STEP_TYPES)
        self.assertIn("BEEP", AVAILABLE_STEP_TYPES)
        self.assertIn("SET_VARIABLE", AVAILABLE_STEP_TYPES)
        self.assertIn("INCREMENT_COUNTER", AVAILABLE_STEP_TYPES)
        self.assertIn("DUMP_WALLS_BATCH", AVAILABLE_STEP_TYPES)
        self.assertIn("BOOST_APPRENTICE", AVAILABLE_STEP_TYPES)

        # Catalog 2 size check (at least 43 condition variables)
        self.assertGreaterEqual(len(AVAILABLE_VARIABLES), 43)
        self.assertIn("gold_resource", AVAILABLE_VARIABLES)
        self.assertIn("gold_capacity_percent", AVAILABLE_VARIABLES)
        self.assertIn("next_builder_finishes_in_hours", AVAILABLE_VARIABLES)
        self.assertIn("apprentice_builder_ready", AVAILABLE_VARIABLES)
        self.assertIn("clock_hour", AVAILABLE_VARIABLES)

        # Test single step execution: SET_VARIABLE and INCREMENT_COUNTER
        engine = FreshBrainEngine(
            config_store=self.store,
            time_provider=self._clock_now,
            live_mode=False,
        )
        bs = engine.brain_sequencer

        step_set = BrainStep(id=1, step_type="SET_VARIABLE", target="wall_counter", payload={"value": 10})
        ok, out, jmp = bs.execute_single_step(step_set, engine)
        self.assertTrue(ok)
        self.assertEqual(bs.get_runtime_var("wall_counter"), 10)

        step_inc = BrainStep(id=2, step_type="INCREMENT_COUNTER", target="wall_counter", payload={"step": 2})
        ok2, out2, jmp2 = bs.execute_single_step(step_inc, engine)
        self.assertTrue(ok2)
        self.assertEqual(bs.get_runtime_var("wall_counter"), 12)

        # Test mouse click and hotkey dispatch
        step_clk = BrainStep(id=3, step_type="CLICK", target="600, 400")
        ok3, out3, jmp3 = bs.execute_single_step(step_clk, engine)
        self.assertTrue(ok3)
        self.assertEqual(out3, "click_executed")

        step_hk = BrainStep(id=4, step_type="HOTKEY", target="esc")
        ok4, out4, jmp4 = bs.execute_single_step(step_hk, engine)
        self.assertTrue(ok4)
        self.assertEqual(out4, "hotkey_executed")

        # Test context population
        ctx = bs.build_runtime_context(engine)
        self.assertIn("gold_resource", ctx)
        self.assertIn("elixir_resource", ctx)
        self.assertIn("dark_elixir_resource", ctx)
        self.assertIn("clock_hour", ctx)
        self.assertIn("clock_weekday", ctx)

    def test_ui_python_editor_mode_autocomplete_and_testing(self):
        """Verifies UI toggling Python Script mode, autocomplete prefix matching, AST validation, and step testing."""
        engine = FreshBrainEngine(
            config_store=self.store,
            time_provider=self._clock_now,
            live_mode=False,
        )
        from fresh_brain.ui import FreshBrainUI, AUTOCOMPLETE_WORDS
        ui = FreshBrainUI(engine=engine)
        try:
            # 1. Mode switching
            ui._set_editor_mode("PYTHON")
            self.assertEqual(ui._current_editor_mode, "PYTHON")
            self.assertEqual(ui.var_step_type.get(), "PYTHON_SCRIPT")

            ui._set_editor_mode("VISUAL")
            self.assertEqual(ui._current_editor_mode, "VISUAL")
            self.assertEqual(ui.var_step_type.get(), "RUN_ABILITY")

            # 2. Autocomplete prefix matching
            matches_gold = [w for w in AUTOCOMPLETE_WORDS if w.lower().startswith("gold_")]
            self.assertIn("gold_resource", matches_gold)
            self.assertIn("gold_capacity_percent", matches_gold)

            matches_jump = [w for w in AUTOCOMPLETE_WORDS if w.lower().startswith("jum")]
            self.assertIn("jump(", matches_jump)

            # 3. Live AST syntax validation
            ui._set_editor_mode("PYTHON")
            ui.txt_python_code.delete("1.0", "end")
            ui.txt_python_code.insert("1.0", "if gold_resource > 5000000:\n    jump(1)\n")
            ui._update_python_syntax_status()
            self.assertEqual(ui.lbl_python_syntax.cget("text"), "🟢 Syntax Valid")

            ui.txt_python_code.delete("1.0", "end")
            ui.txt_python_code.insert("1.0", "if gold_resource > 5000000\n    jump(1)")
            ui._update_python_syntax_status()
            self.assertTrue(ui.lbl_python_syntax.cget("text").startswith("🔴"))

            # 4. Save rejection on invalid syntax
            with patch("tkinter.messagebox.showerror") as mock_err:
                ui._on_brain_apply_step()
                mock_err.assert_called_once()

            # 5. Save acceptance on valid syntax
            ui.txt_python_code.delete("1.0", "end")
            ui.txt_python_code.insert("1.0", "if gold_resource >= 8000000:\n    run_ability('dumping_farming')\n    jump(1)\n")
            with patch("tkinter.messagebox.showinfo") as mock_info:
                ui.var_step_name.set("Custom Gold Dump Test")
                ui._on_brain_apply_step()
                mock_info.assert_called()

            # Verify saved as Step #9 in sequencer
            latest_step = engine.brain_sequencer.steps[-1]
            self.assertEqual(latest_step.step_type, "PYTHON_SCRIPT")
            self.assertIn("gold_resource >= 8000000", latest_step.python_code)

            # 6. Test Step in Python Mode
            with patch("tkinter.messagebox.showinfo") as mock_test_info:
                ui._on_brain_test_step()
                mock_test_info.assert_called_once()
                args, kwargs = mock_test_info.call_args
                self.assertIn("Python Step Test Result", args[0])
                self.assertIn("SUCCESS", args[1])

            # 7. Loading python step back into editor
            ui._load_step_into_editor(latest_step)
            self.assertEqual(ui._current_editor_mode, "PYTHON")
            self.assertIn("gold_resource >= 8000000", ui.txt_python_code.get("1.0", "end"))
        finally:
            engine.brain_sequencer.reset_to_factory_default()
            engine.brain_sequencer.save()
            ui.root.destroy()

    def test_catalog1_and_catalog2_spec_exhaustiveness(self):
        """Verifies that all 38 Action Step Types, all 52 Trigger/Condition Variables, and Autocomplete lists are fully present."""
        from fresh_brain.brain_sequencer import AVAILABLE_STEP_TYPES, AVAILABLE_VARIABLES
        from fresh_brain.ui import AUTOCOMPLETE_WORDS

        # 1. Catalog 1: 38 Action Types
        expected_step_types = [
            "RUN_ABILITY", "CONDITION_BRANCH", "PYTHON_SCRIPT", "RUN_SEQUENCE", "WAIT_OS_CLOCK",
            "DELAY", "JUMP_TO_STEP", "LOG_MESSAGE", "SET_VARIABLE", "INCREMENT_COUNTER",
            "CLICK", "DOUBLE_CLICK", "RIGHT_CLICK", "LONG_PRESS", "DRAG", "PINCH_ZOOM",
            "PINCH_RESET_MAP", "HOTKEY", "CLICK_TEXT", "CLICK_TEMPLATE", "FIND_AND_CLICK",
            "WAIT_FOR_PIXEL", "WAIT_FOR_PIXEL_DISAPPEAR", "DISMISS_MODALS", "SCREENSHOT",
            "DUMP_WALLS_BATCH", "BOOST_APPRENTICE", "BOOST_APPRENTICE_BUILDER", "CLEAR_OBSTACLES",
            "COLLECT_LOOT_CART", "COLLECT_LOOT_CART_AND_TREASURY", "CLOCK_TOWER_BOOST",
            "ACTIVATE_CLOCK_TOWER_BOOST", "SWITCH_ACCOUNT", "RELOAD_GAME", "FOCUS_BLUESTACKS",
            "CLIPBOARD_PASTE", "BEEP", "TELEGRAM_ALERT", "TELEGRAM_NOTIFY", "TELEGRAM_SNAPSHOT",
            "TELEGRAM_SEND_SNAPSHOT", "RECOVERY_RELOAD", "STOP_ENGINE",
        ]
        for st in expected_step_types:
            self.assertIn(st, AVAILABLE_STEP_TYPES, f"Missing action type in AVAILABLE_STEP_TYPES: {st}")

        # 2. Catalog 2: 52 Trigger Variables
        expected_vars = [
            "gold_resource", "elixir_resource", "dark_elixir_resource",
            "gold_capacity_percent", "elixir_capacity_percent", "dark_elixir_capacity_percent",
            "storages_confirmed_full", "loot_cart_has_loot",
            "free_builders", "busy_builders", "workable_free_builders", "total_builders",
            "builder_upgrade_on_cooldown", "next_builder_finishes_in_hours", "nearest_timer_seconds",
            "builder_potion_active", "apprentice_builder_ready",
            "lab_idle", "has_actionable_troop", "available_lab_upgrades_count",
            "pet_idle", "has_actionable_pet", "available_pet_upgrades_count",
            "has_actionable_building", "unmaxed_walls_count", "th_level", "obstacle_count", "clock_tower_boost_ready",
            "raid_loot_available", "is_dead_base", "village_under_shield",
            "is_dumping_schedule", "dumping_toggle_active", "always_refill_enabled",
            "clock_hour", "clock_weekday", "is_night_sleep_window",
            "is_in_home_village", "is_in_builder_base", "disconnect_modal_visible",
            "personal_break_active", "attack_in_progress", "bluestacks_focused",
            "window_is_focused", "screen_is_frozen", "cost_is_affordable",
            "text_on_screen", "template_on_screen", "pixel_matches", "pixel_disappeared",
        ]
        for v in expected_vars:
            self.assertIn(v, AVAILABLE_VARIABLES, f"Missing condition variable in AVAILABLE_VARIABLES: {v}")

        # 3. Autocomplete Words contains functions and variables
        for v in expected_vars:
            self.assertIn(v, AUTOCOMPLETE_WORDS, f"Variable {v} missing in AUTOCOMPLETE_WORDS")
        for fn in ["right_click(", "find_and_click(", "wait_for_pixel(", "wait_for_pixel_disappear(", "pixel_matches(", "template_on_screen(", "cost_is_affordable(", "is_dead_base()"]:
            self.assertIn(fn, AUTOCOMPLETE_WORDS, f"Function {fn} missing in AUTOCOMPLETE_WORDS")

    def test_sequencer_execution_of_new_primitives(self):
        """Verifies sequencer handles RIGHT_CLICK, FIND_AND_CLICK, WAIT_FOR_PIXEL, and WAIT_FOR_PIXEL_DISAPPEAR."""
        from fresh_brain.brain_sequencer import BrainSequencer, BrainStep
        seq = BrainSequencer()
        seq.steps = []

        with patch("input_sender.send_right_click") as mock_rc:
            s_rc = BrainStep(id=1, step_type="RIGHT_CLICK", target="700, 450")
            ok, out, jmp = seq.execute_single_step(s_rc, {})
            self.assertTrue(ok)
            self.assertEqual(out, "right_click_executed")
            mock_rc.assert_called_once_with(700, 450)

        with patch("setting_finder.find_template_in_image", return_value=(300, 200)), \
             patch("input_sender.send_click") as mock_sc:
            s_fac = BrainStep(id=2, step_type="FIND_AND_CLICK", target="btn_attack.png")
            ok, out, jmp = seq.execute_single_step(s_fac, {})
            self.assertTrue(ok)
            self.assertEqual(out, "find_and_clicked")
            mock_sc.assert_called_once_with(300, 200)

        with patch("anomaly_detector.get_pixel_color", return_value=(0, 255, 0)), \
             patch("anomaly_detector.match_single_color", return_value=True):
            s_wfp = BrainStep(id=3, step_type="WAIT_FOR_PIXEL", target="500, 300, #00FF00, 0.1")
            ok, out, jmp = seq.execute_single_step(s_wfp, {})
            self.assertTrue(ok)
            self.assertEqual(out, "pixel_appeared")

        with patch("anomaly_detector.get_pixel_color", return_value=(255, 0, 0)), \
             patch("anomaly_detector.match_single_color", return_value=False):
            s_wfpd = BrainStep(id=4, step_type="WAIT_FOR_PIXEL_DISAPPEAR", target="500, 300, #00FF00, 0.1")
            ok, out, jmp = seq.execute_single_step(s_wfpd, {})
            self.assertTrue(ok)
            self.assertEqual(out, "pixel_disappeared")

    def test_python_sandbox_new_helpers_and_triggers(self):
        """Verifies PythonSandboxExecutor executes scripts using all newly injected action primitives and trigger queries."""
        from fresh_brain.brain_sequencer import PythonSandboxExecutor
        executor = PythonSandboxExecutor()

        script = """
# Test all newly injected actions and trigger helpers
right_click(800, 400)
found = find_and_click("btn_test.png", confidence=0.8)
has_cost = cost_is_affordable()
is_dead = is_dead_base()
has_loot = raid_loot_available(min_gold=500000)
under_shield = village_under_shield()
screen_ok = window_is_focused()
is_px = pixel_matches(500, 300, "#00FF00")
is_tpl = template_on_screen("btn_attack.png")
is_txt = text_on_screen("Attack")

set_var("test_success", True)
set_var("cost_val", has_cost)
set_var("shield_val", under_shield)
jump(1)
"""
        with patch("input_sender.send_right_click") as mock_rc, \
             patch("setting_finder.find_template_in_image", return_value=(400, 250)), \
             patch("input_sender.send_click"):
            res = executor.execute(script, context={"village_under_shield": False, "gold_resource": 10000000})
            self.assertTrue(res["success"])
            self.assertEqual(res["jump_to"], 1)
            self.assertTrue(res["variables_modified"].get("test_success"))
            self.assertFalse(res["variables_modified"].get("shield_val"))
            mock_rc.assert_called_once_with(800, 400)

    def test_brain_sequencer_batch_operations_and_smart_jumps(self):
        """Validates multi-step batch operations, re-indexing, jump shifting, and broken alerts."""
        from fresh_brain.brain_sequencer import BrainSequencer, BrainStep
        test_path = os.path.join(self.tmp_dir.name, "test_batch_brain_seq.json")
        seq = BrainSequencer(sequence_file=test_path)
        seq.steps = [
            BrainStep(id=1, step_type="RUN_ABILITY", name="Step1", target="collect_raw_data", enabled=True),
            BrainStep(id=2, step_type="CONDITION_BRANCH", name="Step2", condition={"variable": "workable_free_builders", "operator": ">", "value": "0"}, then_action={"type": "RUN_ABILITY", "target": "upgrade_building", "jump_to": 5}, else_action={"type": "CONTINUE"}),
            BrainStep(id=3, step_type="PYTHON_SCRIPT", name="Step3", python_code="if gold_resource > 5000000:\n    jump(6)\n"),
            BrainStep(id=4, step_type="JUMP_TO_STEP", name="Step4", target="6"),
            BrainStep(id=5, step_type="RUN_ABILITY", name="Step5", target="upgrade_building"),
            BrainStep(id=6, step_type="WAIT_OS_CLOCK", name="Step6"),
        ]
        seq.save()

        # 1. Batch toggle enabled
        ok = seq.toggle_steps_enabled([2, 4], desired_state=False)
        self.assertTrue(ok)
        self.assertFalse(seq.steps[1].enabled)
        self.assertFalse(seq.steps[3].enabled)
        self.assertTrue(seq.steps[0].enabled)
        seq.toggle_steps_enabled([2, 4], desired_state=True)
        self.assertTrue(seq.steps[1].enabled)
        self.assertTrue(seq.steps[3].enabled)

        # 2. Batch move up / down
        # Moving step 1 up should fail (top boundary)
        self.assertFalse(seq.move_steps([1], direction="up"))
        # Moving step 6 down should fail (bottom boundary)
        self.assertFalse(seq.move_steps([6], direction="down"))
        # Move steps 2 & 3 down
        self.assertTrue(seq.move_steps([2, 3], direction="down"))
        # Order should now be: [Step1, Step4, Step2, Step3, Step5, Step6]
        names = [s.name for s in seq.steps]
        self.assertEqual(names, ["Step1", "Step4", "Step2", "Step3", "Step5", "Step6"])
        # Move them back up
        self.assertTrue(seq.move_steps([3, 4], direction="up"))
        names = [s.name for s in seq.steps]
        self.assertEqual(names, ["Step1", "Step2", "Step3", "Step4", "Step5", "Step6"])

        # 3. Batch duplicate
        dupes = seq.duplicate_steps([1, 2])
        self.assertEqual(len(dupes), 2)
        self.assertEqual(len(seq.steps), 8)
        self.assertEqual(seq.steps[2].name, "Step1 (Copy)")
        self.assertEqual(seq.steps[3].name, "Step2 (Copy)")

        # Re-set clean sequence for jump test
        seq.steps = [
            BrainStep(id=1, step_type="RUN_ABILITY", name="Step1", target="collect_raw_data"),
            BrainStep(id=2, step_type="RUN_ABILITY", name="Step2", target="refill_resources"),
            BrainStep(id=3, step_type="PYTHON_SCRIPT", name="Step3", python_code="if True:\n    jump(6)\n"),
            BrainStep(id=4, step_type="JUMP_TO_STEP", name="Step4", target="6"),
            BrainStep(id=5, step_type="CONDITION_BRANCH", name="Step5", then_action={"type": "RUN_ABILITY", "target": "dumping_farming", "jump_to": 6}),
            BrainStep(id=6, step_type="WAIT_OS_CLOCK", name="Step6"),
        ]
        seq.save()

        # 4. Delete Step 2: Step 6 becomes Step 5.
        # Targets pointing to Step 6 should automatically shift to 5!
        ok, broken, count = seq.delete_steps([2])
        self.assertTrue(ok)
        self.assertEqual(len(seq.steps), 5)
        self.assertEqual(len(broken), 0)
        # Step 4 target was 6, now should be 5
        self.assertEqual(seq.steps[2].target, "5") # python code step is idx 1, jump step is idx 2
        # Step 3 python code was jump(6), now should be jump(5)
        self.assertIn("jump(5)", seq.steps[1].python_code)
        # Step 5 then_action jump_to was 6, now should be 5
        self.assertEqual(seq.steps[3].then_action["jump_to"], 5)

        # 5. Delete the jump target itself (Step 5) -> must trigger broken safety alerts!
        ok, broken, count = seq.delete_steps([5])
        self.assertTrue(ok)
        self.assertGreater(len(broken), 0)
        # Verify alert mentions target was deleted
        self.assertTrue(any("was deleted" in alert for alert in broken))

        if os.path.exists(test_path):
            try:
                os.remove(test_path)
            except Exception:
                pass


if __name__ == "__main__":
    unittest.main()
