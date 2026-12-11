"""Provider-neutral pieces of the LLM layer."""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolSpec:
    """A tool an agent may call. ``parameters`` is a JSON Schema object."""

    name: str
    description: str
    parameters: dict
    handler: Callable[[dict], Any]

    def call(self, args: dict) -> str:
        try:
            result = self.handler(args or {})
        except Exception as exc:  # surface tool errors to the model rather than crash the run
            return json.dumps({"error": f"{type(exc).__name__}: {exc}"})
        return result if isinstance(result, str) else json.dumps(result, default=str)


@dataclass
class ToolCallRecord:
    name: str
    arguments: dict
    result_preview: str


@dataclass
class AgentResult:
    text: str
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    model: str | None = None
    stop_reason: str | None = None


class LLMProvider(ABC):
    name: str

    @abstractmethod
    def run(
        self,
        *,
        system: str,
        prompt: str,
        tools: list[ToolSpec],
        model: str | None = None,
        max_steps: int = 12,
    ) -> AgentResult:
        """Run a tool-calling loop until the model returns a final answer."""


def preview(text: str, limit: int = 500) -> str:
    return text if len(text) <= limit else text[:limit] + "..."
