"""Only door to the database: tools, the API and scripts call these functions."""

from datetime import date

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from db.engine import async_session
from db.models import (
    RESERVATION_CODE_SEQUENCE,
    ApartmentModel,
    AreaModel,
    ChatSessionModel,
    ReservationModel,
    ReservationStatus,
    VisitorModel,
)


class ReservationConflict(Exception):
    """The area already has an active reservation on that date."""


# APARTMENT ############################
async def get_apartment(number: str) -> ApartmentModel | None:
    async with async_session.begin() as session:
        return await session.get(ApartmentModel, number)


# AREA ############################
async def get_area(area_id: str) -> AreaModel | None:
    async with async_session.begin() as session:
        return await session.get(AreaModel, area_id)


async def list_areas() -> list[AreaModel]:
    async with async_session.begin() as session:
        result = await session.execute(select(AreaModel).order_by(AreaModel.id))
        return list(result.scalars())


# RESERVATION ############################
async def is_area_available(area_id: str, day: date) -> bool:
    """Whether the area has no active reservation on `day` (says nothing about the owner)."""
    async with async_session.begin() as session:
        taken = await session.scalar(
            select(func.count())
            .select_from(ReservationModel)
            .where(
                ReservationModel.area_id == area_id,
                ReservationModel.date == day,
                ReservationModel.status == ReservationStatus.ACTIVE,
            )
        )
        return taken == 0


async def create_reservation(apartment: str, area_id: str, day: date) -> ReservationModel:
    """Insert an active reservation with a fresh code.

    Exclusivity is decided here, by the partial unique index `uq_reservation_active`, at the
    instant of the INSERT — not by any previous availability check.

    Raises:
        ReservationConflict: another active reservation for the same area and date exists.
    """
    try:
        async with async_session.begin() as session:
            # nextval is never rolled back: a code is never handed out twice.
            seq = await session.scalar(select(func.nextval(RESERVATION_CODE_SEQUENCE)))
            model = ReservationModel(code=f"RSV-{seq}", apartment=apartment, area_id=area_id, date=day)
            session.add(model)
            await session.flush()
            return model
    except IntegrityError as exc:
        if "uq_reservation_active" in str(exc.orig):
            raise ReservationConflict(f"{area_id} is already booked on {day.isoformat()}") from exc
        raise


async def list_active_reservations(apartment: str) -> list[ReservationModel]:
    async with async_session.begin() as session:
        result = await session.execute(
            select(ReservationModel)
            .where(
                ReservationModel.apartment == apartment,
                ReservationModel.status == ReservationStatus.ACTIVE,
            )
            .order_by(ReservationModel.date, ReservationModel.area_id)
        )
        return list(result.scalars())


async def cancel_reservation(
    apartment: str,
    *,
    code: str | None = None,
    area_id: str | None = None,
    day: date | None = None,
) -> ReservationModel | None:
    """Cancel an active reservation of `apartment`, by code or by (area, date).

    The apartment filter is part of the WHERE clause: another apartment's reservation is
    indistinguishable from a missing one (returns None).
    """
    conditions = [
        ReservationModel.apartment == apartment,
        ReservationModel.status == ReservationStatus.ACTIVE,
    ]
    if code is not None:
        conditions.append(ReservationModel.code == code)
    elif area_id is not None and day is not None:
        conditions += [ReservationModel.area_id == area_id, ReservationModel.date == day]
    else:
        raise ValueError("cancel_reservation needs a code or an area and a date")

    async with async_session.begin() as session:
        result = await session.execute(
            update(ReservationModel)
            .where(*conditions)
            .values(status=ReservationStatus.CANCELLED)
            .returning(ReservationModel)
        )
        return result.scalars().first()


# VISITOR ############################
async def create_visitor(apartment: str, name: str, day: date) -> VisitorModel:
    async with async_session.begin() as session:
        model = VisitorModel(apartment=apartment, name=name, date=day)
        session.add(model)
        await session.flush()
        return model


async def list_visitors(apartment: str) -> list[VisitorModel]:
    async with async_session.begin() as session:
        result = await session.execute(
            select(VisitorModel)
            .where(VisitorModel.apartment == apartment)
            .order_by(VisitorModel.date, VisitorModel.id)
        )
        return list(result.scalars())


# CHAT SESSION ############################
async def create_chat_session(session_id: str, apartment: str) -> ChatSessionModel:
    async with async_session.begin() as session:
        model = ChatSessionModel(session_id=session_id, apartment=apartment)
        session.add(model)
        await session.flush()
        return model


async def get_chat_session(session_id: str) -> ChatSessionModel | None:
    async with async_session.begin() as session:
        return await session.get(ChatSessionModel, session_id)
