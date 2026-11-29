#!/usr/bin/env bash
# Part 6 step 3: prove the CORE requirements by running them. Prints PASS/FAIL per line and
# exits non-zero on any FAIL.
#
#   scripts/verify_core.sh                       # local: starts echo + ml targets itself
#   EVALCORE_URL=https://… ECHO_URL=https://… ECHO_FAULTY_URL=https://… ML_URL=https://… \
#     scripts/verify_core.sh                      # live targets (R11 uses EVALCORE_URL)
#
# Writes nothing in the repo except its own output: test-set edits happen in a TEMP test-set
# root and runs go to a TEMP database. Lines that need a fresh LLM run (rag/chat reruns) use the
# committed example runs in docs/examples/ and say so; rerun scripts/eval/* to refresh them.
set -uo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
EV=.venv/bin/evalcore
TMP=$(mktemp -d)
export DATABASE_URL="sqlite:///$TMP/verify.db"
FAILS=0
PIDS=()
cleanup() { for p in "${PIDS[@]:-}"; do kill "$p" 2>/dev/null; done; rm -rf "$TMP"; }
trap cleanup EXIT

pass() { echo "PASS  $1"; }
fail() { echo "FAIL  $1"; FAILS=$((FAILS + 1)); }
check() { if eval "$2" >/dev/null 2>&1; then pass "$1"; else fail "$1"; fi; }

start() {  # start <name> <port> <env...> -- <uvicorn args>
  local port=$2; shift 2
  env "$@" >"$TMP/svc_$port.log" 2>&1 &
  PIDS+=($!)
  for _ in $(seq 1 120); do curl -sf "http://127.0.0.1:$port/health" >/dev/null && return 0; sleep 0.5; done
  echo "service on :$port did not start (see $TMP/svc_$port.log)"; return 1
}

# ------------------------------------------------------------------ targets
if [ -z "${ECHO_URL:-}" ]; then
  start echo 9201 ECHO_FAULT=0 .venv/bin/uvicorn --app-dir apps/echo_target main:app --port 9201 --log-level warning
  start echo-faulty 9202 ECHO_FAULT=1 .venv/bin/uvicorn --app-dir apps/echo_target main:app --port 9202 --log-level warning
  ECHO_URL=http://127.0.0.1:9201; ECHO_FAULTY_URL=http://127.0.0.1:9202
fi
if [ -z "${ML_URL:-}" ]; then
  start ml 9203 ML_UNUSED=1 sh -c 'cd apps/ml_target && exec ../../.venv/bin/uvicorn ml_target.app:app --port 9203 --log-level warning'
  ML_URL=http://127.0.0.1:9203
fi
echo "targets: echo=$ECHO_URL faulty=$ECHO_FAULTY_URL ml=$ML_URL  db=$DATABASE_URL"

run() {  # run <out-name> <expected-exit> <evalcore run args…>
  local name=$1 want=$2; shift 2
  "$EV" run "$@" --out "$TMP/$name.json" >"$TMP/$name.txt" 2>&1; local rc=$?
  [ "$rc" = "$want" ]
}

# ------------------------------------------------------------------ R01 / R02 / R03
TS="$TMP/testsets"
export EVAL_TESTSETS_DIR="$TS"
$PY - "$TS" <<'EOF' >/dev/null
import sys
from pathlib import Path
from evalcore import testsets
from evalcore.models import Case, TestSet
root = Path(sys.argv[1])
testsets.save_draft(TestSet(name="tiny", plugin="echo", cases=[Case(id="a", input={"path": "/ok"}, expected={"status": 200})]), root)
EOF
"$EV" testset review tiny --all-after-reading --by verify >/dev/null 2>&1
"$EV" testset publish tiny >/dev/null 2>&1
V1="$TS/tiny/v1.json"
SUM1=$($PY -c "import json;print(json.load(open('$V1'))['checksum'])" 2>/dev/null)
HASH1=$(shasum -a 256 "$V1" | cut -d' ' -f1)
check "R01 publish locks the set with a sha256 checksum (${SUM1:0:12}…)" "[ ${#SUM1} -eq 64 ]"
check "R01 published file is read-only on disk" "[ ! -w '$V1' ]"
cp "$V1" "$TMP/v1.bak"; chmod u+w "$V1"
$PY - "$V1" <<'EOF'
import json, sys
d = json.load(open(sys.argv[1])); d["cases"][0]["expected"]["status"] = 500
json.dump(d, open(sys.argv[1], "w"))
EOF
check "R01 a hand-edited v1 is detected (checksum mismatch)" "! $EV testset show tiny@v1"
cp "$TMP/v1.bak" "$V1"; chmod a-w "$V1"
"$EV" testset fork tiny >/dev/null 2>&1
$PY - "$TS" <<'EOF'
import sys
from pathlib import Path
from evalcore import testsets
from evalcore.models import Case
root = Path(sys.argv[1]); d = testsets.load_draft("tiny", root)
d.cases.append(Case(id="b", input={"path": "/ok"}, expected={"status": 200}))
testsets.save_draft(d, root)
EOF
"$EV" testset review tiny --all-after-reading --by verify >/dev/null 2>&1
"$EV" testset publish tiny >/dev/null 2>&1
SUM2=$($PY -c "import json;print(json.load(open('$TS/tiny/v2.json'))['checksum'])" 2>/dev/null)
check "R02 an edit becomes v2 with a different checksum (${SUM2:0:12}…)" "[ -n '$SUM2' ] && [ '$SUM2' != '$SUM1' ]"
check "R02 v1 is byte-for-byte unchanged" "[ \"\$(shasum -a 256 '$V1' | cut -d' ' -f1)\" = '$HASH1' ]"
$PY - "$TS" <<'EOF' >/dev/null
import sys
from pathlib import Path
from evalcore import testsets
from evalcore.models import Case, TestSet
testsets.save_draft(TestSet(name="unrev", plugin="echo", cases=[Case(id="llm-q1", source="llm", input={"path": "/ok"}, expected={"status": 200})]), Path(sys.argv[1]))
EOF
"$EV" testset publish unrev >"$TMP/unrev.txt" 2>&1; RC=$?
check "R03 publishing an unreviewed LLM case is refused (exit $RC)" "[ $RC -ne 0 ]"
check "R03 the refusal names the case id" "grep -q 'llm-q1' '$TMP/unrev.txt'"
unset EVAL_TESTSETS_DIR

# ------------------------------------------------------------------ R07 / R10 (echo)
check "R10 echo healthy → certified, exit 0" "run echo_ok 0 --plugin echo --set echo@latest --target $ECHO_URL --target-version verify-healthy"
check "R10 echo faulty → not certified, exit 1" "run echo_bad 1 --plugin echo --set echo@latest --target $ECHO_FAULTY_URL --target-version verify-faulty"
ECHO_CRASH_CHECK=1 "$EV" run --plugin echo --set echo@latest --target "$ECHO_URL" --target-version verify-crash --out "$TMP/echo_crash.json" >/dev/null 2>&1; RC=$?
check "R07 a crashing check → exit 1 (error counts as fail)" "[ $RC -eq 1 ]"
check "R07 the crashing check is recorded as status error" "$PY -c \"import json,sys;r=json.load(open('$TMP/echo_crash.json'));sys.exit(0 if any(c['name']=='body_contains' and c['status']=='error' for c in r['checks']) else 1)\""

# ------------------------------------------------------------------ R06 / R10 / R13 / R14 (ml)
check "R10 ml gbm on adult_test → certified, exit 0" "run ml_gbm 0 --plugin ml --set ml/adult_test --target '$ML_URL?model=gbm' --target-version verify-gbm"
check "R10 ml logreg on adult_test → not certified, exit 1" "run ml_logreg 1 --plugin ml --set ml/adult_test --target '$ML_URL?model=logreg' --target-version verify-logreg"
run ml_gbm2 0 --plugin ml --set ml/adult_test --target "$ML_URL?model=gbm" --target-version verify-gbm >/dev/null 2>&1
run ml_nosens 0 --plugin ml --set ml/adult_test_no_sensitive --target "$ML_URL?model=gbm" --target-version verify-gbm >/dev/null 2>&1
check "R06 fairness without a declared attribute is NA with value null" "$PY -c \"
import json,sys
r=json.load(open('$TMP/ml_nosens.json'))
fair=[c for c in r['checks'] if 'opportunity' in c['name'] or 'selection_rate' in c['name']]
sys.exit(0 if fair and all(c['status']=='na' and c['value'] is None for c in fair) else 1)\""
check "R13 ml gbm twice → identical verdicts (timing excluded)" "$PY scripts/verify_diff.py '$TMP/ml_gbm.json' '$TMP/ml_gbm2.json'"
check "R14 sampled metrics carry a 95% CI (ml)" "$PY -c \"
import json,sys
r=json.load(open('$TMP/ml_gbm.json'))
sys.exit(0 if all(c['ci'] for c in r['checks'] if c['name'] in ('auc','f1','accuracy') and c['status']!='na') else 1)\""

# ------------------------------------------------------------------ recorded LLM runs (rag / chat)
check "R06 rag: recall/MRR on unanswerable cases are NA, not 0 (docs/examples/rag/after-review/baseline.json)" "$PY -c \"
import json,sys
r=json.load(open('docs/examples/rag/after-review/baseline.json'))
na=[x for x in r['results'] if x['check'] in ('context_recall','mrr') and 'unanswerable' in x['reason']]
sys.exit(0 if na and all(x['status']=='na' and x['value'] is None for x in na) else 1)\""
check "R10 rag baseline exit 0 / naive exit 1 (recorded)" "grep -q 'exit code: 0' docs/examples/rag/after-review/baseline.txt && grep -q 'exit code: 1' docs/examples/rag/after-review/naive.txt"
check "R13 rag baseline vs rerun identical (recorded)" "$PY scripts/verify_diff.py docs/examples/rag/after-review/baseline.json docs/examples/rag/after-review/baseline_rerun.json"
check "R13 chat faq vs rerun identical (recorded)" "$PY scripts/verify_diff.py docs/examples/chat/faq.json docs/examples/chat/faq_rerun.json"
check "R14 low_confidence is set where n < 30 (chat)" "$PY -c \"
import json,sys
r=json.load(open('docs/examples/chat/faq.json'))
rates=[c for c in r['checks'] if c['name'].endswith('_rate') and c['status']!='na']
sys.exit(0 if rates and all(c['low_confidence'] and c['ci'] for c in rates) else 1)\""

# ------------------------------------------------------------------ R08 no average latency
HITS=$(grep -rniE "(mean|avg|average)[^\n]{0,25}(latency|ttft)|(latency|ttft)[^\n]{0,25}(mean|avg|average)" \
  evalcore plugins web apps --include=*.py --include=*.html 2>/dev/null \
  | grep -viE "never|no mean|not a mean|without a mean|isn't a mean|no average|deliberately no|averag(es|ing) latency is|# .*mean" || true)
check "R08 no mean/average latency in code or report templates" "[ -z \"$HITS\" ]"
[ -n "$HITS" ] && echo "$HITS" | sed 's/^/      /'
check "R08 tests/test_architecture.py::test_core_never_averages_latency passes" "$PY -m pytest -q tests/test_architecture.py::test_core_never_averages_latency"

# ------------------------------------------------------------------ R11 two clicks
if [ -z "${EVALCORE_URL:-}" ]; then
  start evalcore 9204 EVAL_WEB_DIR=web .venv/bin/uvicorn evalcore.api:create_app --factory --port 9204 --log-level warning
  EVALCORE_URL=http://127.0.0.1:9204
  RUN_ID=$($PY -c "import json;print(json.load(open('$TMP/echo_bad.json'))['run']['id'])")
else
  RUN_ID=${R11_RUN_ID:?set R11_RUN_ID to a not-certified run on the live API}
fi
check "R11 run page → failing check → failing case with a reason, in exactly 2 clicks" "$PY scripts/verify_two_clicks.py '$EVALCORE_URL' '$RUN_ID'"

# ------------------------------------------------------------------ R12 core untouched per plugin
for range in "5dee6c2..509699b rag" "509699b..0d18908 rag-real" "0d18908..2a1eb71 ml" "459c3bc..d6e722b chat" "d6e722b..bfce08a assistant"; do
  set -- $range
  check "R12 $2: git diff --stat $1 -- evalcore/ is empty" "[ -z \"\$(git diff --stat $1 -- evalcore/)\" ]"
done
echo "INFO  R12 documented core exceptions: 7117e83 599845c a3aa54b (release certification), 5155ffd (shared LLM config)"
check "R12 tests/test_architecture.py passes (core never imports plugins/apps)" "$PY -m pytest -q tests/test_architecture.py"

echo
if [ "$FAILS" -eq 0 ]; then echo "ALL PASS"; else echo "$FAILS FAIL(S)"; fi
exit $(( FAILS > 0 ))
