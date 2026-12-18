"""Fake LLM with simulated web search, for tests and demos: no network, no key."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from app.gateway.types import BackendReply, BackendRequest

Handler = Callable[[BackendRequest], BackendReply | dict[str, Any] | str]


class FakeBackend:
    """Answers with recorded replies, in order, or with the result of a handler.

    A reply can be a BackendReply, a dict (sent as JSON) or a string (sent as is). Every
    request is kept in `calls`. Set `web_searches` to simulate searches done by the model.
    """

    def __init__(
        self,
        replies: list[BackendReply | dict[str, Any] | str] | None = None,
        handler: Handler | None = None,
        *,
        input_tokens: int = 100,
        output_tokens: int = 50,
        web_searches: int = 0,
    ) -> None:
        self._replies = list(replies or [])
        self._handler = handler
        self._defaults = (input_tokens, output_tokens, web_searches)
        self.calls: list[BackendRequest] = []

    def complete(self, request: BackendRequest) -> BackendReply:
        self.calls.append(request)
        if self._handler is not None:
            reply = self._handler(request)
        elif self._replies:
            reply = self._replies.pop(0)
        else:
            raise RuntimeError("FakeBackend has no reply left")
        if isinstance(reply, BackendReply):
            return reply
        text = reply if isinstance(reply, str) else json.dumps(reply)
        tokens_in, tokens_out, searches = self._defaults
        return BackendReply(text, tokens_in, tokens_out, searches if request.web_search else 0)
