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
from typing import Any, Literal, TypedDict

from langgraph.graph import END, StateGraph

from .base import BaseAgent, AgentStatus
from .registry import AgentRegistry
from ..messaging.models import Message, MessageType


class MasterFlowState(TypedDict):
    task_description: str
    task_id: str
    session_id: str | None
    route_type: Literal["chat", "task"] | None
    subtasks: list[dict]
    results: list[dict]
    final_result: dict[str, Any] | None


ROUTING_PROMPT = """你是企业级Agent OS的路由器。判断用户输入属于哪种类型，返回JSON。

返回严格的JSON格式（不要markdown）:
{{"type": "chat" 或 "task", "reason": "简要原因"}}

判断标准:
- "chat": 闲聊、问候、简单问答、信息查询类问题。包括但不限于:
  · 打招呼（你好、哈喽）
  · 简单信息查询
  · 问时间、问路线
  · 简单知识问答
  · 可以直接用模型已有知识回答的问题
- "task": 需要调用专业Agent进行深度分析的业务任务。包括:
  · 分析投诉数据、生成业务报告
  · 监控品牌舆情、分析销售趋势
  · 需要跨部门协作的复杂任务

关键区分: 如果用户只是想获取通用信息，归为"chat"；只有需要专业Agent深度分析的才归为"task"。"""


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
        "1. 对话模式：用户闲聊、打招呼、通用信息查询等简单问题时，直接处理。\n"
        "2. 任务模式：用户提出需要深度分析的业务需求时，你分解任务并调度专业Agent执行。\n"
        "当前是对话模式时，不要提及任务分解、Agent调度等内部机制，像正常AI助手一样回复即可。"
    )

    def __init__(self, registry: AgentRegistry, **kwargs):
        super().__init__(**kwargs)
        self.registry = registry
        self._orchestration_graph = self._build_orchestration_graph()

    def _build_orchestration_graph(self):
        """Build LangGraph workflow for master orchestration."""
        graph = StateGraph(MasterFlowState)
        graph.add_node("route", self._route_node)
        graph.add_node("chat", self._chat_node)
        graph.add_node("plan", self._plan_node)
        graph.add_node("dispatch", self._dispatch_node)
        graph.add_node("aggregate", self._aggregate_node)

        graph.set_entry_point("route")
        graph.add_conditional_edges(
            "route",
            self._route_branch,
            {
                "chat": "chat",
                "task": "plan",
            },
        )
        graph.add_edge("plan", "dispatch")
        graph.add_edge("dispatch", "aggregate")
        graph.add_edge("chat", END)
        graph.add_edge("aggregate", END)

        return graph.compile()

    def _route_branch(self, state: MasterFlowState) -> Literal["chat", "task"]:
        return state.get("route_type") or "task"

    async def _route_node(self, state: MasterFlowState) -> dict:
        is_task = await self._route(state["task_description"])
        return {"route_type": "task" if is_task else "chat"}

    async def _chat_node(self, state: MasterFlowState) -> dict:
        task_description = state["task_description"]
        task_id = state["task_id"]
        session_id = state.get("session_id")
        self._log(f"Chat mode: {task_description}")
        reply = await self.think(task_description, task_id=task_id,
                                 session_id=session_id)
        return {
            "final_result": {
                "task": task_description,
                "total_subtasks": 0,
                "succeeded": 0,
                "failed": 0,
                "results": [],
                "errors": [],
                "summary": reply,
            }
        }

    async def _plan_node(self, state: MasterFlowState) -> dict:
        task_description = state["task_description"]
        task_id = state["task_id"]
        self._log(f"Planning task: {task_description}")
        subtasks = await self._plan(task_description, task_id)
        self._log(f"Decomposed into {len(subtasks)} subtasks")

        # Keep the original behavior: persist the plan for observability.
        await self.remember(
            key=f"plan_{task_id}",
            value=json.dumps(subtasks, ensure_ascii=False),
            scope="private",
            tags=["plan"],
        )
        return {"subtasks": subtasks}

    async def _dispatch_node(self, state: MasterFlowState) -> dict:
        results = await self._dispatch(
            state.get("subtasks", []),
            parent_task_id=state["task_id"],
            session_id=state.get("session_id"),
        )
        return {"results": results}

    async def _aggregate_node(self, state: MasterFlowState) -> dict:
        final = await self._aggregate(
            state["task_description"],
            state.get("results", []),
            state["task_id"],
            session_id=state.get("session_id"),
        )
        return {"final_result": final}

    async def execute(self, task_description: str, session_id: str | None = None,
                      **kwargs) -> dict:
        self.status = AgentStatus.BUSY
        task_id = self.create_task(task_description)
        try:
            final_state = await self._orchestration_graph.ainvoke({
                "task_description": task_description,
                "task_id": task_id,
                "session_id": session_id,
                "route_type": None,
                "subtasks": [],
                "results": [],
                "final_result": None,
            })
            final = final_state.get("final_result")
            if not final:
                raise RuntimeError("Master workflow ended without final_result")

            self.complete_task(task_id, final)
            return final
        except Exception as e:
            self.fail_task(task_id, str(e))
            return {
                "task": task_description,
                "total_subtasks": 0,
                "succeeded": 0,
                "failed": 1,
                "results": [],
                "errors": [{"agent": self.agent_id, "error": str(e)}],
                "summary": f"任务执行失败: {e}",
            }
        finally:
            self.status = AgentStatus.IDLE

    async def execute_stream(self, task_description: str,
                             session_id: str | None = None, **kwargs):
        """Stream the response with SSE events for status, tokens, and metadata."""
        import time as _time
        start = _time.time()
        self.status = AgentStatus.BUSY
        task_id = self.create_task(task_description)

        def sse(type_: str, data) -> str:
            if isinstance(data, str):
                payload = {"type": type_, "content": data}
            else:
                payload = {"type": type_, **data}
            return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

        try:
            yield sse("status", "正在分析请求...")
            is_task = await self._route(task_description)

            if not is_task:
                # Chat mode — stream reply directly
                full_reply = ""
                async for token in self.think_stream(task_description,
                                                     task_id=task_id,
                                                     session_id=session_id):
                    full_reply += token
                    yield sse("token", token)
                elapsed = round(_time.time() - start, 1)
                yield sse("meta", {"elapsed": elapsed, "subtasks": 0,
                                   "agents_used": [], "session_id": session_id or ""})
                yield "data: [DONE]\n\n"
                self.complete_task(task_id, {"summary": full_reply})
                return

            # Task mode — plan → dispatch → aggregate
            yield sse("status", "正在规划子任务...")
            subtasks = await self._plan(task_description, task_id)
            yield sse("status", f"分解为 {len(subtasks)} 个子任务，开始执行...")

            results = []
            agents_used = []
            for i, st in enumerate(subtasks, 1):
                short_desc = st["description"][:30]
                yield sse("status", f"执行子任务 {i}/{len(subtasks)}: {short_desc}...")
                result = await self._dispatch_one(st, task_id, session_id)
                results.append(result)
                if "error" not in result:
                    agent_name = result.get("agent_name", result.get("agent", ""))
                    agents_used.append(agent_name)
                    output = result.get("result", {}).get("output", "")
                    if output:
                        yield sse("detail", {"agent": agent_name, "content": output})

            # Stream aggregated summary
            yield sse("status", "正在汇总结果...")
            successes = [r for r in results if "error" not in r]
            failures  = [r for r in results if "error" in r]
            result_parts = []
            for r in successes:
                aname  = r.get("agent_name", r.get("agent", "unknown"))
                output = r.get("result", {}).get("output", str(r.get("result", "")))
                result_parts.append(f"[{aname}]:\n{output}")
            for r in failures:
                result_parts.append(f"[{r.get('agent', 'unknown')}]: ERROR - {r.get('error')}")

            aggregate_prompt = AGGREGATION_PROMPT.format(
                task=task_description,
                results="\n\n".join(result_parts),
            )
            full_summary = ""
            async for token in self.think_stream(aggregate_prompt,
                                                 task_id=task_id,
                                                 session_id=session_id):
                full_summary += token
                yield sse("token", token)

            elapsed = round(_time.time() - start, 1)
            yield sse("meta", {"elapsed": elapsed, "subtasks": len(subtasks),
                               "agents_used": agents_used, "session_id": session_id or ""})
            yield "data: [DONE]\n\n"
            self.complete_task(task_id, {"summary": full_summary})

        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'content': str(e)}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
            self.fail_task(task_id, str(e))
        finally:
            self.status = AgentStatus.IDLE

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

    async def _dispatch(self, subtasks: list[dict], parent_task_id: str = "",
                        session_id: str | None = None) -> list[dict]:
        tasks = [
            self._dispatch_one(st, parent_task_id, session_id=session_id)
            for st in subtasks
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        return [
            r if not isinstance(r, Exception) else {"error": str(r)}
            for r in results
        ]

    async def _dispatch_one(self, subtask: dict, parent_task_id: str = "",
                            session_id: str | None = None) -> dict:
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
        
        max_retries = 3
        # How long the worker can be silent before the watchdog fires.
        # LLM generation for complex analyst/kb tasks can take 60-90s on slow
        # endpoints — 120s gives headroom without masking true hangs.
        idle_timeout = 120.0
        import time
        
        for attempt in range(max_retries):
            correlation_id = str(uuid.uuid4())
            self._log(f"Attempt {attempt+1}/{max_retries} dispatching to {agent.agent_id}: {subtask['description'][:60]}...")
            
            last_heartbeat = time.time()
            
            async def progress_callback(status: str, detail: str = ""):
                nonlocal last_heartbeat
                last_heartbeat = time.time()
                # Optional: Send status to message bus for trace consistency
                await self.send_message(
                    receiver_id=agent.agent_id,
                    msg_type=MessageType.STATUS_UPDATE,
                    payload={"status": status, "detail": detail, "correlation_id": correlation_id}
                )

            try:
                # Tell MessageBus a task started (non-blocking log basically)
                await self.send_message(
                    receiver_id=agent.agent_id,
                    msg_type=MessageType.COMMAND,
                    payload={
                        "description": subtask["description"],
                        "correlation_id": correlation_id,
                        "priority": subtask.get("priority", 1),
                    },
                )

                # Fire off Worker execution as a parallel task monitored by Watchdog
                execute_task = asyncio.create_task(
                    agent.execute(
                        subtask["description"],
                        progress_callback=progress_callback,
                        session_id=session_id,
                    )
                )

                # Watchdog Loop
                while not execute_task.done():
                    await asyncio.sleep(2.0)
                    if time.time() - last_heartbeat > idle_timeout:
                        execute_task.cancel()  # Abort the worker's frozen coroutine
                        raise asyncio.TimeoutError("WATCHDOG_IDLE_TIMEOUT")

                # Successful finish
                result = execute_task.result()
                return {"agent": agent.agent_id, "agent_name": agent.name, "result": result}
                
            except asyncio.TimeoutError:
                self._log(f"Watchdog warning: Agent {agent.name} went completely silent for > {idle_timeout}s.")
                if attempt == max_retries - 1:
                    return {"agent": agent.agent_id, "error": "WATCHDOG_EXHAUSTED: Task heartbeat timeout and max retries reached."}
                    
            except asyncio.CancelledError:
                self._log(f"Execution cancelled for {agent.name}.")
                if attempt == max_retries - 1:
                    return {"agent": agent.agent_id, "error": "EXECUTION_CANCELLED"}

            except Exception as e:
                self._log(f"Execution error in {agent.name}: {str(e)}")
                if attempt == max_retries - 1:
                    return {"agent": agent.agent_id, "error": f"EXECUTION_FAILURE: {str(e)}"}
            
            # Exponential backoff wait before retrying
            await asyncio.sleep(2 ** attempt)
            
        return {"agent": agent.agent_id, "error": "UNKNOWN_ERROR"}

    async def _aggregate(self, task_description: str, results: list[dict],
                         task_id: str, session_id: str | None = None) -> dict:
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
            summary = await self.think(prompt, task_id=task_id,
                                       session_id=session_id)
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
