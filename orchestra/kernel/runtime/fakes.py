"""Minimal stable ports and deterministic fakes for model and tool results.

No LLM, HTTP, subprocess or live tool is ever used. Fakes depend only on their explicit inputs (no
inherited secrets, no wall clock, no randomness, no network). Inputs and outputs are bounded; every
operation outside the declared surface raises ``UnsupportedOperation``.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Protocol

from orchestra.kernel.domain.ids import CostUnits
from orchestra.kernel.errors import InvalidValue, UnsupportedOperation

MAX_PROMPT_CHARS = 16_384
MAX_OUTPUT_CHARS = 4_096
MAX_TOOL_INPUT_CHARS = 4_096
FAKE_TOOLS = ("echo", "checksum")


@dataclass(frozen=True)
class ModelRequest:
    prompt: str
    max_output_chars: int = 256

    def __post_init__(self):
        if type(self.prompt) is not str or not 0 < len(self.prompt) <= MAX_PROMPT_CHARS:
            raise InvalidValue(f"prompt must be a non-empty str of at most {MAX_PROMPT_CHARS} chars")
        if type(self.max_output_chars) is not int or not 1 <= self.max_output_chars <= MAX_OUTPUT_CHARS:
            raise InvalidValue(f"max_output_chars must be an int in 1..{MAX_OUTPUT_CHARS}")


@dataclass(frozen=True)
class ModelResult:
    text: str
    cost: CostUnits
    provider: str = "fake"


@dataclass(frozen=True)
class ToolCall:
    tool: str
    payload: str

    def __post_init__(self):
        if type(self.tool) is not str or type(self.payload) is not str:
            raise InvalidValue("tool and payload must be str")
        if len(self.payload) > MAX_TOOL_INPUT_CHARS:
            raise InvalidValue(f"tool payload exceeds {MAX_TOOL_INPUT_CHARS} chars")


@dataclass(frozen=True)
class ToolResult:
    tool: str
    output: str
    cost: CostUnits


class ModelPort(Protocol):
    def complete(self, request: ModelRequest) -> ModelResult: ...


class ToolPort(Protocol):
    def invoke(self, call: ToolCall) -> ToolResult: ...


class FakeModel:
    """Deterministic: the output is a function of (seed, prompt, max_output_chars) only."""

    def __init__(self, seed: str):
        if type(seed) is not str or not 0 < len(seed) <= 128:
            raise InvalidValue("fake model seed must be a non-empty str of at most 128 chars")
        self._seed = seed

    def complete(self, request: ModelRequest) -> ModelResult:
        if type(request) is not ModelRequest:
            raise InvalidValue("complete() requires a ModelRequest")
        digest = hashlib.sha256(f"{self._seed}\0{request.prompt}".encode()).hexdigest()
        text = (f"fake:{digest}" * (1 + request.max_output_chars // 69))[: request.max_output_chars]
        return ModelResult(text=text, cost=CostUnits(len(request.prompt) // 4 + 1))

    def stream(self, *_a, **_k):
        raise UnsupportedOperation("streaming is not supported by the fake model")

    def embed(self, *_a, **_k):
        raise UnsupportedOperation("embeddings are not supported by the fake model")


class FakeTool:
    """Two deterministic tools; every other tool name is an explicit unsupported operation."""

    def invoke(self, call: ToolCall) -> ToolResult:
        if type(call) is not ToolCall:
            raise InvalidValue("invoke() requires a ToolCall")
        if call.tool == "echo":
            return ToolResult("echo", call.payload, CostUnits(1))
        if call.tool == "checksum":
            return ToolResult("checksum", hashlib.sha256(call.payload.encode()).hexdigest(), CostUnits(1))
        raise UnsupportedOperation(f"tool {call.tool!r} is not available (fake tools: {', '.join(FAKE_TOOLS)})")
