"""Reservation tools. The apartment always comes from the session, never from an argument."""

import datetime

from google.adk.tools import ToolContext

from agents.aurora_concierge.tool_support import parse_date, session_apartment
from db import repo
from db.models import AreaModel


async def _get_area(area: str) -> AreaModel:
    model = await repo.get_area(area.strip())
    if model is None:
        valid = ", ".join(a.id for a in await repo.list_areas())
        raise ValueError(f"Unknown area {area!r}. Use one of these area ids: {valid}.")
    return model


def _format_brl(amount: float) -> str:
    return f"R$ {amount:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _format_br_date(day: datetime.date) -> str:
    return day.strftime("%d/%m/%Y")


async def list_areas() -> dict:
    """List the common areas that can be booked.

    Returns:
        Dict with "areas": a list of {"area": <area id>, "name": <display name>,
        "fee": <booking fee in BRL; 0 means no charge>}. Pass the `area` id, exactly as
        returned, to the other reservation tools.
    """
    return {"areas": [{"area": a.id, "name": a.name, "fee": float(a.fee)} for a in await repo.list_areas()]}


async def check_availability(area: str, date: str) -> dict:
    """Check whether a common area is free on a date, without booking it.

    Args:
        area: Area id as returned by `list_areas` (e.g. "salao-de-festas", "churrasqueira", "quadra").
        date: Date in the format YYYY-MM-DD.

    Returns:
        Dict with "available": true when the date is free, false when it is taken. It never
        says who holds a reservation.
    """
    area_model = await _get_area(area)
    day = parse_date(date)
    return {"area": area_model.id, "date": day.isoformat(), "available": await repo.is_area_available(area_model.id, day)}


async def list_my_reservations(tool_context: ToolContext) -> dict:
    """List the active reservations of the resident's own apartment.

    Returns:
        Dict with "reservations": a list of {"code", "area", "date"} (may be empty).
    """
    reservations = await repo.list_active_reservations(session_apartment(tool_context))
    return {
        "reservations": [{"code": r.code, "area": r.area_id, "date": r.date.isoformat()} for r in reservations]
    }


async def book_area(area: str, date: str, tool_context: ToolContext) -> dict:
    """Book a common area on a date for the resident's own apartment.

    Areas with a fee only get booked after the resident approves the charge through the
    system's confirmation flow; areas without a fee are booked right away. Call it ONCE
    per booking request.

    Args:
        area: Area id as returned by `list_areas` (e.g. "salao-de-festas", "churrasqueira", "quadra").
        date: Date in the format YYYY-MM-DD.

    Returns:
        Dict with "status":
        - "booked": done; carries "code", "area", "date" and "fee".
        - "awaiting_confirmation": the fee must be approved by the resident; nothing was booked yet.
        - "not_booked": the resident refused the charge; nothing was booked.
        - "unavailable": the area is already taken on that date; nothing was booked.
        - "error": invalid area or date; see "message".
    """
    area_model = await _get_area(area)
    day = parse_date(date)
    fee = float(area_model.fee)

    if tool_context.tool_confirmation is None:
        # The availability check here is only UX (no useless confirmation for a taken date);
        # exclusivity is enforced by the unique index at INSERT time, in repo.create_reservation.
        if not await repo.is_area_available(area_model.id, day):
            return {"status": "unavailable", "area": area_model.id, "date": day.isoformat()}

        # Guarantee 1: the fee comes from the database, not from the model.
        if fee > 0:
            tool_context.request_confirmation(
                hint=(
                    f"Reservar {area_model.name} em {_format_br_date(day)} gera cobrança de "
                    f"{_format_brl(fee)}. Confirma a reserva?"
                ),
                payload={"area": area_model.id, "data": day.isoformat(), "taxa": fee},
            )
            return {"status": "awaiting_confirmation", "area": area_model.id, "date": day.isoformat(), "fee": fee}
    elif not tool_context.tool_confirmation.confirmed:
        return {"status": "not_booked", "area": area_model.id, "date": day.isoformat()}

    try:
        reservation = await repo.create_reservation(session_apartment(tool_context), area_model.id, day)
    except repo.ReservationConflict:
        return {"status": "unavailable", "area": area_model.id, "date": day.isoformat()}

    return {
        "status": "booked",
        "code": reservation.code,
        "area": reservation.area_id,
        "date": reservation.date.isoformat(),
        "fee": fee,
    }


async def cancel_my_reservation(
    tool_context: ToolContext,
    code: str | None = None,
    area: str | None = None,
    date: str | None = None,
) -> dict:
    """Cancel an active reservation of the resident's own apartment. No confirmation needed.

    Identify the reservation by its `code`, or by `area` + `date`.

    Args:
        code: Reservation code (e.g. "RSV-10001"), when the resident gives it.
        area: Area id as returned by `list_areas`, used together with `date`.
        date: Date in the format YYYY-MM-DD, used together with `area`.

    Returns:
        Dict with "status":
        - "cancelled": carries "code", "area", "date" of the cancelled reservation.
        - "not_found": the apartment has no active reservation matching the request.
        - "error": missing or invalid arguments; see "message".
    """
    apartment = session_apartment(tool_context)
    if code:
        cancelled = await repo.cancel_reservation(apartment, code=code.strip().upper())
    elif area and date:
        cancelled = await repo.cancel_reservation(apartment, area_id=(await _get_area(area)).id, day=parse_date(date))
    else:
        raise ValueError("Give the reservation code, or the area and the date of the reservation.")

    if cancelled is None:
        return {"status": "not_found"}
    return {"status": "cancelled", "code": cancelled.code, "area": cancelled.area_id, "date": cancelled.date.isoformat()}
