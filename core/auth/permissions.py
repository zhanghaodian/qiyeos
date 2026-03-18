"""
Permission Manager — enforces access control for agent operations.

Every action in the system goes through permission checks.
Provides audit logging for all permission decisions.
"""

import time
from dataclasses import dataclass, field

from .roles import Role, Permission, RoleManager


@dataclass
class AuditEntry:
    timestamp: float
    agent_id: str
    action: str
    permission: str
    granted: bool
    reason: str


class PermissionManager:
    """Centralized permission enforcement with audit trail."""

    def __init__(self, role_manager: RoleManager):
        self.role_manager = role_manager
        self._agent_roles: dict[str, str] = {}  # agent_id -> role_name
        self._audit_log: list[AuditEntry] = []

    def assign_role(self, agent_id: str, role_name: str) -> bool:
        role = self.role_manager.get(role_name)
        if role is None:
            return False
        self._agent_roles[agent_id] = role_name
        self._log(agent_id, "role_assigned", role_name, True, f"Assigned role: {role_name}")
        return True

    def check(self, agent_id: str, permission: Permission, context: str = "") -> bool:
        role_name = self._agent_roles.get(agent_id)
        if role_name is None:
            self._log(agent_id, context, permission.value, False, "No role assigned")
            return False

        role = self.role_manager.get(role_name)
        if role is None:
            self._log(agent_id, context, permission.value, False, f"Role '{role_name}' not found")
            return False

        granted = role.has_permission(permission)
        reason = "Permission granted" if granted else f"Role '{role_name}' lacks {permission.value}"
        self._log(agent_id, context, permission.value, granted, reason)
        return granted

    def require(self, agent_id: str, permission: Permission, context: str = "") -> None:
        """Check permission and raise if denied."""
        if not self.check(agent_id, permission, context):
            raise PermissionError(
                f"Agent '{agent_id}' denied permission '{permission.value}' for: {context}"
            )

    def get_role(self, agent_id: str) -> Role | None:
        role_name = self._agent_roles.get(agent_id)
        if role_name:
            return self.role_manager.get(role_name)
        return None

    def get_audit_log(self, agent_id: str | None = None,
                      limit: int = 100) -> list[AuditEntry]:
        logs = self._audit_log
        if agent_id:
            logs = [e for e in logs if e.agent_id == agent_id]
        return logs[-limit:]

    def get_denied_entries(self, limit: int = 50) -> list[AuditEntry]:
        return [e for e in self._audit_log if not e.granted][-limit:]

    def _log(self, agent_id: str, action: str, permission: str,
             granted: bool, reason: str) -> None:
        self._audit_log.append(AuditEntry(
            timestamp=time.time(),
            agent_id=agent_id,
            action=action,
            permission=permission,
            granted=granted,
            reason=reason,
        ))
