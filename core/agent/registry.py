"""
Agent Registry — tracks all agents in the system.
"""

from .base import BaseAgent, AgentStatus


class AgentRegistry:
    """Central registry for all active agents."""

    def __init__(self):
        self._agents: dict[str, BaseAgent] = {}

    def register(self, agent: BaseAgent) -> None:
        self._agents[agent.agent_id] = agent

    def unregister(self, agent_id: str) -> None:
        agent = self._agents.pop(agent_id, None)
        if agent:
            agent.status = AgentStatus.STOPPED

    def get(self, agent_id: str) -> BaseAgent | None:
        return self._agents.get(agent_id)

    def list_agents(self) -> list[BaseAgent]:
        return list(self._agents.values())

    def get_by_role(self, role_name: str) -> list[BaseAgent]:
        return [a for a in self._agents.values() if a.role_name == role_name]

    def get_idle_agents(self) -> list[BaseAgent]:
        return [a for a in self._agents.values() if a.status == AgentStatus.IDLE]

    def get_status_summary(self) -> dict:
        summary = {"total": len(self._agents), "by_status": {}, "by_role": {}}
        for agent in self._agents.values():
            s = agent.status.value
            summary["by_status"][s] = summary["by_status"].get(s, 0) + 1
            r = agent.role_name
            summary["by_role"][r] = summary["by_role"].get(r, 0) + 1
        return summary
