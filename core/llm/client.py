"""
LLM Client — OpenAI-compatible API wrapper.

Supports any OpenAI-compatible endpoint:
  OpenAI, DeepSeek, Qwen (DashScope), Moonshot, etc.
"""

import json
import time
from dataclasses import dataclass, field
from openai import AsyncOpenAI


@dataclass
class TokenUsage:
    """Tracks token consumption per agent."""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    call_count: int = 0
    last_call_at: float = 0


class LLMClient:
    """Async LLM client with system prompt and conversation support."""

    def __init__(self, api_key: str, base_url: str, model: str,
                 embedding_model: str = "text-embedding-v3"):
        self.model = model
        self.embedding_model = embedding_model
        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url)
        self._usage: dict[str, TokenUsage] = {}  # agent_id -> TokenUsage
        self._global_usage = TokenUsage()

    def _track_usage(self, usage, agent_id: str | None = None):
        """Record token usage from API response."""
        if not usage:
            return
        prompt = usage.prompt_tokens or 0
        completion = usage.completion_tokens or 0
        total = usage.total_tokens or (prompt + completion)
        now = time.time()

        self._global_usage.prompt_tokens += prompt
        self._global_usage.completion_tokens += completion
        self._global_usage.total_tokens += total
        self._global_usage.call_count += 1
        self._global_usage.last_call_at = now

        if agent_id:
            if agent_id not in self._usage:
                self._usage[agent_id] = TokenUsage()
            u = self._usage[agent_id]
            u.prompt_tokens += prompt
            u.completion_tokens += completion
            u.total_tokens += total
            u.call_count += 1
            u.last_call_at = now

    def get_usage(self, agent_id: str | None = None) -> dict:
        """Get token usage stats."""
        u = self._usage.get(agent_id) if agent_id else self._global_usage
        if not u:
            return {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "call_count": 0}
        return {
            "prompt_tokens": u.prompt_tokens,
            "completion_tokens": u.completion_tokens,
            "total_tokens": u.total_tokens,
            "call_count": u.call_count,
        }

    def get_all_usage(self) -> dict:
        """Get usage for all agents + global."""
        result = {"global": self.get_usage()}
        for agent_id in self._usage:
            result[agent_id] = self.get_usage(agent_id)
        return result

    async def chat(
        self,
        user_message: str,
        system_prompt: str = "",
        history: list[dict] | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2000,
        agent_id: str | None = None,
    ) -> str:
        """Send a chat request and return the text response."""
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        if history:
            messages.extend(history)
        messages.append({"role": "user", "content": user_message})

        response = await self._client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        self._track_usage(response.usage, agent_id)
        return response.choices[0].message.content or ""

    async def chat_json(
        self,
        user_message: str,
        system_prompt: str = "",
        history: list[dict] | None = None,
        temperature: float = 0.3,
        agent_id: str | None = None,
    ) -> dict:
        """Send a chat request expecting JSON response."""
        full_system = (system_prompt or "") + "\n\nIMPORTANT: You must respond with valid JSON only, no markdown fences."
        text = await self.chat(
            user_message=user_message,
            system_prompt=full_system,
            history=history,
            temperature=temperature,
            agent_id=agent_id,
        )
        # Strip markdown fences if present
        text = text.strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[-1]
        if text.endswith("```"):
            text = text.rsplit("```", 1)[0]
        text = text.strip()
        return json.loads(text)

    async def embedding(self, text: str) -> list[float]:
        """Get embedding vector for a text string via API."""
        response = await self._client.embeddings.create(
            model=self.embedding_model,
            input=text,
        )
        return response.data[0].embedding

    async def embeddings_batch(self, texts: list[str]) -> list[list[float]]:
        """Get embedding vectors for multiple texts in one API call."""
        if not texts:
            return []
        response = await self._client.embeddings.create(
            model=self.embedding_model,
            input=texts,
        )
        return [item.embedding for item in response.data]
