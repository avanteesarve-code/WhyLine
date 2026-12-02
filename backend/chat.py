"""Groq tool-calling chat for WhyLine's market assistant."""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any

import httpx

import tools

if TYPE_CHECKING:
    from config import Settings
    from state import MarketState

log = logging.getLogger("whyline.chat")


class ChatUnavailable(Exception):
    pass


class ChatError(Exception):
    pass


def _arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _content(message: dict[str, Any]) -> str:
    value = message.get("content")
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts = []
        for part in value:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        return " ".join(parts).strip()
    return ""


async def reply(
    messages: list[Any],
    market: MarketState,
    settings: Settings,
) -> str:
    if not settings.groq_api_key:
        raise ChatUnavailable("Add GROQ_API_KEY to backend/.env to enable the assistant.")

    conversation: list[dict[str, Any]] = []
    for message in messages:
        role = getattr(message, "role", None)
        content = getattr(message, "content", "")
        if role in ("user", "assistant") and isinstance(content, str) and content.strip():
            conversation.append({"role": role, "content": content.strip()})
    if not conversation or conversation[-1]["role"] != "user":
        raise ChatError("Send a user message to the assistant.")

    payload: dict[str, Any] = {
        "model": settings.groq_chat_model,
        "messages": [
            {"role": "system", "content": tools.SYSTEM_PROMPT},
            *conversation,
        ],
        "tools": tools.TOOL_DEFINITIONS,
        "tool_choice": "auto",
        "temperature": 0.2,
        "max_completion_tokens": 700,
    }
    url = settings.groq_base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {settings.groq_api_key}"}

    async with httpx.AsyncClient(timeout=settings.chat_timeout) as http:
        for _ in range(max(1, settings.chat_tool_rounds)):
            try:
                response = await http.post(url, json=payload, headers=headers)
            except httpx.TimeoutException as exc:
                raise ChatError("The model took too long to respond.") from exc
            except httpx.HTTPError as exc:
                raise ChatError("Could not reach the model provider.") from exc

            if response.status_code in (401, 403):
                raise ChatUnavailable("Groq rejected GROQ_API_KEY. Check backend/.env.")
            if response.status_code >= 500:
                raise ChatError("The model provider is temporarily unavailable.")
            try:
                response.raise_for_status()
                data = response.json()
                choices = data["choices"]
                message = choices[0]["message"]
            except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
                log.warning("chat response malformed (%s)", type(exc).__name__)
                raise ChatError("The model returned an unexpected response.") from exc

            calls = message.get("tool_calls") or []
            if not calls:
                text = _content(message)
                if text:
                    return text
                raise ChatError("The model returned an empty response.")

            payload["messages"].append(message)
            for call in calls:
                function = call.get("function") if isinstance(call, dict) else None
                if not isinstance(function, dict):
                    continue
                name = function.get("name")
                tool_call_id = call.get("id") if isinstance(call, dict) else None
                if not isinstance(name, str):
                    continue
                result = await tools.execute_tool(name, _arguments(function.get("arguments")), market)
                payload["messages"].append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call_id or name,
                        "content": json.dumps(result, separators=(",", ":")),
                    }
                )

    raise ChatError("The assistant used too many tool steps. Try a shorter question.")
