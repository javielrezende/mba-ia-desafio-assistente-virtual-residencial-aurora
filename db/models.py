from datetime import date, datetime, timezone
from decimal import Decimal
from enum import Enum

from sqlalchemy import Date, DateTime, Enum as SqlEnum, ForeignKey, Index, Numeric, String, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Reservation codes come from this Postgres sequence (see engine.init_db). It is NOT part
# of the metadata, so `db.reset` never drops it: codes never repeat, even across resets.
RESERVATION_CODE_SEQUENCE = "reservation_code_seq"
RESERVATION_CODE_START = 10001


class Base(DeclarativeBase):
    pass


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ReservationStatus(str, Enum):
    ACTIVE = "active"
    CANCELLED = "cancelled"


class ApartmentModel(Base):
    __tablename__ = "apartments"

    number: Mapped[str] = mapped_column(String(8), primary_key=True)
    resident: Mapped[str] = mapped_column(String(120))


class AreaModel(Base):
    __tablename__ = "areas"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    fee: Mapped[Decimal] = mapped_column(Numeric(10, 2))


class ReservationModel(Base):
    __tablename__ = "reservations"
    __table_args__ = (
        # Business rule 1 / Guarantee 5: at most one ACTIVE reservation per area and date,
        # enforced by the database at INSERT time (cancelled rows do not block the date).
        Index(
            "uq_reservation_active",
            "area_id",
            "date",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
    )

    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    apartment: Mapped[str] = mapped_column(ForeignKey("apartments.number"), index=True)
    area_id: Mapped[str] = mapped_column(ForeignKey("areas.id"))
    date: Mapped[date] = mapped_column(Date)
    status: Mapped[ReservationStatus] = mapped_column(
        SqlEnum(ReservationStatus, name="reservation_status"), default=ReservationStatus.ACTIVE
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class VisitorModel(Base):
    __tablename__ = "visitors"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    apartment: Mapped[str] = mapped_column(ForeignKey("apartments.number"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    date: Mapped[date] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ChatSessionModel(Base):
    """Binds an ADK session to the apartment chosen once, at session creation (Guarantee 2)."""

    __tablename__ = "chat_sessions"

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    apartment: Mapped[str] = mapped_column(ForeignKey("apartments.number"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
