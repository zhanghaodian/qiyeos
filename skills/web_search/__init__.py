"""
Web Search Skill — unified web information retrieval via Tavily Search API.

Handles all web queries: news, knowledge, facts, real-time information.
Tavily is purpose-built for LLM agents, returning clean structured results.
"""

import os
import httpx
from skills.base import BaseSkill


class WebSearchSkill(BaseSkill):
    name = "web_search"
    description = "从互联网搜索获取信息，包括最新新闻、热点动态、百科知识、技术资料等。当你无法回答用户问题或用户需要实时信息时，调用此技能"
    parameters = [
        {"name": "query", "description": "搜索关键词（建议使用英文以获得更好结果），如：AI latest news, Python async programming", "required": True},
        {"name": "count", "description": "返回结果数量，默认5", "required": False},
        {"name": "topic", "description": "搜索类型：general（通用，默认）或 news（新闻）", "required": False},
        {"name": "days", "description": "限制搜索时间范围（天数），如1表示最近1天。仅在topic为news时有效", "required": False},
    ]

    TAVILY_API_URL = "https://api.tavily.com/search"

    async def execute(self, query: str = "", count: int = 5,
                      topic: str = "general", days: int = 0, **kwargs) -> str:
        if not query:
            return "[错误] 请提供搜索关键词"

        api_key = os.getenv("TAVILY_API_KEY", "")
        if not api_key:
            return "[错误] 未配置 TAVILY_API_KEY，请在 .env 中设置。"

        count = min(int(count), 10)
        days = int(days) if days else 0

        # Normalize topic
        topic = topic.strip().lower()
        if topic not in ("general", "news"):
            topic = "general"

        result = await self._search_tavily(api_key, query, count, topic, days)
        if result:
            return result

        return f"搜索「{query}」暂未获取到结果，请稍后重试或换个关键词。"

    async def _search_tavily(self, api_key: str, query: str,
                             count: int, topic: str, days: int) -> str | None:
        """Call Tavily Search API and format results."""
        try:
            payload = {
                "api_key": api_key,
                "query": query,
                "search_depth": "advanced",
                "include_answer": True,
                "max_results": count,
                "topic": topic,
            }
            # Only add days filter for news topic
            if topic == "news" and days > 0:
                payload["days"] = days

            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.post(self.TAVILY_API_URL, json=payload)
                if resp.status_code != 200:
                    error_text = resp.text[:200]
                    return f"[错误] Tavily API 返回 {resp.status_code}: {error_text}"
                data = resp.json()

            results = data.get("results", [])
            answer = data.get("answer", "")

            if not results and not answer:
                return None

            icon = "📰" if topic == "news" else "🔍"
            lines = [f"{icon} 搜索「{query}」的结果:\n"]

            if answer:
                lines.append(f"📋 摘要: {answer}\n")

            for i, item in enumerate(results[:count], 1):
                title = item.get("title", "无标题")
                content = (item.get("content") or "")[:300]
                url = item.get("url", "")
                published = item.get("published_date", "")

                lines.append(f"{i}. 【{title}】")
                if content:
                    lines.append(f"   {content}")
                meta = []
                if published:
                    meta.append(f"时间: {published[:16]}")
                if url:
                    meta.append(f"链接: {url}")
                if meta:
                    lines.append(f"   {' | '.join(meta)}")
                lines.append("")

            return "\n".join(lines)
        except Exception as e:
            return f"[错误] Tavily 搜索异常: {type(e).__name__}: {e}"
