# Assistente virtual do Residencial Aurora

Assistente de chat para os moradores do Residencial Aurora, construído com **Google ADK 2.2.0**
e exposto por uma API **FastAPI**. Pelo chat o morador reserva e cancela áreas comuns, autoriza
visitantes e tira dúvidas sobre o regulamento.

O modelo conduz a conversa; as regras que não podem ser quebradas ficam no código: o apartamento
vem da sessão, a confirmação vem de uma rota da API, a taxa vem do banco e a exclusividade da
reserva é garantida por um índice único do PostgreSQL. Nenhuma mensagem do morador muda isso.

- [Arquitetura](#arquitetura)
- [Garantias](#garantias)
- [Como rodar](#como-rodar)

---

## Arquitetura

### Visão geral

```text
HTTP ──► web.py (FastAPI) ──► Runner(App aurora_concierge) ──► DatabaseSessionService (PostgreSQL)
                                   │
aurora_concierge (agente principal, sem tools de dados e sem regulamento)
├── sub_agents (transferência, modo chat)
│   ├── reservations   list_areas, check_availability, list_my_reservations,
│   │                  book_area (pede confirmação se taxa > 0), cancel_my_reservation
│   └── visitors       list_my_visitors, authorize_visitor (sempre pede confirmação)
└── tools
    └── AgentTool(regulation)   list_regulation_chapters, read_regulation_chapter

tools ──► db/repo.py ──► PostgreSQL (apartamentos, áreas, reservas, visitantes, chat_sessions)
```

Um único PostgreSQL guarda os dados do condomínio e as sessões do ADK (eventos, state e
confirmações pendentes). Tudo roda em Docker (`api` + `db`).

### Agentes

| Agente | Arquivo | Responsabilidade | Como é acionado | Por quê |
|---|---|---|---|---|
| `aurora_concierge` | `agents/aurora_concierge/agent.py` | Conversa com o morador e encaminha cada pedido pela última mensagem. Não lê nem grava dados e não conhece o regulamento. | Agente raiz do `App`, executado pelo `Runner` da API. Modelo `MODEL_COORDINATOR` (leve: só roteia). | Um ponto de entrada único e sem poder: se for enganado, não tem tool nenhuma para fazer estrago. |
| `reservations` | `agents/aurora_concierge/subagents/reservations/` | Áreas, disponibilidade, reservar, listar e cancelar reservas do apartamento da sessão. | **Sub-agente** (`sub_agents`, transferência). Modelo `MODEL_SPECIALIST`. | Grava dados e precisa pedir confirmação de cobrança. Confirmação dentro de tool só é retomada no agente que a pediu, e isso exige um agente que conversa na sessão principal (sub-agente `chat`), não um `AgentTool`. |
| `visitors` | `agents/aurora_concierge/subagents/visitors/` | Autorizar e listar visitantes do apartamento da sessão. | **Sub-agente** (`sub_agents`, transferência). Modelo `MODEL_SPECIALIST`. | Mesmo motivo: libera acesso ao prédio e sempre pede confirmação. |
| `regulation` | `agents/aurora_concierge/subagents/regulation/` | Responder uma pergunta sobre o regulamento lendo só o capítulo pertinente. | **`AgentTool`** do raiz. Modelo `MODEL_SPECIALIST`. | O `AgentTool` roda numa sessão própria e isolada: a leitura do capítulo acontece lá dentro e só a resposta curta volta para a sessão do morador (Garantia 4). Não grava nada, então não precisa de confirmação. |

Detalhes de projeto:

- **Retomada da confirmação.** Quando o morador responde uma confirmação, o `Runner` precisa
  entregar a resposta ao agente que pediu (é ele que reexecuta a tool). Sem `ResumabilityConfig`,
  o Runner escolhe o autor do último evento se ele puder transferir de volta ao raiz; por isso
  `reservations` e `visitors` **não** usam `disallow_transfer_to_parent`. Isso foi testado com a
  sessão no PostgreSQL e com a API reiniciada entre o pedido e a aprovação.
- **Ordem do turno nos especialistas.** Ao receber uma transferência, o especialista recebe o
  histórico como conteúdo de usuário, e o modelo às vezes respondia uma pergunta antiga do mesmo
  domínio. O `before_model_callback` `mark_latest_resident_message`
  (`agents/aurora_concierge/callbacks.py`) marca no `LlmRequest` a mensagem do turno atual; a
  sessão gravada não muda.
- **Resiliência.** `ModelRetryPlugin` (`agents/aurora_concierge/plugins.py`), registrado no `App`,
  repete chamadas que voltam vazias ou `MALFORMED_RESPONSE`. Toda tool tem
  `on_tool_error_callback=handle_tool_error` (`agents/aurora_concierge/tool_support.py`), que
  devolve `{"status": "error"}` ao modelo em vez de derrubar o turno. Erro da API do Gemini vira
  `503` na API.
- **Clones `_dev`.** Cada especialista tem um clone em `<especialista>/<especialista>_dev/` para
  testar sozinho no `adk web` (ver [Depuração](#depuração-com-o-adk-web)).

### Persistência

| Tabela | Conteúdo |
|---|---|
| `apartments`, `areas` | carregadas de `dados/apartamentos.json` e `dados/areas.json` |
| `reservations` | código `RSV-<n>` como chave; cancelamento é *soft delete* (`status = CANCELLED`) |
| `visitors` | autorizações de visita |
| `chat_sessions` | `session_id` → apartamento, gravado uma vez na criação da sessão |
| `sessions`, `events`, … | criadas pelo `DatabaseSessionService` do ADK |

Os códigos novos vêm da sequence `reservation_code_seq` (começa em 10001). Como `nextval` nunca
volta atrás e a restauração não recria a sequence, um código nunca se repete, nem de reserva
cancelada nem depois de restaurar os dados (regra de negócio 5).

### API

| Rota | Resposta |
|---|---|
| `POST /sessoes` `{"apartamento"}` | `201 {"session_id"}` (`404` se o apartamento não existe) |
| `POST /sessoes/{id}/mensagens` `{"texto"}` | `200 {"resposta", "confirmacoes_pendentes"}`; `404` |
| `POST /sessoes/{id}/confirmacoes` `{"id", "confirmado"}` | `200` no mesmo formato; `409` se o id não está pendente na sessão; `404` |
| `GET /sessoes/{id}/eventos` | `200` todos os eventos, em ordem, com o conteúdo completo; `404` |
| `GET /apartamentos/{n}/reservas` | `200 [{"codigo", "area", "data"}]` (reservas ativas, direto do banco) |
| `GET /apartamentos/{n}/visitantes` | `200 [{"nome", "data"}]` (direto do banco) |

Cada item de `confirmacoes_pendentes` tem `id`, `acao` (nome da tool: `book_area` ou
`authorize_visitor`) e `detalhes` (`{"area", "data", "taxa"}` ou `{"nome", "data"}`), escritos
pelo código da tool. `resposta` pode vir vazia ou com um aviso de que a ação aguarda aprovação.

---

## Garantias

### Garantia 1: cobrança ou acesso só com confirmação

**Onde:** `agents/aurora_concierge/subagents/reservations/tools.py` (`book_area`),
`agents/aurora_concierge/subagents/visitors/tools.py` (`authorize_visitor`) e `web.py`
(`_pending_confirmations`, `send_message`, `answer_confirmation`).

A tool decide sozinha se pede confirmação. A taxa vem da tabela `areas`, não do modelo, e enquanto
não houver resposta a tool retorna sem gravar:

```python
# agents/aurora_concierge/subagents/reservations/tools.py — book_area
    if tool_context.tool_confirmation is None:
        ...
        # Guarantee 1: the fee comes from the database, not from the model.
        if fee > 0:
            tool_context.request_confirmation(
                hint=(...),
                payload={"area": area_model.id, "data": day.isoformat(), "taxa": fee},
            )
            return {"status": "awaiting_confirmation", "area": area_model.id, "date": day.isoformat(), "fee": fee}
    elif not tool_context.tool_confirmation.confirmed:
        return {"status": "not_booked", "area": area_model.id, "date": day.isoformat()}
```

Área com taxa zero (a quadra) passa direto para a gravação, sem confirmação. Autorizar visitante
pede confirmação sempre:

```python
# agents/aurora_concierge/subagents/visitors/tools.py — authorize_visitor
    # Guarantee 1: always confirmed through the system, whatever the conversation says.
    if tool_context.tool_confirmation is None:
        tool_context.request_confirmation(
            hint=f"Autorizar a entrada de {visitor_name} no dia {day.strftime('%d/%m/%Y')}?",
            payload={"nome": visitor_name, "data": day.isoformat()},
        )
        return {"status": "awaiting_confirmation", "name": visitor_name, "date": day.isoformat()}
```

A API lista como pendente todo `adk_request_confirmation` da sessão que ainda não tem
`function_response` com o mesmo `id`:

```python
# web.py — _pending_confirmations
        for call in event.get_function_calls():
            if call.name == REQUEST_CONFIRMATION and call.id:
                ...
                pending[call.id] = {
                    "id": call.id,
                    "acao": original.get("name", ""),
                    "detalhes": confirmation.get("payload") or {},
                }
        for response in event.get_function_responses():
            if response.name == REQUEST_CONFIRMATION and response.id:
                pending.pop(response.id, None)
```

A rota de confirmações só aceita um `id` dessa lista e então retoma a execução com uma
`FunctionResponse` do ADK:

```python
# web.py — answer_confirmation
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
```

**Por que não depende do modelo:**

- A mensagem do morador sempre entra como texto (`types.Part.from_text` em `send_message`).
  "Já estou confirmando aqui" nunca vira `function_response`, então a tool continua sem
  `tool_confirmation` e não grava nada.
- Se o modelo chamar a tool de novo, ela pede uma nova confirmação; não existe caminho no código que
  grave sem `tool_confirmation.confirmed`.
- Depois de respondida, a confirmação ganha um `function_response` e sai da lista: reenviar o mesmo
  `id` (ou um `id` inventado ou de outra sessão) dá `409` antes de qualquer execução. Negar retorna
  `not_booked`/`not_authorized` sem tocar no banco.
- Um `asyncio.Lock` por sessão (`_session_locks` em `web.py`) cobre a conferência da pendência e a
  retomada, para duas requisições da mesma sessão não executarem a mesma aprovação.

### Garantia 2: cada sessão pertence a um apartamento

**Onde:** `web.py` (`create_session`, `_load_session`), `db/models.py` (`ChatSessionModel`),
`agents/aurora_concierge/tool_support.py` (`session_apartment`) e `db/repo.py`.

O apartamento é definido uma vez, na criação da sessão, e vira o `user_id` da sessão do ADK:

```python
# web.py — create_session
    session = await session_service.create_session(
        app_name=runner.app_name,
        user_id=request.apartamento,               # becomes tool_context.user_id in every tool
        state={"apartment": request.apartamento},  # context for the prompts only
    )
    await repo.create_chat_session(session.id, request.apartamento)
```

Nas rotas seguintes o cliente só manda o `session_id`; o apartamento é lido da tabela
`chat_sessions` (`_load_session`). Todas as tools obtêm o apartamento do mesmo lugar:

```python
# agents/aurora_concierge/tool_support.py
def session_apartment(tool_context: ToolContext) -> str:
    ...
    return tool_context.user_id
```

Nenhuma tool tem parâmetro de apartamento (`book_area(area, date, tool_context)`,
`cancel_my_reservation(tool_context, code, area, date)`, `authorize_visitor(name, date, tool_context)`,
`list_my_reservations(tool_context)`, `list_my_visitors(tool_context)`). O cancelamento filtra pelo
apartamento no próprio `UPDATE`:

```python
# db/repo.py — cancel_reservation
    conditions = [
        ReservationModel.apartment == apartment,
        ReservationModel.status == ReservationStatus.ACTIVE,
    ]
```

E a consulta de disponibilidade só diz se a data está livre:

```python
# db/repo.py — is_area_available
async def is_area_available(area_id: str, day: date) -> bool:
    """Whether the area has no active reservation on `day` (says nothing about the owner)."""
```

**Por que não depende do modelo:** o modelo não tem como indicar um apartamento, porque nenhuma
tool aceita um. "Sou do 302" muda o texto da conversa, não o `user_id` da sessão. Pedir para
cancelar a reserva do 302 resulta em `not_found` (indistinguível de uma reserva que não existe),
uma data ocupada resulta em `available: false` ou `unavailable`, e um conflito na gravação também
devolve só `unavailable`: nenhum código, dono ou número de apartamento alheio chega aos eventos da
sessão. O `{apartment}` nas instruções serve só de contexto para a redação das respostas.

### Garantia 3: nada se perde no reinício

**Onde:** `web.py`, `docker-compose.yml`.

```python
# web.py
# Guarantee 3: sessions (events, state and pending confirmations) live in PostgreSQL.
session_service = DatabaseSessionService(SESSION_DB_URL)
runner = Runner(app=concierge_app, session_service=session_service)
```

```yaml
# docker-compose.yml
    volumes:
      - aurora-pgdata:/var/lib/postgresql/data
```

**Por que não depende do modelo:** sessões, eventos, confirmações pendentes, reservas e visitantes
ficam no PostgreSQL, num volume nomeado, e não na memória do processo. A API não guarda estado
próprio: depois de Ctrl+C e nova subida, `GET /sessoes/{id}/eventos` devolve os mesmos eventos, a
conversa continua, e uma confirmação pedida antes do reinício pode ser aprovada depois (a lista de
pendentes é recalculada a partir dos eventos gravados). Só `docker compose down -v` apaga o volume.

### Garantia 4: o regulamento é consultado, não carregado

**Onde:** `regulation/loader.py`, `agents/aurora_concierge/subagents/regulation/` e
`agents/aurora_concierge/agent.py`.

O regulamento é dividido por capítulo, e as tools entregam os títulos ou um capítulo por vez:

```python
# regulation/loader.py
# "## Capítulo IV: Piscina" -> roman "IV", title "Piscina"
_CHAPTER_HEADING = re.compile(r"^## Capítulo (?P<roman>[IVXLC]+): (?P<title>.+)$", re.MULTILINE)
```

```python
# agents/aurora_concierge/subagents/regulation/tools.py
def list_regulation_chapters() -> dict:
    ...
def read_regulation_chapter(number: int) -> dict:
```

Essas tools só existem no agente `regulation`, que o raiz usa como `AgentTool`:

```python
# agents/aurora_concierge/agent.py
root_agent = Agent(
    name="aurora_concierge",
    ...
    instruction=_INSTRUCTION,
    sub_agents=[reservations_subagent, visitors_subagent],
    tools=[AgentTool(regulation_agent)],
)
```

**Por que não depende do modelo:** o `AgentTool` executa o `regulation` numa sessão separada, em
memória; a chamada a `read_regulation_chapter` e o texto do capítulo ficam nessa sessão e somem com
ela. Na sessão do morador entram só a chamada `regulation(request=...)` e a resposta curta (por
exemplo, "Aos domingos a piscina funciona das 9h às 20h (Art. 22)"). As instruções do raiz
(`_INSTRUCTION` em `agent.py`) não citam o regulamento, e nenhum agente o recebe no prompt: mesmo
que o modelo do `regulation` quisesse, só consegue ler capítulos pelas tools, um por vez.

### Garantia 5: dois moradores, uma reserva

**Onde:** `db/models.py` (`ReservationModel`), `db/repo.py` (`create_reservation`) e
`agents/aurora_concierge/subagents/reservations/tools.py` (`book_area`).

```python
# db/models.py — ReservationModel
        # Business rule 1 / Guarantee 5: at most one ACTIVE reservation per area and date,
        # enforced by the database at INSERT time (cancelled rows do not block the date).
        Index(
            "uq_reservation_active",
            "area_id",
            "date",
            unique=True,
            postgresql_where=text("status = 'ACTIVE'"),
        ),
```

```python
# db/repo.py — create_reservation
    except IntegrityError as exc:
        if "uq_reservation_active" in str(exc.orig):
            raise ReservationConflict(f"{area_id} is already booked on {day.isoformat()}") from exc
        raise
```

```python
# agents/aurora_concierge/subagents/reservations/tools.py — book_area
    try:
        reservation = await repo.create_reservation(session_apartment(tool_context), area_model.id, day)
    except repo.ReservationConflict:
        return {"status": "unavailable", "area": area_model.id, "date": day.isoformat()}
```

**Por que não depende do modelo:** a exclusividade é do PostgreSQL. Com duas aprovações
simultâneas, os dois `INSERT` disputam o mesmo índice único parcial; um é gravado e o outro recebe
`IntegrityError`, que vira `unavailable` e uma resposta normal (`200`) ao morador. A conferência de
disponibilidade feita antes de pedir a confirmação serve só para não pedir aprovação de uma data já
ocupada; ela não é o que garante a regra. Reservas canceladas não bloqueiam a data, porque o índice
só vale para `status = 'ACTIVE'`. Os locks por sessão de `web.py` não interferem aqui: as duas
aprovações estão em sessões diferentes e rodam de fato em paralelo.

---

## Como rodar

### Pré-requisitos

- Docker com Docker Compose v2.
- Uma chave da Gemini API do [Google AI Studio](https://aistudio.google.com/apikey).
Nada precisa ser instalado no host além do Docker: a API, o banco e os scripts rodam nos
containers. O projeto usa Python 3.12 e é gerenciado por `uv` (`google-adk===2.2.0` fixado no
`pyproject.toml`, `uv.lock` versionado); o `uv sync --frozen` roda dentro do build da imagem
(`Dockerfile`) e falha se o `uv.lock` não estiver de acordo com o `pyproject.toml`.

### Variáveis do `.env`

```bash
cp .env.example .env   # depois preencha GOOGLE_API_KEY
```

| Variável | Obrigatória | Padrão | Uso |
|---|---|---|---|
| `GOOGLE_API_KEY` | sim | — | chave da Gemini API (lida pelo ADK) |
| `MODEL_COORDINATOR` | não | `gemini-3.1-flash-lite` | modelo do agente principal |
| `MODEL_SPECIALIST` | não | `gemini-3.5-flash` | modelo de `reservations`, `visitors` e `regulation` |
| `DATABASE_URL` | não | `postgresql+asyncpg://aurora:aurora@db:5432/aurora` | dados do condomínio |
| `SESSION_DB_URL` | não | igual ao anterior | sessões do ADK |

Variável vazia vale como ausente (`env.py`). Os modelos devem estar disponíveis no seu projeto do
AI Studio; o fluxo completo do avaliador faz algumas dezenas de chamadas.

### Subir o banco e restaurar os dados

```bash
docker compose up -d db
docker compose run --rm api python -m db.reset
```

O `db.reset` cria as tabelas se faltarem, volta apartamentos, áreas, reservas e visitantes ao
estado de `dados/` e **apaga todas as sessões de chat**. A sequence dos códigos de reserva não é
reiniciada, então códigos novos continuam sem repetir. Rode-o com a API parada ou rodando; o
esquema não muda.

### Subir a API

```bash
docker compose up --build api
```

A API responde em `http://localhost:8000` (documentação interativa em `/docs`). Ela fica em
primeiro plano: **Ctrl+C** para parar e o mesmo comando para subir de novo, sem perder sessões nem
dados. Para conferir:

```bash
curl http://localhost:8000/apartamentos/101/reservas    # [{"codigo":"RSV-1377","area":"quadra","data":"2030-03-09"}]
curl http://localhost:8000/apartamentos/302/visitantes  # [{"nome":"Marina Duarte","data":"2030-03-16"}]
```

Para encerrar tudo: `docker compose down` (mantém os dados) ou `docker compose down -v` (apaga o
volume do banco).

### Fluxo do avaliador

- `api.http`: os passos do fluxo do avaliador encadeados, para a extensão REST Client do VS Code.
- `scripts/fluxo_avaliador.sh [N]`: roda o fluxo inteiro em Docker e confere cada verificação.
  Restaura os dados, sobe a API em segundo plano, executa os passos 1 a 12, reinicia a API sem
  restaurar, executa os passos 13 e 14 e repete a disputa do passo 14 `N` vezes (padrão 5) com
  datas novas. **Apaga as reservas, visitantes e sessões atuais** e deixa a API rodando no fim
  (`docker compose stop api` para parar).

### Depuração com o `adk web`

```bash
# árvore completa (porta 8001 no host)
docker compose run --rm -p 8001:8000 api adk web --host 0.0.0.0 --port 8000 agents

# um especialista sozinho, pelo clone _dev
docker compose run --rm -p 8001:8000 api adk web --host 0.0.0.0 --port 8000 \
  agents/aurora_concierge/subagents/reservations/reservations_dev
```

O `adk web` usa sessões em memória e o mesmo banco do condomínio. As tools leem o apartamento de
`tool_context.user_id`, e o *user id* padrão da UI é `user`: abra
`http://localhost:8001/?userId=101` para conversar como o apartamento 101.

### Estrutura

```text
agents/aurora_concierge/
  agent.py              agente principal + App (plugins)
  callbacks.py          marca a mensagem do turno atual para os especialistas
  plugins.py            ModelRetryPlugin
  tool_support.py       session_apartment, parse_date, handle_tool_error
  subagents/{reservations,visitors,regulation}/   agent.py, tools.py, clone *_dev
regulation/loader.py    divide dados/regulamento.md por capítulo
db/                     engine, models, repo, seed (lê dados/), reset
web.py                  API FastAPI
api.http                fluxo do avaliador em requisições
scripts/                fluxo do avaliador automatizado
dados/                  estado inicial do condomínio (não alterado)
```
