"""A small client for any OpenAI-compatible chat-completions endpoint.

Gemini, OpenAI, Groq and OpenRouter all speak this shape, so the deployment can
switch provider with two environment variables and no code change.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

import httpx

from ..config import settings


class LLMError(Exception):
    pass


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict
    # Some providers attach data to a tool call that must be echoed back verbatim on the
    # next turn (Gemini 3 sends a thought_signature here and rejects the call without it).
    extra: dict | None = None


@dataclass
class LLMResult:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    model: str = ""

    @property
    def cost_usd(self) -> float:
        return (self.input_tokens / 1_000_000) * settings.llm_input_cost_per_m + \
               (self.output_tokens / 1_000_000) * settings.llm_output_cost_per_m


def _tool_schema(specs: list[dict]) -> list[dict]:
    return [{"type": "function", "function": spec} for spec in specs]


async def stream_chat(messages: list[dict], specs: list[dict], on_token=None,
                      temperature: float = 0.2) -> LLMResult:
    """One model turn, streamed. Calls on_token(text) for each text delta."""
    if not settings.llm_ready:
        raise LLMError("LLM_API_KEY is not set, so Genie cannot think. Set it in the environment.")

    payload = {
        "model": settings.llm_model,
        "messages": messages,
        "tools": _tool_schema(specs),
        "temperature": temperature,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    url = settings.llm_base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {settings.llm_api_key}", "Content-Type": "application/json"}

    started = time.perf_counter()
    result = LLMResult(model=settings.llm_model)
    # Tool-call fragments arrive across chunks and are stitched together by index.
    partial: dict[int, dict] = {}

    async with httpx.AsyncClient(timeout=90) as client:
        async with client.stream("POST", url, json=payload, headers=headers) as response:
            if response.status_code == 400 and "stream_options" in json.dumps(payload):
                # Some compatible gateways reject stream_options; retry without it.
                body = await response.aread()
                payload.pop("stream_options", None)
                return await _retry_without_usage(url, payload, headers, on_token, started, result, body)
            if response.status_code >= 400:
                body = await response.aread()
                raise LLMError(f"{response.status_code} from the model provider: {body[:400]!r}")
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    continue
                usage = chunk.get("usage")
                if usage:
                    result.input_tokens = usage.get("prompt_tokens", result.input_tokens)
                    result.output_tokens = usage.get("completion_tokens", result.output_tokens)
                for choice in chunk.get("choices", []):
                    delta = choice.get("delta") or {}
                    text = delta.get("content")
                    if text:
                        result.text += text
                        if on_token:
                            await on_token(text)
                    for call in delta.get("tool_calls") or []:
                        index = call.get("index", 0)
                        slot = partial.setdefault(index, {"id": "", "name": "", "arguments": "", "extra": None})
                        if call.get("extra_content"):
                            slot["extra"] = call["extra_content"]
                        if call.get("id"):
                            slot["id"] = call["id"]
                        function = call.get("function") or {}
                        if function.get("name"):
                            slot["name"] += function["name"]
                        if function.get("arguments"):
                            slot["arguments"] += function["arguments"]

    result.latency_ms = int((time.perf_counter() - started) * 1000)
    if not result.input_tokens:
        # Providers that do not return usage: estimate from characters.
        result.input_tokens = max(1, len(json.dumps(messages)) // 4)
        result.output_tokens = max(1, len(result.text) // 4)

    for index in sorted(partial):
        slot = partial[index]
        try:
            arguments = json.loads(slot["arguments"] or "{}")
        except json.JSONDecodeError:
            arguments = {}
        result.tool_calls.append(ToolCall(id=slot["id"] or f"call_{index}", name=slot["name"],
                                          arguments=arguments, extra=slot.get("extra")))
    return result


async def _retry_without_usage(url, payload, headers, on_token, started, result, first_body) -> LLMResult:
    payload["stream"] = False
    async with httpx.AsyncClient(timeout=90) as client:
        response = await client.post(url, json=payload, headers=headers)
    if response.status_code >= 400:
        raise LLMError(f"{response.status_code} from the model provider: "
                       f"{first_body[:200]!r} / {response.text[:200]!r}")
    data = response.json()
    result.latency_ms = int((time.perf_counter() - started) * 1000)
    usage = data.get("usage") or {}
    result.input_tokens = usage.get("prompt_tokens") or max(1, len(json.dumps(payload["messages"])) // 4)
    result.output_tokens = usage.get("completion_tokens") or 1
    message = (data.get("choices") or [{}])[0].get("message") or {}
    result.text = message.get("content") or ""
    if result.text and on_token:
        await on_token(result.text)
    for index, call in enumerate(message.get("tool_calls") or []):
        function = call.get("function") or {}
        try:
            arguments = json.loads(function.get("arguments") or "{}")
        except json.JSONDecodeError:
            arguments = {}
        result.tool_calls.append(ToolCall(id=call.get("id") or f"call_{index}",
                                          name=function.get("name", ""), arguments=arguments,
                                          extra=call.get("extra_content")))
    return result
