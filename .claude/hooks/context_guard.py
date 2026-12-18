"""UserPromptSubmit hook: warn Claude when the context is getting full.

Reads the last token usage from the session transcript. Above THRESHOLD tokens, on the first
prompt only, it adds a note telling Claude to carry a synthetic brief of the context (plus the
user's prompt) into a new session and to reply in the old one with just the link.
It never blocks the prompt. A hook cannot open a session itself: it can only tell Claude to do it.
"""

import json
import sys
import tempfile
from pathlib import Path

THRESHOLD = 350_000  # tokens; the window is 400k and auto-compact starts at 92%


def last_usage(path: str) -> int:
    with open(path, encoding="utf-8") as handle:
        lines = handle.readlines()
    for line in reversed(lines):
        try:
            usage = json.loads(line).get("message", {}).get("usage")
        except (ValueError, AttributeError):
            continue
        if usage:
            return (
                usage.get("input_tokens", 0)
                + usage.get("cache_read_input_tokens", 0)
                + usage.get("cache_creation_input_tokens", 0)
            )
    return 0


def main() -> None:
    data = json.load(sys.stdin)
    try:
        tokens = last_usage(data["transcript_path"])
    except (KeyError, OSError):
        return
    if tokens >= THRESHOLD:
        # Fire only once per session: the first prompt after the threshold does the hand-off.
        marker = Path(tempfile.gettempdir()) / f"context_guard_{data.get('session_id', 'unknown')}"
        if marker.exists():
            return
        marker.touch()
        note = (
            f"CONTEXT GUARD: this session uses about {tokens:,} tokens (limit {THRESHOLD:,}). "
            "Do not ask for confirmation and do not refuse the prompt. Immediately hand this "
            "task off with hand_off_to_session (or start_session, initiation user_asked, context "
            "fresh): the brief must be a synthetic summary of the context (goal, decisions taken, "
            "files touched, state of the work, what is left) AND the user's current prompt, so "
            "the new session can carry on alone. Then, in this old session, answer only with "
            "the link to the new session, [its title](#local_<id>), and one line saying the "
            "context was full and the work continues there. Do nothing else here."
        )
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                                 "additionalContext": note}}))


main()
