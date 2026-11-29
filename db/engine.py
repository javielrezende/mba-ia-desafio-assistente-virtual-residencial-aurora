from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from env import DATABASE_URL

from .models import RESERVATION_CODE_SEQUENCE, RESERVATION_CODE_START, Base

engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)

async_session: async_sessionmaker[AsyncSession] = async_sessionmaker(engine, expire_on_commit=False)


async def init_db() -> None:
    """Create the reservation-code sequence and the tables if they do not exist (idempotent)."""
    async with engine.begin() as conn:
        await conn.execute(
            text(f"CREATE SEQUENCE IF NOT EXISTS {RESERVATION_CODE_SEQUENCE} START WITH {RESERVATION_CODE_START}")
        )
        await conn.run_sync(Base.metadata.create_all)


async def close_db() -> None:
    """Close the connection pool — called on shutdown."""
    await engine.dispose()
