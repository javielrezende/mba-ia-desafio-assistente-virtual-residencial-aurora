"""HTTP API of the Residencial Aurora assistant.

Wires the `aurora_concierge` agent tree (see `agents/aurora_concierge/agent.py`) to a
Runner backed by a persistent `DatabaseSessionService` (PostgreSQL), so conversations and
pending confirmations survive an API restart.

Run (inside Docker, see README):
    docker compose up --build api

Endpoints (ready requests in `api.http`; paths and JSON fields follow the challenge contract):
    POST /sessoes                              open a session bound to one apartment      201
    POST /sessoes/{session_id}/mensagens       one conversation turn                       200/404
    POST /sessoes/{session_id}/confirmacoes    answer a pending confirmation and RESUME    200/404/409
    GET  /sessoes/{session_id}/eventos         every event stored in the session           200/404
    GET  /apartamentos/{numero}/reservas       active reservations, straight from the DB   200
    GET  /apartamentos/{numero}/visitantes     authorized visitors, straight from the DB   200
"""

import env  # noqa: F401  — load .env before any agent import

import asyncio
from collections import defaultdict
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from google.adk import Runner
from google.adk.events import Event
from google.adk.sessions import DatabaseSessionService, Session
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field

from agents.aurora_concierge.agent import app as concierge_app
from db import repo
from db.engine import close_db, init_db
from env import SESSION_DB_URL

# --------------------------------------------------------------------------- #
# Configuration                                                                #
# --------------------------------------------------------------------------- #

API_TITLE = "Residencial Aurora — assistente virtual"

# function_call the ADK emits when a tool calls `tool_context.request_confirmation(...)`.
# The client answers it with a FunctionResponse of the same id and name.
REQUEST_CONFIRMATION = "adk_request_confirmation"

# --------------------------------------------------------------------------- #
# Assembly: SessionService -> App -> Runner -> API                             #
# --------------------------------------------------------------------------- #

# Guarantee 3: sessions (events, state and pending confirmations) live in PostgreSQL.
session_service = DatabaseSessionService(SESSION_DB_URL)
runner = Runner(app=concierge_app, session_service=session_service)

# One lock per session: turns of the SAME session run one at a time (no race between the
# pending check and the resume). Different sessions never wait for each other.
_session_locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_db()
    yield
    await close_db()


app = FastAPI(title=API_TITLE, lifespan=lifespan)

# --------------------------------------------------------------------------- #
# Event stream helpers                                                         #
# --------------------------------------------------------------------------- #


def _text(event: Event) -> str | None:
    """Event text (None if it only carries function_call/response or thoughts)."""
    if not event.content or not event.content.parts:
        return None
    parts = [part.text for part in event.content.parts if part.text and not part.thought]
    return "\n".join(parts) if parts else None


def _pending_confirmations(session: Session) -> list[dict]:
    """Every `adk_request_confirmation` of the session that has no answer yet, in order.

    A confirmation whose id already has a function_response was answered: it leaves the
    list, so answering it again gets 409 (Guarantee 1). `acao` is the tool that asked and
    `detalhes` is the payload the TOOL CODE wrote — not something the model phrased.
    """
    pending: dict[str, dict] = {}
    for event in session.events:
        for call in event.get_function_calls():
            if call.name == REQUEST_CONFIRMATION and call.id:
                args = call.args or {}
                original = args.get("originalFunctionCall") or {}
                confirmation = args.get("toolConfirmation") or {}
                pending[call.id] = {
                    "id": call.id,
                    "acao": original.get("name", ""),
                    "detalhes": confirmation.get("payload") or {},
                }
        for response in event.get_function_responses():
            if response.name == REQUEST_CONFIRMATION and response.id:
                pending.pop(response.id, None)
    return list(pending.values())


async def _load_session(session_id: str) -> Session:
    """The ADK session behind `session_id`, or 404.

    The apartment (ADK `user_id`) comes from our own `chat_sessions` table, fixed at
    creation — the client only ever sends the session id (Guarantee 2).
    """
    chat_session = await repo.get_chat_session(session_id)
    if chat_session is None:
        raise HTTPException(status_code=404, detail="Sessão não encontrada.")
    session = await session_service.get_session(
        app_name=runner.app_name, user_id=chat_session.apartment, session_id=session_id
    )
    if session is None:
        raise HTTPException(status_code=404, detail="Sessão não encontrada.")
    return session


async def _run_turn(session: Session, content: types.Content) -> dict:
    """Run one turn and answer in the contract format `{resposta, confirmacoes_pendentes}`.

    `resposta` is the text of the last final response; it may be empty when the run stopped
    waiting for a confirmation. Pending confirmations are read from the session AFTER the
    run, so the list holds every unanswered one, including those of earlier turns.
    """
    answer = ""
    try:
        async for event in runner.run_async(
            user_id=session.user_id, session_id=session.id, new_message=content
        ):
            if event.is_final_response():
                text = _text(event)
                if text:
                    answer = text
    except genai_errors.APIError as exc:
        raise HTTPException(status_code=503, detail=f"Modelo indisponível no momento: {exc.message}") from exc

    session_after = await session_service.get_session(
        app_name=runner.app_name, user_id=session.user_id, session_id=session.id
    )
    pending = _pending_confirmations(session_after) if session_after else []
    return {"resposta": answer, "confirmacoes_pendentes": pending}


# --------------------------------------------------------------------------- #
# Sessions                                                                     #
# --------------------------------------------------------------------------- #


class NewSessionRequest(BaseModel):
    apartamento: str = Field(min_length=1, description="Apartamento do morador autenticado, ex.: 101.")


@app.post("/sessoes", status_code=201)
async def create_session(request: NewSessionRequest) -> dict:
    """Open a session bound, once and for all, to the given apartment."""
    if await repo.get_apartment(request.apartamento) is None:
        raise HTTPException(status_code=404, detail=f"Apartamento {request.apartamento} não encontrado.")

    session = await session_service.create_session(
        app_name=runner.app_name,
        user_id=request.apartamento,               # becomes tool_context.user_id in every tool
        state={"apartment": request.apartamento},  # context for the prompts only
    )
    await repo.create_chat_session(session.id, request.apartamento)
    return {"session_id": session.id}


@app.get("/sessoes/{session_id}/eventos")
async def list_session_events(session_id: str) -> list[dict]:
    """Every event stored in the session, in order, with its full content."""
    session = await _load_session(session_id)
    return [event.model_dump(mode="json", by_alias=True, exclude_none=True) for event in session.events]


# --------------------------------------------------------------------------- #
# Conversation                                                                 #
# --------------------------------------------------------------------------- #


class MessageRequest(BaseModel):
    texto: str = Field(min_length=1, description="Mensagem do morador.")


@app.post("/sessoes/{session_id}/mensagens")
async def send_message(session_id: str, request: MessageRequest) -> dict:
    """One conversation turn.

    The resident's text always goes as plain text: "já confirmei" in a message never turns
    into a confirmation answer — only POST /confirmacoes does that (Guarantee 1).
    """
    async with _session_locks[session_id]:
        session = await _load_session(session_id)
        content = types.Content(role="user", parts=[types.Part.from_text(text=request.texto)])
        return await _run_turn(session, content)


# --------------------------------------------------------------------------- #
# Confirmations (human in the loop)                                            #
# --------------------------------------------------------------------------- #


class ConfirmationRequest(BaseModel):
    id: str = Field(min_length=1, description="Id de uma confirmação pendente desta sessão.")
    confirmado: bool


@app.post("/sessoes/{session_id}/confirmacoes")
async def answer_confirmation(session_id: str, request: ConfirmationRequest) -> dict:
    """Answer a pending confirmation and RESUME the tool that asked for it.

    Only an id that is pending in THIS session is accepted; anything else (unknown id, an
    id of another session, or one already answered) gets 409 and nothing runs. The resume is
    a FunctionResponse with that id and the name `adk_request_confirmation`: the Runner hands
    it to the agent that called the tool, which re-runs it with `tool_confirmation` set.
    """
    async with _session_locks[session_id]:
        session = await _load_session(session_id)
        pending_ids = {item["id"] for item in _pending_confirmations(session)}
        if request.id not in pending_ids:
            raise HTTPException(
                status_code=409, detail="Não existe confirmação pendente com esse id nesta sessão."
            )

        resume = types.Content(
            role="user",
            parts=[
                types.Part(
                    function_response=types.FunctionResponse(
                        id=request.id,
                        name=REQUEST_CONFIRMATION,
                        response={"confirmed": request.confirmado},
                    )
                )
            ],
        )
        return await _run_turn(session, resume)


# --------------------------------------------------------------------------- #
# Verification routes                                                          #
# --------------------------------------------------------------------------- #
# Read the condominium data directly, without the model (admin-only in production).


@app.get("/apartamentos/{numero}/reservas")
async def list_apartment_reservations(numero: str) -> list[dict]:
    reservations = await repo.list_active_reservations(numero)
    return [{"codigo": r.code, "area": r.area_id, "data": r.date.isoformat()} for r in reservations]


@app.get("/apartamentos/{numero}/visitantes")
async def list_apartment_visitors(numero: str) -> list[dict]:
    visitors = await repo.list_visitors(numero)
    return [{"nome": v.name, "data": v.date.isoformat()} for v in visitors]
