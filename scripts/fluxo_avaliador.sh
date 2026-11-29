#!/usr/bin/env bash
# Fluxo do avaliador ponta a ponta, tudo em Docker: restaura os dados, sobe a API, roda os
# passos 1 a 12, reinicia a API (passo 13: parar e subir de novo, sem restaurar), roda os
# passos 13 e 14 e repete a disputa do passo 14 N vezes com datas novas.
#
#   scripts/fluxo_avaliador.sh        # disputa extra repetida 5 vezes
#   scripts/fluxo_avaliador.sh 10     # ... 10 vezes
#
# Atenção: apaga reservas, visitantes e sessões atuais (db.reset). A API fica rodando no fim.
set -euo pipefail
cd "$(dirname "$0")/.."

REPETICOES="${1:-5}"
ESTADO=.fluxo_avaliador.json
URL=http://localhost:8000/apartamentos/101/reservas

flow() {  # roda o script num container à parte, na rede do compose
  docker compose run --rm --no-deps -T -e AURORA_API=http://api:8000 api \
    python scripts/fluxo_avaliador.py "$@"
}

wait_api() {
  for _ in $(seq 1 60); do
    curl -sf -o /dev/null "$URL" && return 0
    sleep 1
  done
  echo "API não respondeu em $URL" >&2
  exit 1
}

trap 'rm -f "$ESTADO"' EXIT

echo "== build, banco e restauração"
docker compose build api
docker compose stop api   # a API sobe de novo, já com o código atual, depois do reset
docker compose up -d db
docker compose run --rm api python -m db.reset

echo "== sobe a API"
docker compose up -d api
wait_api

echo "== passos 1 a 12"
flow antes --estado "/app/$ESTADO"

echo "== passo 13: reinicia a API (stop envia SIGTERM, como o Ctrl+C) sem restaurar"
docker compose stop api
docker compose up -d api
wait_api

echo "== passos 13 e 14"
flow depois --estado "/app/$ESTADO"

echo "== disputa repetida $REPETICOES vezes"
flow disputa --repeticoes "$REPETICOES"

echo "== tudo OK"
