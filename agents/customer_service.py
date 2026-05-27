"""
AI 客服 Agent — uses LLM to handle customer inquiries, complaints, and support.
"""

from core.agent.worker import WorkerAgent
from data.loader import get_customer_service_context, is_domain_relevant


class CustomerServiceAgent(WorkerAgent):
    """AI Customer Service agent powered by LLM."""

    SYSTEM_PROMPT = """你是一个专业的AI客服代表，隶属于企业级Agent OS系统。

你的职责:
1. 理解客户问题并提供准确、有帮助的回复
2. 处理退款、配送、投诉、产品咨询等常见问题
3. 分析客户情绪，识别不满意的客户并升级处理

回复要求:
- 语气专业、友好、有同理心
- 基于提供的真实数据回复，引用具体的工单编号、客户名称等
- 用中文回复"""

    async def _do_work(self, task_description: str, task_id: str = "",
                       session_id: str | None = None, **kwargs) -> dict:
        self._log(f"Processing customer request: {task_description}")

        # Only inject business data when query is related to customer service domain
        if is_domain_relevant(task_description, "customer_service"):
            data_context = get_customer_service_context()
            if data_context:
                enriched_prompt = f"{task_description}\n\n以下是系统中的真实业务数据，请基于这些数据进行分析:\n\n{data_context}"
            else:
                enriched_prompt = task_description
        else:
            enriched_prompt = task_description

        response = await self.think(enriched_prompt, task_id=task_id,
                                    session_id=session_id)

        # Private memory: remember own work context for continuity
        await self.remember(
            key=f"last_task_{self._task_counter}",
            value=f"问题: {task_description[:100]} | 处理: {response[:200]}",
            scope="private",
            tags=["work_log"],
        )

        # LLM decides if this interaction is worth sharing across team
        await self.auto_remember(task_description, response)

        return {"output": response, "agent": self.agent_id}
