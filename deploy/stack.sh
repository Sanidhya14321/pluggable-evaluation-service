#!/usr/bin/env bash
# Local container stack with Apple `container` (same images as Render):
#   Postgres + evalcore-api + echo-target + echo-target-faulty.
# Usage: deploy/stack.sh up | test | down
# `test` runs both evaluations from inside the API container (container-to-container, like
# Render), checks the exit codes, and fails if either verdict is not the expected one.
set -euo pipefail
cd "$(dirname "$0")/.."

ip_of() { container inspect "$1" | python3 -c '
import json, sys
d = json.load(sys.stdin); d = d[0] if isinstance(d, list) else d
print(d["status"]["networks"][0]["ipv4Address"].split("/")[0])'; }

LOG=.cache/stack.log
quiet() { mkdir -p .cache; "$@" >>"$LOG" 2>&1 || { echo "failed: $*" >&2; tail -20 "$LOG" >&2; exit 1; }; }

wait_for() { for _ in $(seq 1 40); do eval "$1" >/dev/null 2>&1 && return 0; sleep 0.5; done
             echo "timed out: $1" >&2; return 1; }

up() {
  down >/dev/null 2>&1 || true
  mkdir -p .cache && : >"$LOG"
  echo "building images (log: $LOG)…"
  quiet container build -t evalcore-api:local -f deploy/evalcore.Dockerfile .
  quiet container build -t echo-target:local -f apps/echo_target/Dockerfile apps/echo_target
  quiet container run -d --name ev-db -e POSTGRES_USER=eval -e POSTGRES_PASSWORD=eval \
    -e POSTGRES_DB=evalcore postgres:16-alpine
  quiet container run -d --name ev-echo -e ECHO_VERSION=1.0.0 -p 9101:8000 echo-target:local
  quiet container run -d --name ev-echo-faulty -e ECHO_FAULT=1 -e ECHO_VERSION=1.0.0-faulty \
    -p 9102:8000 echo-target:local
  wait_for "container exec ev-db pg_isready -U eval -q"
  # postgres:// on purpose: that is the form Render injects (normalised by evalcore.db)
  quiet container run -d --name ev-api -e EVAL_SEED=42 -p 9100:8000 \
    -e DATABASE_URL="postgres://eval:eval@$(ip_of ev-db):5432/evalcore" evalcore-api:local
  wait_for "container exec ev-api python -c \"import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health')\""
  echo "stack up: API http://localhost:9100/ui/runs (container IP $(ip_of ev-api):8000)"
  echo "          echo $(ip_of ev-echo):8000   faulty $(ip_of ev-echo-faulty):8000"
}

test_stack() {
  local ok faulty rc=0
  ok="http://$(ip_of ev-echo):8000"; faulty="http://$(ip_of ev-echo-faulty):8000"
  container exec ev-api evalcore run --plugin echo --set echo@latest --target "$ok" \
    --target-version 1.0.0 && a=0 || a=$?
  container exec ev-api evalcore run --plugin echo --set echo@latest --target "$faulty" \
    --target-version 1.0.0-faulty && b=0 || b=$?
  echo "healthy exit=$a (want 0)   faulty exit=$b (want 1)"
  [[ $a == 0 && $b == 1 ]] || rc=1
  return $rc
}

down() { for n in ev-api ev-echo ev-echo-faulty ev-db; do container rm -f "$n" >/dev/null 2>&1 || true; done; }

case "${1:-}" in
  up) up ;;
  test) test_stack ;;
  down) down; echo "stack down" ;;
  *) echo "usage: $0 up|test|down" >&2; exit 2 ;;
esac
