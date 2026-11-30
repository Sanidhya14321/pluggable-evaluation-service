#!/usr/bin/env bash
set -euo pipefail
: "${API_URL:?}" "${FRONTEND_URL:?}" "${TARGET_DOMAIN:?}"
: "${INTERNAL_SERVICE_KEY:?}" "${EVAL_RUNNER_API_KEY:?}"
root="$(cd "$(dirname "$0")/.." && pwd)"
bash "$root/scripts/warmup.sh" "${1:-}"

expect_status() {
  local want="$1" url="$2" result
  shift 2
  result="$(curl --silent --show-error --max-time 150 --output /dev/null \
    --write-out '%{http_code}' "$@" "$url")"
  [[ $want == "$result" ]] || { echo "Expected $want, got $result at $url" >&2; return 1; }
  printf '%s %s\n' "$result" "$url"
}

key="X-Service-Key: $INTERNAL_SERVICE_KEY"
json="Content-Type: application/json"
runner="Authorization: Bearer $EVAL_RUNNER_API_KEY"
rag="https://rag.$TARGET_DOMAIN"
chat="https://chat.$TARGET_DOMAIN"
ml="https://ml.$TARGET_DOMAIN"
assistant="https://assistant.$TARGET_DOMAIN"
ok="https://echo-ok.$TARGET_DOMAIN"
fail="https://echo-fail.$TARGET_DOMAIN"

expect_status 200 "$rag/ask" -H "$key" -H "$json" --data '{"question":"How do I submit a travel expense?"}'
expect_status 200 "$chat/v1/chat/completions" -H "$key" -H "$json" \
  --data '{"model":"northwind-faq","messages":[{"role":"user","content":"How do I report a lost card?"}]}'
expect_status 200 "$ml/models" -H "$key"
expect_status 200 "$assistant/v1/chat/completions" -H "$key" -H "$json" \
  --data '{"model":"northwind-assistant","messages":[{"role":"user","content":"How do I submit a travel expense?"}]}'
expect_status 200 "$ok/ok" -H "$key"
expect_status 500 "$fail/ok" -H "$key"

for target in "$rag" "$chat" "$ml" "$assistant" "$ok" "$fail"; do
  expect_status 401 "$target/docs"
  headers="$(curl -fsS -D - -o /dev/null --max-time 15 "$target/health")"
  for header in Strict-Transport-Security X-Content-Type-Options X-Frame-Options Referrer-Policy; do
    grep -qi "^$header:" <<< "$headers"
  done
done
expect_status 401 "$API_URL/docs"
expect_status 200 "$API_URL/docs" -H "$runner"
expect_status 400 "$API_URL/runs" -H "$runner" -H "$json" \
  --data '{"plugin":"echo","set":"echo","target":"https://example.com","target_version":"x@1"}'

for pair in "true $ok" "false $fail"; do
  read -r expected target <<< "$pair"
  sha="$(curl -fsS --max-time 15 "$target/health" | jq -er '.git_sha')"
  data="$(jq -nc --arg target "$target" --arg sha "$sha" \
    '{plugin:"echo",set:"echo",target:$target,target_version:$sha}')"
  result="$(curl -fsS --max-time 150 -H "$runner" -H "$json" --data "$data" "$API_URL/runs")"
  id="$(jq -er --argjson expected "$expected" 'select(.certified == $expected) | .run.id' <<< "$result")"
  curl -fsS --max-time 30 -H "$runner" "$API_URL/runs/$id" |
    jq -e --arg id "$id" --argjson expected "$expected" '.run.id == $id and .certified == $expected'
  printf 'Persisted report %s/runs/%s\n' "$FRONTEND_URL" "$id"
done
