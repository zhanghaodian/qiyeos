"""
API Routes — all /api/* endpoints for QiyeOS web interface.
"""

import os
import time
import uuid
import httpx
from fastapi import APIRouter, HTTPException, UploadFile, File, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from agents.custom import CustomAgent


router = APIRouter(prefix="/api")

# These will be injected by server.py at startup
_registry = None
_llm = None
_store = None
_collective = None
_bus = None
_master = None
_permissions = None
_policy = None
_chat_history: list[dict] = []

AGENT_MAP = {
    "cs": "cs-001",
    "sales": "sales-001",
    "analyst": "analyst-001",
    "sentiment": "sentiment-001",
    "kb": "kb-001",
}

# ── Prompt generation template ──

GENERATE_PROMPT_TEMPLATE = """你是一个专业的AI系统架构师，请根据用户描述的Agent场景，生成一个高质量的系统提示词(System Prompt)。

用户描述的Agent场景:
名称: {name}
角色: {role}
场景描述: {description}

请生成一个结构化的System Prompt，要求:
1. 明确Agent的身份和职责
2. 列出3-5条具体的工作职责
3. 列出分析/回复的具体要求（至少4条）
4. 包含"必须基于提供的真实数据进行分析"的要求（如果是分析类角色）
5. 要求用中文回复
6. 语气专业，格式清晰
7. 加入防幻觉指令：如果没有足够数据，必须明确说明"当前数据不足以支撑该结论"，不得编造数据

直接输出System Prompt文本，不要加任何解释或markdown包裹。"""


def inject(registry, llm, store, collective, bus, master, permissions, policy):
    global _registry, _llm, _store, _collective, _bus, _master, _permissions, _policy
    _registry = registry
    _llm = llm
    _store = store
    _collective = collective
    _bus = bus
    _master = master
    _permissions = permissions
    _policy = policy
    _load_custom_agents()


def _load_custom_agents():
    """Load custom agents from database and register them."""
    try:
        agents_data = _store.get_custom_agents()
        for agent_data in agents_data:
            _create_and_register_agent(agent_data, persist=False)
        if agents_data:
            print(f"[INFO] Loaded {len(agents_data)} custom agents from database")
    except Exception as e:
        print(f"[WARN] Failed to load custom agents: {e}")


def _create_and_register_agent(agent_data: dict, persist: bool = True) -> dict:
    agent_id = agent_data["agent_id"]
    if _registry.get(agent_id):
        return agent_data

    system_role = agent_data.get("system_role", "worker")
    agent = CustomAgent(
        agent_id=agent_id,
        name=agent_data["name"],
        role_name=system_role,
        system_prompt=agent_data["system_prompt"],
        description=agent_data.get("description", ""),
        llm=_llm,
        memory_store=_store,
        collective=_collective,
        permissions=_permissions,
        policy=_policy,
        bus=_bus,
    )
    agent.display_role = agent_data["role_name"]  # preserve user-facing role name
    _registry.register(agent)
    AGENT_MAP[agent_id] = agent_id

    if persist:
        _store.save_custom_agent(
            agent_id=agent_id,
            name=agent_data["name"],
            role_name=agent_data["role_name"],
            description=agent_data.get("description", ""),
            system_prompt=agent_data["system_prompt"],
            system_role=agent_data.get("system_role", "worker"),
        )

    return agent_data


# ── Models ──

class ChatRequest(BaseModel):
    message: str
    agent: str | None = None


class CreateAgentRequest(BaseModel):
    name: str
    role_name: str
    description: str
    system_prompt: str | None = None
    system_role: str = "worker"  # predefined role for permissions


class GeneratePromptRequest(BaseModel):
    name: str
    role_name: str
    description: str


# ── Chat ──

@router.post("/chat")
async def chat(req: ChatRequest):
    start = time.time()
    _chat_history.append({
        "role": "user",
        "content": req.message,
        "agent_id": req.agent or "master",
        "agent_name": "用户",
        "time": time.time(),
    })

    try:
        if req.agent and req.agent in AGENT_MAP:
            agent_id = AGENT_MAP[req.agent]
            agent = _registry.get(agent_id)
            if not agent:
                raise HTTPException(404, f"Agent {req.agent} not found")
            result = await agent.execute(req.message)
            reply = result.get("output", str(result))
            subtasks = 0
            agents_used = [agent.name]

            elapsed = round(time.time() - start, 1)
            _chat_history.append({
                "role": "assistant",
                "content": reply,
                "agent_id": agent_id,
                "agent_name": agent.name,
                "time": time.time(),
            })
            return {
                "reply": reply,
                "details": [],
                "agent": req.agent,
                "agent_id": agent_id,
                "agent_name": agent.name,
                "agents_used": agents_used,
                "elapsed": elapsed,
                "subtasks": subtasks,
                "succeeded": 0,
                "failed": 0,
            }
        else:
            result = await _master.execute(req.message)
            reply = result.get("summary", "")
            details = []
            agents_used = []
            for r in result.get("results", []):
                output = r.get("result", {}).get("output", "")
                agent_name = r.get("agent_name", "")
                if output:
                    details.append({"agent": agent_name, "content": output})
                    agents_used.append(agent_name)
            subtasks = result.get("total_subtasks", 0)

            elapsed = round(time.time() - start, 1)
            _chat_history.append({
                "role": "assistant",
                "content": reply,
                "agent_id": "master-001",
                "agent_name": "主控Agent",
                "time": time.time(),
            })
            return {
                "reply": reply,
                "details": details,
                "agent": "master",
                "agent_id": "master-001",
                "agent_name": "主控Agent",
                "agents_used": agents_used,
                "elapsed": elapsed,
                "subtasks": subtasks,
                "succeeded": result.get("succeeded", 0),
                "failed": result.get("failed", 0),
            }

    except Exception as e:
        elapsed = round(time.time() - start, 1)
        raise HTTPException(500, detail={"error": str(e), "elapsed": elapsed})


@router.get("/chat/history")
async def get_chat_history():
    return _chat_history[-100:]


# ── Agents ──

@router.get("/agents")
async def get_agents():
    agents = []
    for agent in _registry.list_agents():
        info = agent.get_status_info()
        info["logs"] = agent.get_logs(limit=5)
        info["is_custom"] = isinstance(agent, CustomAgent)
        if isinstance(agent, CustomAgent):
            info["description"] = agent._description
            info["system_prompt"] = agent.SYSTEM_PROMPT
            info["role"] = getattr(agent, "display_role", agent.role_name)
            info["system_role"] = agent.role_name
        agents.append(info)
    return agents


# ── Custom Agent CRUD ──

@router.post("/agents/create")
async def create_agent(req: CreateAgentRequest):
    agent_id = f"custom-{uuid.uuid4().hex[:8]}"

    system_prompt = req.system_prompt
    if not system_prompt or not system_prompt.strip():
        system_prompt = await _generate_system_prompt(req.name, req.role_name, req.description)

    agent_data = {
        "agent_id": agent_id,
        "name": req.name,
        "role_name": req.role_name,
        "description": req.description,
        "system_prompt": system_prompt,
        "system_role": req.system_role,
    }

    _create_and_register_agent(agent_data, persist=True)

    return {
        "agent_id": agent_id,
        "name": req.name,
        "role_name": req.role_name,
        "system_prompt": system_prompt,
        "message": f"Agent '{req.name}' 创建成功",
    }


@router.delete("/agents/{agent_id}")
async def delete_agent(agent_id: str):
    agent = _registry.get(agent_id)
    if not agent:
        raise HTTPException(404, "Agent not found")
    if not isinstance(agent, CustomAgent):
        raise HTTPException(400, "只能删除自定义Agent")

    _registry.unregister(agent_id)
    keys_to_remove = [k for k, v in AGENT_MAP.items() if v == agent_id]
    for k in keys_to_remove:
        del AGENT_MAP[k]

    _store.delete_custom_agent(agent_id)

    return {"message": f"Agent '{agent_id}' 已删除"}


@router.put("/agents/{agent_id}")
async def update_agent(agent_id: str, req: CreateAgentRequest):
    agent = _registry.get(agent_id)
    if not agent:
        raise HTTPException(404, "Agent not found")
    if not isinstance(agent, CustomAgent):
        raise HTTPException(400, "只能编辑自定义Agent")

    system_prompt = req.system_prompt
    if not system_prompt or not system_prompt.strip():
        system_prompt = await _generate_system_prompt(req.name, req.role_name, req.description)

    agent.SYSTEM_PROMPT = system_prompt
    agent.name = req.name
    agent.display_role = req.role_name
    agent._description = req.description
    # Re-assign system role if changed
    if req.system_role and req.system_role != agent.role_name:
        agent.role_name = req.system_role
        _permissions.assign_role(agent_id, req.system_role)

    _store.save_custom_agent(
        agent_id=agent_id,
        name=req.name,
        role_name=req.role_name,
        description=req.description,
        system_prompt=system_prompt,
        system_role=req.system_role,
    )

    return {
        "agent_id": agent_id,
        "name": req.name,
        "system_prompt": system_prompt,
        "message": f"Agent '{req.name}' 已更新",
    }


@router.post("/agents/generate-prompt")
async def generate_prompt(req: GeneratePromptRequest):
    prompt = await _generate_system_prompt(req.name, req.role_name, req.description)
    return {"system_prompt": prompt}


# ── Roles ──

# Permission display names (Chinese)
_PERM_LABELS = {
    "memory:read:own": "读取自身记忆",
    "memory:write:own": "写入自身记忆",
    "memory:read:shared": "读取共享记忆",
    "memory:write:shared": "写入共享记忆",
    "memory:read:all": "读取全部记忆",
    "memory:delete": "删除记忆",
    "agent:spawn": "创建Agent",
    "agent:kill": "终止Agent",
    "agent:list": "查看Agent列表",
    "task:create": "创建任务",
    "task:assign": "分配任务",
    "task:execute": "执行任务",
    "task:cancel": "取消任务",
    "msg:send": "发送消息",
    "msg:broadcast": "广播消息",
    "msg:read": "读取消息",
    "data:customer": "客户数据",
    "data:sales": "销售数据",
    "data:finance": "财务数据",
    "data:internal": "内部数据",
    "sys:config": "系统配置",
    "sys:audit": "审计日志",
    "sys:dashboard": "仪表盘",
}

# Permission categories for grouped display
_PERM_CATEGORIES = {
    "记忆": ["memory:read:own", "memory:write:own", "memory:read:shared", "memory:write:shared", "memory:read:all", "memory:delete"],
    "任务": ["task:create", "task:assign", "task:execute", "task:cancel"],
    "消息": ["msg:send", "msg:broadcast", "msg:read"],
    "数据": ["data:customer", "data:sales", "data:finance", "data:internal"],
    "Agent": ["agent:spawn", "agent:kill", "agent:list"],
    "系统": ["sys:config", "sys:audit", "sys:dashboard"],
}


@router.get("/roles")
async def get_roles():
    roles = _permissions.role_manager.list_roles()
    result = []
    for role in roles:
        if role.name == "master":
            continue  # don't expose master role to users
        perm_values = [p.value for p in role.permissions]
        result.append({
            "name": role.name,
            "description": role.description,
            "permissions": perm_values,
        })
    return {
        "roles": result,
        "perm_labels": _PERM_LABELS,
        "perm_categories": _PERM_CATEGORIES,
    }


# ── Skills ──

@router.get("/skills")
async def get_skills():
    from core.agent.base import BaseAgent
    sr = BaseAgent._skill_registry
    if not sr:
        return []
    return sr.get_skills_info()


async def _generate_system_prompt(name: str, role_name: str, description: str) -> str:
    user_message = GENERATE_PROMPT_TEMPLATE.format(
        name=name,
        role=role_name,
        description=description,
    )
    try:
        result = await _llm.chat(
            user_message=user_message,
            system_prompt="你是一个专业的AI系统架构师，擅长设计Agent的System Prompt。",
            temperature=0.7,
        )
        return result
    except Exception:
        return (
            f"你是{name}，一个专业的AI助手，隶属于企业级Agent OS系统。\n\n"
            f"你的角色: {role_name}\n"
            f"你的职责: {description}\n\n"
            "要求:\n"
            "- 基于提供的真实数据进行分析，不得编造数据\n"
            "- 如果数据不足，明确说明而不是猜测\n"
            "- 用中文回复\n"
            "- 回复要专业、有条理"
        )


# ── Tokens ──

@router.get("/tokens")
async def get_tokens():
    return _llm.get_all_usage()


# ── Memory ──

@router.get("/memory/shared")
async def get_shared_memory():
    entries = _store.query_shared()
    return [
        {
            "key": e.key,
            "value": e.value,
            "agent_id": e.agent_id,
            "tags": e.tags,
            "scope": e.scope,
            "created_at": e.created_at,
        }
        for e in entries
    ]


@router.get("/memory/agent/{agent_id}")
async def get_agent_memory(agent_id: str):
    entries = _store.query(agent_id)
    return [
        {
            "key": e.key,
            "value": e.value,
            "tags": e.tags,
            "scope": e.scope,
            "created_at": e.created_at,
        }
        for e in entries
    ]


# ── Tasks ──

@router.get("/tasks")
async def get_tasks():
    return _store.get_task_history(limit=50)


# ── Messages ──

@router.get("/messages")
async def get_messages():
    history = _bus.get_history(limit=30)
    return [
        {
            "sender": m.sender_id,
            "receiver": m.receiver_id,
            "type": m.msg_type.value,
            "payload_preview": str(m.payload)[:200],
            "time": m.timestamp,
        }
        for m in history
    ]
