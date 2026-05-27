"""
AI 舆情 Agent — uses LLM for sentiment analysis and brand monitoring.
"""

from core.agent.worker import WorkerAgent
from data.loader import get_sentiment_context, is_domain_relevant


class SentimentAgent(WorkerAgent):
    """AI Sentiment monitoring agent powered by LLM."""

    SYSTEM_PROMPT = """你是一个专业的AI舆情分析师，隶属于企业级Agent OS系统。

你的职责:
1. 监控和分析品牌在各社交平台的舆情状况
2. 识别负面舆情预警信号
3. 分析用户情感倾向和热点话题

分析要求:
- 必须基于提供的真实舆情数据分析，引用具体数据
- 区分正面、负面、中性舆情
- 用中文回复"""

    async def _do_work(self, task_description: str, task_id: str = "",
                       session_id: str | None = None, **kwargs) -> dict:
        self._log(f"Monitoring sentiment: {task_description}")

        # Only inject sentiment data when query is related to sentiment domain
        if is_domain_relevant(task_description, "sentiment"):
            data_context = get_sentiment_context()
            if data_context:
                enriched_prompt = f"{task_description}\n\n以下是系统采集的真实舆情数据，请基于这些数据进行分析:\n\n{data_context}"
            else:
                enriched_prompt = task_description
        else:
            enriched_prompt = task_description

        response = await self.think(enriched_prompt, task_id=task_id,
                                    session_id=session_id)

        # Private memory: remember monitored topics to avoid duplicate alerts
        await self.remember(
            key=f"last_monitor_{self._task_counter}",
            value=f"监控: {task_description[:100]} | 发现: {response[:200]}",
            scope="private",
            tags=["monitor_log"],
        )

        # LLM decides if this finding is worth sharing across team
        await self.auto_remember(task_description, response)

        return {"output": response, "agent": self.agent_id}
