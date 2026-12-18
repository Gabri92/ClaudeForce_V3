"""Exceptions shared by all modules."""

MSG_NO_AGENT = "L'agente non è attivo: manca la chiave di Claude nel file .env."


class ClaudeForceError(Exception):
    """Base class of every error raised on purpose by the program."""


class ConfigError(ClaudeForceError):
    """Configuration is missing, unknown or unsafe. Stops the program at once."""


class SchemaViolation(ClaudeForceError):
    """An agent answer does not match its schema. It is logged as an error, never used."""


class GatewayError(ClaudeForceError):
    """A call to Claude failed."""


class ReaderError(ClaudeForceError):
    """A page could not be read."""


class ManualError(ClaudeForceError):
    """A change to the Manual is not allowed or does not fit the template."""


class SearchError(ClaudeForceError):
    """A search step is not allowed or cannot be done.

    `kind` says why (the API maps it to an HTTP code): not_found, conflict (wrong state),
    unavailable (no agent), upstream (the agent's result is unusable), invalid (nothing to
    show), bad_choice (the zones chosen are not valid).
    """

    def __init__(self, message: str, kind: str = "invalid") -> None:
        super().__init__(message)
        self.kind = kind


class ManualIncomplete(ClaudeForceError):  # noqa: N818
    """A search cannot start: required fields of the Manual are missing."""

    def __init__(self, missing: list[str]) -> None:
        super().__init__(f"Manual incomplete, missing fields: {', '.join(missing)}")
        self.missing = missing
