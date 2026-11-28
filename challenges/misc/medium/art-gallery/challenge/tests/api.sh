#!/usr/bin/env bash
# End-to-end tests of the REST API against a running server.
#
#   API=http://127.0.0.1:5000 tests/api.sh
#
# Every check prints PASS or FAIL, the exit code is nonzero if any check failed.
# Later steps add their own `section_*` function and call it at the bottom.
set -euo pipefail

API="${API:-http://127.0.0.1:5000}"
ASSETS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/assets"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# A request body that is over the limit of the form endpoints.
head -c 5000 /dev/zero | tr '\0' 'a' > "$WORK/big"

PASSED=0
FAILED=0

# Filled in by `request`.
STATUS=""
BODY=""
HEADERS=""

pass() { PASSED=$((PASSED + 1)); echo "PASS: $1"; }
fail() { FAILED=$((FAILED + 1)); echo "FAIL: $1"; [ $# -lt 2 ] || echo "      $2"; }

# request METHOD PATH [curl arguments...]
# Sets STATUS, BODY and HEADERS (the response headers) for the checks below.
request() {
    local method="$1" path="$2"
    shift 2
    STATUS="$(curl -s -o "$WORK/body" -D "$WORK/headers" -w '%{http_code}' -X "$method" "$@" "$API$path" || true)"
    BODY="$(cat "$WORK/body" 2>/dev/null || true)"
    HEADERS="$(tr -d '\r' < "$WORK/headers" 2>/dev/null || true)"
}

# check_status NAME EXPECTED_STATUS
check_status() {
    if [ "$STATUS" = "$2" ]; then pass "$1"; else fail "$1" "expected status $2, got '$STATUS' (body: $BODY)"; fi
}

# check_body NAME EXPECTED_BODY
check_body() {
    if [ "$BODY" = "$2" ]; then pass "$1"; else fail "$1" "expected body '$2', got '$BODY'"; fi
}

# check_header NAME EXTENDED_REGEX: the response headers must contain a matching line.
check_header() {
    if grep -Eiq "$2" <<< "$HEADERS"; then pass "$1"; else fail "$1" "no header matching '$2' in: $HEADERS"; fi
}

# check_no_header NAME EXTENDED_REGEX
check_no_header() {
    if grep -Eiq "$2" <<< "$HEADERS"; then fail "$1" "unexpected header matching '$2'"; else pass "$1"; fi
}

# check_json NAME PYTHON_EXPRESSION: parses the body as JSON into `d`, the expression must be true.
# Uses python3, which makes the escaping checks independent of how the server writes the JSON.
check_json() {
    local result
    result="$(printf '%s' "$BODY" | python3 -c 'import json, sys; d = json.loads(sys.stdin.read()); print(bool('"$2"'))' 2>&1 || true)"
    if [ "$result" = "True" ]; then pass "$1"; else fail "$1" "expression '$2' gave '$result' for body: $BODY"; fi
}

# check_no_raw_control NAME: JSON must escape control characters, so the body has none.
check_no_raw_control() {
    if printf '%s' "$BODY" | LC_ALL=C grep -q '[[:cntrl:]]'; then fail "$1" "raw control character in: $BODY"; else pass "$1"; fi
}

FORM_TYPE=(-H 'Content-Type: application/x-www-form-urlencoded')

# new_user PREFIX JAR: registers a random user and logs in, the name is left in $NEW_USER.
new_user() {
    NEW_USER="$1_$$_$RANDOM"
    : > "$2"
    request POST /api/register "${FORM_TYPE[@]}" --data "username=$NEW_USER&password=pw-$NEW_USER"
    [ "$STATUS" = "201" ] || fail "setup: register $NEW_USER" "status $STATUS"
    request POST /api/login "${FORM_TYPE[@]}" --data "username=$NEW_USER&password=pw-$NEW_USER" -c "$2"
    [ "$STATUS" = "200" ] || fail "setup: login $NEW_USER" "status $STATUS"
}

section_health() {
    echo "== health"
    request GET /api/health
    check_status "health returns 200" 200
    check_body "health body" '{"ok":true}'
    check_header "health is JSON" '^content-type: application/json'
    check_header "health is not cached" '^cache-control: no-store'

    request POST /api/health
    check_status "POST health returns 405" 405
    check_header "405 lists the allowed method" '^allow: GET'

    request GET /api/nope
    check_status "unknown route returns 404" 404
    check_body "404 body is JSON" '{"error":"not found"}'

    request DELETE /api/me
    check_status "DELETE me returns 405" 405
}

section_auth() {
    echo "== auth"
    local user="user_$$_$RANDOM"
    local jar="$WORK/jar"
    : > "$jar"
    local form_type=(-H 'Content-Type: application/x-www-form-urlencoded')

    # Registration
    request POST /api/register "${form_type[@]}" --data "username=$user&password=hunter2"
    check_status "register returns 201" 201
    check_body "register body" "{\"username\":\"$user\"}"

    request POST /api/register "${form_type[@]}" --data "username=$user&password=other"
    check_status "duplicate register returns 409" 409

    request POST /api/register "${form_type[@]}" --data "username=bad%20name&password=x"
    check_status "username with a space returns 400" 400
    request POST /api/register "${form_type[@]}" --data "username=&password=x"
    check_status "empty username returns 400" 400
    request POST /api/register "${form_type[@]}" --data "username=a%00b&password=x"
    check_status "NUL in username returns 400" 400
    request POST /api/register "${form_type[@]}" --data "username=$(printf 'a%.0s' {1..32})&password=x"
    check_status "32 byte username returns 400" 400
    request POST /api/register "${form_type[@]}" --data "username=${user}_b"
    check_status "missing password returns 400" 400
    request POST /api/register "${form_type[@]}" --data "username=${user}_b&password=$(printf 'p%.0s' {1..64})"
    check_status "64 byte password returns 400" 400
    request POST /api/register "${form_type[@]}" --data "password=x"
    check_status "missing username returns 400" 400
    request POST /api/register "${form_type[@]}" --data "username=<script>&password=x"
    check_status "markup in username returns 400" 400
    check_body "error body is JSON and does not echo the input" '{"error":"invalid input"}'

    # Content type and size limits
    request POST /api/register --data "username=${user}_c&password=x"
    check_status "curl default form type is accepted" 201
    request POST /api/register -H 'Content-Type: application/json' --data '{"username":"x","password":"y"}'
    check_status "JSON body returns 415" 415
    request POST /api/register --data-binary "username=${user}_d&password=x" -H 'Content-Type:'
    check_status "missing content type returns 415" 415
    request POST /api/register -H 'Content-Type: application/x-www-form-urlencoded; charset=UTF-8' --data "username=${user}_e&password=x"
    check_status "content type with charset is accepted" 201
    request POST /api/register -H 'Content-Type: application/x-www-form-urlencoded-evil' --data "username=${user}_f&password=x"
    check_status "content type with a suffix returns 415" 415
    request POST /api/register "${form_type[@]}" --data-binary "@$WORK/big"
    check_status "oversized body returns 413" 413
    request GET /api/register
    check_status "GET register returns 405" 405
    check_header "405 lists POST" '^allow: POST'

    # Login
    request POST /api/login "${form_type[@]}" --data "username=$user&password=wrong"
    check_status "wrong password returns 401" 401
    check_no_header "failed login sets no cookie" '^set-cookie:'
    local wrong_body="$BODY"
    request POST /api/login "${form_type[@]}" --data "username=nobody_$RANDOM&password=wrong"
    check_status "unknown user returns 401" 401
    check_body "unknown user looks the same as a wrong password" "$wrong_body"
    request POST /api/login "${form_type[@]}" --data "username=bad%20name&password=x"
    check_status "login with an invalid username returns 401" 401
    check_body "invalid username looks the same as a wrong password" "$wrong_body"
    request POST /api/login "${form_type[@]}" --data "username=%3Cscript%3E&password=x"
    check_status "login with markup in the username returns 401" 401
    request POST /api/login "${form_type[@]}" --data "username=$user"
    check_status "login without password returns 400" 400
    request POST /api/login -H 'Content-Type: text/plain' --data "username=$user&password=hunter2"
    check_status "login with wrong content type returns 415" 415

    request POST /api/login "${form_type[@]}" --data "username=$user&password=hunter2" -c "$jar"
    check_status "login returns 200" 200
    check_body "login body" "{\"username\":\"$user\"}"
    check_header "login sets a session cookie" '^set-cookie: session=[0-9a-f]{32}; HttpOnly; SameSite=Strict; Path=/$'

    # Authenticated requests
    request GET /api/me -b "$jar"
    check_status "me returns 200" 200
    check_body "me body" "{\"username\":\"$user\",\"metadata\":[]}"
    check_header "me is not cached" '^cache-control: no-store'

    request GET /api/me
    check_status "me without a cookie returns 401" 401
    check_no_header "401 without a cookie does not clear anything" '^set-cookie:'
    request GET /api/me -H 'Cookie: session=nonsense'
    check_status "malformed session cookie returns 401" 401
    check_header "malformed cookie is cleared" '^set-cookie: session=; Max-Age=0; HttpOnly; SameSite=Strict; Path=/$'
    request GET /api/me -H 'Cookie: session=00000000000000000000000000000000'
    check_status "unknown session token returns 401" 401
    request GET /api/me -H "Cookie: session=$(printf 'a%.0s' {1..200})"
    check_status "very long session cookie returns 401" 401
    request GET /api/me -H 'Cookie: session='
    check_status "empty session cookie returns 401" 401

    local token
    token="$(awk '$6 == "session" {print $7}' "$jar")"
    request GET /api/me -H "Cookie: xsession=$token"
    check_status "cookie with a different name returns 401" 401
    request GET /api/me -H "Cookie: other=1; session=$token; more=2"
    check_status "session among other cookies returns 200" 200
    request POST /api/me -b "$jar"
    check_status "POST me returns 405" 405

    # A second login gives a second, independent session.
    local jar2="$WORK/jar2"
    request POST /api/login "${form_type[@]}" --data "username=$user&password=hunter2" -c "$jar2"
    check_status "second login returns 200" 200

    # Logout
    request POST /api/logout
    check_status "logout without a cookie returns 401" 401
    request POST /api/logout -b "$jar" -c "$jar"
    check_status "logout returns 200" 200
    check_body "logout body" '{"ok":true}'
    check_header "logout clears the cookie" '^set-cookie: session=; Max-Age=0; HttpOnly; SameSite=Strict; Path=/$'
    request GET /api/me -b "$jar"
    check_status "me after logout returns 401" 401
    request GET /api/me -H "Cookie: session=$token"
    check_status "old token after logout returns 401" 401
    request POST /api/logout -H "Cookie: session=$token"
    check_status "second logout returns 401" 401
    request GET /api/me -b "$jar2"
    check_status "other session is unaffected by the logout" 200
    request GET /api/logout -b "$jar2"
    check_status "GET logout returns 405" 405
}

section_metadata() {
    echo "== metadata"
    local jar="$WORK/meta_jar" jar2="$WORK/meta_jar2" other_jar="$WORK/meta_other_jar"
    new_user meta "$jar"
    local user="$NEW_USER"
    local path=/api/profile/metadata

    request GET $path -b "$jar"
    check_status "empty list returns 200" 200
    check_body "empty list body" '[]'
    check_header "list is JSON" '^content-type: application/json'

    request POST $path -b "$jar" "${FORM_TYPE[@]}" --data-urlencode 'value=first entry'
    check_status "add returns 200" 200
    check_body "add returns the updated list" '["first entry"]'

    # Values that need escaping. They go in as raw bytes and have to come out as valid JSON.
    local values=(
        $'quote " and backslash \\'
        $'line one\nline two'
        $'tab\there'
        $'control \x01 char'
        '</script><script>alert(1)</script>'
        $'caf\xc3\xa9 \xe2\x9c\x93'
    )
    local value
    for value in "${values[@]}"; do
        request POST $path -b "$jar" "${FORM_TYPE[@]}" --data-urlencode "value=$value"
        check_status "add special value returns 200" 200
    done
    local expected='["first entry", "quote \" and backslash \\", "line one\nline two", "tab\there", "control \x01 char", "</script><script>alert(1)</script>", "caf\u00e9 \u2713"]'
    request GET $path -b "$jar"
    check_status "list with special values returns 200" 200
    check_json "list round trips special values" "d == $expected"
    check_no_raw_control "list has no raw control characters"
    request GET /api/me -b "$jar"
    check_json "me shows the same metadata" "d['username'] == '$user' and d['metadata'] == $expected"
    check_no_raw_control "me has no raw control characters"

    # Deleting shifts the later entries down.
    request DELETE "$path?index=0" -b "$jar"
    check_status "delete index 0 returns 200" 200
    check_json "delete returns the updated list" "d == ${expected%]}][1:]"
    request DELETE "$path?index=99" -b "$jar"
    check_status "delete index 99 returns 404" 404
    request DELETE "$path?index=6" -b "$jar"
    check_status "delete index == count returns 404" 404
    local bad_index
    for bad_index in '-1' 'abc' '' '1x' '%201' '1%20' '%2B1' '12345' '99999999999999999999' '1.0' '0x1'; do
        request DELETE "$path?index=$bad_index" -b "$jar"
        check_status "delete index='$bad_index' returns 400" 400
    done
    request DELETE "$path" -b "$jar"
    check_status "delete without index returns 400" 400
    request DELETE "$path?other=1" -b "$jar"
    check_status "delete with another parameter returns 400" 400
    request GET $path -b "$jar"
    check_json "failed deletes changed nothing" "d == ${expected%]}][1:]"

    request DELETE "$path?index=5" -b "$jar"
    check_status "delete the last entry returns 200" 200
    check_json "last entry is gone" "d == ${expected%]}][1:6]"
    request DELETE "$path?index=00" -b "$jar"
    check_status "index with leading zeros is still decimal" 200
    local i
    for i in 1 2 3 4; do
        request DELETE "$path?index=0" -b "$jar"
    done
    check_body "everything deleted" '[]'
    request DELETE "$path?index=0" -b "$jar"
    check_status "delete from an empty list returns 404" 404

    # Limits on the value
    local v127 v128
    v127="$(printf 'v%.0s' {1..127})"
    v128="${v127}v"
    request POST $path -b "$jar" "${FORM_TYPE[@]}" --data-urlencode "value=$v127"
    check_status "127 byte value returns 200" 200
    request POST $path -b "$jar" "${FORM_TYPE[@]}" --data-urlencode "value=$v128"
    check_status "128 byte value returns 400" 400
    request POST $path -b "$jar" "${FORM_TYPE[@]}" --data 'value='
    check_status "empty value returns 400" 400
    request POST $path -b "$jar" "${FORM_TYPE[@]}" --data 'other=1'
    check_status "missing value returns 400" 400
    request POST $path -b "$jar" "${FORM_TYPE[@]}" --data 'value=a%00b'
    check_status "NUL in value returns 400" 400
    request POST $path -b "$jar" -H 'Content-Type: application/json' --data '{"value":"x"}'
    check_status "JSON body returns 415" 415
    request POST $path -b "$jar" "${FORM_TYPE[@]}" --data-binary "@$WORK/big"
    check_status "oversized body returns 413" 413

    # At most 8 entries
    for i in 2 3 4 5 6 7 8; do
        request POST $path -b "$jar" "${FORM_TYPE[@]}" --data-urlencode "value=$v127"
        check_status "add entry $i of 8 returns 200" 200
    done
    request POST $path -b "$jar" "${FORM_TYPE[@]}" --data-urlencode "value=one too many"
    check_status "9th entry returns 409" 409
    request GET /api/me -b "$jar"
    check_json "me shows 8 entries of 127 bytes" "len(d['metadata']) == 8 and all(x == '$v127' for x in d['metadata'])"
    request DELETE "$path?index=3" -b "$jar"
    check_status "delete makes room again" 200
    request POST $path -b "$jar" "${FORM_TYPE[@]}" --data-urlencode "value=last one"
    check_status "add after delete returns 200" 200
    check_json "new entry is at the end" "len(d) == 8 and d[7] == 'last one'"

    # Authentication
    request GET $path
    check_status "list without a cookie returns 401" 401
    request POST $path "${FORM_TYPE[@]}" --data 'value=x'
    check_status "add without a cookie returns 401" 401
    request DELETE "$path?index=0"
    check_status "delete without a cookie returns 401" 401
    request GET $path -H 'Cookie: session=00000000000000000000000000000000'
    check_status "list with an unknown session returns 401" 401
    request PUT $path -b "$jar"
    check_status "PUT returns 405" 405
    check_header "405 lists all methods" '^allow: GET, POST, DELETE'

    # Metadata belongs to the user and persists across sessions.
    request POST /api/logout -b "$jar"
    check_status "logout returns 200" 200
    request GET $path -b "$jar"
    check_status "list after logout returns 401" 401
    : > "$jar2"
    request POST /api/login "${FORM_TYPE[@]}" --data "username=$user&password=pw-$user" -c "$jar2"
    check_status "login again returns 200" 200
    request GET $path -b "$jar2"
    check_json "metadata persists across logins" "len(d) == 8 and d[7] == 'last one'"

    # Users are isolated from each other.
    new_user metaother "$other_jar"
    request GET $path -b "$other_jar"
    check_body "another user starts with an empty list" '[]'
    request POST $path -b "$other_jar" "${FORM_TYPE[@]}" --data-urlencode 'value=other entry'
    check_body "another user adds an entry" '["other entry"]'
    request GET $path -b "$jar2"
    check_json "the first user's list is unchanged" "len(d) == 8 and 'other entry' not in d"
    request DELETE "$path?index=1" -b "$other_jar"
    check_status "deleting beyond another user's list returns 404" 404
    request GET $path -b "$jar2"
    check_json "the first user's list is still unchanged" "len(d) == 8"
}

section_sessions() {
    echo "== sessions"
    local jar_a="$WORK/sess_jar_a" jar_a2="$WORK/sess_jar_a2" jar_b="$WORK/sess_jar_b"
    local path=/api/sessions

    request GET $path
    check_status "sessions without a cookie returns 401" 401
    request GET $path -H 'Cookie: session=00000000000000000000000000000000'
    check_status "sessions with an unknown session returns 401" 401

    new_user sessa "$jar_a"
    local user_a="$NEW_USER"
    new_user sessb "$jar_b"
    local user_b="$NEW_USER"
    : > "$jar_a2"
    request POST /api/login "${FORM_TYPE[@]}" --data "username=$user_a&password=pw-$user_a" -c "$jar_a2"
    check_status "second login of the same user returns 200" 200

    local token_a token_a2 token_b
    token_a="$(awk '$6 == "session" {print $7}' "$jar_a")"
    token_a2="$(awk '$6 == "session" {print $7}' "$jar_a2")"
    token_b="$(awk '$6 == "session" {print $7}' "$jar_b")"

    request POST $path -b "$jar_a"
    check_status "POST sessions returns 405" 405
    check_header "405 lists GET" '^allow: GET'

    # The request of a session counts as activity, so it ends up first in the list.
    sleep 1
    request GET $path -b "$jar_a"
    check_status "sessions returns 200" 200
    check_header "sessions is JSON" '^content-type: application/json'
    check_header "sessions is not cached" '^cache-control: no-store'
    check_json "body is a list" "isinstance(d, list)"
    check_json "keys are exactly username, created and last_seen" "all(sorted(e.keys()) == ['created', 'last_seen', 'username'] for e in d)"
    check_json "times are integers" "all(type(e['created']) is int and type(e['last_seen']) is int for e in d)"
    check_json "user A appears twice" "[e['username'] for e in d].count('$user_a') == 2"
    check_json "user B appears once" "[e['username'] for e in d].count('$user_b') == 1"
    check_json "sorted by last_seen, newest first" "all(d[i]['last_seen'] >= d[i + 1]['last_seen'] for i in range(len(d) - 1))"
    check_json "the requesting session is first, with a fresh last_seen" "d[0]['username'] == '$user_a' and d[0]['last_seen'] > d[0]['created']"
    local now
    now="$(date +%s)"
    check_json "times are consistent and recent" "all(e['created'] <= e['last_seen'] and abs(e['last_seen'] - $now) < 30 for e in d if e['username'] in ('$user_a', '$user_b'))"

    local secret
    for secret in "$token_a" "$token_a2" "$token_b"; do
        if grep -Fq "$secret" <<< "$BODY"; then fail "no session token in the body" "found $secret"; else pass "no session token in the body"; fi
    done
    if grep -Eq '[0-9a-f]{32}' <<< "$BODY"; then fail "nothing token-like in the body"; else pass "nothing token-like in the body"; fi

    # Users see each other.
    request GET $path -b "$jar_b"
    check_json "user B sees both users" "{'$user_a', '$user_b'} <= {e['username'] for e in d}"

    # Logging out removes the session from the list.
    request POST /api/logout -b "$jar_b"
    check_status "logout of user B returns 200" 200
    request GET $path -b "$jar_a"
    check_json "user B is gone after the logout" "'$user_b' not in [e['username'] for e in d]"
    check_json "user A still has both sessions" "[e['username'] for e in d].count('$user_a') == 2"

    request POST /api/logout -b "$jar_a2"
    check_status "logout of the second session of user A returns 200" 200
    request GET $path -b "$jar_a"
    check_json "user A has one session left" "[e['username'] for e in d].count('$user_a') == 1"
}

# png_size FILE: prints "WIDTH HEIGHT" from the IHDR chunk.
png_size() {
    python3 -c 'import struct, sys; d = open(sys.argv[1], "rb").read(24); print(*struct.unpack(">II", d[16:24]))' "$1"
}

section_generate() {
    echo "== generate"
    local jar="$WORK/gen_jar"
    local path=/api/generate
    local png="$ASSETS/pride-wit.png"
    local png_type=(-H 'Content-Type: image/png')
    local small='triangles=20&tries=10&seed=1'
    new_user gen "$jar"
    local user="$NEW_USER"

    # Authentication, method and content type
    request POST "$path?$small" "${png_type[@]}" --data-binary "@$png"
    check_status "generate without a cookie returns 401" 401
    request GET "$path?$small" -b "$jar"
    check_status "GET generate returns 405" 405
    check_header "405 lists POST" '^allow: POST'
    request POST "$path?$small" -b "$jar" -H 'Content-Type: application/octet-stream' --data-binary "@$png"
    check_status "wrong content type returns 415" 415
    request POST "$path?$small" -b "$jar" -H 'Content-Type:' --data-binary "@$png"
    check_status "missing content type returns 415" 415
    request POST "$path?$small" -b "$jar" -H 'Content-Type: image/pngx' --data-binary "@$png"
    check_status "content type with a suffix returns 415" 415

    # Parameters
    local bad
    for bad in triangles=0 triangles=2001 triangles=abc triangles=-1 triangles= triangles=%2B5 'triangles=1.5' \
               tries=0 tries=501 seed=99999999999 seed=-1 seed=4294967296 \
               'triangles=99999999999999999999'; do
        request POST "$path?$bad" -b "$jar" "${png_type[@]}" --data-binary "@$png"
        check_status "$bad returns 400" 400
    done
    request POST "$path?triangles=0" -b "$jar" "${png_type[@]}" --data-binary "@$png"
    check_body "the error names the parameter" '{"error":"invalid '"'"'triangles'"'"', expected a number from 1 to 2000"}'

    # Bad bodies
    request POST "$path?$small" -b "$jar" "${png_type[@]}" --data-binary 'this is not a PNG at all'
    check_status "non-PNG body returns 400" 400
    request POST "$path?$small" -b "$jar" "${png_type[@]}" --data-binary ''
    check_status "empty body returns 400" 400
    head -c 20000 "$png" > "$WORK/truncated.png"
    request POST "$path?$small" -b "$jar" "${png_type[@]}" --data-binary "@$WORK/truncated.png"
    check_status "truncated PNG returns 400" 400
    check_body "truncated PNG error" '{"error":"truncated PNG data"}'
    python3 - "$WORK/huge.png" <<'PY'
import struct, sys, zlib
ihdr = struct.pack(">IIBBBBB", 5000, 5000, 8, 6, 0, 0, 0)
chunk = struct.pack(">I", 13) + b"IHDR" + ihdr + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr))
open(sys.argv[1], "wb").write(b"\x89PNG\r\n\x1a\n" + chunk)
PY
    request POST "$path?$small" -b "$jar" "${png_type[@]}" --data-binary "@$WORK/huge.png"
    check_status "PNG with too many pixels returns 413" 413
    head -c $((8 * 1024 * 1024 + 1)) /dev/zero > "$WORK/toobig.png"
    request POST "$path?$small" -b "$jar" "${png_type[@]}" --data-binary "@$WORK/toobig.png"
    check_status "body over 8 MiB returns 413" 413
    request GET /api/me -b "$jar"
    check_status "the session is still valid after the errors" 200

    # A successful run, without profile strings first.
    read -r width height < <(png_size "$png")
    request POST "$path?$small" -b "$jar" "${png_type[@]}" --data-binary "@$png"
    cp "$WORK/body" "$WORK/gen1.svg"
    check_status "generate returns 200" 200
    check_header "response is an SVG" '^content-type: image/svg\+xml'
    check_header "response has a restrictive CSP" "^content-security-policy: default-src 'none'; style-src 'unsafe-inline'; sandbox"
    check_header "response is not sniffed" '^x-content-type-options: nosniff'
    check_header "response is not cached" '^cache-control: no-store'
    if xmllint --noout "$WORK/gen1.svg" 2> "$WORK/xmllint.log"; then pass "SVG is well-formed XML"; else fail "SVG is well-formed XML" "$(cat "$WORK/xmllint.log")"; fi
    check_header "response has a content length" "^content-length: [0-9]+"
    if grep -q "<svg [^>]*width=\"$width\" height=\"$height\" viewBox=\"0 0 512 277\"" "$WORK/gen1.svg"; then pass "SVG has the original size ${width}x${height} and a scaled viewBox"; else fail "SVG has the original size and a scaled viewBox" "$(grep -o '<svg[^>]*>' "$WORK/gen1.svg")"; fi
    if [ "$(grep -c '<polygon' "$WORK/gen1.svg")" = 20 ]; then pass "SVG has 20 triangles"; else fail "SVG has 20 triangles"; fi
    if grep -q '<metadata>' "$WORK/gen1.svg"; then fail "no metadata without profile strings"; else pass "no metadata without profile strings"; fi

    # The same seed and parameters give the same image, a different seed does not.
    request POST "$path?$small" -b "$jar" "${png_type[@]}" --data-binary "@$png"
    cp "$WORK/body" "$WORK/gen2.svg"
    if cmp -s "$WORK/gen1.svg" "$WORK/gen2.svg"; then pass "same seed gives the same SVG"; else fail "same seed gives the same SVG"; fi
    request POST "$path?triangles=20&tries=10&seed=2" -b "$jar" "${png_type[@]}" --data-binary "@$png"
    cp "$WORK/body" "$WORK/gen3.svg"
    if cmp -s "$WORK/gen1.svg" "$WORK/gen3.svg"; then fail "another seed gives another SVG"; else pass "another seed gives another SVG"; fi
    request POST "$path?triangles=3&tries=1" -b "$jar" "${png_type[@]}" --data-binary "@$png"
    check_status "generate without a seed returns 200" 200
    request POST "$path?triangles=3&tries=1&seed=0" -b "$jar" "${png_type[@]}" --data-binary "@$png"
    check_status "seed 0 returns 200" 200

    # Profile strings end up in the SVG, escaped.
    request POST /api/profile/metadata -b "$jar" "${FORM_TYPE[@]}" --data-urlencode 'value=<&"'"'"' ]]> tag'
    check_status "add a profile string" 200
    request POST /api/profile/metadata -b "$jar" "${FORM_TYPE[@]}" --data-urlencode "value=owner $user"
    check_status "add another profile string" 200
    request POST "$path?$small" -b "$jar" "${png_type[@]}" --data-binary "@$png"
    cp "$WORK/body" "$WORK/gen4.svg"
    check_status "generate with profile strings returns 200" 200
    if xmllint --noout "$WORK/gen4.svg" 2> "$WORK/xmllint.log"; then pass "SVG with profile strings is well-formed XML"; else fail "SVG with profile strings is well-formed XML" "$(cat "$WORK/xmllint.log")"; fi
    if grep -Fq '&lt;&amp;&quot;&apos; ]]&gt; tag' "$WORK/gen4.svg"; then pass "profile string is escaped"; else fail "profile string is escaped"; fi
    if grep -Fq '<&"' "$WORK/gen4.svg"; then fail "no unescaped profile string in the SVG"; else pass "no unescaped profile string in the SVG"; fi
    if [ "$(grep -c "owner $user" "$WORK/gen4.svg")" = 2 ]; then pass "profile strings are in the metadata and as visible text"; else fail "profile strings are in the metadata and as visible text"; fi
    if python3 -c 'import sys, xml.dom.minidom as m; m.parse(sys.argv[1])' "$WORK/gen4.svg" 2>/dev/null; then pass "SVG parses as XML in python"; else fail "SVG parses as XML in python"; fi

    # A palette image that has to be scaled in the other direction.
    local mona="$ASSETS/Mona-Lisa-PNG-89877924.png"
    request POST "$path?$small" -b "$jar" "${png_type[@]}" --data-binary "@$mona"
    cp "$WORK/body" "$WORK/mona.svg"
    check_status "palette PNG returns 200" 200
    read -r width height < <(png_size "$mona")
    if grep -q "<svg [^>]*width=\"$width\" height=\"$height\" viewBox=\"0 0 343 512\"" "$WORK/mona.svg"; then pass "palette PNG keeps its original size ${width}x${height}"; else fail "palette PNG keeps its original size" "$(grep -o '<svg[^>]*>' "$WORK/mona.svg")"; fi

    # Two requests at the same time are both served.
    local statuses=() i
    for i in 1 2; do
        curl -s -o "$WORK/parallel$i.svg" -w '%{http_code}' -X POST -b "$jar" "${png_type[@]}" --data-binary "@$png" \
            "$API$path?triangles=30&tries=20&seed=$i" > "$WORK/parallel$i.status" &
    done
    wait
    for i in 1 2; do
        if [ "$(cat "$WORK/parallel$i.status")" = 200 ] && xmllint --noout "$WORK/parallel$i.svg" 2>/dev/null; then pass "parallel request $i returns a valid SVG"; else fail "parallel request $i returns a valid SVG" "status $(cat "$WORK/parallel$i.status")"; fi
    done

    # Parameters that do not exist, such as the removed `failures`, are ignored.
    request POST "$path?$small&failures=5&unknown=1" -b "$jar" "${png_type[@]}" --data-binary "@$png"
    check_status "unknown query parameters are ignored" 200

    # After logout the endpoint is closed again.
    request POST /api/logout -b "$jar"
    request POST "$path?$small" -b "$jar" "${png_type[@]}" --data-binary "@$png"
    check_status "generate after logout returns 401" 401
}

# A burst of slow generate requests: only a few are accepted, the rest is turned away quickly with a
# 503, and the rest of the API stays responsive. API_BURST_PARAMS should take about 1.5 seconds per
# request (e.g. a slower setup such as valgrind can use smaller ones, and a higher API_HEALTH_LIMIT
# in seconds, since everything is slow there).
section_busy() {
    echo "== busy"
    local jar="$WORK/busy_jar"
    local params="${API_BURST_PARAMS:-triangles=1000&tries=300&seed=1}"
    local requests=10 i
    new_user busy "$jar"

    for i in $(seq "$requests"); do
        curl -s -o "$WORK/busy$i.body" -D "$WORK/busy$i.headers" -w '%{http_code}' -X POST -b "$jar" \
            -H 'Content-Type: image/png' --data-binary "@$ASSETS/pride-wit.png" \
            "$API/api/generate?$params" > "$WORK/busy$i.status" &
    done

    # While the generations are running, the rest of the API has to answer quickly.
    sleep 0.3
    local slowest=0 sample ok=1
    for i in 1 2 3 4 5; do
        sample="$(curl -s -o /dev/null -w '%{http_code} %{time_total}' "$API/api/health" || true)"
        [ "${sample%% *}" = 200 ] || ok=0
        if awk -v t="${sample##* }" -v m="$slowest" 'BEGIN { exit !(t > m) }'; then slowest="${sample##* }"; fi
        sleep 0.1
    done
    if [ "$ok" = 1 ] && awk -v t="$slowest" -v m="${API_HEALTH_LIMIT:-1}" 'BEGIN { exit !(t < m) }'; then pass "health stays fast during the burst (slowest ${slowest}s)"; else fail "health stays fast during the burst" "slowest ${slowest}s, last sample '$sample'"; fi
    request GET /api/me -b "$jar"
    check_status "me is served during the burst" 200

    wait
    local accepted=0 busy=0 other=0 status
    for i in $(seq "$requests"); do
        status="$(cat "$WORK/busy$i.status")"
        case "$status" in
            200) accepted=$((accepted + 1)) ;;
            503)
                busy=$((busy + 1))
                if ! tr -d '\r' < "$WORK/busy$i.headers" | grep -Eiq '^retry-after: 5$'; then fail "503 has a Retry-After header"; fi
                if [ "$(cat "$WORK/busy$i.body")" != '{"error":"busy, try again"}' ]; then fail "503 body is the busy message" "$(cat "$WORK/busy$i.body")"; fi
                ;;
            *) other=$((other + 1)) ;;
        esac
    done
    if [ "$accepted" -ge 1 ]; then pass "some burst requests are accepted ($accepted)"; else fail "some burst requests are accepted" "got $accepted"; fi
    if [ "$busy" -ge 1 ]; then pass "some burst requests get 503 with Retry-After ($busy)"; else fail "some burst requests get 503 with Retry-After" "got $busy"; fi
    if [ "$other" -eq 0 ]; then pass "all burst requests are either 200 or 503"; else fail "all burst requests are either 200 or 503" "$other others"; fi

    # The slots are released again afterwards.
    request POST "/api/generate?triangles=3&tries=1&seed=1" -b "$jar" -H 'Content-Type: image/png' --data-binary "@$ASSETS/pride-wit.png"
    check_status "generate works again after the burst" 200
    request POST "/api/generate?triangles=3&tries=1&seed=1" -b "$jar" -H 'Content-Type: image/png' --data-binary "@$ASSETS/pride-wit.png"
    check_status "and again" 200
}

section_health
section_auth
section_metadata
section_sessions
section_generate
section_busy

echo
echo "$PASSED passed, $FAILED failed"
[ "$FAILED" -eq 0 ]
