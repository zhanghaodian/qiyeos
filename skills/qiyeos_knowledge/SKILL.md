---
name: knowledge_base
description: Use the QiyeOS knowledge-base workflow for questions about uploaded documents, internal policies, manuals, or file-grounded answers.
---

# Knowledge Base

Use this skill when the user asks about uploaded documents, internal files, product manuals, policies, or answers that must be grounded in the QiyeOS knowledge base.

Preferred behavior:

- If you are the KnowledgeAgent, use the retrieved context already provided in your prompt.
- If you are the MasterAgent, route document-grounded questions to the knowledge worker instead of answering from memory.
- If no retrieved document context is available, clearly say the knowledge base does not contain enough information.

Always cite sources when document chunks include filename and page number.
