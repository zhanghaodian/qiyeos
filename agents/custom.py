"""
Custom Agent — user-defined agent with dynamic system prompt.
"""

from core.agent.worker import WorkerAgent


class CustomAgent(WorkerAgent):
    """User-created agent with a custom system prompt and optional data context."""

    def __init__(self, system_prompt: str, description: str = "", **kwargs):
        # Set the dynamic SYSTEM_PROMPT *before* super().__init__
        self.SYSTEM_PROMPT = system_prompt
        self._description = description
        super().__init__(**kwargs)

    async def _do_work(self, task_description: str, task_id: str = "",
                       session_id: str | None = None, **kwargs) -> dict:
        self._log(f"Processing task: {task_description}")

        response = await self.think(task_description, task_id=task_id,
                                    session_id=session_id)
        await self.auto_remember(task_description, response)

        return {"output": response, "agent": self.agent_id}
