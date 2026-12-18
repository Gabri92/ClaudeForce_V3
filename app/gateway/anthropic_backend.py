"""Real backend: the only module that imports the Anthropic client."""

from __future__ import annotations

import anthropic

from app.common.errors import ConfigError
from app.common.settings import Settings
from app.gateway.types import BackendReply, BackendRequest


class AnthropicBackend:
    def __init__(self, api_key: str) -> None:
        self._client = anthropic.Anthropic(api_key=api_key, max_retries=2)

    def complete(self, request: BackendRequest) -> BackendReply:
        tools = []
        if request.web_search:
            tools.append(
                {
                    "type": request.web_search_tool_type,
                    "name": "web_search",
                    "max_uses": request.max_web_searches,
                }
            )
        kwargs = {"tools": tools} if tools else {}
        response = self._client.messages.create(
            model=request.model,
            max_tokens=request.max_tokens,
            system=request.system,
            messages=[{"role": "user", "content": request.user}],
            timeout=request.timeout_s,
            **kwargs,
        )
        text = "".join(block.text for block in response.content if block.type == "text")
        usage = response.usage
        server_tools = getattr(usage, "server_tool_use", None)
        searches = getattr(server_tools, "web_search_requests", 0) or 0
        stop = str(getattr(response, "stop_reason", "") or "")
        return BackendReply(text, usage.input_tokens, usage.output_tokens, searches, stop)


def build_backend(settings: Settings) -> AnthropicBackend:
    """Real backend from the settings; a missing key is a configuration error."""
    if not settings.api_key:
        raise ConfigError("ANTHROPIC_API_KEY is missing: put it in .env (see .env.example)")
    return AnthropicBackend(settings.api_key)
