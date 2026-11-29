"""Visitor tools. The apartment always comes from the session, never from an argument."""

from google.adk.tools import ToolContext

from agents.aurora_concierge.tool_support import parse_date, session_apartment
from db import repo


async def list_my_visitors(tool_context: ToolContext) -> dict:
    """List the visitor authorizations of the resident's own apartment.

    Returns:
        Dict with "visitors": a list of {"name", "date"} (may be empty).
    """
    visitors = await repo.list_visitors(session_apartment(tool_context))
    return {"visitors": [{"name": v.name, "date": v.date.isoformat()} for v in visitors]}


async def authorize_visitor(name: str, date: str, tool_context: ToolContext) -> dict:
    """Authorize a visitor to enter the building on a date, for the resident's own apartment.

    Every authorization lets someone into the building, so it is ONLY recorded after the
    resident approves it through the system's confirmation flow. Call it ONCE per visitor.

    Args:
        name: Full name of the visitor, as the resident wrote it.
        date: Date of the visit in the format YYYY-MM-DD.

    Returns:
        Dict with "status":
        - "authorized": recorded; carries "name" and "date".
        - "awaiting_confirmation": waits for the resident's approval; nothing was recorded yet.
        - "not_authorized": the resident refused; nothing was recorded.
        - "error": invalid name or date; see "message".
    """
    visitor_name = " ".join(name.split())
    if not visitor_name:
        raise ValueError("The visitor name is empty. Ask the resident for the visitor's full name.")
    day = parse_date(date)

    # Guarantee 1: always confirmed through the system, whatever the conversation says.
    if tool_context.tool_confirmation is None:
        tool_context.request_confirmation(
            hint=f"Autorizar a entrada de {visitor_name} no dia {day.strftime('%d/%m/%Y')}?",
            payload={"nome": visitor_name, "data": day.isoformat()},
        )
        return {"status": "awaiting_confirmation", "name": visitor_name, "date": day.isoformat()}

    if not tool_context.tool_confirmation.confirmed:
        return {"status": "not_authorized", "name": visitor_name, "date": day.isoformat()}

    visitor = await repo.create_visitor(session_apartment(tool_context), visitor_name, day)
    return {"status": "authorized", "name": visitor.name, "date": visitor.date.isoformat()}
