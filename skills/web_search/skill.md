---
name: web_search
description: 统一的互联网搜索技能，基于Tavily Search API。支持新闻搜索和通用信息检索，LLM无法回答或需要实时信息时自动调用。
---

# Web Search Skill

## 概述
基于 Tavily Search API 的统一网络搜索技能，覆盖新闻、知识、事实查询等所有需要联网获取信息的场景。

## 数据源

| 来源 | 说明 |
|------|------|
| [Tavily Search](https://tavily.com) | 专为 AI Agent 打造的搜索 API，支持通用搜索和新闻搜索 |

- **认证**: 需要 API Key（在 .env 中配置 `TAVILY_API_KEY`）
- **免费额度**: 1000 次/月

## 功能

| 功能 | 说明 |
|------|------|
| 新闻搜索 | 设置 topic=news，获取最新新闻和热点动态 |
| 通用搜索 | 默认 topic=general，查找百科、技术资料、事实等 |
| AI 摘要 | 自动生成搜索结果的简要摘要 |
| 相关度评分 | 每条结果附带相关度分数 |

## 参数

| 参数名 | 类型 | 必填 | 默认值 | 说明 |
|--------|------|------|--------|------|
| `query` | string | 是 | - | 搜索关键词 |
| `count` | int | 否 | `5` | 返回结果数量，最多 10 |
| `topic` | string | 否 | `general` | 搜索类型：`general`（通用）或 `news`（新闻） |

## 调用示例

```json
{"skill": "web_search", "params": {"query": "今日AI新闻", "topic": "news"}}
{"skill": "web_search", "params": {"query": "Python asyncio教程"}}
{"skill": "web_search", "params": {"query": "量子计算原理", "count": 3}}
```

## 配置

在 `.env` 中添加:
```
TAVILY_API_KEY=tvly-xxxxxxxxxxxxx
```

可在 https://app.tavily.com 注册获取免费 API Key。

## 典型触发场景

- "今天有什么新闻" → topic=news
- "最近AI领域有什么新动态" → topic=news
- "什么是量子计算" → topic=general
- "Python 异步编程最佳实践" → topic=general
- LLM 无法确定答案时主动调用

## 注意事项

- 未配置 `TAVILY_API_KEY` 时返回错误提示
- 新闻类查询自动设置 `topic: "news"` 以获取更好的结果
- 搜索结果包含发布时间、来源链接和相关度评分
