"""
Worker Agent — base class for domain-specific worker agents.
Uses LLM for actual reasoning and task execution.
"""

from .base import BaseAgent, AgentStatus
from ..messaging.models import Message, MessageType


class WorkerAgent(BaseAgent):
    """Worker agent that executes domain tasks via LLM."""

    async def _handle_message(self, message: Message) -> None:
        await super()._handle_message(message)

        if message.msg_type == MessageType.TASK_REQUEST:
            description = message.payload.get("description", "")
            self._log(f"Received task request: {description}")
            try:
                result = await self.execute(description)
                await self.send_message(
                    receiver_id=message.sender_id,
                    msg_type=MessageType.TASK_RESULT,
                    payload={
                        "result": result,
                        "correlation_id": message.payload.get("correlation_id", ""),
                    },
                )
            except Exception as e:
                await self.send_message(
                    receiver_id=message.sender_id,
                    msg_type=MessageType.ERROR,
                    payload={"error": str(e)},
                )

    async def execute(self, task_description: str, **kwargs) -> dict:
        self.status = AgentStatus.BUSY
        task_id = self.create_task(task_description)

        try:
            result = await self._do_work(task_description, task_id=task_id, **kwargs)
            self.complete_task(task_id, result)
            self.status = AgentStatus.IDLE
            return result
        except Exception as e:
            self.fail_task(task_id, str(e))
            self.status = AgentStatus.ERROR
            raise

    async def _do_work(self, task_description: str, task_id: str = "", **kwargs) -> dict:
        """Default: use LLM to handle the task. Override for domain-specific logic."""
        response = await self.think(task_description, task_id=task_id)
        return {"output": response}
