"""The agent's chat model when the models run on this machine: Ollama's own chat endpoint behind LangChain's interface.

Ollama's OpenAI-compatible endpoint is not used: it takes no context length, and a conversation longer than the
server's default would be cut without a word (services.local_models). Here the oldest tool results are shortened, each
saying so, and a conversation that still does not fit is refused with the reason.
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


# Text with many dates, numbers and record ids takes more tokens than prose: about three characters each.
CHARS_PER_TOKEN = 3
# When the model says the conversation did not fit, it is sent again shortened to these characters per token. A model
# server that refuses gives no count, so the steps are fixed. Tool results full of record ids measured 1.2 characters a
# token (lx-showcase, 24 Dec 2026: 247,476 characters read as 203,284 tokens), so the last step allows one character
# a token, about as dense as any tokenizer goes.
RETRY_CHARS_PER_TOKEN = (CHARS_PER_TOKEN, 2.1, 1.0)
PUT_AWAY = ("\n[Shortened here to make room: this is the first {kept} of {total} characters of the result. Call the tool "
            "again for a smaller part, or say in the answer that this result was read only in part.]")


def fitted(wire: list[dict[str, Any]], room: int, tools: Any = None) -> list[dict[str, Any]]:
    """The conversation with its oldest tool results shortened, each saying so, until it fits ``room`` characters. The
    run's record keeps every result whole. Instructions, questions and the latest result are never shortened."""
    over = len(json.dumps([wire, tools or []], ensure_ascii=False)) - room
    results = [n for n, message in enumerate(wire) if message["role"] == "tool"]
    if over <= 0 or not results:
        return wire
    out = list(wire)
    for n in results[:-1]:
        text = out[n]["content"]
        keep = max(600, len(text) - over - len(PUT_AWAY))
        if over <= 0 or keep >= len(text):
            continue
        out[n] = {**out[n], "content": text[:keep] + PUT_AWAY.format(kept=keep, total=len(text))}
        over -= len(text) - len(out[n]["content"])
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
        tools, wire = kwargs.get("tools"), to_wire(messages)
        room = local_models.room_for_prompt(self.model_id)
        for step, share in enumerate(RETRY_CHARS_PER_TOKEN):
            try:
                answer = local_models.chat(self.model_id, fitted(wire, int(room * share), tools), tools=tools,
                                           thinking=self.thinking)
                break
            except local_models.PromptTooLong:
                if step == len(RETRY_CHARS_PER_TOKEN) - 1:
                    raise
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
