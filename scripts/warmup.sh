#!/usr/bin/env bash
set -euo pipefail
: "${API_URL:?set the Render HTTPS origin}" "${TARGET_DOMAIN:?set the shared target domain}"
if [[ ${1:-} && ! ${1:-} =~ ^[a-f0-9]{40}$ ]]; then
  echo "Expected a full Git SHA" >&2
  exit 2
fi
expected="${1:-}"

wait_for_health() {
  local name="$1" url="$2" attempts="$3" start body
  start=$SECONDS
  for ((i=0; i<attempts; i++)); do
    if body="$(curl --fail --silent --max-time 10 "$url")" &&
      jq -e --arg expected "$expected" '
        (.ok == true or .status == "ok") and
        ($expected == "" or .git_sha == $expected)
      ' <<< "$body" >/dev/null 2>&1; then
      printf '%-12s %3ss  %s\n' "$name" "$((SECONDS-start))" "$url"
      return 0
    fi
    sleep 4
  done
  echo "$name did not become healthy at the expected revision: $url" >&2
  return 1
}

wait_for_health evalcore "${API_URL%/}/health" 90
for name in rag chat ml assistant echo-ok echo-fail; do
  wait_for_health "$name" "https://$name.$TARGET_DOMAIN/health" 12
done
if [[ ${FRONTEND_URL:-} ]]; then
  wait_for_health frontend "${FRONTEND_URL%/}/api/health" 60
fi
