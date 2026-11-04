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
        self.assertIn(plan["decision"]["action"], ["LOCK_POTION", "MICRO_FIT_BREAK", "STAGGER_HOLD_WALLS", "START_MAJOR_DEFENSE"])

if __name__ == '__main__':
    unittest.main()
