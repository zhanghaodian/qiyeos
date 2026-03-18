"""
Policy Engine — high-level policy rules beyond simple RBAC.

Supports:
- Rate limiting per agent
- Data isolation policies
- Cross-agent access policies
"""

import time
from dataclasses import dataclass, field


@dataclass
class RateLimit:
    max_calls: int
    window_seconds: float
    _calls: list[float] = field(default_factory=list)

    def allow(self) -> bool:
        now = time.time()
        self._calls = [t for t in self._calls if now - t < self.window_seconds]
        if len(self._calls) >= self.max_calls:
            return False
        self._calls.append(now)
        return True


@dataclass
class DataIsolationPolicy:
    """Defines which agents can access which data domains."""
    agent_id: str
    allowed_domains: set[str] = field(default_factory=set)
    denied_domains: set[str] = field(default_factory=set)

    def can_access(self, domain: str) -> bool:
        if domain in self.denied_domains:
            return False
        if self.allowed_domains and domain not in self.allowed_domains:
            return False
        return True


class PolicyEngine:
    """Evaluates policies beyond simple role-based permissions."""

    def __init__(self):
        self._rate_limits: dict[str, RateLimit] = {}
        self._isolation_policies: dict[str, DataIsolationPolicy] = {}

    def set_rate_limit(self, agent_id: str, max_calls: int = 100,
                       window_seconds: float = 60.0) -> None:
        self._rate_limits[agent_id] = RateLimit(max_calls, window_seconds)

    def check_rate_limit(self, agent_id: str) -> bool:
        rl = self._rate_limits.get(agent_id)
        if rl is None:
            return True
        return rl.allow()

    def set_data_isolation(self, agent_id: str,
                           allowed: set[str] | None = None,
                           denied: set[str] | None = None) -> None:
        self._isolation_policies[agent_id] = DataIsolationPolicy(
            agent_id=agent_id,
            allowed_domains=allowed or set(),
            denied_domains=denied or set(),
        )

    def check_data_access(self, agent_id: str, domain: str) -> bool:
        policy = self._isolation_policies.get(agent_id)
        if policy is None:
            return True
        return policy.can_access(domain)

    def enforce(self, agent_id: str, domain: str | None = None) -> tuple[bool, str]:
        """Run all policy checks, return (allowed, reason)."""
        if not self.check_rate_limit(agent_id):
            return False, f"Rate limit exceeded for agent '{agent_id}'"
        if domain and not self.check_data_access(agent_id, domain):
            return False, f"Agent '{agent_id}' denied access to domain '{domain}'"
        return True, "Policy check passed"
