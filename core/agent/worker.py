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
            correlation_id = message.payload.get("correlation_id", "")
            
            # Helper to report progress back to Master
            async def progress_callback(status: str, detail: str = ""):
                await self.send_message(
                    receiver_id=message.sender_id,
                    msg_type=MessageType.STATUS_UPDATE,
                    payload={
                        "correlation_id": correlation_id,
                        "status": status,
                        "detail": detail
                    }
                )
            
            self._log(f"Received task request: {description}")
            
            try:
                await progress_callback("STARTING", "Task execution started")
                result = await self.execute(description, progress_callback=progress_callback)
                await self.send_message(
                    receiver_id=message.sender_id,
                    msg_type=MessageType.TASK_RESULT,
                    payload={
                        "result": result,
                        "correlation_id": correlation_id,
                    },
                )
            except Exception as e:
                await self.send_message(
                    receiver_id=message.sender_id,
                    msg_type=MessageType.ERROR,
                    payload={"error": str(e), "correlation_id": correlation_id},
                )

    async def execute(self, task_description: str, progress_callback=None,
                      session_id: str | None = None, **kwargs) -> dict:
        self.status = AgentStatus.BUSY
        task_id = self.create_task(task_description)

        try:
            # Pass progress callback to _do_work if implemented
            if progress_callback:
                kwargs["progress_callback"] = progress_callback
            result = await self._do_work(task_description, task_id=task_id,
                                         session_id=session_id, **kwargs)
            self.complete_task(task_id, result)
            self.status = AgentStatus.IDLE
            return result
        except Exception as e:
            self.fail_task(task_id, str(e))
            self.status = AgentStatus.ERROR
            raise

    async def execute_stream(self, task_description: str,
                             session_id: str | None = None, **kwargs):
        """Stream the LLM response while tracking task state."""
        self.status = AgentStatus.BUSY
        task_id = self.create_task(task_description)
        full_response = ""
        try:
            async for token in self.think_stream(task_description,
                                                 task_id=task_id,
                                                 session_id=session_id):
                full_response += token
                yield token
            self.complete_task(task_id, {"output": full_response})
        except Exception as e:
            self.fail_task(task_id, str(e))
            raise
        finally:
            self.status = AgentStatus.IDLE

    async def _do_work(self, task_description: str, task_id: str = "",
                       session_id: str | None = None, **kwargs) -> dict:
        """Default: use LLM to handle the task. Override for domain-specific logic."""
        progress = kwargs.get("progress_callback", None)
        if progress:
            await progress("THINKING", "Generating LLM response...")

        response = await self.think(task_description, task_id=task_id,
                                    session_id=session_id)
        
        if progress:
            await progress("COMPLETED", "Task execution generated")
            
        return {"output": response}
