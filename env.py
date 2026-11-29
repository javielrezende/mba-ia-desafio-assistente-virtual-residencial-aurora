"""Central configuration. Import this module before any agent or db module."""

import os

from dotenv import load_dotenv

load_dotenv()


def _get(name: str, default: str) -> str:
    """Read an env var, treating an empty value as unset (`.env.example` ships names only)."""
    return os.environ.get(name) or default


# Models — every Agent reads its model from here, never a hardcoded string.
MODEL_COORDINATOR = _get("MODEL_COORDINATOR", "gemini-3.1-flash-lite")
MODEL_SPECIALIST = _get("MODEL_SPECIALIST", "gemini-3.5-flash")

# Storage — condominium data and ADK sessions (same Postgres by default).
_DEFAULT_DB_URL = "postgresql+asyncpg://aurora:aurora@db:5432/aurora"
DATABASE_URL = _get("DATABASE_URL", _DEFAULT_DB_URL)
SESSION_DB_URL = _get("SESSION_DB_URL", _DEFAULT_DB_URL)
