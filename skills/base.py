"""
BaseSkill — abstract interface for all agent skills.

Each skill has:
- name: unique identifier (e.g. "weather", "news")
- description: what it does (shown to LLM so it can decide when to use)
- parameters: list of param dicts with name, description, required
- execute(): async function that runs the skill and returns a result string
"""

from abc import ABC, abstractmethod


class BaseSkill(ABC):
    name: str = ""
    description: str = ""
    parameters: list[dict] = []

    @abstractmethod
    async def execute(self, **kwargs) -> str:
        """Run the skill with given parameters. Returns a text result for LLM consumption."""
        ...

    def get_schema(self) -> dict:
        """Return skill metadata for prompt injection."""
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
        }
