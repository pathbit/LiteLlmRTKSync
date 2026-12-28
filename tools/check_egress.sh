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
fail()  { TOTAL=$((TOTAL+1)); FAILURES=$((FAILURES+1)); printf '  FALHA %-56s %s\n' "$1" "${2:-}"; }

# Returns the seen_from field the destination saw, or empty if it did not answer.
seen_origin() {  # seen_origin <url-do-proxy-ou-vazio> <path>
  local proxy="$1" path="$2" response
  if [ -n "$proxy" ]; then
    response=$(curl -s --max-time 8 -x "$proxy" "$ECHO_URL$path" 2>/dev/null)
  else
    response=$(curl -s --max-time 8 "$ECHO_HOST$path" 2>/dev/null)
  fi
  printf '%s' "$response" | sed -n 's/.*"seen_from": *"\([^"]*\)".*/\1/p'
}

echo "===================================================================="
echo " Por onde o trafego sai"
echo "===================================================================="

echo
echo "-- 1. a bancada responde? --"
for name in echo proxy-a proxy-b; do
  case "$name" in
    echo)    target="$ECHO_HOST" ;;
    proxy-a) target="$PROXY_A" ;;
    proxy-b) target="$PROXY_B" ;;
  esac
  if curl -s -o /dev/null --max-time 5 --connect-timeout 3 "$target" 2>/dev/null \
     || nc -z "${target#http://}" 2>/dev/null \
     || curl -s -o /dev/null --max-time 5 -x "$target" "$ECHO_URL/ping" 2>/dev/null; then
    ok "$name responde"
  else
    fail "$name responde" "suba a bancada: docker compose -f docker-compose.egress-test.yml up -d"
  fi
done

echo
echo "-- 2. linha de base: sem proxy, o destino ve o endereco da maquina --"
seen=$(seen_origin "" "/direto")
if [ "$seen" = "$IP_HOST" ]; then
  ok "saida direta vista como $IP_HOST"
else
  fail "saida direta vista como $IP_HOST" "obtido=${seen:-<sem resposta>}"
fi

echo
echo "-- 3. com proxy, o destino ve o endereco DO PROXY, nao o da maquina --"
seen=$(seen_origin "$PROXY_A" "/via-a")
if [ "$seen" = "$IP_PROXY_A" ]; then
  ok "pelo proxy A, visto como $IP_PROXY_A"
else
  fail "pelo proxy A, visto como $IP_PROXY_A" "obtido=${seen:-<sem resposta>}"
fi

echo
echo "-- 4. proxies distintos produzem enderecos distintos --"
echo "     (e o que permite uma conta por endereco; com um proxy so, nao da"
echo "      para distinguir 'saiu pelo proxy' de 'saiu por qualquer proxy')"
a=$(seen_origin "$PROXY_A" "/conta-a")
b=$(seen_origin "$PROXY_B" "/conta-b")
if [ -n "$a" ] && [ -n "$b" ] && [ "$a" != "$b" ]; then
  ok "conta A ($a) e conta B ($b) saem por enderecos diferentes"
else
  fail "conta A e conta B saem por enderecos diferentes" "A=${a:-<->} B=${b:-<->}"
fi

echo
echo "-- 5. A PERGUNTA QUE IMPORTA: com o proxy fora do ar, o que acontece? --"
echo "     Se a requisicao ainda for atendida, ela saiu DIRETO -- pelo IP da"
echo "     maquina, com o token da conta. E o vazamento silencioso."
if docker ps --format '{{.Names}}' | grep -qx litellmrtk-proxy-b; then
  docker stop litellmrtk-proxy-b >/dev/null 2>&1
  sleep 2
  seen=$(seen_origin "$PROXY_B" "/proxy-morto")
  if [ -z "$seen" ]; then
    ok "proxy fora do ar -> a requisicao FALHA" "nenhuma resposta, como deve ser"
  elif [ "$seen" = "$IP_HOST" ]; then
    fail "proxy fora do ar -> a requisicao FALHA" \
          "VAZOU: saiu direto, visto como $IP_HOST"
  else
    fail "proxy fora do ar -> a requisicao FALHA" "resposta inesperada de $seen"
  fi
  docker start litellmrtk-proxy-b >/dev/null 2>&1
  sleep 3
else
  fail "proxy fora do ar -> a requisicao FALHA" "litellmrtk-proxy-b nao esta na bancada"
fi

echo
echo "-- 6. o proxy volta e a saida volta com ele --"
seen=$(seen_origin "$PROXY_B" "/depois-de-voltar")
if [ "$seen" = "$IP_PROXY_B" ]; then
  ok "proxy de volta, visto como $IP_PROXY_B"
else
  fail "proxy de volta, visto como $IP_PROXY_B" "obtido=${seen:-<sem resposta>}"
fi

echo
echo "===================================================================="
printf ' verificacoes: %s   falhas: %s\n' "$TOTAL" "$FAILURES"
echo "===================================================================="
echo
echo "Leitura do resultado:"
echo "  - o passo 5 e o unico que distingue isolamento de aparencia de"
echo "    isolamento. Um 'ok' ali significa que a queda do proxy interrompe o"
echo "    trafego em vez de desviá-lo pelo endereco da maquina."
echo "  - o passo 4 e o que sustenta uma conta por endereco: sem ele, todas as"
echo "    contas compartilham a mesma saida, que e o padrao que chama atencao."
echo
echo "Ao ligar isso num gateway real, aponte ECHO_URL para o destino que o"
echo "gateway alcanca e configure o proxy NO GATEWAY -- nao no curl. O que se"
echo "quer medir e a decisao do gateway, nao a do cliente."

exit $((FAILURES > 0))
