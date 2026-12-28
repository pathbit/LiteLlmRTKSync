# Encadenar gateways: LiteLLM delante de 9Router y OmniRoute

[English](Chaining-Gateways.md) | [Português (Brasil)](Chaining-Gateways-pt-BR.md) | Español

9Router y OmniRoute ya son enrutadores. Cada uno elige por su cuenta una cuenta y un proveedor final.
Así que poner un tercer proxy delante solo se justifica si hace algo que ninguno de los dos hace, y la
respuesta honesta es que no hace nada en cuanto al enrutamiento. Lo que añade ocurre **antes** de que la
petición llegue a un gateway.

Esta página explica cómo se monta la cadena y cómo *demostrar* que funciona. Los comandos y las salidas
de abajo se ejecutaron contra los stacks el 13/09/2026, y la parte de 9Router otra vez el 14/09/2026.

---

## 0. Este stack tiene su propio 9Router

El stack ejecuta su propio gateway, `litellmrtk-9router` (`decolua/9router:0.6.5`), con volumen y clave
propios, así que levantar solo este stack ya da una cadena que funciona.

| | puerto interno | puerto en el host | pertenece a |
|---|---|---|---|
| `litellmrtk-9router` | `20128` | `8383` | **este stack** |
| `litellmrtk-router` (LiteLLM) | `4000` | `8083` | este stack |
| `9rtk-router` | `20128` | `8081` | 9RTKSync |
| `omnirtk-router` | `20128` | `8082` | OmniRTKSync |

* Su `api_base` es `http://litellmrtk-9router:20128/v1`, resuelto en la red de gestión propia de este
  stack.
* La red de inferencia compartida (`rtk-inference-net`) es solo la forma en que este proxy alcanza un
  gateway de otro stack, es decir, OmniRoute. `litellmrtk-router` sigue declarándola, así que tiene que
  existir antes de un `up` (§3.1, §5.7).

`INITIAL_PASSWORD` y `JWT_SECRET` son obligatorias, sin valor por defecto; `.env.example` las trae vacías
en la sección 8.

---

## 1. Por qué encadenar

Sin la cadena, quien llama tiene que saber qué gateway quiere, en qué puerto vive y qué dialecto habla.
Con ella hay una dirección, un dialecto y una credencial, y la elección del gateway se vuelve un **nombre
de modelo**:

```
$ python3 tools/register_gateways.py --check
gateway models registered on this proxy:
  gateway-omniroute-granite
    model      = openai/openrouter/ibm-granite/granite-4.2-8b
    api_base   = http://omnirtk-router:20128/v1
    credential = gateway-cred-omniroute
    api_key in the response = no (expected)
  gateway-9router-gemini
    model      = openai/gemini/gemini-3.8-flash
    api_base   = http://litellmrtk-9router:20128/v1
    credential = gateway-cred-9router
    api_key in the response = no (expected)
```

De ahí salen tres cosas, y solo la primera es cosmética:

* **Una sola puerta.** Los dos gateways responden en `127.0.0.1:8083` bajo la clave de LiteLLM. Quien
  llama nunca tiene `NINEROUTER_API_KEY` ni `OMNIROUTE_API_KEY`: las guarda el proxy, cifradas con
  `LITELLM_SALT_KEY`.
* **Claves, equipos y techos.** Una clave de gateway es una credencial con un conjunto de límites. Delante
  de ella, LiteLLM emite claves por equipo cuyos límites se comprueban en cuanto a coherencia; vea
  [Coherencia de los límites](Rate-Limit-Coherence-es.md). Esa es la capacidad que los gateways
  simplemente no tienen.
* **Contabilidad entre ambos.** Los contadores de gasto y de tasa viven en un solo lugar en vez de uno por
  gateway.

Lo que la cadena **no** da gratis es failover. Es una función de LiteLLM, pero nada la configura aquí, y el
propio proxy lo dice cuando un gateway está caído: `Available Model Group Fallbacks=None`. Trate un modelo
encadenado como un punto único de fallo hasta que declare un grupo de fallback.

## 2. Por qué dos redes, y nunca una

Cada stack tiene una red de **gestión**: su sincronizador, su base de datos, su gateway. Los gateways que
tienen que alcanzarse *entre* stacks comparten además una segunda red, de **inferencia**:

```
$ docker network inspect rtk-inference-net --format '{{range .Containers}}{{.Name}} {{end}}'
omnirtk-router 9rtk-router litellmrtk-router
```

Solo se unen a ella los enrutadores. Los sincronizadores quedan fuera, porque no tienen nada que hacer en
el camino de inferencia, y también `litellmrtk-9router`: es miembro de este stack, así que se le alcanza
en casa y ponerlo en una red compartida solo lo expondría a los vecinos sin ningún beneficio.

**La red de inferencia existe para que el tráfico pase entre stacks.** Sin ella el proxy ni siquiera puede
nombrar un gateway que vive en otra parte; con ella, el nombre del servicio se resuelve:

```
$ docker exec litellmrtk-router python3 -c "..."
  RESOLVE     9rtk-router -> 172.24.0.2
  RESOLVE     omnirtk-router -> 172.24.0.3
  RESOLVE     litellmrtk-db -> 172.22.0.2
```

(Docker reasigna las subredes cuando se recrean las redes: compare los nombres de las redes, no las
direcciones.)

**La cadena de 9Router pasa por la red de gestión.** Medido el 14/09/2026:

```
$ docker exec litellmrtk-router python -c "..."
resolve litellmrtk-9router -> 172.24.0.5
GET http://litellmrtk-9router:20128/api/health -> 200 {"ok":true}

$ docker inspect litellmrtk-9router --format '{{json .NetworkSettings.Networks}}'
litellmrtksync-net 172.24.0.5        # y solo esa
```

Por eso también `api_base` es `http://litellmrtk-9router:20128/v1` y nunca `http://127.0.0.1:8383`. Dentro
del contenedor del proxy, el loopback es el proxy.

**La red de gestión deja los nombres de cada stack para sí.** En la red por defecto de Docker el mismo
nombre corto puede resolver a otro stack, y nadie puede saber a qué gateway llegó un panel. Con una red por
stack:

```
$ docker exec 9rtk-sync getent hosts <name>
  resolves    9rtk-router
  unresolved  omnirtk-router (rc=2)
  unresolved  litellmrtk-router (rc=2)
```

Cada sincronizador ve su propio gateway y ningún otro. **Borre la red de gestión, ponga todo en una sola, y
la ambigüedad vuelve enseguida.**

### Diga qué es este aislamiento, y qué no es

Es aislamiento **por nombre**, no por ruta. Medido desde un sincronizador, por IP en vez de por nombre de
host:

```
$ docker exec 9rtk-sync python3 -c "..."
  REACHES  omnirtk-router management  172.21.0.2 20128
  blocked  omnirtk-router inference   172.24.0.3 20128 ( TimeoutError )
```

La dirección de gestión responde; la de inferencia agota el tiempo. Fíjese en el sentido: **la red
compartida es la que bloquea.** Añade un nombre, no un camino: publicar un puerto ya abre un contenedor a
otros bridges, sean cuales sean las redes.

Así que la división es una frontera de corrección contra *accidentes*, un panel que de otro modo
resolvería el gateway equivocado, y no una frontera de seguridad contra alguien que usa una IP a propósito.
Los dos enrutadores publican solo en `127.0.0.1`, que es lo que mantiene esto fuera de la red de la
máquina.

## 3. El procedimiento, desde cero

### 3.1 Crear primero la red compartida

`litellmrtk-router` la declara, pero solo para alcanzar **OmniRoute**. Si OmniRoute no está en su
escenario, la cadena de 9Router de este stack funciona sin nada de esto.

Está declarada `external: true` en los tres composes, a propósito: compartida por tres stacks, propiedad de
ninguno, así que cualquiera puede arrancar primero y detener uno nunca se lleva la red. El precio es que
tiene que existir **antes** del primer `up`. Los tres repositorios tienen el objetivo:

```bash
make inference-network      # en 9RTKSync, OmniRTKSync y LiteLlmRTKSync
```

```
network rtk-inference-net ready.
```

Es idempotente: volver a ejecutarlo imprime la misma línea y no crea nada. El equivalente directo, si no usa
el Makefile:

```bash
docker network create rtk-inference-net
```

`make setup` también lo ejecuta.

### 3.2 Levantar el stack

```bash
docker compose -f docker-compose.example.yml --env-file .env up -d
```

Este único comando le da la cadena completa: proxy, base de datos, **9Router** y sincronizador. Levante
también el stack de OmniRTKSync solo si quiere el tramo de OmniRoute.

Antes de ejecutarlo, complete `INITIAL_PASSWORD` y `JWT_SECRET` en `.env`. No tienen valor por defecto a
propósito, y el rechazo nombra la variable, nunca un valor:

```
$ docker compose -f docker-compose.example.yml config -q
error while interpolating services.litellmrtk-9router.environment.[]: required
variable INITIAL_PASSWORD is missing a value: set INITIAL_PASSWORD in .env
error while interpolating services.litellmrtk-9router.environment.[]: required
variable JWT_SECRET is missing a value: set JWT_SECRET in .env (openssl rand -hex 32)
```

Con las dos completas, el gateway arranca y se declara sano en su propio `/api/health`, no en `/dashboard`,
que responde `307` y dejaría pasar por sano un gateway que solo sabe redirigir:

```
$ docker ps --filter name=litellmrtk-9router
litellmrtk-9router  decolua/9router:0.6.5  127.0.0.1:8383->20128/tcp  Up 11 seconds (healthy)

$ curl -s http://127.0.0.1:8383/api/health
{"ok":true}
```

### 3.3 Registrar al menos una cuenta en cada gateway

Un gateway recién instalado no enruta nada, porque no tiene ninguna cuenta *hacia* la que enrutar, y los
ids de modelo del siguiente paso no existirán. Esto se hace en el panel de cada gateway (`127.0.0.1:8383`
para el 9Router de este stack, `127.0.0.1:8082` para OmniRoute).

El registro de 9Router nombra la cuenta en uso en cada petición, como `ACC:<account>`, que es lo que hace
que la prueba del §4 identifique la *instancia*, y no solo la imagen.

Medido en un `litellmrtk-9router` recién creado. Primero la sesión del panel (`POST /api/auth/login` con
`INITIAL_PASSWORD`; la sesión vuelve en la cookie `auth_token`), luego el `POST /api/providers` del propio
gateway con `{"provider","authType","name","apiKey",...}`; el campo de la clave se llama `apiKey`:

```
dashboard login -> HTTP 200; cookies: ['auth_token']
providers already registered: (none)
gemini account created -> HTTP 201; key AQ.Ab8*** (len=53)
```

### 3.4 Emitir una clave por gateway

Cada gateway valida su clave contra su propia base de datos local. No son intercambiables, por eso hay dos
variables. 9Router 0.6.5 respondió `401` al proxy sin su clave; OmniRoute 3.8.56 atendió chat sin clave
mientras `REQUIRE_API_KEY` estaba en `false` (§5.3). Su compose de ejemplo lo pone en `true`. Este es el
único paso manual de todo el camino, así que vale la pena ser precisos.

Las rutas de claves necesitan una **cookie de sesión del panel**, no una cabecera bearer:

```
$ curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8383/api/keys   -> 401
$ curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8082/api/keys   -> 401
```

La sesión sale del `POST /api/auth/login` del propio gateway, con la contraseña en el cuerpo; en el gateway
vuelve como una cookie llamada `auth_token`:

```
gateway 9rtk-router (127.0.0.1:8081)
POST /api/auth/login -> HTTP 200 | body: {"success":true,"mustChangePassword":false}
session cookies received: ['auth_token']
```

Con esa cookie, el `GET /api/keys` del gateway lista lo que existe, y el valor de la clave está en un campo
llamado `key`, medido contra 9Router:

```
gateway 9rtk-router (127.0.0.1:8081)
GET /api/keys WITH session -> HTTP 200 | keys: 2
   id=ddc65e6b…  name='Default Key'     fields=['createdAt','id','isActive','key','machineId','name']
   id=487eb9dd…  name='litellm-bridge'  fields=['createdAt','id','isActive','key','machineId','name']
```

En esa misma sesión del gateway, crear una es `POST /api/keys` con `{"name": "litellm-bridge"}`; el panel
hace lo mismo. Medido en `litellmrtk-9router`:

```
key 'litellm-bridge' created -> HTTP 201
key value: sk-0fe*** (len=35)
NINEROUTER_API_KEY written to .env (gitignored)
```

Escriba el valor en `LiteLlmRTKSync/.env` **en el mismo paso** en que la crea:

```
NINEROUTER_API_KEY=sk-...
OMNIROUTE_API_KEY=sk-...
```

Hágalo con un script que lea y escriba el archivo, no con `sed` en la línea de comandos: un argumento queda
en `ps` y en el historial del shell.

No se comprobó aquí: si el panel de OmniRoute muestra el valor de la clave una sola vez. En la duda,
guárdelo en `.env` antes de cerrar la pantalla.

### 3.5 Encontrar un id de modelo que el gateway sirva de verdad

Liste el catálogo con la clave que acaba de emitir:

```
9Router    /v1/models WITH key -> HTTP 200  bytes=18751
OmniRoute  /v1/models WITH key -> HTTP 200  bytes=683123
```

Un gateway con exactamente una cuenta tiene un catálogo acorde, lo que ilustra mejor que uno grande: este es
`litellmrtk-9router` justo después de la única cuenta Gemini del §3.3:

```
GET /v1/models -> 200 | models: 8
with 'flash' in the id: ['gemini/gemini-3.8-flash', 'gemini/gemini-3.7-flash', ...]
```

No se detenga ahí. Vea el §5.1: estar en el catálogo no significa que se sirva.

### 3.6 Registrar los gateways como proveedores

```bash
python3 tools/register_gateways.py
```

En una instalación limpia, donde todavía no existen ni la credencial ni el modelo:

```
[9router] → http://litellmrtk-9router:20128/v1
  key NINEROUTER_API_KEY = sk-0fe*** (len=35)
  + credential 'gateway-cred-9router' created from NINEROUTER_API_KEY
  + model 'gateway-9router-gemini' created → openai/gemini/gemini-3.8-flash

[omniroute] → http://omnirtk-router:20128/v1
  key OMNIROUTE_API_KEY = sk-cf2*** (len=35)
  + credential 'gateway-cred-omniroute' created from OMNIROUTE_API_KEY
  + model 'gateway-omniroute-granite' created → openai/openrouter/ibm-granite/granite-4.2-8b

2 model(s) created in this run.
```

Lee las dos claves del entorno, nunca de `argv` (un argumento de línea de comandos aparece en `ps` y en el
historial del shell), y nunca imprime un valor, solo el prefijo y la longitud. Es seguro volver a
ejecutarlo: no crea un segundo modelo, actualiza cada credencial con la clave actual y recrea un modelo cuyo
`api_base` cambió. `--dry-run` muestra lo que haría, y `--check`, lo que está registrado.

## 4. Cómo probar — y qué prueba cuenta de verdad

```bash
python3 tools/register_gateways.py --probe
```

Para cada gateway comprueba la clave contra `/v1/models`, hace una llamada de chat e imprime el comando que
muestra el rastro en el registro de ese gateway. **Esa salida no es la prueba.** Es la invitación a ir a
buscarla.

### La prueba que no cuenta

Una respuesta bonita de LiteLLM solo dice que *algo* respondió. Por sí sola no descarta una respuesta en
caché, un fallback a otro proveedor ni un segundo despliegue con el mismo nombre. Y en OmniRoute es mucho
más débil de lo que parece: vea el §5.2, donde una llamada **sin ninguna clave** devuelve HTTP 200.

### La prueba que cuenta: la línea en el registro del propio gateway

Envíe un nonce único, anote el reloj del host en UTC y lea el registro del gateway con `docker logs -t`. La
marca de tiempo de la aplicación usa la zona horaria del contenedor; solo `-t` le da algo comparable.

**La versión más afilada de esta prueba** muestra que el stack es autosuficiente: ejecute la llamada y
luego busque en la *misma* ventana en los dos 9Router. Medido el 14/09/2026, ventana abierta a las
`01:04:01Z`:

```
$ python3 tools/register_gateways.py --probe
[9router] calling 'gateway-9router-gemini' …
  ✓ credential accepted by the gateway (/v1/models)
  ✓ HTTP 200 · content: 'PROOF-9ROUTER'
    check on the gateway:  docker logs litellmrtk-9router --since 2m | tail -20

$ docker logs -t litellmrtk-9router --since 3m | grep -iE "gemini|DONE"
2026-09-14T01:04:01.927Z [01:04:01] 🟢 ▶ POST gemini/gemini-3.8-flash → gemini/gemini-3.8-flash
                                    · FMT: openai→gemini · 1 MSG · ACC:Google AI Studio (LiteLlmRTKSync)
2026-09-14T01:04:03.306Z [01:04:03] 🟢 📊 DONE 1405ms · IN 15 · OUT 6

$ docker logs -t 9rtk-router --since 3m | grep -iE "gemini|DONE"
(nothing)
```

Tres cosas lo hacen concluyente. La **marca de tiempo** coincide hasta la décima de segundo. El **nombre de
la cuenta** es `Google AI Studio (LiteLlmRTKSync)`, la creada en el §3.3, en el gateway de *este* stack y en
ningún otro. Y el registro del vecino está **vacío en la misma ventana**, que es lo que descarta que la
respuesta haya venido del vecino.

El proxy dice lo mismo en una cabecera, más barata de comprobar que un registro:

```
x-litellm-model-api-base: http://litellmrtk-9router:20128/v1
x-litellm-model-id: gateway-9router-gemini
content: 'PROOF-HEADER'
```

Sin un nombre de cuenta único, haga coincidir tres cosas independientes entre la respuesta del proxy y la
línea del registro del gateway: la marca de tiempo, la duración y el recuento de tokens.

En OmniRoute el registro lleva en cambio el id de la clave:

```
$ docker logs -t omnirtk-router --since 3m | grep -iE "apiKeyId|POST /v1/chat"
2026-09-13T20:04:07.123211341Z [SKILLS_INJECTION] {"apiKeyId":"11e94a34-efa5-4b9c-8c84-3e8c243633df",...}
2026-09-13T20:04:07.136928716Z ... "msg":"📥 POST /v1/chat/completions | openrouter/ibm-granite/granite-4.2-8b | 1 msgs"
```

Ese `apiKeyId` es la clave creada para este puente. Es lo único en OmniRoute que demuestra que se usó la
credencial.

### La prueba decisiva: quitar el gateway

Si la respuesta sobrevive a que el gateway esté caído, nunca vino del gateway. Deténgalo
(`docker stop litellmrtk-9router`), vuelva a llamar y luego arránquelo. Con el gateway de la cadena detenido,
la llamada devolvió `HTTP=500` tras 26,016 s con `Available Model Group Fallbacks=None`: la respuesta
desapareció y nada la sirvió en silencio. Recuerde los **26 segundos**: una llamada encadenada que parece
colgarse suele ser un gateway caído, no un modelo lento.

## 5. Qué sale mal, y qué verá en la práctica

### 5.1 Un id de modelo en el catálogo no es un modelo que el gateway sirva

Esta es la trampa que más conviene conocer. El catálogo de OmniRoute anuncia 1749 ids, y
`groq/llama-3.3-70b-versatile` es uno de ellos:

```
total ids in the catalog: 1749
contains 'groq/llama-3.3-70b-versatile'? True
```

Pídalo por el camino de inferencia y se rechaza, con clave válida o sin ella:

```
groq/llama-3.3-70b-versatile -> HTTP 400
{"error":{"message":"Model 'llama-3.3-70b-versatile' is not available in the
 active live catalog for provider 'groq'.","code":"bad_request"}}
```

Anuncio y servicio son dos listas distintas. **Haga siempre una llamada real a un id antes de fijarlo.**
`openrouter/ibm-granite/granite-4.2-8b` se eligió aquí porque respondió tres de tres veces, exacto.

### 5.2 En OmniRoute, HTTP 200 no significa que su clave funcionó

9Router rechaza una clave anónima o errónea en el camino de chat:

```
9router  /v1/chat/completions  no key      -> 401 {"error":"API key required for remote API access"}
9router  /v1/chat/completions  BOGUS key   -> 401
```

OmniRoute, con `REQUIRE_API_KEY=false`, no: la inferencia está abierta:

```
omniroute /v1/chat/completions no key -> HTTP 200
```

Medido en una ventana de registro limpia, una llamada sin clave deja una línea de petición y **ningún
rastro de credencial**:

```
  baseline (empty window) POST chat: 0
  omniroute no key -> HTTP 200
  POST chat in the window : 1
  apiKeyId in the window  : 0
```

Así que una llamada de chat correcta no dice nada sobre `OMNIROUTE_API_KEY`: vacía, errónea o revocada,
sigue respondiendo 200, y la única señal es el `apiKeyId` que falta. Por eso `--probe` consulta
`/v1/models` antes de chatear.

**El endpoint que sí demuestra la clave es `/v1/models`**, y se comporta igual en los dos gateways:

```
9router   /v1/models no key -> 401      BOGUS key -> 401      the key -> 200
omniroute /v1/models no key -> 401      BOGUS key -> 401      the key -> 200
```

Úselo, y no una llamada de chat, siempre que la pregunta sea "¿sirve esta clave?".

### 5.3 `REQUIRE_API_KEY=false`: nada en 9Router, sin clave en OmniRoute

La variable parece un permiso para saltarse la clave. En 9Router no lo es, y en 0.6.5 no es nada en
absoluto: la variable no cambió ninguna respuesta. Un vecino en una red Docker se consideró remoto en las
rutas que llama el proxy y recibió `401` sin una clave válida en todos los estados de los ajustes del
gateway. El mensaje lo dice, *remote*:

```
401  {"error":"API key required for remote API access"}
```

El proxy llega al gateway como vecino de contenedor, así que siempre es remoto y siempre necesita clave,
diga lo que diga la variable. Lo que existe es el ajuste `Require API key` del propio gateway, activado en un
volumen nuevo. Déjelo activado: con él desactivado, el chat se atendió sin clave en el loopback del propio
gateway.

En OmniRoute la variable es real, salvo que el mismo ajuste se haya guardado en la base de datos del
gateway, que tiene prioridad sobre ella. En 3.8.56, con `REQUIRE_API_KEY=false`, el chat se atendió a un
contenedor vecino sin clave, y con una inválida, mientras que `/v1/models`, con el inicio de sesión del
gateway activado, que es como arranca, siguió respondiendo `401`. El proxy presenta su clave de todos modos,
pero todos los demás contenedores de la red compartida también alcanzan ese gateway: haga que exija la clave.
Cómo hacerlo, y ambas mediciones, están en las páginas de acceso remoto de
[9RTKSync](https://github.com/pathbit/9RTKSync/blob/main/docs/wiki/Remote-Access-es.md)
y [OmniRTKSync](https://github.com/pathbit/OmniRTKSync/blob/main/docs/wiki/Remote-Access-es.md).

### 5.4 Una clave rotada solo llega al proxy cuando vuelve a ejecutar el script

El proxy guarda su propia copia cifrada de la clave de cada gateway. Cambie la clave (a mano, o porque
`docker compose down -v` destruyó la base de datos del gateway y emitió una nueva) y el proxy seguirá
enviando la antigua: 9Router responde 401; OmniRoute, por el §5.2, puede que ni se queje. Ponga el valor
nuevo en `.env`, expórtelo y vuelva a ejecutar `register_gateways.py`: recrea la credencial. Luego
compruébelo con `/v1/models`.

### 5.5 Renombrar un modelo deja el antiguo registrado

El script encuentra un modelo por su nombre y usa ese nombre como `model_info.id`. Renombre un modelo en el
script y se añade el nuevo mientras el antiguo permanece. Borre el antiguo con `POST /model/delete` y
`{"id": "<old name>"}`.

### 5.6 `max_tokens` es un presupuesto que el razonamiento consume primero

Un modelo de razonamiento gasta el presupuesto de salida pensando antes de escribir nada. Con 40 tokens la
respuesta volvió **vacía**, lo que se lee exactamente como una integración rota y no lo es:

```
max_tokens=40   HTTP 200 finish=length  content=''
                reasoning_tokens=41
max_tokens=200  HTTP 200 finish=stop    content='PROOF-OMNIROUTE'
                reasoning_tokens=86  completion_tokens=96
```

Un `content` vacío junto con `finish_reason: length` significa que el presupuesto se agotó durante el
razonamiento. Suba `max_tokens`; el transporte nunca fue el problema.

### 5.7 En un clon limpio, todo `up` falla hasta que existe la red

La red es `external: true` en los tres stacks, así que `docker compose up` se detiene con
`network rtk-inference-net declared as external, but could not be found`. Ejecute antes
`make inference-network` (§3.1). Si renuncia al tramo de OmniRoute, puede quitar la declaración de
`litellmrtk-router`, y este fallo desaparece con ella.

### 5.8 Un modelo combo es una mala prueba

`auto/best-fast` de OmniRoute deja que el gateway elija la cuenta y el proveedor, lo que es correcto en
producción y equivocado en una prueba. Cuatro llamadas idénticas, mismo prompt, mismos parámetros:

```
1) served=inference-net/schematron-v2-turbo  finish=stop  content='{\n  "result": "PROOF-OMNIROUTE"\n}'
2) served=inference-net/schematron-v2-turbo  finish=stop  content='PROOF-OMNIROUTE'
3) served=inference-net/schematron-v2-turbo  finish=stop  content='PROOF-OMNIROUTE'
4) served=inference-net/schematron-v2-turbo  finish=stop  content='**Result:**  \nThe provided text contains no information that matches the re…'
```

El combo se resolvió cada vez a un modelo de **extracción**, y aun así solo dos de las cuatro respuestas
coincidieron exactamente: una llegó envuelta en JSON, otra fue un rechazo al estilo de extracción. Una
prueba que falla así no está midiendo la integración, está midiendo el sorteo, y produce falsos negativos
(transporte correcto, texto distinto) con la misma facilidad que falsos positivos. Registre un id concreto
para probar y use el combo para el tráfico real.
