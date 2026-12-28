# Banco de pruebas

[English](Test-Bench.md) | [Português (Brasil)](Test-Bench-pt-BR.md) | Español

Un proxy LiteLLM recién creado no tiene nada que merezca la pena mirar. Ninguna clave tiene vencimiento,
ningún modelo lleva una credencial legible, ningún equipo está por encima de un techo. Abra el panel contra
él y cada celda interesante es honesta y está vacía:

```
Remaining    Expiry unknown
Credential   Not exposed by the gateway
Status       Not checked
```

Nada de eso es un defecto del panel. Es la ausencia de datos al otro lado, y hace imposible ejercitar el
sincronizador, porque no hay nada que pueda encontrar.

`tools/seed_test_bench.py` crea el otro lado.

## Qué construye

| Objeto | Nombre | Por qué existe |
| :--- | :--- | :--- |
| Equipo | `bench-team-strict` | rpm 60 / tpm 20.000 / presupuesto 5 — queda por debajo del techo de la plataforma |
| Equipo | `bench-team-relaxed` | rpm 300 / tpm 400.000 / presupuesto 250 — **por encima** de él, en los tres campos |
| Clave | `bench-key-active` | 30 días de vigencia → `Activo` |
| Clave | `bench-key-renewing` | 14 minutos frente a un margen de 15 minutos → `Por expirar` |
| Clave | `bench-key-expired` | un segundo de vigencia → `Expirado`, y sigue registrada |
| Clave | `bench-key-incoherent` | rpm 600 dentro de un equipo con techo de 60 → un hallazgo de límite |
| Clave | `bench-key-blocked` | creada bloqueada → `Bloqueada` |
| Credencial | `bench-cred-<provider>` | credencial con nombre, valor leído del entorno |
| Modelo | `bench-<provider>-<model>` | proveedor real, ligado a la credencial con nombre |

Cada objeto lleva el prefijo `bench-`. Ese prefijo es el contrato con `--cleanup`: borra los objetos
`bench-`, y los `bancada-` de la versión 1.1.0 y anteriores, y nada más.

## Cómo ejecutarlo

```bash
docker compose -f docker-compose.example.yml --env-file .env up -d
python3 tools/seed_test_bench.py
docker compose -f docker-compose.example.yml --env-file .env restart litellmrtk-sync
```

El reinicio no es decoración. La tabla de claves virtuales se lee en vivo en cada carga de la página, pero
la de modelos viene del último ciclo completado; sin un ciclo nuevo, los modelos conservan el veredicto que
tenían antes de que existiera el banco.

| Opción | Efecto |
| :--- | :--- |
| *(ninguna)* | crea lo que falte; ejecutarlo dos veces no crea nada la segunda |
| `--check` | imprime el estado actual y no escribe nada |
| `--cleanup` | borra los objetos del banco (prefijos `bench-` y `bancada-`), y solo esos |
| `--retire-demo` | elimina además los objetos de demostración hechos a mano que el banco sustituye, nombrados uno a uno |
| `--env-reference` | guarda la credencial como `os.environ/NAME`; vea la limitación de abajo |
| `--url` | la dirección del proxy, cuando no es `http://127.0.0.1:8083` |

## De dónde salen los secretos

El script no guarda ninguno. Lee `GROQ_API_KEY`, `MISTRAL_API_KEY` y `GEMINI_API_KEY` del entorno y, si
no, del `.env` del repositorio, que está en el gitignore. Un proveedor cuya variable está vacía se omite con
un aviso: sin modelo, sin credencial, sin fallo.

Los composes no se las pasan al contenedor del **proxy**. Para que un modelo apunte a `os.environ/NAME` en
lugar de guardar el secreto en la base de datos del proxy, añada `- NAME` al `environment` del servicio del
proxy.

## Dos limitaciones con las que se encontrará, y qué dice la pantalla sobre ellas

### El gateway elimina la clave de API del modelo — no la enmascara

`GET /model/info` ejecuta `remove_sensitive_info_from_deployment`, que hace
`litellm_params.pop("api_key", None)` antes de cualquier enmascaramiento. El campo no llega censurado; no
llega en absoluto. Ni el secreto ni una referencia `os.environ/NAME` sobreviven al viaje.

Dos consecuencias:

* un modelo con una clave en línea perfectamente válida se lee, desde la API, exactamente igual que un
  modelo sin ninguna credencial. El panel dice **"No expuesta por la pasarela"**, la afirmación honesta de
  lo que pasó;
* la credencial no se puede validar a partir del registro, porque el registro no tiene credencial. El
  veredicto viene de `GET /health` en el propio proxy, que hace una llamada real a cada proveedor con la
  clave que de verdad tiene. `Aceptada`, `Rechazada`, `Límite de tasa` e `Inaccesible` en la tabla de
  modelos son esa respuesta, traducida. Depende de `CREDENTIAL_CHECK_ENABLED`, y cuesta una llamada real al
  proveedor por modelo y por ciclo.

Una **credencial con nombre** es la única procedencia que sobrevive, porque `litellm_credential_name` está
en la lista de excepciones del enmascarador. Por eso el banco liga cada modelo a una.

### Una credencial con nombre no resuelve `os.environ/`

`CredentialAccessor.get_credential_values` devuelve el valor guardado tal cual; nunca pasa por
`get_secret`. Escriba `os.environ/GROQ_API_KEY` en una credencial con nombre y el proveedor recibe esa
cadena literal y responde `Invalid API Key`. La referencia *sí* se resuelve cuando está en
`litellm_params.api_key` del modelo, pero entonces `/model/info` elimina el campo, y la procedencia
desaparece otra vez de la pantalla.

Así que los dos objetivos se excluyen mutuamente en LiteLLM 1.100.1:

| Camino | Funciona en ejecución | Visible en el panel |
| :--- | :--- | :--- |
| `litellm_params.api_key = os.environ/NAME` | sí | no — se elimina el campo |
| Credencial con nombre que guarda el valor | sí | sí — `Credencial con nombre` |
| Credencial con nombre que guarda `os.environ/NAME` | **no** | sí |

El banco usa la fila del medio por defecto. `--env-reference` usa la de abajo, y existe para el día en que el
upstream lo arregle.

## Estados transitorios

`bench-key-renewing` nace un minuto dentro de la ventana de renovación actual, así que se lee `Por expirar`
hasta que la ventana se cierra y `Expirado` después. De eso se trata: el estado es real, no simulado.
También es la única celda del banco que se deteriora sola, así que es el único objeto que el script vuelve a
evaluar en lugar de omitirlo por alias:

```bash
python3 tools/seed_test_bench.py      # rearma la clave si salió de la ventana de renovación
```

La clave lleva `"ephemeral": True` en su diseño. En cada ejecución el script lee el `expires` en vivo y la
rearma (la borra y la vuelve a crear) siempre que el tiempo restante se haya agotado o sea mayor que
`REFRESH_MARGIN`. Su `duration` se deriva de ese mismo margen (`margin - 60s`, con un mínimo de 60s), nunca
se escribe a mano: un `14m` fijo quedaría *fuera* de un margen de, digamos, 600s, y la clave se rearmaría en
cada ejecución: se pierde la idempotencia, y la pantalla mostraría `Activo` donde el objetivo era
`Por expirar`. El margen se lee en el momento de la llamada, no al importar, así que un valor que solo está
en el `.env` se respeta en lugar de sustituirse en silencio por el valor por defecto de 900s.

Todos los demás objetos se omiten mientras exista su alias, así que una segunda ejecución sigue sin escribir
nada:

```
= team 'bench-team-strict' already exists
= key 'bench-key-active' already exists
```

Sin esto, la idempotencia por alias omitiría la clave expirada para siempre y la pantalla perdería el estado
`Por expirar` de forma permanente, el único estado que el margen de renovación existe para mostrar.

## Ejercitar el detector de límites

La comparación entre equipo y plataforma se omite por completo mientras los techos de la plataforma estén
vacíos. Defínalos en el `.env` y recree el sincronizador:

```
PLATFORM_RPM_LIMIT=120
PLATFORM_TPM_LIMIT=200000
PLATFORM_MAX_BUDGET=100
```

`bench-team-relaxed` supera entonces los tres, y `bench-key-incoherent` supera a su propio equipo en dos más:
cinco hallazgos donde un proxy vacío no produce ninguno. Vea
[Coherencia de los límites](Rate-Limit-Coherence-es.md) para la regla en sí.

## Verificar en la pantalla, no en la API

Que una API devuelva `200` no demuestra nada sobre el panel. Lea la página: las etiquetas de abajo son las
inglesas, con las que empieza una instalación nueva. Una actualizada puede estar en portugués: elija primero
inglés en el selector de banderas:

```bash
curl -s -u "admin:$DASHBOARD_PASSWORD" http://127.0.0.1:9093/ > /tmp/dashboard.html
grep -o "Expiry unknown" /tmp/dashboard.html | wc -l
grep -o "Not exposed by the gateway" /tmp/dashboard.html | wc -l
grep -o "Not checked" /tmp/dashboard.html | wc -l
```

Cuente apariciones, no líneas: varias celdas comparten una línea en el HTML generado, y `grep -c` oculta la
diferencia.
