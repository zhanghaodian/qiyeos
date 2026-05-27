"""
LLM Client — OpenAI-compatible API wrapper.

Supports any OpenAI-compatible endpoint:
  OpenAI, DeepSeek, Qwen (DashScope), Moonshot, etc.
"""

import json
import re
import time
from dataclasses import dataclass, field
from html import unescape
from typing import Any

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

    _DSML_INVOKE_RE = re.compile(
        r"<\|\|DSML\|\|invoke\b(?P<attrs>[^>]*)>(?P<body>.*?)</\|\|DSML\|\|invoke>",
        re.DOTALL,
    )
    _DSML_PARAMETER_RE = re.compile(
        r"<\|\|DSML\|\|parameter\b(?P<attrs>[^>]*)>(?P<body>.*?)</\|\|DSML\|\|parameter>",
        re.DOTALL,
    )
    _XML_TOOL_CALLS_RE = re.compile(
        r"<tool_calls>(?P<body>.*?)</tool_calls>",
        re.DOTALL | re.IGNORECASE,
    )
    _XML_TOOL_CALL_RE = re.compile(
        r"<tool_call(?P<attrs>[^>]*)>(?P<body>.*?)</tool_call>",
        re.DOTALL | re.IGNORECASE,
    )
    _ATTR_RE = re.compile(r"([A-Za-z_][\w-]*)=\"([^\"]*)\"")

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

    @staticmethod
    def build_messages(user_message: str, system_prompt: str = "",
                       history: list[dict] | None = None) -> list[dict]:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        if history:
            messages.extend(history)
        messages.append({"role": "user", "content": user_message})
        return messages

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
        messages = self.build_messages(user_message, system_prompt, history)

        response = await self._client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        self._track_usage(response.usage, agent_id)
        return response.choices[0].message.content or ""

    async def chat_stream(
        self,
        user_message: str,
        system_prompt: str = "",
        history: list[dict] | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2000,
        agent_id: str | None = None,
    ):
        """Stream a chat response, yielding text chunks as they arrive."""
        messages = self.build_messages(user_message, system_prompt, history)
        stream = await self._client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=True,
        )
        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content

    async def chat_with_tools(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        temperature: float = 0.7,
        max_tokens: int = 2000,
        agent_id: str | None = None,
    ) -> dict[str, Any]:
        """Send a chat request and return an assistant message dict, including tool_calls."""
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"

        response = await self._client.chat.completions.create(**kwargs)
        self._track_usage(response.usage, agent_id)
        message = response.choices[0].message
        payload = message.model_dump(exclude_none=True)
        if tools and not payload.get("tool_calls"):
            synthetic_calls = self._parse_dsml_tool_calls(payload.get("content") or "")
            if not synthetic_calls:
                synthetic_calls = self._parse_xml_tool_calls(payload.get("content") or "")
            if synthetic_calls:
                return {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": synthetic_calls,
                    "_qiyeos_synthetic_tool_calls": True,
                    "_qiyeos_original_content": payload.get("content") or "",
                }
        return payload

    @classmethod
    def _parse_dsml_tool_calls(cls, content: str) -> list[dict[str, Any]]:
        """Parse text-form DSML tool calls emitted by some OpenAI-compatible models."""
        if not content or "DSML" not in content:
            return []

        normalized = content.replace("｜", "|")
        calls: list[dict[str, Any]] = []
        for index, invoke in enumerate(cls._DSML_INVOKE_RE.finditer(normalized), start=1):
            attrs = cls._parse_attrs(invoke.group("attrs"))
            name = str(attrs.get("name") or "").strip()
            if not name:
                continue

            args: dict[str, Any] = {}
            for param in cls._DSML_PARAMETER_RE.finditer(invoke.group("body")):
                param_attrs = cls._parse_attrs(param.group("attrs"))
                param_name = str(param_attrs.get("name") or "").strip()
                if not param_name:
                    continue
                raw_value = unescape(param.group("body").strip())
                is_string = str(param_attrs.get("string", "true")).lower() != "false"
                args[param_name] = raw_value if is_string else cls._parse_non_string_value(raw_value)

            calls.append({
                "id": f"call_dsml_{index}",
                "type": "function",
                "function": {
                    "name": name,
                    "arguments": json.dumps(args, ensure_ascii=False),
                },
            })
        return calls

    @classmethod
    def _parse_xml_tool_calls(cls, content: str) -> list[dict[str, Any]]:
        if not content or "<tool_call" not in content:
            return []

        match = cls._XML_TOOL_CALLS_RE.search(content)
        body = match.group("body") if match else content
        calls: list[dict[str, Any]] = []

        for index, tool_call in enumerate(cls._XML_TOOL_CALL_RE.finditer(body), start=1):
            attrs = cls._parse_attrs(tool_call.group("attrs"))
            call_id = str(attrs.get("id") or f"call_xml_{index}")
            raw_body = unescape(tool_call.group("body").strip())
            name = ""
            args: dict[str, Any] = {}

            if raw_body:
                try:
                    payload = json.loads(raw_body)
                except json.JSONDecodeError:
                    payload = None

                if isinstance(payload, dict):
                    name = str(payload.get("name") or "").strip()
                    raw_args = payload.get("arguments", {})
                    if isinstance(raw_args, str):
                        try:
                            args = json.loads(raw_args)
                        except json.JSONDecodeError:
                            args = {"_raw": raw_args}
                    elif isinstance(raw_args, dict):
                        args = raw_args
                    else:
                        args = {"value": raw_args}
                else:
                    name = raw_body.strip()

            if not name:
                continue

            calls.append({
                "id": call_id,
                "type": "function",
                "function": {
                    "name": name,
                    "arguments": json.dumps(args, ensure_ascii=False),
                },
            })

        return calls

    @classmethod
    def _parse_attrs(cls, text: str) -> dict[str, str]:
        return {match.group(1): unescape(match.group(2)) for match in cls._ATTR_RE.finditer(text)}

    @staticmethod
    def _parse_non_string_value(value: str) -> Any:
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            pass
        lowered = value.lower()
        if lowered == "true":
            return True
        if lowered == "false":
            return False
        if lowered in {"null", "none"}:
            return None
        try:
            return int(value)
        except ValueError:
            pass
        try:
            return float(value)
        except ValueError:
            return value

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
