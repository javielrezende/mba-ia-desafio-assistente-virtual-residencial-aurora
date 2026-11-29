"""Helpers shared by the specialists' tools."""

import logging
from datetime import date
from typing import Any

from google.adk.tools import BaseTool, ToolContext

logger = logging.getLogger(__name__)


def session_apartment(tool_context: ToolContext) -> str:
    """The apartment that owns this session (Guarantee 2).

    It is the session's `user_id`, fixed by the API when the session is created. No tool
    takes an apartment argument, so nothing the model writes can point a tool elsewhere.
    """
    return tool_context.user_id


def parse_date(value: str) -> date:
    """Parse a YYYY-MM-DD date coming from the model."""
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise ValueError(f"Invalid date {value!r}. Use the format YYYY-MM-DD, e.g. 2030-04-20.") from None


def handle_tool_error(
    tool: BaseTool, args: dict[str, Any], tool_context: ToolContext, error: Exception
) -> dict | None:
    logger.error("Error running tool %s: %s", tool.name, error)
    if isinstance(error, ValueError):
        return {"status": "error", "message": str(error)}
    return {"status": "error", "message": "An unexpected error occurred while processing the request."}
