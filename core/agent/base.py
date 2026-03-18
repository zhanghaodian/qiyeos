"""
Base Agent — foundation class for all agents in the OS.

Every agent has:
- Identity & role
- LLM reasoning capability (with smart memory injection)
- Access to collective memory
- Message handling capability
- Permission-gated operations
- Persistent task and conversation history
"""

import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any

from ..llm import LLMClient
from ..memory import CollectiveMemory, MemoryStore
from ..memory.store import MemoryEntry
from ..auth.permissions import PermissionManager
from ..auth.roles import Permission
from ..auth.policy import PolicyEngine
from ..messaging.bus import MessageBus
from ..messaging.models import Message, MessageType


RELEVANCE_PROMPT = """判断以下任务是否需要参考历史知识来回答。如果需要，提取1-3个检索关键词。

任务: {task}

返回JSON（不要markdown）:
{{"need_memory": true/false, "keywords": ["关键词1"], "reason": "简要原因"}}

判断标准:
- 如果是闲聊、问天气、打招呼等通用问题 → need_memory: false
- 如果涉及业务数据、之前的分析、历史记录 → need_memory: true
- 如果任务明确提到"之前"、"上次"、"历史"等 → need_memory: true"""


MEMORY_DECISION_PROMPT = """你刚完成了一个任务。请严格判断结果是否包含对其他团队成员有价值的跨领域信息，值得写入团队共享知识库。

任务: {task}
结果摘要: {result}

返回JSON（不要markdown）:
{{"should_share": true/false, "summary": "一句话摘要(如果should_share为true)", "tags": ["标签1"], "reason": "判断原因"}}

必须共享（should_share: true）:
- 发现了具体的业务风险或异常（如"退款率环比上升12%"、"用户X已投诉3次"）
- 跨部门有影响的结论（如客服发现的问题，销售/舆情也需要知道）
- 可复用的解决方案或决策（如"物流延迟问题已切换到B供应商"）

不要共享（should_share: false）:
- 闲聊、通用知识、打招呼、问天气
- 对单个用户的简单回答（如"你的退款预计3天到账"）
- 新闻摘要、外部信息搬运（技能返回的结果不需要存）
- 执行计划、中间步骤、调度日志
- 没有具体数据支撑的笼统建议

注意：宁可漏存也不要多存。只有真正有跨团队复用价值的信息才值得共享。"""


class AgentStatus(Enum):
    IDLE = "idle"
    BUSY = "busy"
    WAITING = "waiting"
    ERROR = "error"
    STOPPED = "stopped"


@dataclass
class TaskRecord:
    task_id: str
    description: str
    status: str = "pending"
    result: Any = None
    started_at: float = 0
    completed_at: float = 0


class BaseAgent:
    """Base class for all agents in QiyeOS."""

    SYSTEM_PROMPT: str = "You are a helpful AI agent."

    # Shared registries — set once at startup via class methods
    _skill_registry = None
    _retriever = None  # HybridRetriever instance

    @classmethod
    def set_skill_registry(cls, registry) -> None:
        cls._skill_registry = registry

    @classmethod
    def set_retriever(cls, retriever) -> None:
        cls._retriever = retriever

    def __init__(
        self,
        agent_id: str,
        name: str,
        role_name: str,
        llm: LLMClient,
        memory_store: MemoryStore,
        collective: CollectiveMemory,
        permissions: PermissionManager,
        policy: PolicyEngine,
        bus: MessageBus,
    ):
        self.agent_id = agent_id
        self.name = name
        self.role_name = role_name
        self.status = AgentStatus.IDLE
        self.created_at = time.time()

        self._llm = llm
        self._memory_store = memory_store
        self._collective = collective
        self._permissions = permissions
        self._policy = policy
        self._bus = bus

        self._tasks: dict[str, TaskRecord] = {}
        self._task_counter = 0
        self._logs: list[str] = []

        self._permissions.assign_role(agent_id, role_name)
        self._bus.register(agent_id, self._handle_message)

    # ── LLM ──

    MAX_SKILL_ROUNDS = 3  # prevent infinite skill-call loops

    async def think(self, prompt: str, task_id: str | None = None,
                    temperature: float = 0.7) -> str:
        """Call LLM with smart memory injection and skill calling support."""
        history = []
        if task_id:
            history = self._memory_store.get_conversation(self.agent_id, task_id, limit=10)

        # Build system prompt with memory + skills + current date + response rules
        now = datetime.now()
        system = self.SYSTEM_PROMPT + f"\n\n当前时间: {now.strftime('%Y-%m-%d %H:%M')}（{['星期一','星期二','星期三','星期四','星期五','星期六','星期日'][now.weekday()]}）"
        system += """

回复通用规则（所有Agent必须遵守）:
- 直接回答用户的问题，不要过度包装成"报告"或"研判"
- 回复的详细程度必须匹配用户需求：用户要列表就给列表，要分析就写分析，问简单问题就简短回答
- 不要主动添加用户没有要求的内容，如"下一步建议"、"替代方案"、"可执行建议"、"附录"等
- 不要使用过多的表格、emoji装饰、分隔线，保持干净简洁
- 严禁编造数据、新闻或事实。没有真实数据就如实说明"""
        memory_context = await self._fetch_relevant_memory(prompt)
        if memory_context:
            system += "\n\n" + memory_context

        # Inject available skills into system prompt
        if self._skill_registry:
            skill_block = self._skill_registry.get_prompt_block()
            if skill_block:
                system += "\n\n" + skill_block

        self._memory_store.save_message(self.agent_id, "user", prompt, task_id)

        # LLM call with skill-calling loop
        response = await self._llm.chat(
            user_message=prompt,
            system_prompt=system,
            history=history,
            temperature=temperature,
            agent_id=self.agent_id,
        )

        # Check if LLM wants to call a skill (up to MAX_SKILL_ROUNDS)
        for _ in range(self.MAX_SKILL_ROUNDS):
            if not self._skill_registry:
                break
            call = self._skill_registry.parse_skill_call(response)
            if not call:
                break

            skill_name = call["skill"]
            params = call["params"]
            self._log(f"Skill call: {skill_name}({params})")

            skill_result = await self._skill_registry.execute(skill_name, params)
            self._log(f"Skill result: {skill_result[:100]}...")

            # Feed skill result back to LLM for final answer
            is_error = skill_result.startswith("[错误]") or "暂时无法" in skill_result or "暂未获取" in skill_result or "请稍后重试" in skill_result
            if is_error:
                skill_msg = (
                    f"[技能 {skill_name} 调用失败]\n{skill_result}\n\n"
                    f"技能未能获取到数据。请如实告知用户当前无法获取该信息，不要编造任何内容。"
                    f"你可以建议用户稍后重试，或尝试调用其他技能（如 web_search）获取相关信息。"
                )
            else:
                skill_msg = f"[技能 {skill_name} 返回结果]\n{skill_result}\n\n请基于以上信息为用户组织完整的回答，不要添加技能未提供的虚构内容。"
            history.append({"role": "assistant", "content": response})
            history.append({"role": "user", "content": skill_msg})

            response = await self._llm.chat(
                user_message=skill_msg,
                system_prompt=system,
                history=history[:-1],  # history already includes prior turns
                temperature=temperature,
                agent_id=self.agent_id,
            )

        self._memory_store.save_message(self.agent_id, "assistant", response, task_id)
        return response

    async def _fetch_relevant_memory(self, task: str) -> str:
        """Fetch relevant shared memories using hybrid retrieval (BM25 + embedding)."""
        # If hybrid retriever is available, use it
        if self._retriever:
            return await self._fetch_memory_hybrid(task)

        # Fallback: old keyword-based approach
        return await self._fetch_memory_legacy(task)

    async def _fetch_memory_hybrid(self, task: str) -> str:
        """Use BM25 + cosine similarity to find relevant memories."""
        try:
            results = await self._retriever.search(task, top_k=5)
        except Exception as e:
            self._log(f"Hybrid retrieval failed: {e}, falling back to legacy")
            return await self._fetch_memory_legacy(task)

        if not results:
            return ""

        parts = ["=== Related Knowledge from Team ==="]
        for m in results:
            parts.append(f"[{m.agent_id}] {m.key}: {m.value[:300]}")
        parts.append("=== End Knowledge ===")

        self._log(f"Memory injected (hybrid): {len(results)} entries")
        return "\n".join(parts)

    async def _fetch_memory_legacy(self, task: str) -> str:
        """Legacy keyword-based memory retrieval as fallback."""
        all_shared = self.recall_shared()
        if not all_shared:
            return ""

        try:
            decision = await self._llm.chat_json(
                user_message=RELEVANCE_PROMPT.format(task=task[:200]),
                system_prompt="You are a relevance judge. Respond in JSON only.",
                temperature=0.1,
                agent_id=self.agent_id,
            )
        except Exception:
            self._log("Memory relevance check failed, skipping")
            return ""

        if not decision.get("need_memory", False):
            self._log(f"Memory skip: {decision.get('reason', 'not needed')}")
            return ""

        keywords = decision.get("keywords", [])
        self._log(f"Memory search (legacy): keywords={keywords}")

        relevant = []
        if keywords:
            for kw in keywords:
                matches = self.recall_shared(tags=[kw])
                relevant.extend(matches)

        if not relevant and keywords:
            for mem in all_shared:
                for kw in keywords:
                    if kw in mem.value or kw in mem.key:
                        relevant.append(mem)
                        break

        if not relevant:
            return ""

        seen = set()
        unique = []
        for m in relevant:
            if m.key not in seen:
                seen.add(m.key)
                unique.append(m)

        parts = ["=== Related Knowledge from Team ==="]
        for m in unique[:5]:
            parts.append(f"[{m.agent_id}] {m.key}: {m.value[:300]}")
        parts.append("=== End Knowledge ===")

        self._log(f"Memory injected (legacy): {len(unique[:5])} entries")
        return "\n".join(parts)

    async def think_json(self, prompt: str, task_id: str | None = None) -> dict:
        """Call LLM expecting JSON (no memory injection for structured calls)."""
        history = []
        if task_id:
            history = self._memory_store.get_conversation(self.agent_id, task_id, limit=10)

        return await self._llm.chat_json(
            user_message=prompt,
            system_prompt=self.SYSTEM_PROMPT,
            history=history,
            agent_id=self.agent_id,
        )

    # ── Smart Memory Storage ──

    async def auto_remember(self, task: str, result: str) -> None:
        """Let LLM decide if this result is worth sharing to the team."""
        try:
            decision = await self._llm.chat_json(
                user_message=MEMORY_DECISION_PROMPT.format(
                    task=task[:200],
                    result=result[:500],
                ),
                system_prompt="You are a knowledge manager. Respond in JSON only.",
                temperature=0.1,
                agent_id=self.agent_id,
            )
        except Exception:
            self._log("Memory decision failed, skipping")
            return

        if not decision.get("should_share", False):
            self._log(f"Memory skip store: {decision.get('reason', 'not valuable')}")
            return

        summary = decision.get("summary", result[:200])
        tags = decision.get("tags", [])

        await self.remember(
            key=f"{self.agent_id}_insight_{self._task_counter}",
            value=summary,
            scope="shared",
            tags=tags,
        )
        self._log(f"Memory shared: tags={tags}")

    # ── Memory Operations ──

    async def remember(self, key: str, value: str, scope: str = "private",
                       tags: list[str] | None = None) -> None:
        perm = Permission.MEMORY_WRITE_SHARED if scope == "shared" else Permission.MEMORY_WRITE_OWN
        self._permissions.require(self.agent_id, perm, f"remember({key})")

        if scope == "shared":
            self._collective.publish(self.agent_id, key, value, tags=tags)
            # Compute embedding for shared memories (async)
            if self._retriever:
                try:
                    entry = self._memory_store.get(self.agent_id, key)
                    if entry:
                        await self._retriever.index_entry(entry)
                        self._log(f"Embedding indexed: {key}")
                except Exception:
                    self._log(f"Embedding index failed for: {key}")
        else:
            entry = MemoryEntry(
                key=key, value=value, agent_id=self.agent_id,
                scope=scope, tags=tags or [],
            )
            self._memory_store.put(entry)
        self._log(f"Remembered: {key} (scope={scope})")

    def recall(self, key: str) -> str | None:
        self._permissions.require(self.agent_id, Permission.MEMORY_READ_OWN, f"recall({key})")
        entry = self._memory_store.get(self.agent_id, key)
        return entry.value if entry else None

    def recall_shared(self, tags: list[str] | None = None) -> list[MemoryEntry]:
        self._permissions.require(self.agent_id, Permission.MEMORY_READ_SHARED, "recall_shared")
        return self._collective.recall(tags=tags)

    # ── Messaging ──

    async def send_message(self, receiver_id: str, msg_type: MessageType,
                           payload: dict) -> None:
        self._permissions.require(self.agent_id, Permission.MSG_SEND, f"send_to({receiver_id})")
        allowed, reason = self._policy.enforce(self.agent_id)
        if not allowed:
            raise RuntimeError(f"Policy denied: {reason}")

        msg = Message(
            sender_id=self.agent_id, receiver_id=receiver_id,
            msg_type=msg_type, payload=payload,
        )
        await self._bus.send(msg)
        self._log(f"Sent {msg_type.value} to {receiver_id}")

    async def broadcast(self, msg_type: MessageType, payload: dict) -> None:
        self._permissions.require(self.agent_id, Permission.MSG_SEND, "broadcast")
        msg = Message(
            sender_id=self.agent_id, receiver_id="*",
            msg_type=msg_type, payload=payload,
        )
        await self._bus.send(msg)
        self._log(f"Broadcast {msg_type.value}")

    async def _handle_message(self, message: Message) -> None:
        self._log(f"Received {message.msg_type.value} from {message.sender_id}")

    # ── Task Management ──

    def create_task(self, description: str, parent_task_id: str | None = None) -> str:
        self._task_counter += 1
        task_id = f"{self.agent_id}_task_{self._task_counter}"
        self._tasks[task_id] = TaskRecord(
            task_id=task_id, description=description, started_at=time.time()
        )
        self._memory_store.log_task_start(task_id, self.agent_id, description, parent_task_id)
        self._log(f"Created task: {task_id} - {description}")
        return task_id

    def complete_task(self, task_id: str, result: Any = None) -> None:
        task = self._tasks.get(task_id)
        if task:
            task.status = "completed"
            task.result = result
            task.completed_at = time.time()
            self._memory_store.log_task_complete(task_id, str(result)[:2000])
            self._log(f"Completed task: {task_id}")

    def fail_task(self, task_id: str, error: str) -> None:
        task = self._tasks.get(task_id)
        if task:
            task.status = "failed"
            task.result = {"error": error}
            task.completed_at = time.time()
            self._memory_store.log_task_fail(task_id, error)
            self._log(f"Failed task: {task_id} - {error}")

    async def execute(self, task_description: str, **kwargs) -> dict:
        raise NotImplementedError

    def _log(self, message: str) -> None:
        self._logs.append(f"[{self.agent_id}] {message}")

    def get_logs(self, limit: int = 50) -> list[str]:
        return self._logs[-limit:]

    def get_status_info(self) -> dict:
        active_tasks = sum(1 for t in self._tasks.values() if t.status == "running")
        return {
            "agent_id": self.agent_id,
            "name": self.name,
            "role": self.role_name,
            "status": self.status.value,
            "active_tasks": active_tasks,
            "total_tasks": len(self._tasks),
            "log_count": len(self._logs),
        }
