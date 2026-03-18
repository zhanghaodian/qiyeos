"""
Master Agent — the brain of the Agent OS.

Uses LLM to:
- Analyze incoming tasks and decompose them into subtasks
- Decide which agent role should handle each subtask
- Aggregate results from workers and produce final summary
"""

import asyncio
import json
import uuid

from .base import BaseAgent, AgentStatus
from .registry import AgentRegistry
from ..messaging.models import Message, MessageType


ROUTING_PROMPT = """你是企业级Agent OS的路由器。判断用户输入属于哪种类型，返回JSON。

返回严格的JSON格式（不要markdown）:
{{"type": "chat" 或 "task", "reason": "简要原因"}}

判断标准:
- "chat": 闲聊、问候、简单问答、信息查询类问题。包括但不限于:
  · 打招呼（你好、哈喽）
  · 查天气、查新闻、搜索信息
  · 问时间、问路线
  · 简单知识问答
  · 任何可以通过搜索/技能直接回答的问题
- "task": 需要调用专业Agent进行深度分析的业务任务。包括:
  · 分析投诉数据、生成业务报告
  · 监控品牌舆情、分析销售趋势
  · 需要跨部门协作的复杂任务

关键区分: 如果用户只是想获取信息（查新闻、查天气、搜索某个话题），归为"chat"；只有需要专业Agent深度分析的才归为"task"。"""


PLANNING_PROMPT = """你是企业级Agent OS的主控Agent，负责任务分解和调度。

当前可用的Agent角色:
{available_roles}

请分析以下任务，将其分解为可以分派给不同Agent的子任务。

返回严格的JSON格式:
{{
  "analysis": "对任务的简要分析",
  "subtasks": [
    {{
      "description": "具体的子任务描述，要足够详细让执行Agent理解",
      "target_role": "目标角色名称(必须是上面列出的角色之一)",
      "priority": 1
    }}
  ]
}}

注意:
- 每个子任务的description要具体、可执行
- target_role必须是可用角色之一
- priority: 1=高优先级, 2=中, 3=低
- 合理分配，不要所有任务都给同一个角色"""


AGGREGATION_PROMPT = """你是企业级Agent OS的主控Agent。以下是各个子Agent针对任务的执行结果。

原始任务: {task}

各Agent执行结果:
{results}

请综合以上结果，直接回答用户的原始任务。要求:
1. 整合各Agent的输出，去除重复内容
2. 回复风格必须匹配用户需求——用户要列表就给列表，要分析就写分析，要简短就简短
3. 不要把回复包装成"报告"、"研判"等格式，除非用户明确要求
4. 不要添加用户没有要求的额外内容（如"下一步建议"、"替代方案"等）
5. 用中文回复"""


class MasterAgent(BaseAgent):
    """Master agent that uses LLM to plan and coordinate worker agents."""

    SYSTEM_PROMPT = (
        "你是QiyeOS企业级Agent操作系统的主控Agent。\n"
        "你有两种模式：\n"
        "1. 对话模式：用户闲聊、打招呼、查天气、查新闻、搜索信息等简单问题时，直接处理。"
        "你可以调用技能（如web_search、weather）来获取实时信息，然后直接回答用户。\n"
        "2. 任务模式：用户提出需要深度分析的业务需求时，你分解任务并调度专业Agent执行。\n"
        "当前是对话模式时，不要提及任务分解、Agent调度等内部机制，像正常AI助手一样回复即可。"
    )

    def __init__(self, registry: AgentRegistry, **kwargs):
        super().__init__(**kwargs)
        self.registry = registry

    async def execute(self, task_description: str, **kwargs) -> dict:
        self.status = AgentStatus.BUSY
        task_id = self.create_task(task_description)

        # Step 0: Route — is this chat or a real task?
        is_task = await self._route(task_description)
        if not is_task:
            self._log(f"Chat mode: {task_description}")
            reply = await self.think(task_description, task_id=task_id)
            self.complete_task(task_id, reply)
            self.status = AgentStatus.IDLE
            return {
                "task": task_description,
                "total_subtasks": 0,
                "succeeded": 0,
                "failed": 0,
                "results": [],
                "errors": [],
                "summary": reply,
            }

        self._log(f"Planning task: {task_description}")

        # Step 1: LLM-based planning
        subtasks = await self._plan(task_description, task_id)
        self._log(f"Decomposed into {len(subtasks)} subtasks")

        # Store plan in private memory (only master needs it)
        await self.remember(
            key=f"plan_{task_id}",
            value=json.dumps(subtasks, ensure_ascii=False),
            scope="private",
            tags=["plan"],
        )

        # Step 2: Dispatch subtasks to workers
        results = await self._dispatch(subtasks, parent_task_id=task_id)

        # Step 3: LLM-based aggregation
        final = await self._aggregate(task_description, results, task_id)
        self.complete_task(task_id, final)

        self.status = AgentStatus.IDLE
        return final

    async def _route(self, task_description: str) -> bool:
        """Quick LLM check: is this a business task or just chat?"""
        try:
            result = await self._llm.chat_json(
                user_message=ROUTING_PROMPT + f"\n\n用户输入: {task_description}",
                system_prompt="You are a router. Respond in JSON only.",
                temperature=0.1,
                agent_id=self.agent_id,
            )
            is_task = result.get("type") == "task"
            self._log(f"Route: {'task' if is_task else 'chat'} — {result.get('reason', '')}")
            return is_task
        except Exception:
            # If routing fails, assume it's a task
            return True

    async def _plan(self, task_description: str, task_id: str) -> list[dict]:
        """Use LLM to decompose the task."""
        # Build available roles description
        agents = self.registry.list_agents()
        role_lines = []
        seen_roles = set()
        for agent in agents:
            if agent.agent_id == self.agent_id:
                continue
            if agent.role_name not in seen_roles:
                seen_roles.add(agent.role_name)
                role_lines.append(f"- {agent.role_name}: {agent.name} (agent_id: {agent.agent_id})")

        prompt = PLANNING_PROMPT.format(
            available_roles="\n".join(role_lines)
        ) + f"\n\n任务: {task_description}"

        try:
            result = await self.think_json(prompt, task_id=task_id)
            subtasks = result.get("subtasks", [])
            if subtasks:
                return subtasks
        except Exception as e:
            self._log(f"LLM planning failed: {e}, using fallback")

        # Fallback: send entire task to a general worker
        return [{"description": task_description, "target_role": "analyst", "priority": 1}]

    async def _dispatch(self, subtasks: list[dict], parent_task_id: str = "") -> list[dict]:
        tasks = [self._dispatch_one(st, parent_task_id) for st in subtasks]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        return [
            r if not isinstance(r, Exception) else {"error": str(r)}
            for r in results
        ]

    async def _dispatch_one(self, subtask: dict, parent_task_id: str = "") -> dict:
        target_role = subtask["target_role"]
        candidates = self.registry.get_by_role(target_role)

        if not candidates:
            candidates = [
                a for a in self.registry.get_idle_agents()
                if a.agent_id != self.agent_id
            ]

        if not candidates:
            return {"error": f"No available agent for role '{target_role}'"}

        agent = candidates[0]
        self._log(f"Dispatching to {agent.agent_id}: {subtask['description'][:60]}...")

        correlation_id = str(uuid.uuid4())
        await self.send_message(
            receiver_id=agent.agent_id,
            msg_type=MessageType.TASK_REQUEST,
            payload={
                "description": subtask["description"],
                "correlation_id": correlation_id,
                "priority": subtask.get("priority", 1),
            },
        )

        try:
            result = await agent.execute(subtask["description"])
            return {"agent": agent.agent_id, "agent_name": agent.name, "result": result}
        except Exception as e:
            return {"agent": agent.agent_id, "error": str(e)}

    async def _aggregate(self, task_description: str, results: list[dict],
                         task_id: str) -> dict:
        successes = [r for r in results if "error" not in r]
        failures = [r for r in results if "error" in r]

        # Build results text for LLM
        result_parts = []
        for r in successes:
            agent_name = r.get("agent_name", r.get("agent", "unknown"))
            output = r.get("result", {}).get("output", str(r.get("result", "")))
            result_parts.append(f"[{agent_name}]:\n{output}")
        for r in failures:
            result_parts.append(f"[{r.get('agent', 'unknown')}]: ERROR - {r.get('error')}")

        # Use LLM to generate final summary
        prompt = AGGREGATION_PROMPT.format(
            task=task_description,
            results="\n\n".join(result_parts),
        )

        try:
            summary = await self.think(prompt, task_id=task_id)
        except Exception as e:
            self._log(f"LLM aggregation failed: {e}")
            summary = "\n".join(result_parts)

        return {
            "task": task_description,
            "total_subtasks": len(results),
            "succeeded": len(successes),
            "failed": len(failures),
            "results": successes,
            "errors": failures,
            "summary": summary,
        }
