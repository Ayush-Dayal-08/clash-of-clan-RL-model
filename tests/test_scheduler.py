import unittest
import os
from brain.scheduler import PreemptiveScheduler
from brain.memory import GlobalMemoryGraph
from spine.contracts import AccountSnapshot

class TestScheduler(unittest.TestCase):
    def setUp(self):
        self.test_file = os.path.join("scratch", "test_sched_accounts.json")
        if os.path.exists(self.test_file):
            os.remove(self.test_file)
        self.mem = GlobalMemoryGraph(accounts_file=self.test_file)
        self.sched = PreemptiveScheduler(self.mem)

        # Setup standard 5-account roster
        self.main_th17 = AccountSnapshot(
            tag="#L80L2C2YQ", name="Main", th_level=17, lab_level=14,
            builder_count=6, free_builders=0, earliest_free_sec=35000.0,
            priority=0, unmaxed_walls_count=325
        )
        self.acc2_th8 = AccountSnapshot(
            tag="#GGULV9YY0", name="Acc2", th_level=8, lab_level=6,
            builder_count=2, free_builders=2, earliest_free_sec=0,
            priority=1, unmaxed_walls_count=155 # Huge wall dumping capacity
        )
        self.acc3_th5 = AccountSnapshot(
            tag="#R0J82RJVJ", name="Acc3", th_level=5, lab_level=3,
            builder_count=2, free_builders=2, earliest_free_sec=0,
            priority=1, unmaxed_walls_count=0   # MAXED WALLS -> 0 capacity!
        )
        self.mem.accounts[self.main_th17.tag] = self.main_th17
        self.mem.accounts[self.acc2_th8.tag] = self.acc2_th8
        self.mem.accounts[self.acc3_th5.tag] = self.acc3_th5

    def tearDown(self):
        if os.path.exists(self.test_file):
            os.remove(self.test_file)

    def test_always_one_active_sink_selection(self):
        # When currently playing Acc 4 and Main is busy:
        self.sched.start_session("#OTHER")
        next_acc = self.sched.select_next_account()

        # Acc 2 has 155 unmaxed walls; Acc 3 has 0 unmaxed walls.
        # It MUST select Acc 2 to avoid global freeze and wasted loot!
        self.assertEqual(next_acc.tag, "#GGULV9YY0")

    def test_vip_main_preemption(self):
        self.sched.start_session("#GGULV9YY0")
        
        # When Main is busy, should_preempt is False
        preempt, reason = self.sched.should_preempt_current_session()
        self.assertFalse(preempt)

        # Now Main finishes an upgrade -> 1 free builder!
        self.main_th17.free_builders = 1
        preempt, reason = self.sched.should_preempt_current_session()
        self.assertTrue(preempt)
        self.assertIn("VIP Preemption", reason)

        # Scheduler must immediately return Main TH17
        next_acc = self.sched.select_next_account()
        self.assertEqual(next_acc.tag, "#L80L2C2YQ")

if __name__ == '__main__':
    unittest.main()
