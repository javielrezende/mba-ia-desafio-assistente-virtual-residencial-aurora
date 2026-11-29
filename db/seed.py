"""Initial condominium state, read from `dados/*.json` (those files are never modified)."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from db.models import ApartmentModel, AreaModel, ReservationModel, VisitorModel

DATA_DIR = Path(__file__).resolve().parent.parent / "dados"


def _load(name: str) -> list[dict]:
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


async def seed(session: AsyncSession) -> None:
    """Insert apartments, areas, reservations and visitors exactly as in `dados/`."""
    session.add_all(
        ApartmentModel(number=row["numero"], resident=row["morador"]) for row in _load("apartamentos.json")
    )
    session.add_all(
        AreaModel(id=row["id"], name=row["nome"], fee=Decimal(str(row["taxa"]))) for row in _load("areas.json")
    )
    await session.flush()
    session.add_all(
        ReservationModel(
            code=row["codigo"],
            apartment=row["apartamento"],
            area_id=row["area"],
            date=date.fromisoformat(row["data"]),
        )
        for row in _load("reservas.json")
    )
    session.add_all(
        VisitorModel(apartment=row["apartamento"], name=row["nome"], date=date.fromisoformat(row["data"]))
        for row in _load("visitantes.json")
    )
