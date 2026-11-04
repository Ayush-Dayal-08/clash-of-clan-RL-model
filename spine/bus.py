"""
Synaptic Bus: Decoupled Message & Command Broker between Brain and Hand.
Enforces that Brain never calls Hand directly, and Hand never manipulates Brain state.
"""

from typing import Callable, Dict, List, Optional
from spine.contracts import Command, CommandType, Event, EventType
import logging

logger = logging.getLogger("SpineBus")

class SynapticBus:
    def __init__(self):
        self._command_executors: Dict[CommandType, Callable[[Command], Event]] = {}
        self._event_subscribers: Dict[EventType, List[Callable[[Event], None]]] = {}

    def register_executor(self, cmd_type: CommandType, executor: Callable[[Command], Event]) -> None:
        """Register the Hand's motor skill executor for a specific command type."""
        self._command_executors[cmd_type] = executor
        logger.debug(f"Registered executor for {cmd_type.value}")

    def subscribe(self, event_type: EventType, listener: Callable[[Event], None]) -> None:
        """Register a Brain listener for events emitted by the Hand."""
        if event_type not in self._event_subscribers:
            self._event_subscribers[event_type] = []
        self._event_subscribers[event_type].append(listener)
        logger.debug(f"Subscribed listener to {event_type.value}")

    def dispatch_command(self, command: Command) -> Event:
        """Brain calls this to send an actionable command to the Hand."""
        executor = self._command_executors.get(command.cmd_type)
        if not executor:
            err = f"No motor skill executor registered for command: {command.cmd_type.value}"
            logger.error(err)
            return Event(
                event_type=EventType.COMMAND_FAILED,
                cmd_id=command.cmd_id,
                success=False,
                error=err
            )
        try:
            result = executor(command)
            self.publish_event(result)
            return result
        except Exception as e:
            logger.exception(f"Execution error on {command.cmd_type.value}: {e}")
            fail_event = Event(
                event_type=EventType.COMMAND_FAILED,
                cmd_id=command.cmd_id,
                success=False,
                error=str(e)
            )
            self.publish_event(fail_event)
            return fail_event

    def publish_event(self, event: Event) -> None:
        """Publish an event to all subscribed listeners."""
        listeners = self._event_subscribers.get(event.event_type, [])
        for listener in listeners:
            try:
                listener(event)
            except Exception as e:
                logger.error(f"Error in event listener for {event.event_type.value}: {e}")
