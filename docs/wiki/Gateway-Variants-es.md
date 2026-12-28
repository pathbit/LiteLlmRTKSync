# Variantes de gateway

[English](Gateway-Variants.md) | [Português (Brasil)](Gateway-Variants-pt-BR.md) | Español

LiteLlmRTKSync lee la API HTTP de administración del proxy LiteLLM (`/key/list`, `/team/list`,
`/model/info`, `/router/settings`, `/health`, `/health/liveliness`) y nunca escribe en el gateway.
Así que solo cambian dos cosas entre variantes: qué dirección sirve esa API, y si el producto la
tiene siquiera.

## Compatibilidad

| Gateway / despliegue | Probado | Resultado | Qué configurar |
| :--- | :--- | :--- | :--- |
| LiteLLM oficial, proxy Python (por defecto en la imagen) | `ghcr.io/berriai/litellm:main-stable`, v1.115.0 | Funciona | La dirección del proxy, puerto `4000` |
| LiteLLM oficial, gateway Rust delante (`LITELLM_RUST_FIRST=true` en el proxy) | misma imagen | Funciona | Lo mismo que el proxy Python: el proceso Rust escucha en `4000` y reenvía las rutas de administración a Python |
| LiteLLM oficial, en componentes: un contenedor `gateway` y un contenedor `backend` (la disposición del chart de Helm) | misma imagen, comandos `gateway` y `backend` | Funciona solo contra el backend | La dirección del backend, puerto `4001` |
| LiteLLM oficial, binario `litellm-gateway` solo | misma imagen, comando `litellm-gateway` | No admitido | Nada: toda ruta responde 501, liveliness incluida. El binario necesita un `config.yaml` para arrancar |
| `majiayu000/litellm-rs` | `ghcr.io/majiayu000/litellm-rs:0.11.1` | No admitido | Nada: es otro producto, con su propia API de administración (`/v1/keys`, `/v1/teams`) y sin master key en el sentido de LiteLLM |
| `LiteLLM-Labs/litellm-rust` | compilado desde el código, commit `76f8325` del 25/06/2026 (sin imagen publicada) | No admitido | Nada: no tiene ninguna de las rutas de administración de LiteLLM (`/key/list`, `/team/list`, `/model/info`, `/router/settings`) |

## Qué definir

Proxy Python, con o sin el gateway Rust delante:

```bash
LITELLM_URL=http://<proxy>:4000
LITELLM_MASTER_KEY=<la master key del proxy>
```

Despliegue en componentes — el backend, no el componente gateway:

```bash
LITELLM_URL=http://<backend>:4001
LITELLM_MASTER_KEY=<la master key del proxy>
```

En el componente gateway (puerto `4000`), `/key/list`, `/team/list`, `/model/info` y
`/router/settings` responden 404, mientras que `/health/liveliness` responde 200.

## Gateways no admitidos

La dirección responde HTTP, pero la API de administración no está ahí. Un despliegue en componentes
apuntado al componente gateway se ve igual. El sincronizador imprime esto (una sola línea, partida
aquí):

```text
[ERROR] LiteLLM: /key/list: the address in LITELLM_URL answers (HTTP 404) but does not expose the
LiteLLM management API. In a deployment split into gateway and backend, point LITELLM_URL to the
backend (port 4001). Gateways written only in Rust (litellm-gateway running alone, litellm-rs,
litellm-rust) do not have this API and are not supported.
```

Dos gateways imprimen otra cosa:

- `litellm-rs` con la autenticación activada rechaza la master key antes de buscar la ruta:
  `/key/list: master key refused` y, tras unas cuantas peticiones rechazadas,
  `HTTP Error 429: Too Many Requests`. El mensaje de arriba es el que da con la autenticación desactivada.
- `litellm-rust` responde 200 con su propia página web en las rutas que no tiene:
  `/key/list: the answer is not JSON (...)`, seguido del aviso de que `LITELLM_URL` probablemente
  está mal. Cualquier servidor web puesto en `LITELLM_URL` da lo mismo.

En todos los casos:

- `--status` lo imprime y sale con `2`. `litellm-gateway` solo da `HTTP 501` en lugar de `HTTP 404`.
- `--once` sale con `1` y `[FAILURE] Could not read keys:` seguido del error.
- `/healthz` responde `503 LITELLM_UNREACHABLE`, y la tarjeta del gateway en el panel dice DESCONECTADO.
- Un servidor que responde 200 con un cuerpo vacío o con un JSON cualquiera se rechaza de la misma forma:
  `... answers (HTTP 200), but not in the shape of the LiteLLM management API.
  Check that LITELLM_URL points to the LiteLLM proxy.`

## Comprobar un despliegue

```bash
# Salida 0: leyó; 1: hay un límite incoherente o cero; 2: la causa sale impresa
docker exec litellmrtk-sync litellmrtksync --status; echo "exit=$?"

# 200 OK, o 503 LITELLM_UNREACHABLE
curl -s -w ' %{http_code}\n' http://127.0.0.1:9093/healthz

# La causa detrás de un 503
docker logs litellmrtk-sync 2>&1 | grep -F '[ERROR]' | tail -3

# Pregunte a la dirección: 200 application/json = API de administración; 200 text/html, 404 o 501 = no se
# sirve ahí; 401 = master key rechazada.
# Ejecútelo donde las dos variables estén definidas y la dirección se resuelva (la imagen del sincronizador no tiene curl;
# desde el host del stack de ejemplo el proxy es http://127.0.0.1:8083)
curl -s -o /dev/null -w '%{http_code} %{content_type}\n' -H "Authorization: Bearer $LITELLM_MASTER_KEY" "$LITELLM_URL/key/list"
```

## Cómo se probó esto

En vivo el 25/12/2026, en Docker, con datos falsos y sin ruta de salida, contra las versiones de la
tabla. No se midió: la
disposición en componentes desplegada por el chart de Helm real en Kubernetes (se montó con dos
contenedores de la misma imagen), ni la disposición en componentes sin el gateway Rust delante. Las notas
sobre `litellm-gateway`, `litellm-rs` y `litellm-rust` provienen de una segunda ronda el 28/12/2026
con la 1.1.0.
