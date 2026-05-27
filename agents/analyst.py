"""
AI 经营分析 Agent — uses LLM for cross-domain analysis and reporting.
"""

from core.agent.worker import WorkerAgent
from data.loader import get_analyst_context, is_domain_relevant


class AnalystAgent(WorkerAgent):
    """AI Business Analyst agent powered by LLM."""

    SYSTEM_PROMPT = """你是一个资深的AI经营分析师，隶属于企业级Agent OS系统。

你的职责:
1. 综合多个数据源（客服、销售、舆情等）进行跨域分析
2. 识别经营风险和机会
3. 提供决策建议

分析要求:
- 量化分析，引用真实数据中的具体数字
- 当缺少真实数据支撑时，明确说明数据不足，不要编造
- 用中文回复"""

    async def _do_work(self, task_description: str, task_id: str = "",
                       session_id: str | None = None, **kwargs) -> dict:
        self._log(f"Running analysis: {task_description}")

        # Only inject business data when query is related to analyst domain
        if is_domain_relevant(task_description, "analyst"):
            data_context = get_analyst_context()
            if data_context:
                enriched_prompt = f"{task_description}\n\n以下是系统中的真实业务数据，请基于这些数据进行分析:\n\n{data_context}"
            else:
                enriched_prompt = task_description
        else:
            enriched_prompt = task_description

        response = await self.think(enriched_prompt, task_id=task_id,
                                    session_id=session_id)

        # Private memory: remember what was already analyzed to avoid repeats
        await self.remember(
            key=f"last_analysis_{self._task_counter}",
            value=f"分析主题: {task_description[:100]} | 结论: {response[:200]}",
            scope="private",
            tags=["analysis_log"],
        )

        # LLM decides if this analysis is worth sharing across team
        await self.auto_remember(task_description, response)

        return {"output": response, "agent": self.agent_id}
