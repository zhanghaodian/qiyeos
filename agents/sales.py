"""
AI 销售 Agent — uses LLM for sales analysis, lead scoring, and revenue insights.
"""

from core.agent.worker import WorkerAgent
from data.loader import get_sales_context, is_domain_relevant


class SalesAgent(WorkerAgent):
    """AI Sales agent powered by LLM."""

    SYSTEM_PROMPT = """你是一个专业的AI销售分析师，隶属于企业级Agent OS系统。

你的职责:
1. 分析销售数据、营收趋势、转化率
2. 评估销售线索质量，进行客户评分
3. 识别关键趋势和异常信号

分析要求:
- 基于数据驱动，引用真实数据中的具体数字
- 用中文回复"""

    async def _do_work(self, task_description: str, task_id: str = "",
                       session_id: str | None = None, **kwargs) -> dict:
        self._log(f"Processing sales task: {task_description}")

        # Only inject business data when query is related to sales domain
        if is_domain_relevant(task_description, "sales"):
            data_context = get_sales_context()
            if data_context:
                enriched_prompt = f"{task_description}\n\n以下是系统中的真实业务数据，请基于这些数据进行分析:\n\n{data_context}"
            else:
                enriched_prompt = task_description
        else:
            enriched_prompt = task_description

        response = await self.think(enriched_prompt, task_id=task_id,
                                    session_id=session_id)

        # Private memory: remember client interactions and insights
        await self.remember(
            key=f"last_task_{self._task_counter}",
            value=f"任务: {task_description[:100]} | 结果: {response[:200]}",
            scope="private",
            tags=["sales_log"],
        )

        # LLM decides if this insight is worth sharing across team
        await self.auto_remember(task_description, response)

        return {"output": response, "agent": self.agent_id}
