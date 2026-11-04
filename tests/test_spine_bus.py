import unittest
from spine.contracts import Command, CommandType, Event, EventType
from spine.bus import SynapticBus

class TestSpineBus(unittest.TestCase):
    def setUp(self):
        self.bus = SynapticBus()

    def test_executor_registration_and_dispatch(self):
        def mock_executor(cmd: Command) -> Event:
            return Event(
                event_type=EventType.COMMAND_SUCCESS,
                cmd_id=cmd.cmd_id,
                payload={"switched_to": cmd.payload.get("account_tag")}
            )

        self.bus.register_executor(CommandType.SWITCH_ACCOUNT, mock_executor)
        
        cmd = Command(CommandType.SWITCH_ACCOUNT, payload={"account_tag": "#L80L2C2YQ"})
        res = self.bus.dispatch_command(cmd)

        self.assertTrue(res.success)
        self.assertEqual(res.event_type, EventType.COMMAND_SUCCESS)
        self.assertEqual(res.payload["switched_to"], "#L80L2C2YQ")

    def test_missing_executor_returns_failure(self):
        cmd = Command(CommandType.UPGRADE_TARGET, payload={"target": 1000008})
        res = self.bus.dispatch_command(cmd)
        self.assertFalse(res.success)
        self.assertEqual(res.event_type, EventType.COMMAND_FAILED)
        self.assertIn("No motor skill executor", res.error)

    def test_event_subscription(self):
        received_events = []
        def listener(evt: Event):
            received_events.append(evt)

        self.bus.subscribe(EventType.VILLAGE_DATA_READY, listener)

        test_evt = Event(EventType.VILLAGE_DATA_READY, payload={"th": 17})
        self.bus.publish_event(test_evt)

        self.assertEqual(len(received_events), 1)
        self.assertEqual(received_events[0].payload["th"], 17)

if __name__ == '__main__':
    unittest.main()
