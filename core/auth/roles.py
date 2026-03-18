"""
Role definitions for the Agent OS RBAC system.

Roles define what an agent can do and what data it can access.
"""

from dataclasses import dataclass, field
from enum import Enum


class Permission(Enum):
    # Memory permissions
    MEMORY_READ_OWN = "memory:read:own"
    MEMORY_WRITE_OWN = "memory:write:own"
    MEMORY_READ_SHARED = "memory:read:shared"
    MEMORY_WRITE_SHARED = "memory:write:shared"
    MEMORY_READ_ALL = "memory:read:all"
    MEMORY_DELETE = "memory:delete"

    # Agent permissions
    AGENT_SPAWN = "agent:spawn"
    AGENT_KILL = "agent:kill"
    AGENT_LIST = "agent:list"

    # Task permissions
    TASK_CREATE = "task:create"
    TASK_ASSIGN = "task:assign"
    TASK_EXECUTE = "task:execute"
    TASK_CANCEL = "task:cancel"

    # Message permissions
    MSG_SEND = "msg:send"
    MSG_BROADCAST = "msg:broadcast"
    MSG_READ = "msg:read"

    # Data scope permissions
    DATA_CUSTOMER = "data:customer"
    DATA_SALES = "data:sales"
    DATA_FINANCE = "data:finance"
    DATA_INTERNAL = "data:internal"

    # System permissions
    SYS_CONFIG = "sys:config"
    SYS_AUDIT = "sys:audit"
    SYS_DASHBOARD = "sys:dashboard"


@dataclass
class Role:
    name: str
    description: str
    permissions: set[Permission] = field(default_factory=set)
    max_memory_mb: int = 100
    max_tasks_concurrent: int = 5
    priority: int = 0  # higher = more priority

    def has_permission(self, perm: Permission) -> bool:
        return perm in self.permissions


class RoleManager:
    """Manages role definitions and provides preset roles."""

    def __init__(self):
        self._roles: dict[str, Role] = {}
        self._init_default_roles()

    def _init_default_roles(self):
        self.register(Role(
            name="master",
            description="Master agent — full system control",
            permissions=set(Permission),
            max_memory_mb=512,
            max_tasks_concurrent=50,
            priority=100,
        ))

        self.register(Role(
            name="worker",
            description="Standard worker agent",
            permissions={
                Permission.MEMORY_READ_OWN, Permission.MEMORY_WRITE_OWN,
                Permission.MEMORY_READ_SHARED, Permission.MEMORY_WRITE_SHARED,
                Permission.TASK_EXECUTE, Permission.MSG_SEND, Permission.MSG_READ,
            },
            max_memory_mb=100,
            max_tasks_concurrent=5,
            priority=10,
        ))

        self.register(Role(
            name="customer_service",
            description="Customer service agent — access to customer data",
            permissions={
                Permission.MEMORY_READ_OWN, Permission.MEMORY_WRITE_OWN,
                Permission.MEMORY_READ_SHARED, Permission.MEMORY_WRITE_SHARED,
                Permission.TASK_EXECUTE, Permission.MSG_SEND, Permission.MSG_READ,
                Permission.DATA_CUSTOMER,
            },
            max_memory_mb=200,
            max_tasks_concurrent=10,
            priority=20,
        ))

        self.register(Role(
            name="sales",
            description="Sales agent — access to sales and customer data",
            permissions={
                Permission.MEMORY_READ_OWN, Permission.MEMORY_WRITE_OWN,
                Permission.MEMORY_READ_SHARED, Permission.MEMORY_WRITE_SHARED,
                Permission.TASK_EXECUTE, Permission.MSG_SEND, Permission.MSG_READ,
                Permission.DATA_CUSTOMER, Permission.DATA_SALES,
            },
            max_memory_mb=200,
            max_tasks_concurrent=8,
            priority=20,
        ))

        self.register(Role(
            name="analyst",
            description="Analyst agent — read access to all data domains",
            permissions={
                Permission.MEMORY_READ_OWN, Permission.MEMORY_WRITE_OWN,
                Permission.MEMORY_READ_SHARED, Permission.MEMORY_WRITE_SHARED,
                Permission.MEMORY_READ_ALL,
                Permission.TASK_EXECUTE, Permission.MSG_SEND, Permission.MSG_READ,
                Permission.DATA_CUSTOMER, Permission.DATA_SALES,
                Permission.DATA_FINANCE, Permission.DATA_INTERNAL,
                Permission.SYS_DASHBOARD,
            },
            max_memory_mb=300,
            max_tasks_concurrent=3,
            priority=30,
        ))

        self.register(Role(
            name="viewer",
            description="Read-only observer",
            permissions={
                Permission.MEMORY_READ_OWN, Permission.MEMORY_READ_SHARED,
                Permission.MSG_READ, Permission.AGENT_LIST, Permission.SYS_DASHBOARD,
            },
            max_memory_mb=50,
            max_tasks_concurrent=0,
            priority=0,
        ))

    def register(self, role: Role) -> None:
        self._roles[role.name] = role

    def get(self, name: str) -> Role | None:
        return self._roles.get(name)

    def list_roles(self) -> list[Role]:
        return list(self._roles.values())
