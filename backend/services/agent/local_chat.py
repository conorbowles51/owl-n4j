"""The agent's chat model when the models run on this machine: Ollama's own chat endpoint behind LangChain's interface.

Ollama's OpenAI-compatible endpoint is not used: it takes no context length, and a conversation longer than the
server's default would be cut without a word (services.local_models). Here a conversation that does not fit is refused
with the reason.
"""
from __future__ import annotations

import json
import uuid
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool

from services import local_models


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(p.get("text") or "") if isinstance(p, dict) else str(p) for p in content)
    return str(content or "")


def to_wire(messages: list[Any]) -> list[dict[str, Any]]:
    """LangChain messages in Ollama's form: a tool's arguments stay an object, a result names its tool."""
    out: list[dict[str, Any]] = []
    for message in messages:
        if isinstance(message, SystemMessage):
            out.append({"role": "system", "content": _text(message.content)})
        elif isinstance(message, ToolMessage):
            out.append({"role": "tool", "tool_name": message.name or "", "content": _text(message.content)})
        elif isinstance(message, AIMessage):
            item: dict[str, Any] = {"role": "assistant", "content": _text(message.content)}
            if message.tool_calls:
                item["tool_calls"] = [{"function": {"name": call["name"], "arguments": call.get("args") or {}}}
                                      for call in message.tool_calls]
            out.append(item)
        else:
            out.append({"role": "user", "content": _text(message.content)})
    return out


def _calls(raw: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    good, bad = [], []
    for entry in raw:
        function = entry.get("function") or {}
        arguments = function.get("arguments")
        call_id = str(entry.get("id") or f"call_{uuid.uuid4().hex[:12]}")
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments or "{}")
            except ValueError as exc:
                bad.append({"name": function.get("name"), "args": arguments, "id": call_id, "error": str(exc)})
                continue
        good.append({"name": str(function.get("name") or ""), "args": arguments or {}, "id": call_id})
    return good, bad


class LocalChat(BaseChatModel):
    model_id: str
    thinking: bool = False

    @property
    def _llm_type(self) -> str:
        return "loupe-local"

    @property
    def _identifying_params(self) -> dict[str, Any]:
        return {"model": self.model_id}

    def bind_tools(self, tools: Any, *, tool_choice: Any = None, **kwargs: Any):
        return self.bind(tools=[convert_to_openai_tool(tool) for tool in tools], **kwargs)

    def _generate(self, messages: list[Any], stop: list[str] | None = None, run_manager: Any = None,
                  **kwargs: Any) -> ChatResult:
        answer = local_models.chat(self.model_id, to_wire(messages), tools=kwargs.get("tools"),
                                   thinking=self.thinking)
        if answer["finish_reason"] != "stop":
            # An answer cut at its limit is never shown as whole, and a cut tool call is never run.
            raise local_models.LocalModelError(
                "The model on this machine reached its length limit before it finished. Ask for a smaller part.")
        calls, unreadable = _calls(answer["tool_calls"])
        usage = answer["usage"]
        message = AIMessage(
            content=answer["text"], tool_calls=calls, invalid_tool_calls=unreadable,
            usage_metadata={"input_tokens": usage["prompt_tokens"], "output_tokens": usage["completion_tokens"],
                            "total_tokens": usage["total_tokens"]},
            response_metadata={"model_name": self.model_id, "finish_reason": answer["finish_reason"]})
        return ChatResult(generations=[ChatGeneration(message=message)])
