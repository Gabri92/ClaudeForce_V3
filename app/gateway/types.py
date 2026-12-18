"""Types of the Gateway: what an agent asks, what a backend does, what comes back."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from pydantic import BaseModel


@dataclass(frozen=True)
class LLMRequest:
    """One call to Claude, as an agent describes it."""

    agent: str
    system: str
    prompt: str
    # Text from sites, PDFs or search results: it enters the prompt only between delimiters.
    external: list[str] = field(default_factory=list)
    web_search: bool = False
    model: str | None = None
    max_tokens: int | None = None
    # Web searches allowed in this call; None means the default of the llm settings.
    max_web_searches: int | None = None
    search_id: int | None = None


@dataclass(frozen=True)
class BackendRequest:
    """What the Gateway sends to a backend (the real client or the fake)."""

    model: str
    system: str
    user: str
    max_tokens: int
    timeout_s: float
    web_search: bool
    max_web_searches: int
    web_search_tool_type: str


@dataclass(frozen=True)
class BackendReply:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    web_searches: int = 0
    stop_reason: str = ""


class Backend(Protocol):
    def complete(self, request: BackendRequest) -> BackendReply: ...


@dataclass(frozen=True)
class GatewayResult[T: BaseModel]:
    data: T
    model: str
    input_tokens: int
    output_tokens: int
    web_searches: int
    cost_usd: float
