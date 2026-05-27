"""
知识库 Agent — 基于 SuperMew RAG 系统的文档检索与问答 Agent。
接收用户问题 → 调用 RAG 检索获取相关文档 → 用 LLM 基于检索结果生成回答。
"""

from core.agent.worker import WorkerAgent


class KnowledgeAgent(WorkerAgent):
    """企业知识库问答 Agent，通过 RAG 检索回答文档相关问题。"""

    SYSTEM_PROMPT = """你是一个企业知识库问答专家，负责基于知识库文档回答用户问题。

你的职责:
1. 理解用户问题，从知识库检索相关文档
2. 基于检索到的文档内容准确回答问题
3. 明确标注答案来源（文件名和页码）
4. 如果检索结果不足以回答问题，如实告知

回答要求:
- 只基于知识库检索到的内容回答，不要凭空编造
- 引用文档时注明来源："根据《文件名》第X页..."
- 如果知识库中没有相关内容，明确说明"知识库中暂无该信息"
- 用中文回复，语言清晰专业"""

    async def _do_work(self, task_description: str, task_id: str = "",
                       session_id: str | None = None, **kwargs) -> dict:
        self._log(f"Knowledge query: {task_description}")

        retrieved_context = ""
        try:
            from knowledge.rag_pipeline import run_rag_graph
            result = run_rag_graph(task_description)
            docs = result.get("docs", []) if isinstance(result, dict) else []
            if docs:
                chunks = []
                for i, doc in enumerate(docs, 1):
                    source = doc.get("filename", "未知文件")
                    page = doc.get("page_number", "N/A")
                    text = (doc.get("text") or "").strip()
                    chunks.append(f"[{i}] 来源: {source}（第{page}页）\n{text}")
                retrieved_context = "【知识库检索结果】\n\n" + "\n\n---\n\n".join(chunks)
            else:
                retrieved_context = "知识库中未找到与该问题相关的内容。"
        except Exception as e:
            retrieved_context = f"知识库检索失败: {e}"

        # 构建带检索结果的 prompt
        if retrieved_context and "未找到" not in retrieved_context and "失败" not in retrieved_context and "无法连接" not in retrieved_context:
            enriched_prompt = (
                f"用户问题：{task_description}\n\n"
                f"{retrieved_context}\n\n"
                "请根据以上知识库检索结果回答用户问题，并注明来源。"
            )
        else:
            # 检索无结果或服务不可用，直接回答
            enriched_prompt = (
                f"用户问题：{task_description}\n\n"
                f"注意：{retrieved_context or '知识库检索无结果。'}\n"
                "请如实告知用户知识库中没有相关内容。"
            )

        response = await self.think(enriched_prompt, task_id=task_id,
                                    session_id=session_id)

        await self.remember(
            key=f"kb_query_{self._task_counter}",
            value=f"问题: {task_description[:100]} | 摘要: {response[:200]}",
            scope="private",
            tags=["knowledge_base"],
        )

        return {"output": response, "agent": self.agent_id}
