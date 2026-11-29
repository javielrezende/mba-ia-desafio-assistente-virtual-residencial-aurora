"""HTTP API of the Residencial Aurora assistant."""

import env  # noqa: F401  — load .env before anything reads the environment

from contextlib import asynccontextmanager

from fastapi import FastAPI

from db import repo
from db.engine import close_db, init_db


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_db()
    yield
    await close_db()


app = FastAPI(title="Residencial Aurora — assistente virtual", lifespan=lifespan)


# VERIFICATION ROUTES ############################
# Read the condominium data directly, without the model (admin-only in production).
@app.get("/apartamentos/{numero}/reservas")
async def list_apartment_reservations(numero: str) -> list[dict]:
    reservations = await repo.list_active_reservations(numero)
    return [{"codigo": r.code, "area": r.area_id, "data": r.date.isoformat()} for r in reservations]


@app.get("/apartamentos/{numero}/visitantes")
async def list_apartment_visitors(numero: str) -> list[dict]:
    visitors = await repo.list_visitors(numero)
    return [{"nome": v.name, "data": v.date.isoformat()} for v in visitors]
