"""
Message models for inter-agent communication.
"""

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class MessageType(Enum):
    TASK_REQUEST = "task_request"
    TASK_RESULT = "task_result"
    KNOWLEDGE_SHARE = "knowledge_share"
    STATUS_UPDATE = "status_update"
    BROADCAST = "broadcast"
    COMMAND = "command"
    ERROR = "error"


@dataclass
class Message:
    sender_id: str
    receiver_id: str  # "*" for broadcast
    msg_type: MessageType
    payload: dict[str, Any]
    timestamp: float = field(default_factory=time.time)
    correlation_id: str = ""  # for request-response pairing

    def __str__(self) -> str:
        return (
            f"[{self.msg_type.value}] {self.sender_id} -> {self.receiver_id}: "
            f"{self.payload}"
        )
