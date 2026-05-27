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

import json
import shlex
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
- 新闻摘要、外部信息搬运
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

    # Shared services — set once at startup via class methods
    _retriever = None      # HybridRetriever instance
    _skill_manager = None
    _compressor = None     # ConversationCompressor instance

    @classmethod
    def set_retriever(cls, retriever) -> None:
        cls._retriever = retriever

    @classmethod
    def set_skill_manager(cls, manager) -> None:
        cls._skill_manager = manager

    @classmethod
    def set_compressor(cls, compressor) -> None:
        cls._compressor = compressor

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

    MAX_SKILL_TOOL_ROUNDS = 4
    FRESH_WEB_SEARCH_TERMS = (
        "联网", "搜索", "查一下", "查找", "检索", "新闻", "最新", "今天",
        "实时", "进展", "动态", "近况", "recent", "latest", "today",
        "news", "search", "web",
    )
    FRESH_WEB_EXCLUDE_TERMS = ("天气", "几点", "日期", "星期几")

    async def think(self, prompt: str, task_id: str | None = None,
                    session_id: str | None = None,
                    temperature: float = 0.7) -> str:
        """Call LLM with smart memory injection."""
        if session_id and self._compressor:
            await self._compressor.compress_if_needed(
                self.agent_id, session_id, self._memory_store, self._llm
            )
        needs_fresh_web = self._needs_fresh_web_search(prompt)
        history = []
        if needs_fresh_web:
            # Freshness-sensitive answers should not be anchored by stale session turns.
            history = []
        elif session_id:
            history = self._memory_store.get_conversation(
                self.agent_id, session_id=session_id, limit=20)
        elif task_id:
            history = self._memory_store.get_conversation(
                self.agent_id, task_id=task_id, limit=10)

        # Build system prompt with memory + current date + response rules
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

        skill_snapshot = None
        skill_tools = []
        if self._skill_manager:
            skill_snapshot = self._skill_manager.get_snapshot(
                agent_id=self.agent_id,
                session_id=session_id or task_id,
            )
            skill_prompt = self._skill_manager.prompt_block(skill_snapshot)
            if skill_prompt:
                system += "\n\n" + skill_prompt
                skill_tools = self._skill_manager.tools_schema(skill_snapshot)

            fresh_result = await self._fresh_web_search_context(prompt, skill_snapshot)
            if fresh_result:
                system += "\n\n" + fresh_result

        self._memory_store.save_message(self.agent_id, "user", prompt,
                                        task_id=task_id, session_id=session_id)

        if skill_tools and skill_snapshot:
            try:
                response = await self._chat_with_skill_tools(
                    user_message=prompt,
                    system_prompt=system,
                    history=history,
                    tools=skill_tools,
                    skill_snapshot=skill_snapshot,
                    temperature=temperature,
                )
            except Exception as e:
                self._log(f"Skill tool loop failed, falling back to plain chat: {e}")
                response = await self._llm.chat(
                    user_message=prompt,
                    system_prompt=system,
                    history=history,
                    temperature=temperature,
                    agent_id=self.agent_id,
                )
        else:
            response = await self._llm.chat(
                user_message=prompt,
                system_prompt=system,
                history=history,
                temperature=temperature,
                agent_id=self.agent_id,
            )

        self._memory_store.save_message(self.agent_id, "assistant", response,
                                        task_id=task_id, session_id=session_id)
        return response

    async def think_stream(self, prompt: str, task_id: str | None = None,
                           session_id: str | None = None, temperature: float = 0.7):
        """Stream LLM response token by token, saving history to DB."""
        if session_id and self._compressor:
            await self._compressor.compress_if_needed(
                self.agent_id, session_id, self._memory_store, self._llm
            )
        needs_fresh_web = self._needs_fresh_web_search(prompt)
        history = []
        if not needs_fresh_web:
            if session_id:
                history = self._memory_store.get_conversation(
                    self.agent_id, session_id=session_id, limit=20)
            elif task_id:
                history = self._memory_store.get_conversation(
                    self.agent_id, task_id=task_id, limit=10)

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

        skill_snapshot = None
        skill_tools = []
        skill_prompt = ""
        if self._skill_manager:
            skill_snapshot = self._skill_manager.get_snapshot(
                agent_id=self.agent_id,
                session_id=session_id or task_id,
            )
            skill_prompt = self._skill_manager.prompt_block(skill_snapshot)
            skill_tools = self._skill_manager.tools_schema(skill_snapshot)
            fresh_result = await self._fresh_web_search_context(prompt, skill_snapshot)
            if fresh_result:
                system += "\n\n" + fresh_result

        self._memory_store.save_message(self.agent_id, "user", prompt,
                                        task_id=task_id, session_id=session_id)
        full_response = ""
        use_tool_flow = bool(skill_tools) and self._should_use_tool_calls(prompt, skill_snapshot)
        if use_tool_flow:
            system_with_tools = system
            if skill_prompt:
                system_with_tools += "\n\n" + skill_prompt
            try:
                full_response = await self._chat_with_skill_tools(
                    user_message=prompt,
                    system_prompt=system_with_tools,
                    history=history,
                    tools=skill_tools,
                    skill_snapshot=skill_snapshot,
                    temperature=temperature,
                )
                for i in range(0, len(full_response), 16):
                    yield full_response[i:i + 16]
            except Exception as e:
                self._log(f"Skill tool loop failed in stream, falling back to plain stream: {e}")
                async for token in self._llm.chat_stream(
                    user_message=prompt,
                    system_prompt=system,
                    history=history,
                    temperature=temperature,
                    agent_id=self.agent_id,
                ):
                    full_response += token
                    yield token
        else:
            async for token in self._llm.chat_stream(
                user_message=prompt,
                system_prompt=system,
                history=history,
                temperature=temperature,
                agent_id=self.agent_id,
            ):
                full_response += token
                yield token

        self._memory_store.save_message(self.agent_id, "assistant", full_response,
                                        task_id=task_id, session_id=session_id)

    async def _chat_with_skill_tools(
        self,
        user_message: str,
        system_prompt: str,
        history: list[dict],
        tools: list[dict],
        skill_snapshot,
        temperature: float,
    ) -> str:
        messages = self._llm.build_messages(user_message, system_prompt, history)
        response = ""

        for _ in range(self.MAX_SKILL_TOOL_ROUNDS):
            assistant_msg = await self._llm.chat_with_tools(
                messages=messages,
                tools=tools,
                temperature=temperature,
                agent_id=self.agent_id,
            )
            tool_calls = assistant_msg.get("tool_calls") or []
            if not tool_calls:
                response = assistant_msg.get("content") or ""
                break

            synthetic_tool_calls = bool(assistant_msg.get("_qiyeos_synthetic_tool_calls"))
            if synthetic_tool_calls:
                messages.append({
                    "role": "assistant",
                    "content": assistant_msg.get("_qiyeos_original_content") or "",
                })
                synthetic_results = []
            else:
                messages.append(assistant_msg)

            for call in tool_calls:
                function = call.get("function") or {}
                tool_name = function.get("name", "")
                raw_args = function.get("arguments") or "{}"
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except json.JSONDecodeError:
                    args = {}

                if (
                    tool_name
                    and tool_name not in {
                        self._skill_manager.READ_TOOL,
                        self._skill_manager.LIST_TOOL,
                        self._skill_manager.SHELL_TOOL,
                    }
                    and skill_snapshot
                    and skill_snapshot.get(tool_name)
                ):
                    args = {"name": tool_name}
                    tool_name = self._skill_manager.READ_TOOL

                result = await self._skill_manager.run_tool(skill_snapshot, tool_name, args)
                self._log(f"Skill tool: {tool_name}({args})")
                if synthetic_tool_calls:
                    synthetic_results.append(
                        f"Tool `{tool_name}` arguments:\n"
                        f"{json.dumps(args, ensure_ascii=False)}\n\n"
                        f"Tool result:\n{result}"
                    )
                else:
                    messages.append({
                        "role": "tool",
                        "tool_call_id": call.get("id", ""),
                        "content": result,
                    })

            if synthetic_tool_calls:
                messages.append({
                    "role": "user",
                    "content": (
                        "以下是刚才工具调用的执行结果。请基于这些结果继续完成用户请求；"
                        "如果信息还不够，可以继续调用可用工具。\n\n"
                        + "\n\n---\n\n".join(synthetic_results)
                    ),
                })
        else:
            messages.append({
                "role": "user",
                "content": "请基于已经读取到的技能说明和上下文，直接回答用户，不要继续调用工具。",
            })
            assistant_msg = await self._llm.chat_with_tools(
                messages=messages,
                tools=[],
                temperature=temperature,
                agent_id=self.agent_id,
            )
            response = assistant_msg.get("content") or ""

        return response

    def _needs_fresh_web_search(self, prompt: str) -> bool:
        text = (prompt or "").strip().lower()
        if not text:
            return False
        if any(term in text for term in self.FRESH_WEB_EXCLUDE_TERMS):
            return False
        return any(term in text for term in self.FRESH_WEB_SEARCH_TERMS)

    def _should_use_tool_calls(self, prompt: str, skill_snapshot) -> bool:
        if not self._skill_manager or not skill_snapshot:
            return False
        text = (prompt or "").strip().lower()
        if not text:
            return False

        for skill in skill_snapshot.skills:
            name = str(getattr(skill, "name", "")).strip().lower()
            if name and name in text:
                return True

        if skill_snapshot.get("weather"):
            weather_terms = ("天气", "气温", "温度", "预报", "weather", "forecast")
            if any(term in text for term in weather_terms):
                return True

        if skill_snapshot.get("websearch"):
            web_terms = ("搜索", "查找", "检索", "websearch", "search", "联网", "新闻", "最新")
            if any(term in text for term in web_terms):
                return True

        return False

    async def _fresh_web_search_context(self, prompt: str, skill_snapshot) -> str:
        if not self._skill_manager or not self._needs_fresh_web_search(prompt):
            return ""
        if not skill_snapshot or not skill_snapshot.get("websearch"):
            return ""

        command = f"/usr/local/bin/websearch --news {shlex.quote(prompt)}"
        result = await self._skill_manager.run_tool(
            skill_snapshot,
            self._skill_manager.SHELL_TOOL,
            {
                "skill": "websearch",
                "command": command,
                "timeout_seconds": 25,
            },
        )
        self._log(f"Fresh websearch prefetch: {command}")
        formatted_result = self._format_fresh_web_search_result(result)
        return (
            "=== Fresh Web Search Results ===\n"
            "The current user request is freshness-sensitive, so QiyeOS already "
            "ran the websearch skill before answering. Use these results as the "
            "primary source. Ignore stale prior-session search conclusions if they conflict. "
            "Do not claim an item happened today unless the result itself provides that date; "
            "otherwise call it a recent result. Only state facts supported by the numbered "
            "search results below, and include the source title or URL for each news item.\n\n"
            f"{formatted_result}\n"
            "=== End Fresh Web Search Results ==="
        )

    @staticmethod
    def _format_fresh_web_search_result(raw_result: str) -> str:
        marker = "Output:\n"
        payload = raw_result.split(marker, 1)[1].strip() if marker in raw_result else raw_result.strip()
        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            return raw_result

        lines = [
            f"Query: {data.get('query', '')}",
            f"Mode: {data.get('mode', '')}",
            f"Engines: {data.get('engines', '')}",
            f"Result count: {data.get('number_of_results', 0)}",
        ]
        attempts = data.get("attempts") or []
        if attempts:
            lines.append(f"Attempts: {json.dumps(attempts, ensure_ascii=False)[:1200]}")
        results = data.get("results") or []
        if not results:
            lines.append("No search results returned.")
            return "\n".join(lines)

        lines.append("Numbered results:")
        for index, item in enumerate(results[:10], start=1):
            title = str(item.get("title") or "").strip()
            url = str(item.get("url") or "").strip()
            content = " ".join(str(item.get("content") or "").split())
            engine = item.get("engine") or ""
            published = item.get("publishedDate") or "unknown"
            lines.extend([
                f"[{index}] {title}",
                f"URL: {url}",
                f"Engine: {engine}",
                f"Published: {published}",
                f"Snippet: {content[:500]}",
            ])
        return "\n".join(lines)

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
