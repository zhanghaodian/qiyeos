"""
Collective Memory — Group memory mechanism for multi-agent knowledge sharing.

Features:
- Agents can publish facts/knowledge to shared pool
- Agents can subscribe to memory change events
- Automatic deduplication and conflict resolution (last-write-wins)
- Tag-based retrieval for cross-agent knowledge discovery
"""

import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from .store import MemoryStore, MemoryEntry


@dataclass
class MemoryEvent:
    event_type: str  # "created" | "updated" | "deleted"
    entry: MemoryEntry
    timestamp: float = field(default_factory=time.time)


class CollectiveMemory:
    """
    Shared memory layer on top of MemoryStore.
    Allows agents to publish/subscribe to group knowledge.
    """

    def __init__(self, store: MemoryStore):
        self.store = store
        self._subscribers: dict[str, list[Callable[[MemoryEvent], None]]] = {}
        self._history: list[MemoryEvent] = []

    def publish(self, agent_id: str, key: str, value: str,
                tags: Optional[list[str]] = None, ttl: Optional[float] = None) -> None:
        """Publish a memory entry to the collective pool."""
        existing = self.store.get(agent_id, key)
        entry = MemoryEntry(
            key=key,
            value=value,
            agent_id=agent_id,
            scope="shared",
            tags=tags or [],
            ttl=ttl,
        )
        self.store.put(entry)

        event_type = "updated" if existing else "created"
        event = MemoryEvent(event_type=event_type, entry=entry)
        self._history.append(event)
        self._notify(event)

    def recall(self, tags: Optional[list[str]] = None,
               agent_id: Optional[str] = None) -> list[MemoryEntry]:
        """Recall memories from the collective pool."""
        if agent_id:
            return self.store.query(agent_id, scope="shared", tags=tags)
        return self.store.query_shared(tags=tags)

    def subscribe(self, subscriber_id: str,
                  callback: Callable[[MemoryEvent], None]) -> None:
        """Subscribe to memory change events."""
        if subscriber_id not in self._subscribers:
            self._subscribers[subscriber_id] = []
        self._subscribers[subscriber_id].append(callback)

    def unsubscribe(self, subscriber_id: str) -> None:
        self._subscribers.pop(subscriber_id, None)

    def get_history(self, limit: int = 50) -> list[MemoryEvent]:
        return self._history[-limit:]

    def _notify(self, event: MemoryEvent) -> None:
        for subscriber_id, callbacks in self._subscribers.items():
            if subscriber_id == event.entry.agent_id:
                continue  # don't notify the publisher
            for cb in callbacks:
                try:
                    cb(event)
                except Exception:
                    pass  # don't let one subscriber break others
