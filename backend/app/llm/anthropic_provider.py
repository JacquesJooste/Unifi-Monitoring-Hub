from __future__ import annotations

import anthropic

from .base import AgentResult, LLMProvider, ToolCallRecord, ToolSpec, preview

# Models that accept the server-side refusal fallback ("fallbacks": "default").
_FALLBACK_MODELS = {"claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1"}


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, api_key: str | None, default_model: str = "claude-opus-5-5", client=None):
        self.client = client or anthropic.Anthropic(api_key=api_key or None)
        self.default_model = default_model

    def run(self, *, system, prompt, tools, model=None, max_steps=12) -> AgentResult:
        model = model or self.default_model
        by_name = {t.name: t for t in tools}
        tool_defs = [{"name": t.name, "description": t.description, "input_schema": t.parameters} for t in tools]
        messages: list = [{"role": "user", "content": prompt}]
        calls: list[ToolCallRecord] = []

        for _ in range(max_steps):
            kwargs = dict(model=model, max_tokens=16000, system=system, messages=messages, tools=tool_defs)
            if model in _FALLBACK_MODELS:
                # If a safety classifier declines, the API re-runs the turn on a fallback model.
                response = self.client.beta.messages.create(
                    **kwargs, betas=["server-side-fallback-2026-07-01"], fallbacks="default"
                )
            else:
                response = self.client.messages.create(**kwargs)

            if response.stop_reason == "refusal":
                return AgentResult(text="The model declined this request.", tool_calls=calls, model=model, stop_reason="refusal")

            if response.stop_reason == "pause_turn":
                messages.append({"role": "assistant", "content": response.content})
                continue

            tool_uses = [b for b in response.content if b.type == "tool_use"]
            if response.stop_reason != "tool_use" or not tool_uses:
                text = "\n".join(b.text for b in response.content if b.type == "text").strip()
                return AgentResult(text=text, tool_calls=calls, model=response.model, stop_reason=response.stop_reason)

            # Keep the full assistant content (thinking blocks included) unchanged.
            messages.append({"role": "assistant", "content": response.content})
            results = []
            for block in tool_uses:
                tool = by_name.get(block.name)
                output = tool.call(block.input) if tool else f'{{"error": "unknown tool {block.name}"}}'
                calls.append(ToolCallRecord(block.name, dict(block.input or {}), preview(output)))
                results.append(
                    {"type": "tool_result", "tool_use_id": block.id, "content": output, "is_error": tool is None}
                )
            # All results for one turn go back in a single user message.
            messages.append({"role": "user", "content": results})

        return AgentResult(text="Stopped: the agent reached its step limit.", tool_calls=calls, model=model, stop_reason="max_steps")
