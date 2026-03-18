"""
Message Bus — central communication hub for all agents.

Supports:
- Direct messaging (agent-to-agent)
- Broadcast messaging (agent-to-all)
- Topic-based subscriptions
- Message history for audit
"""

import asyncio
from typing import Callable, Awaitable
from .models import Message, MessageType


MessageHandler = Callable[[Message], Awaitable[None]]


class MessageBus:
    """Async message bus for inter-agent communication."""

    def __init__(self):
        self._handlers: dict[str, list[MessageHandler]] = {}
        self._topic_handlers: dict[str, list[MessageHandler]] = {}
        self._history: list[Message] = []
        self._message_count = 0

    def register(self, agent_id: str, handler: MessageHandler) -> None:
        if agent_id not in self._handlers:
            self._handlers[agent_id] = []
        self._handlers[agent_id].append(handler)

    def subscribe_topic(self, topic: str, handler: MessageHandler) -> None:
        if topic not in self._topic_handlers:
            self._topic_handlers[topic] = []
        self._topic_handlers[topic].append(handler)

    async def send(self, message: Message) -> None:
        self._history.append(message)
        self._message_count += 1

        if message.receiver_id == "*":
            # Broadcast to all registered agents (except sender)
            for agent_id, handlers in self._handlers.items():
                if agent_id != message.sender_id:
                    for handler in handlers:
                        await handler(message)
        else:
            # Direct message
            handlers = self._handlers.get(message.receiver_id, [])
            for handler in handlers:
                await handler(message)

        # Topic-based delivery
        topic = message.msg_type.value
        for handler in self._topic_handlers.get(topic, []):
            await handler(message)

    async def request(self, message: Message, timeout: float = 10.0) -> Message | None:
        """Send a message and wait for a correlated response."""
        import uuid
        correlation_id = str(uuid.uuid4())
        message.correlation_id = correlation_id

        response_future: asyncio.Future[Message] = asyncio.get_event_loop().create_future()

        async def _response_handler(msg: Message):
            if msg.correlation_id == correlation_id:
                if not response_future.done():
                    response_future.set_result(msg)

        self.register(message.sender_id, _response_handler)

        await self.send(message)

        try:
            return await asyncio.wait_for(response_future, timeout=timeout)
        except asyncio.TimeoutError:
            return None
        finally:
            # Clean up the temporary handler
            if message.sender_id in self._handlers:
                self._handlers[message.sender_id] = [
                    h for h in self._handlers[message.sender_id]
                    if h is not _response_handler
                ]

    def get_history(self, agent_id: str | None = None,
                    limit: int = 100) -> list[Message]:
        msgs = self._history
        if agent_id:
            msgs = [m for m in msgs
                    if m.sender_id == agent_id or m.receiver_id == agent_id]
        return msgs[-limit:]

    @property
    def message_count(self) -> int:
        return self._message_count
