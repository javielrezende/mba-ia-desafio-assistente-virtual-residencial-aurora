"""Restore the initial condominium state from `dados/` and wipe all chat sessions.

Run: docker compose run --rm api python -m db.reset
"""

from asyncio import run

from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import create_async_engine

from env import SESSION_DB_URL

from db.engine import Base, async_session, close_db, init_db
from db.seed import seed

# Tables created by google.adk DatabaseSessionService (schema v1). `adk_internal_metadata`
# (schema version) is kept so the service does not try to migrate again.
ADK_SESSION_TABLES = ("events", "sessions", "user_states", "app_states")


async def reset_domain() -> None:
    """Empty the domain tables and seed them again.

    TRUNCATE instead of drop/create: the schema (and its enum type) stays the same, so a
    running API keeps working, and the reservation-code sequence is never restarted.
    """
    await init_db()
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    async with async_session.begin() as session:
        await session.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
        await seed(session)


async def reset_adk_sessions() -> None:
    """Delete every ADK session, event and state row (tables are created lazily by the ADK)."""
    session_engine = create_async_engine(SESSION_DB_URL)
    try:
        async with session_engine.begin() as conn:
            existing = await conn.run_sync(lambda sync_conn: set(inspect(sync_conn).get_table_names()))
            for table in ADK_SESSION_TABLES:
                if table in existing:
                    await conn.execute(text(f"DELETE FROM {table}"))
    finally:
        await session_engine.dispose()


async def reset_db() -> None:
    await reset_adk_sessions()
    await reset_domain()
    await close_db()
    print("Database restored from dados/ (reservations, visitors) and chat sessions cleared.")


if __name__ == "__main__":
    run(reset_db())
