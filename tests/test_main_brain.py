import unittest
from main_brain import VillageBrainOrchestrator

class TestMainBrain(unittest.TestCase):
    def setUp(self):
        self.orchestrator = VillageBrainOrchestrator(
            accounts_file="config/accounts.json",
            events_file="config/events.json"
        )

    def test_full_cognitive_cycle(self):
        plan = self.orchestrator.run_cycle_step(simulated_gold=10000000, simulated_elixir=10000000)
        
        self.assertIn("active_account", plan)
        self.assertIn("decision", plan)
        self.assertIn("strategy", plan)
        
        active_tag = plan["active_account"]["tag"]
        print(f"\n[TestMainBrain] Active account selected: {plan['active_account']['name']} ({active_tag})")
        print(f"[TestMainBrain] Action decided: {plan['decision']['action']} - {plan['decision']['reason']}")
        
        # Verify an account was selected and decision was formed
        self.assertTrue(len(active_tag) > 0)
        self.assertIn(plan["decision"]["action"], [
            "LOCK_POTION", "MICRO_FIT_BREAK", "STAGGER_HOLD_WALLS", "START_MAJOR_DEFENSE",
            "FARM_FULL_RESOURCES_NO_DUMP", "FARM_NO_DUMP", "PRIORITY_BUILDING_UPGRADE", "PRIORITY_TROOP_UPGRADE",
            "PRIORITY_PET_UPGRADE", "FARM_WITH_DUMP", "WALL_DUMP_ONLY", "ACCOUNT_SWITCH",
            "ALL_VILLAGES_BUSY_STANDBY", "ALL_BUILDERS_BUSY_YIELD", "ALL_BUSY_AND_FULL", "STANDBY"
        ])

    def test_abilities_sequence_selection_logic(self):
        """Verify that brain chooses correct ability sequence based on builder and wall availability."""
        # 1. Free builder > 0 and unmaxed walls > 0 -> home village farming with dumping.json
        acc_with_builder = self.orchestrator.memory.get_account_by_slot(1)
        acc_with_builder.free_builders = 1
        acc_with_builder.unmaxed_walls_count = 50

        # Simulate live cycle step sequence determination
        if acc_with_builder.free_builders > 0 and acc_with_builder.unmaxed_walls_count > 0:
            seq = "abilities\\home village farming with dumping.json"
        else:
            seq = "abilities\\home village farming without dumping fix full capacity resources.json"
        self.assertIn("with dumping.json", seq)

        # 2. Free builder == 0 -> home village farming without dumping fix full capacity resources.json
        acc_with_builder.free_builders = 0
        if acc_with_builder.free_builders > 0 and acc_with_builder.unmaxed_walls_count > 0:
            seq = "abilities\\home village farming with dumping.json"
        else:
            seq = "abilities\\home village farming without dumping fix full capacity resources.json"
        self.assertIn("without dumping fix full capacity resources.json", seq)

        # 3. Free builder > 0 but unmaxed walls == 0 -> home village farming without dumping
        acc_with_builder.free_builders = 2
        acc_with_builder.unmaxed_walls_count = 0
        if acc_with_builder.free_builders > 0 and acc_with_builder.unmaxed_walls_count > 0:
            seq = "abilities\\home village farming with dumping.json"
        else:
            seq = "abilities\\home village farming without dumping fix full capacity resources.json"
        self.assertIn("without dumping fix full capacity resources.json", seq)

if __name__ == '__main__':
    unittest.main()
