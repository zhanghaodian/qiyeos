"""知识库 LangChain Agent + 会话存储"""
import os
import json
import asyncio
from pathlib import Path

from langchain.chat_models import init_chat_model
from langchain.agents import create_agent
from langchain_core.messages import HumanMessage, AIMessage, AIMessageChunk, SystemMessage
from datetime import datetime

from config import Config
from knowledge.tools import search_knowledge_base, get_last_rag_context, reset_tool_call_guards, set_rag_step_queue

# 存储文件路径
_KB_CONVERSATIONS_PATH = Path(__file__).resolve().parent.parent / "data" / "kb_conversations.json"

# 模块级延迟初始化
_kb_agent = None
_kb_model = None


class ConversationStorage:
    """对话存储 - 基于 JSON 文件"""

    def __init__(self, storage_path: Path = None):
        self.storage_file = storage_path or _KB_CONVERSATIONS_PATH
        self.storage_file.parent.mkdir(parents=True, exist_ok=True)

    def save(self, user_id: str, session_id: str, messages: list, metadata: dict = None, extra_message_data: list = None):
        data = self._load()

        if user_id not in data:
            data[user_id] = {}

        serialized = []
        for idx, msg in enumerate(messages):
            record = {
                "type": msg.type,
                "content": msg.content,
                "timestamp": datetime.now().isoformat()
            }
            if extra_message_data and idx < len(extra_message_data):
                extra = extra_message_data[idx] or {}
                if "rag_trace" in extra:
                    record["rag_trace"] = extra["rag_trace"]
            serialized.append(record)

        data[user_id][session_id] = {
            "messages": serialized,
            "metadata": metadata or {},
            "updated_at": datetime.now().isoformat()
        }

        with open(self.storage_file, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def load(self, user_id: str, session_id: str) -> list:
        data = self._load()

        if user_id not in data or session_id not in data[user_id]:
            return []

        messages = []
        for msg_data in data[user_id][session_id]["messages"]:
            if msg_data["type"] == "human":
                messages.append(HumanMessage(content=msg_data["content"]))
            elif msg_data["type"] == "ai":
                messages.append(AIMessage(content=msg_data["content"]))
            elif msg_data["type"] == "system":
                messages.append(SystemMessage(content=msg_data["content"]))

        return messages

    def list_sessions(self, user_id: str) -> list:
        data = self._load()
        if user_id not in data:
            return []
        return list(data[user_id].keys())

    def delete_session(self, user_id: str, session_id: str) -> bool:
        data = self._load()
        if user_id not in data or session_id not in data[user_id]:
            return False

        del data[user_id][session_id]
        if not data[user_id]:
            del data[user_id]

        with open(self.storage_file, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return True

    def _load(self) -> dict:
        if not self.storage_file.exists():
            return {}
        try:
            with open(self.storage_file, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return {}


def _get_agent_and_model():
    """延迟初始化知识库 Agent 和模型。"""
    global _kb_agent, _kb_model
    if _kb_agent is None or _kb_model is None:
        _kb_model = init_chat_model(
            model=Config.LLM_MODEL,
            model_provider="openai",
            api_key=Config.LLM_API_KEY,
            base_url=Config.LLM_BASE_URL,
            temperature=0.3,
            stream_usage=True,
        )
        _kb_agent = create_agent(
            model=_kb_model,
            tools=[search_knowledge_base],
            system_prompt=(
                "你是企业知识库智能助手，专门负责基于企业文档回答用户问题。\n"
                "当用户询问文档内容、产品手册、政策规定、内部知识等问题时，使用 search_knowledge_base 工具检索。\n"
                "每轮对话最多调用一次 search_knowledge_base，收到检索结果后立即给出最终答案。\n"
                "如果检索结果不足以回答问题，诚实告知用户知识库中暂无相关信息，不要编造内容。\n"
                "回答时引用具体来源文档，帮助用户验证信息。"
            ),
        )
    return _kb_agent, _kb_model


# 全局存储实例
storage = ConversationStorage()


def _summarize_old_messages(model, messages: list) -> str:
    old_conversation = "\n".join([
        f"{'用户' if msg.type == 'human' else 'AI'}: {msg.content}"
        for msg in messages
    ])
    summary_prompt = f"请总结以下对话的关键信息：\n\n{old_conversation}\n\n总结（包含用户问题、重要事实）："
    return model.invoke(summary_prompt).content


def chat_with_agent(user_text: str, user_id: str = "default_user", session_id: str = "default_session"):
    agent, model = _get_agent_and_model()
    messages = storage.load(user_id, session_id)

    get_last_rag_context(clear=True)
    reset_tool_call_guards()

    if len(messages) > 50:
        summary = _summarize_old_messages(model, messages[:40])
        messages = [SystemMessage(content=f"之前的对话摘要：\n{summary}")] + messages[40:]

    messages.append(HumanMessage(content=user_text))
    result = agent.invoke({"messages": messages}, config={"recursion_limit": 8})

    response_content = ""
    if isinstance(result, dict):
        if "output" in result:
            response_content = result["output"]
        elif "messages" in result and result["messages"]:
            msg = result["messages"][-1]
            response_content = getattr(msg, "content", str(msg))
        else:
            response_content = str(result)
    elif hasattr(result, "content"):
        response_content = result.content
    else:
        response_content = str(result)

    messages.append(AIMessage(content=response_content))

    rag_context = get_last_rag_context(clear=True)
    rag_trace = rag_context.get("rag_trace") if rag_context else None

    extra_message_data = [None] * (len(messages) - 1) + [{"rag_trace": rag_trace}]
    storage.save(user_id, session_id, messages, extra_message_data=extra_message_data)

    return {"response": response_content, "rag_trace": rag_trace}


async def chat_with_agent_stream(user_text: str, user_id: str = "default_user", session_id: str = "default_session"):
    """流式对话：统一队列 + 后台任务，RAG 步骤实时推送。"""
    agent, model = _get_agent_and_model()
    messages = storage.load(user_id, session_id)

    get_last_rag_context(clear=True)
    reset_tool_call_guards()

    output_queue = asyncio.Queue()

    class _RagStepProxy:
        def put_nowait(self, step):
            output_queue.put_nowait({"type": "rag_step", "step": step})

    set_rag_step_queue(_RagStepProxy())

    if len(messages) > 50:
        summary = _summarize_old_messages(model, messages[:40])
        messages = [SystemMessage(content=f"之前的对话摘要：\n{summary}")] + messages[40:]

    messages.append(HumanMessage(content=user_text))

    full_response = ""

    async def _agent_worker():
        nonlocal full_response
        try:
            async for msg, metadata in agent.astream(
                {"messages": messages},
                stream_mode="messages",
                config={"recursion_limit": 8},
            ):
                if not isinstance(msg, AIMessageChunk):
                    continue
                if getattr(msg, "tool_call_chunks", None):
                    continue

                content = ""
                if isinstance(msg.content, str):
                    content = msg.content
                elif isinstance(msg.content, list):
                    for block in msg.content:
                        if isinstance(block, str):
                            content += block
                        elif isinstance(block, dict) and block.get("type") == "text":
                            content += block.get("text", "")

                if content:
                    full_response += content
                    await output_queue.put({"type": "content", "content": content})
        except Exception as e:
            await output_queue.put({"type": "error", "content": str(e)})
        finally:
            await output_queue.put(None)

    agent_task = asyncio.create_task(_agent_worker())

    try:
        while True:
            event = await output_queue.get()
            if event is None:
                break
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
    except GeneratorExit:
        agent_task.cancel()
        try:
            await agent_task
        except asyncio.CancelledError:
            pass
        raise
    finally:
        set_rag_step_queue(None)
        if not agent_task.done():
            agent_task.cancel()

    rag_context = get_last_rag_context(clear=True)
    rag_trace = rag_context.get("rag_trace") if rag_context else None

    if rag_trace:
        yield f"data: {json.dumps({'type': 'trace', 'rag_trace': rag_trace}, ensure_ascii=False)}\n\n"

    yield "data: [DONE]\n\n"

    messages.append(AIMessage(content=full_response))
    extra_message_data = [None] * (len(messages) - 1) + [{"rag_trace": rag_trace}]
    storage.save(user_id, session_id, messages, extra_message_data=extra_message_data)
