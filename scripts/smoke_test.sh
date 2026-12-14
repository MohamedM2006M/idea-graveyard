#!/usr/bin/env bash
# Smoke test for Idea Graveyard: calls every endpoint and exits 1 on any failure.
# Needs only curl and grep.
#
# Usage:  bash scripts/smoke_test.sh [BASE_URL]
#         bash scripts/smoke_test.sh                        # http://localhost:5000
#         bash scripts/smoke_test.sh "$(minikube service graveyard-app --url)"
set -u

BASE_URL="${1:-http://localhost:5000}"
BASE_URL="${BASE_URL%/}"
BODY_FILE="$(mktemp)"
trap 'rm -f "$BODY_FILE"' EXIT

FAILED=0
CODE=""
BODY=""

# request METHOD PATH [JSON_BODY]  -> sets CODE and BODY
request() {
  local method="$1" path="$2" data="${3:-}"
  if [ -n "$data" ]; then
    CODE=$(curl -sS -o "$BODY_FILE" -w '%{http_code}' -X "$method" \
      -H 'Content-Type: application/json' --data "$data" "$BASE_URL$path") || CODE="000"
  else
    CODE=$(curl -sS -o "$BODY_FILE" -w '%{http_code}' -X "$method" "$BASE_URL$path") || CODE="000"
  fi
  BODY=$(cat "$BODY_FILE")
}

# check NAME EXPECTED_HTTP_CODE [GREP_PATTERN]
check() {
  local name="$1" expected="$2" pattern="${3:-}"
  if [ "$CODE" = "$expected" ] && { [ -z "$pattern" ] || printf '%s' "$BODY" | grep -q -- "$pattern"; }; then
    echo "✓ $name"
  else
    echo "✗ $name  (got HTTP $CODE, expected $expected${pattern:+ and a body matching $pattern})"
    printf '    %.300s\n' "$BODY"
    FAILED=1
  fi
}

echo "Smoke testing $BASE_URL"
echo

request GET /health
check "GET /health -> 200, db connected" 200 '"db": *"connected"'

request GET /whoami
check "GET /whoami -> 200" 200

request POST /api/ideas '{"title":"Smoke test idea","cause_of_death":"Killed by a shell script","epitaph":"It passed every test but one","category":"Side Project","buried_by":"smoke_test"}'
check "POST /api/ideas -> 201 (create)" 201 '"title": *"Smoke test idea"'

ID=$(printf '%s' "$BODY" | grep -o '"id": *[0-9][0-9]*' | head -n 1 | grep -o '[0-9][0-9]*$')
if [ -z "$ID" ]; then
  echo "✗ could not read the new idea's id, stopping here"
  exit 1
fi
echo "    (new idea id=$ID)"

request POST /api/ideas '{"title":"","cause_of_death":"no title"}'
check "POST /api/ideas without a title -> 400" 400 '"error"'

request GET "/api/ideas/$ID"
check "GET /api/ideas/$ID -> 200 (read)" 200 '"cause_of_death": *"Killed by a shell script"'

request POST "/api/ideas/$ID/rip"
check "POST /api/ideas/$ID/rip -> rip_count 1" 200 '"rip_count": *1[,}]'

request PUT "/api/ideas/$ID" '{"epitaph":"Updated by the smoke test"}'
check "PUT /api/ideas/$ID -> 200 (update)" 200 '"epitaph": *"Updated by the smoke test"'

request PUT "/api/ideas/$ID" '{"category":"Not a category"}'
check "PUT /api/ideas/$ID with a bad category -> 400" 400 '"error"'

request GET /api/ideas
check "GET /api/ideas -> list contains id $ID" 200 "\"id\": *$ID[,}]"

request DELETE "/api/ideas/$ID"
check "DELETE /api/ideas/$ID -> 200 (exhume)" 200 "\"exhumed\": *$ID"

request GET "/api/ideas/$ID"
check "GET /api/ideas/$ID after delete -> 404" 404 '"error"'

request GET /
check "GET / (graveyard page) -> 200" 200 'Idea Graveyard'

echo
if [ "$FAILED" -ne 0 ]; then
  echo "SMOKE TEST FAILED"
  exit 1
fi
echo "All checks passed. Rest in peace, smoke test idea."
