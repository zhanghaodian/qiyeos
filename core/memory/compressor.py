"""
ConversationCompressor — token-aware sliding-window context compression.

Triggers when estimated token usage of a session exceeds TOKEN_THRESHOLD,
then compresses the oldest COMPRESS_RATIO fraction into a structured summary,
keeping the newest messages verbatim.

Token estimation: len(text) // 3  (conservative for mixed CN/EN text;
pure English would be ~4 chars/token, Chinese ~1.5 chars/token, so 3 is
a safe middle ground that biases slightly toward earlier compression).

Only applies to session-scoped conversations. Task-scoped conversations
(short, internal agent calls) are never compressed.
"""

import logging

logger = logging.getLogger(__name__)

# Trigger when the session's estimated token count exceeds this value.
# For a 32K context model keep it around 60-70% of the window to leave
# headroom for system prompt + current turn.  8000 works well as a
# conservative default for 16K–32K models.
TOKEN_THRESHOLD = 8000

# Compress the oldest this fraction of messages once the threshold fires.
COMPRESS_RATIO = 0.70

# Characters-per-token estimate for mixed Chinese/English text.
_CHARS_PER_TOKEN = 3


def _estimate_tokens(text: str) -> int:
    """Rough token estimate: 3 chars ≈ 1 token (safe for CN/EN mix)."""
    return max(1, len(text) // _CHARS_PER_TOKEN)


_COMPRESSION_SYSTEM = (
    "你是一个对话压缩助手，擅长提炼对话核心信息。"
    "只输出摘要内容，不添加任何额外说明。"
)

_COMPRESSION_PROMPT = """请将以下对话历史压缩成结构化摘要。保留所有关键信息，丢弃闲聊和重复内容。

{history}

请严格按以下格式输出：

【会话意图】
<用户的核心目标和需求>

【关键决策与共识】
<对话中达成的重要决定和确认的方案>

【重要信息】
<不能丢失的具体细节：数据、名称、文件路径、错误信息等>

【当前进展】
<任务/对话当前状态，下一步方向>"""


class ConversationCompressor:
    """Compresses old session messages into a structured summary via LLM."""

    token_threshold: int = TOKEN_THRESHOLD
    ratio: float = COMPRESS_RATIO

    async def compress_if_needed(
        self,
        agent_id: str,
        session_id: str,
        store,  # MemoryStore
        llm,    # LLMClient
        force: bool = False,
    ) -> dict:
        """Check if compression is needed and perform it.

        Returns a dict with keys:
          - compressed (bool): whether compression actually ran
          - total_tokens (int): estimated tokens before compression
          - msg_count (int): total messages before compression
          - compressed_count (int): messages that were compressed
          - skipped_reason (str | None): reason if skipped
        """
        rows = store.get_all_session_messages(agent_id, session_id)
        if not rows:
            return {"compressed": False, "total_tokens": 0, "msg_count": 0,
                    "compressed_count": 0, "skipped_reason": "no messages"}

        total_tokens = sum(_estimate_tokens(r["content"]) for r in rows)
        msg_count = len(rows)

        if not force and total_tokens < self.token_threshold:
            return {"compressed": False, "total_tokens": total_tokens,
                    "msg_count": msg_count, "compressed_count": 0,
                    "skipped_reason": f"below threshold ({total_tokens}/{self.token_threshold} tokens)"}

        compress_count = int(msg_count * self.ratio)
        if compress_count < 2:
            return {"compressed": False, "total_tokens": total_tokens,
                    "msg_count": msg_count, "compressed_count": 0,
                    "skipped_reason": "too few messages to compress"}

        to_compress = rows[:compress_count]
        history_text = self._format_for_compression(to_compress)

        try:
            summary = await llm.chat(
                user_message=_COMPRESSION_PROMPT.format(history=history_text),
                system_prompt=_COMPRESSION_SYSTEM,
                temperature=0.3,
                max_tokens=1200,
                agent_id=f"{agent_id}_compressor",
            )
        except Exception as exc:
            logger.warning(
                "Context compression failed for %s/%s: %s", agent_id, session_id, exc
            )
            return {"compressed": False, "total_tokens": total_tokens,
                    "msg_count": msg_count, "compressed_count": 0,
                    "skipped_reason": str(exc)}

        ids = [r["id"] for r in to_compress]
        summary_ts = to_compress[-1]["created_at"]
        store.replace_with_summary(agent_id, session_id, ids, summary.strip(), summary_ts)
        logger.info(
            "Compressed %d msgs (~%d tokens) → summary  agent=%s  session=%s",
            compress_count, total_tokens, agent_id, session_id,
        )
        return {"compressed": True, "total_tokens": total_tokens,
                "msg_count": msg_count, "compressed_count": compress_count,
                "skipped_reason": None}

    @staticmethod
    def _format_for_compression(rows: list[dict]) -> str:
        parts = []
        for row in rows:
            if row.get("is_summary"):
                parts.append(f"[前期摘要]\n{row['content'][:1200]}")
            else:
                label = "用户" if row["role"] == "user" else "助手"
                parts.append(f"{label}: {row['content'][:800]}")
        return "\n\n".join(parts)
