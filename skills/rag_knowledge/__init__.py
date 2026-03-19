"""
RAG Knowledge Base Skill — 调用本地 knowledge 模块进行文档检索。
直接复用 QiyeOS 内置 RAG 管线，无需外部 SuperMew 服务。
"""

from skills.base import BaseSkill


class KnowledgeSearchSkill(BaseSkill):
    name = "knowledge_search"
    description = (
        "在企业知识库中检索相关文档片段。当用户询问关于上传文件、"
        "产品手册、政策文档、内部知识等内容时调用。"
        "返回与问题最相关的文档段落及来源。"
    )
    parameters = [
        {
            "name": "query",
            "description": "检索查询，用自然语言描述要查找的内容",
            "required": True,
        }
    ]

    async def execute(self, query: str = "", **kwargs) -> str:
        if not query:
            return "检索查询不能为空。"

        try:
            from knowledge.rag_pipeline import run_rag_graph
            result = run_rag_graph(query)
            docs = result.get("docs", []) if isinstance(result, dict) else []
        except Exception as e:
            return f"知识库检索失败: {e}"

        if not docs:
            return "知识库中未找到与该问题相关的内容。"

        chunks = []
        for i, doc in enumerate(docs, 1):
            source = doc.get("filename", "未知文件")
            page = doc.get("page_number", "N/A")
            text = (doc.get("text") or "").strip()
            chunks.append(f"[{i}] 来源: {source}（第{page}页）\n{text}")

        return "【知识库检索结果】\n\n" + "\n\n---\n\n".join(chunks)
