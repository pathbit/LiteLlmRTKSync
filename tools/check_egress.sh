#!/usr/bin/env bash
# Tests WHERE a gateway's traffic leaves from.
#
# Reading code cannot answer the central question: when an account is bound to a
# proxy and that proxy goes down, does the gateway FAIL -- or go out directly,
# from the machine's IP, with the account's token? The difference between the two
# answers is the difference between isolation and the appearance of isolation.
#
# How it works: the destination is a local server that returns the source address
# it saw. There is no guesswork -- it says whether the request arrived through
# proxy A, through B or directly. Nothing touches the internet.
#
# The requests here are made by curl: the six steps check the test bench, not the
# gateway. What LiteLLM v1.115.0 did with the proxy up and down is in
# docs/wiki/Egress-Testing.md, measured on 2026-12-25.
#
# Usage:
#   docker compose -f docker-compose.egress-test.yml up -d
#   tools/check_egress.sh
#
# Variables (all with defaults):
#   ECHO_URL    destination seen from inside the test network  (10.77.33.20:8080)
#   ECHO_HOST   destination, from the host (baseline, step 2)  (127.0.0.1:18100)
#   PROXY_A     proxy A, from the host                         (127.0.0.1:18101)
#   PROXY_B     proxy B, from the host                         (127.0.0.1:18102)
#   IP_HOST     what the destination sees on a direct exit     (10.77.33.1)
#   IP_PROXY_A / IP_PROXY_B   proxy addresses                  (10.77.33.11/.12)

set -uo pipefail

ECHO_URL="${ECHO_URL:-http://10.77.33.20:8080}"
ECHO_HOST="${ECHO_HOST:-http://127.0.0.1:18100}"
PROXY_A="${PROXY_A:-http://127.0.0.1:18101}"
PROXY_B="${PROXY_B:-http://127.0.0.1:18102}"
IP_HOST="${IP_HOST:-10.77.33.1}"
IP_PROXY_A="${IP_PROXY_A:-10.77.33.11}"
IP_PROXY_B="${IP_PROXY_B:-10.77.33.12}"

TOTAL=0
FAILURES=0

ok()    { TOTAL=$((TOTAL+1)); printf '  ok    %-56s %s\n' "$1" "${2:-}"; }
fail()  { TOTAL=$((TOTAL+1)); FAILURES=$((FAILURES+1)); printf '  FAIL  %-56s %s\n' "$1" "${2:-}"; }

# Returns the seen_from field the destination saw, or empty if it did not answer.
seen_origin() {  # seen_origin <proxy-url-or-empty> <path>
  local proxy="$1" path="$2" response
  if [ -n "$proxy" ]; then
    response=$(curl -s --max-time 8 -x "$proxy" "$ECHO_URL$path" 2>/dev/null)
  else
    response=$(curl -s --max-time 8 "$ECHO_HOST$path" 2>/dev/null)
  fi
  printf '%s' "$response" | sed -n 's/.*"seen_from": *"\([^"]*\)".*/\1/p'
}

echo "===================================================================="
echo " Where the traffic leaves from"
echo "===================================================================="

echo
echo "-- 1. does the test bench answer? --"
for name in echo proxy-a proxy-b; do
  case "$name" in
    echo)    target="$ECHO_HOST" ;;
    proxy-a) target="$PROXY_A" ;;
    proxy-b) target="$PROXY_B" ;;
  esac
  if curl -s -o /dev/null --max-time 5 --connect-timeout 3 "$target" 2>/dev/null \
     || nc -z "${target#http://}" 2>/dev/null \
     || curl -s -o /dev/null --max-time 5 -x "$target" "$ECHO_URL/ping" 2>/dev/null; then
    ok "$name responds"
  else
    fail "$name responds" "start the test bench: docker compose -f docker-compose.egress-test.yml up -d"
  fi
done

echo
echo "-- 2. baseline: with no proxy, the destination sees the machine's address --"
seen=$(seen_origin "" "/direct")
if [ "$seen" = "$IP_HOST" ]; then
  ok "direct exit seen as $IP_HOST"
else
  fail "direct exit seen as $IP_HOST" "got=${seen:-<no response>}"
fi

echo
echo "-- 3. with a proxy, the destination sees the PROXY's address, not the machine's --"
seen=$(seen_origin "$PROXY_A" "/via-a")
if [ "$seen" = "$IP_PROXY_A" ]; then
  ok "through proxy A, seen as $IP_PROXY_A"
else
  fail "through proxy A, seen as $IP_PROXY_A" "got=${seen:-<no response>}"
fi

echo
echo "-- 4. different proxies produce different addresses --"
echo "     (this is what allows one account per address; with a single proxy there"
echo "      is no telling 'left through the proxy' from 'left through any proxy')"
a=$(seen_origin "$PROXY_A" "/account-a")
b=$(seen_origin "$PROXY_B" "/account-b")
if [ -n "$a" ] && [ -n "$b" ] && [ "$a" != "$b" ]; then
  ok "account A ($a) and account B ($b) leave through different addresses"
else
  fail "account A and account B leave through different addresses" "A=${a:-<->} B=${b:-<->}"
fi

echo
echo "-- 5. THE QUESTION THAT MATTERS: with the proxy down, what happens? --"
echo "     If the request is still served, it went out DIRECTLY -- from the"
echo "     machine's IP, with the account's token. That is the silent leak."
if docker ps --format '{{.Names}}' | grep -qx litellmrtk-proxy-b; then
  docker stop litellmrtk-proxy-b >/dev/null 2>&1
  sleep 2
  seen=$(seen_origin "$PROXY_B" "/dead-proxy")
  if [ -z "$seen" ]; then
    ok "proxy down -> the request FAILS" "no response, as it should be"
  elif [ "$seen" = "$IP_HOST" ]; then
    fail "proxy down -> the request FAILS" \
          "LEAKED: went out directly, seen as $IP_HOST"
  else
    fail "proxy down -> the request FAILS" "unexpected response from $seen"
  fi
  docker start litellmrtk-proxy-b >/dev/null 2>&1
  sleep 3
else
  fail "proxy down -> the request FAILS" "litellmrtk-proxy-b is not on the test bench"
fi

echo
echo "-- 6. the proxy comes back and the egress comes back with it --"
seen=$(seen_origin "$PROXY_B" "/after-restart")
if [ "$seen" = "$IP_PROXY_B" ]; then
  ok "proxy back, seen as $IP_PROXY_B"
else
  fail "proxy back, seen as $IP_PROXY_B" "got=${seen:-<no response>}"
fi

echo
echo "===================================================================="
printf ' checks: %s   failures: %s\n' "$TOTAL" "$FAILURES"
echo "===================================================================="
echo
echo "How to read the result:"
echo "  - step 5 is the only one that tells isolation from the appearance of"
echo "    isolation. An 'ok' there means that a proxy outage stops the"
echo "    traffic instead of diverting it through the machine's address."
echo "  - step 4 is what supports one account per address: without it, all the"
echo "    accounts share the same egress, which is the pattern that draws attention."
echo
echo "When wiring this into a real gateway, point ECHO_URL at the destination the"
echo "gateway can reach and configure the proxy ON THE GATEWAY -- not in curl. What"
echo "you want to measure is the gateway's decision, not the client's."

exit $((FAILURES > 0))
