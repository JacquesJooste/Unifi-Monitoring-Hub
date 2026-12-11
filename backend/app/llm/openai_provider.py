"""OpenAI Responses and Ollama-compatible chat-completions providers."""
from __future__ import annotations

import json

import openai

from .base import AgentResult, LLMProvider, ToolCallRecord, ToolSpec, preview


class OpenAICompatibleProvider(LLMProvider):
    def __init__(self, name: str, api_key: str | None, default_model: str, base_url: str | None = None, client=None):
        self.name = name
        self.client = client or openai.OpenAI(api_key=api_key or "unused", base_url=base_url or None)
        self.default_model = default_model

    def run(self, *, system, prompt, tools, model=None, max_steps=12) -> AgentResult:
        model = model or self.default_model
        by_name = {t.name: t for t in tools}
        tool_defs = [
            {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}
            for t in tools
        ]
        messages: list[dict] = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        calls: list[ToolCallRecord] = []

        for _ in range(max_steps):
            kwargs = {"model": model, "messages": messages}
            if tool_defs:
                kwargs["tools"] = tool_defs
            response = self.client.chat.completions.create(**kwargs)
            choice = response.choices[0]
            msg = choice.message
            if not msg.tool_calls:
                return AgentResult(text=(msg.content or "").strip(), tool_calls=calls, model=response.model, stop_reason=choice.finish_reason)

            messages.append(
                {
                    "role": "assistant",
                    "content": msg.content or "",
                    "tool_calls": [
                        {"id": tc.id, "type": "function", "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                        for tc in msg.tool_calls
                    ],
                }
            )
            for tc in msg.tool_calls:
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                tool = by_name.get(tc.function.name)
                output = tool.call(args) if tool else json.dumps({"error": f"unknown tool {tc.function.name}"})
                calls.append(ToolCallRecord(tc.function.name, args, preview(output)))
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": output})

        return AgentResult(text="Stopped: the agent reached its step limit.", tool_calls=calls, model=model, stop_reason="max_steps")


class OpenAIProvider(OpenAICompatibleProvider):
    def run(self, *, system, prompt, tools, model=None, max_steps=12) -> AgentResult:
        model = model or self.default_model
        by_name = {t.name: t for t in tools}
        tool_defs = [
            {"type": "function", "name": t.name, "description": t.description, "parameters": t.parameters, "strict": False}
            for t in tools
        ]
        inputs: list[dict] = [{"role": "user", "content": prompt}]
        calls: list[ToolCallRecord] = []

        for _ in range(max_steps):
            kwargs = {"model": model, "instructions": system, "input": inputs}
            if tool_defs:
                kwargs["tools"] = tool_defs
            response = self.client.responses.create(**kwargs)
            if response.status != "completed":
                raise RuntimeError(f"OpenAI response {response.status}: {response.error or response.incomplete_details}")

            tool_calls = [item for item in response.output if item.type == "function_call"]
            if not tool_calls:
                refusals = [
                    block.refusal for item in response.output if item.type == "message"
                    for block in item.content if block.type == "refusal"
                ]
                if refusals:
                    return AgentResult(text="\n".join(refusals), tool_calls=calls, model=response.model, stop_reason="refusal")
                if not response.output_text.strip():
                    raise RuntimeError("OpenAI response contained no text or function calls")
                return AgentResult(text=response.output_text.strip(), tool_calls=calls, model=response.model, stop_reason="completed")

            inputs = inputs + [item.model_dump(exclude_none=True) for item in response.output]
            for tc in tool_calls:
                try:
                    args = json.loads(tc.arguments)
                    if not isinstance(args, dict):
                        raise ValueError("tool arguments must be a JSON object")
                except (json.JSONDecodeError, ValueError) as exc:
                    raise ValueError(f"Invalid arguments for tool {tc.name}: {exc}") from exc
                tool = by_name.get(tc.name)
                output = tool.call(args) if tool else json.dumps({"error": f"unknown tool {tc.name}"})
                calls.append(ToolCallRecord(tc.name, args, preview(output)))
                inputs.append({"type": "function_call_output", "call_id": tc.call_id, "output": output})

        return AgentResult(text="Stopped: the agent reached its step limit.", tool_calls=calls, model=model, stop_reason="max_steps")
