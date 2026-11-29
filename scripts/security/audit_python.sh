#!/usr/bin/env bash
# pip-audit every Python service separately (each ships as its own image), on Python 3.11.
# Reviewed exceptions: scripts/security/pip_audit_exceptions.txt (per service, with expiry).
# Exit 1 on any unreviewed vulnerability or an expired exception. Used by CI.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
EXC="$ROOT/scripts/security/pip_audit_exceptions.txt"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
today="$(date -u +%F)"
status=0

while read -r id services expires _; do
  [[ -z "${id:-}" || "$id" == \#* ]] && continue
  if [[ "$expires" < "$today" ]]; then
    echo "EXPIRED exception $id ($expires): re-review it"; status=1
  fi
done < "$EXC"

ignores_for() {  # --ignore-vuln flags for one service
  while read -r id services expires _; do
    [[ -z "${id:-}" || "$id" == \#* ]] && continue
    [[ ",$services," == *",$1,"* ]] && printf -- "--ignore-vuln %s " "$id"
  done < "$EXC"
}

uv pip compile "$ROOT/pyproject.toml" --extra postgres --python-version 3.11 -q -o "$TMP/evalcore.txt"
for req in "$TMP/evalcore.txt" "$ROOT"/apps/*/requirements.txt; do
  name="$(basename "$(dirname "$req")")"; [ "$req" = "$TMP/evalcore.txt" ] && name="evalcore"
  flags="$(ignores_for "$name")"
  echo "== $name ${flags:+(reviewed exceptions: $flags)}"
  # shellcheck disable=SC2086
  uvx --python 3.11 pip-audit --progress-spinner off -r "$req" $flags || status=1
done
exit $status
