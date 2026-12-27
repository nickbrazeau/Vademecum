"""What every tool module shares: error translation and a few annotations."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Awaitable
from typing import Any, TypeVar

from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import ValidationError

from vademecum.storage.common import RESULT_BYTES, fitting

from ..api_client import ApiError

T = TypeVar("T")

# Read-only: answers from the Mac, changes nothing, contacts nothing outside it. Handing out text to work
# with is reading, too: the turn it opens changes nothing of the person's, and what comes back is a write.
READ = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
# Writes a record on the Mac. Nothing leaves the machine.
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
# Starts something that transmits: a model turn on the Mac's own connection (Codex or Claude), or a PubMed
# lookup. The host shows these differently, which is the point of saying so.
TRANSMITS = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=True)


async def call(awaitable: Awaitable[T]) -> T:
    """Run one API call, turning a refusal into a message the model can read.

    The API's message is already plain language and never echoes what was
    submitted. Nothing else about the failure -- no status line, no body, no
    traceback -- crosses into the tool result.
    """
    try:
        return await awaitable
    except ApiError as exc:
        raise ToolError(exc.message) from None


def refusal(error: ValidationError) -> str:
    """ "Not accepted. explanation 3 quote: Field required." The field and the rule, never what was sent."""
    rules: dict[str, list[str]] = defaultdict(list)
    for problem in error.errors(include_input=False, include_url=False, include_context=False):
        where = problem["loc"][:-1] if problem["type"] == "extra_forbidden" else problem["loc"]  # Its name was sent, too.
        rules[problem["msg"]].append(" ".join(str(part + 1) if isinstance(part, int) else part for part in where))
    return "Not accepted. " + " ".join(
        f"{', '.join(fields[:10])}{f' and {len(fields) - 10} more' if len(fields) > 10 else ''}: {rule}."
        for rule, fields in rules.items()
    )


def once(result: dict[str, Any]) -> str:
    """A long result, as text only. As an object it goes out twice, and a client that cuts long output shows neither whole."""
    return json.dumps(result, ensure_ascii=False, separators=(",", ":"))


def listing(items: list[Any], **extra: Any) -> dict[str, Any]:
    """A list, as an object: structured output wants a top-level object."""
    return {"count": len(items), "items": items, **extra}


def newest(items: list[Any], limit: int | None = None) -> str:
    """As many of the newest as one result holds, and how many older ones there are. The list comes with the newest first."""
    shown = fitting(items[:limit], RESULT_BYTES - 100)
    older = len(items) - len(shown)
    return once(listing(shown, **({"older_not_shown": older} if older else {})))
