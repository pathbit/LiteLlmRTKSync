# Licenciamiento y capacidad

[English](Licensing-And-Capacity.md) | [Português (Brasil)](Licensing-And-Capacity-pt-BR.md) | Español

"Somos doce desarrolladores, ¿cuántas licencias compro?" es la pregunta con la que
llega todo el mundo, y en este repositorio tiene **la forma equivocada**.

Los proyectos hermanos multiplexan suscripciones de consumo: para ellos una
licencia es una cuenta, con un titular, y el recuento es la respuesta. LiteLLM
multiplexa **claves virtuales emitidas sobre una credencial de API que ya es
suya**. Aquí nadie compra "una licencia más". Usted reparte un techo que ya compró
y sube de tier cuando aprieta. Lo que se dimensiona no es el número de personas:
son `rpm_limit`, `tpm_limit` y un presupuesto, dispuestos en una cadena que esta
herramienta existe para comprobar:

```
Σ (claves de un equipo)  ≤  techo del equipo  ≤  PLATFORM_*  ≤  el tier de API del proveedor
```

El eslabón de abajo es lo que [Coherencia de los límites](Rate-Limit-Coherence-es.md)
verifica e informa. El eslabón de arriba está **publicado**, así que, a diferencia
del camino de suscripción, este se resuelve en números reales. Esta página es cómo
pasar del número de personas a esos números, y volver al panel que le dice si
acertó.

---

## Qué está publicado y qué no

**Las suscripciones de consumo no publican capacidad absoluta.** Anthropic publica
una ventana y un multiplicador (*"Your session-based usage limit will reset every
five hours"*, *"Max 5x provides five times more usage per session than the Pro
plan"*) y nunca un número
`[FUENTE: https://support.claude.com/en/articles/11049741-what-is-the-max-plan — leído el 12/09/2026]`.
Su página de límites dice que el uso depende de *"the length and complexity of
your conversations, the features you use, which Claude model you're chatting with,
and the effort level you've selected"*
`[FUENTE: https://support.claude.com/en/articles/11647753-how-do-usage-and-length-limits-work — leído el 12/09/2026]`.
Por eso nadie puede escribir con honestidad una tabla del tipo "1 licencia = 4
desarrolladores", ni aquí ni en las wikis hermanas.

**El camino de API es la excepción, y es el camino de este proyecto**
`[FUENTE: https://platform.claude.com/docs/en/api/rate-limits — leído el 12/09/2026]`:

| Tier | RPM (Opus 5 / Sonnet 5) | ITPM | OTPM | Tope de gasto mensual |
| :--- | ---: | ---: | ---: | ---: |
| Start | 1.000 | 2.000.000 | 400.000 | US$ 500 |
| Build | 5.000 | 5.000.000 | 1.000.000 | US$ 1.000 |
| Scale | 10.000 | 10.000.000 | 2.000.000 | US$ 200.000 |

Dos salvedades de la misma página importan a un equipo que entra todo el mismo
día: las organizaciones nuevas pueden empezar en el **Evaluation tier, con límites
por debajo de los límites estándar** que se muestran ahí, y un aumento brusco del
uso activa **acceleration limits** (429). El tier elegido abajo es el de régimen,
no el del primer día.

**Esa tabla es de Anthropic, y LiteLLM es multiproveedor a propósito**: cada
entrada de `/model/info` lleva su propio `provider`
`[FUENTE: src/litellm_rtksync/models.py, RegisteredModelRecord.provider]`. Para cada otro proveedor de su
catálogo, la cima de la cadena es la página de límites de tasa publicada por *ese*
proveedor, que tiene que leer y citar con URL y fecha, como esta página cita la de
Anthropic. No suponga simetría entre proveedores; aquí solo se leyó la de
Anthropic.

## La regla que cambia la aritmética

Citado literalmente de la misma página: *"For most Claude models, only uncached
input tokens count toward your ITPM rate limits."* `input_tokens` cuenta,
`cache_creation_input_tokens` cuenta, `cache_read_input_tokens` **no**. En el
historial medido abajo, **el 98,2% de todos los tokens movidos son lecturas de
caché**, y la razón entre la mediana de la entrada total y la mediana de la
entrada que cuenta es **23,6×**, en este corpus, en este instante; la razón se
mueve con la carga de trabajo, así que mida la suya. Si dimensiona el camino de
este gateway sumando los tokens totales, comprará algo así como veinte veces el
tier que necesita.

La regla es de la página de límites de la **API**, que es exactamente donde está
LiteLLM, así que aquí la demanda se mide en entrada no cacheada. Los medidores de
suscripción de los gateways hermanos no prometen nada parecido, y por eso sus
páginas usan los tokens totales.

## La demanda, medida

`[FUENTE: tools/measure_agent_usage.py sobre ~/.claude/projects/**/*.jsonl, una
máquina, instantánea tomada el 2026-09-13T02:11:02Z]`

**Lea el bloque de abajo como una instantánea, no como una constante.** El corpus
es el historial de Claude Code de un solo operador, y crece con cada sesión:
volver a ejecutar el script en esta misma máquina da otros números; dio una
respuesta distinta en cada ejecución mientras se reescribía esta página. Así que
los números de aquí están fechados al segundo y atados a una máquina, y **el único
perfil que debe dimensionar su cadena es el que obtenga ejecutando el script
usted mismo**. Lo que se reproduce entre máquinas es el método; los valores nunca
lo iban a hacer.

Esta es la salida completa del script en ese instante: cada línea que imprime,
ninguna editada:

```
== full history (no session filter) ==
type=assistant lines with usage             : 36200
distinct message.id                         : 16698
inflation factor from counting lines        : 2.17x

== sample (sessions with >= 10 turns and >= 300s active) ==
sessions analyzed                           : 134
unique turns (dedup by message.id)          : 7441
T_in  input counted for ITPM     median     : 3745
T_in  input counted for ITPM     p90        : 7668
T_out output                     median     : 732
T_out output                     p90        : 1351
T_cache cache read               median     : 83413
T_tot total input (counted+cache) median    : 88353
T_tot total input (counted+cache) p90       : 205437
R_h   requests per active hour   median     : 213
R_h   requests per active hour   p90        : 342
cache read share of total                   : 98.2%
total input / counted input ratio           : 23.6x
peak concurrent sessions                    : 13
```

**Los dos encabezados son dos universos distintos, y mezclarlos es el error más
fácil de cometer aquí.** `full history` recorre cada línea del historial, sin
filtrar. `sample` conserva solo las sesiones con al menos 10 turnos y 300 segundos
activos, porque una sesión de tres mensajes no dice nada sobre el ritmo, y el
ritmo es lo que mide el resto del bloque. Por eso los 7.441 turnos de la muestra y
los 16.698 ids distintos del historial **no** son la misma magnitud: el filtro es
`MIN_TURNS_PER_SESSION` y `MIN_ACTIVE_SECONDS`, y el script lo imprime en el
encabezado.

Tres salvedades viajan con esos números, y ninguna es decoración:

1. **La deduplicación no es opcional.** Una respuesta de la API se escribe en
   varias líneas `type: "assistant"` (el texto más cada bloque de herramienta),
   repitiendo el mismo `message.id` y el mismo `usage`. Contar líneas infla todo en
   **2,17×**: `36.200 líneas frente a 16.698 ids distintos`, las tres líneas bajo
   `full history` de arriba, impresas por el mismo script en la misma ejecución.
   Cualquier cifra de consumo derivada del JSONL de Claude Code sin deduplicar por
   `message.id` está equivocada por un factor de dos.
2. **23,6× es la razón entre dos medianas**, no la mediana de las razones: un orden
   de magnitud, no contabilidad.
3. **La máquina medida ejecuta orquestación con subagentes.** Lea
   `R_h ≈ 213 req/h` como *una sesión de agente* (una petición cada ~17 s), no como
   *un desarrollador escribiendo*. El uso interactivo de la CLI sin subagentes mide
   menos. Ejecute el script en su máquina antes de fiarse de la tabla de abajo.

## Dimensionar la cadena — la tabla que sí se resuelve

`[FUENTE: tools/sizing.py, ejecutado el 13/09/2026, con el perfil medido de arriba
y la tabla publicada de tiers]`

`c` es el factor de concurrencia: la fracción del equipo que hace peticiones en el
mismo momento. **`c` y la holgura `F` se eligen, no se miden.** Los 0,4 / 0,6 / 1,0
y el 30% de abajo se eligieron, y varían entre las filas a propósito, para mostrar
cuánto mueven la respuesta; `tools/sizing.py` es el lugar donde esos dos números
se *escogieron*, así que citarlo como su fuente sería circular. Mida su propio `c`
en el registro de gasto, como describe la sección del panel más abajo, y
sustitúyalos. La aritmética es por minuto, porque un techo por minuto salta antes
que uno por ventana:

```
RPM_requerido  = N × c × R_h / 60 × (1 + F)
ITPM_requerido = RPM_requerido × T_in        (entrada no cacheada — vea la regla de arriba)
OTPM_requerido = RPM_requerido × T_out
```

**Perfil mediano** (`R_h`=213, `T_in`=3.745, `T_out`=732), holgura `F` = 30%:

| devs | c | sesiones | RPM | ITPM | OTPM | tier mínimo |
| ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| 3 | 0,4 | 1,2 | 6 | 20.740 | 4.054 | Start |
| 3 | 0,6 | 1,8 | 8 | 31.110 | 6.081 | Start |
| 3 | 1,0 | 3,0 | 14 | 51.850 | 10.135 | Start |
| 12 | 0,4 | 4,8 | 22 | 82.959 | 16.215 | Start |
| 12 | 0,6 | 7,2 | 33 | 124.439 | 24.323 | Start |
| 12 | 1,0 | 12,0 | 55 | 207.398 | 40.538 | Start |
| 40 | 0,4 | 16,0 | 74 | 276.531 | 54.051 | Start |
| 40 | 0,6 | 24,0 | 111 | 414.796 | 81.076 | Start |
| 40 | 1,0 | 40,0 | 185 | 691.327 | 135.127 | Start |

**Perfil p90** (`R_h`=342, `T_in`=7.668, `T_out`=1.351), misma holgura:

| devs | c | sesiones | RPM | ITPM | OTPM | tier mínimo |
| ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| 3 | 0,4 | 1,2 | 9 | 68.184 | 12.013 | Start |
| 3 | 0,6 | 1,8 | 13 | 102.276 | 18.020 | Start |
| 3 | 1,0 | 3,0 | 22 | 170.460 | 30.033 | Start |
| 12 | 0,4 | 4,8 | 36 | 272.735 | 48.052 | Start |
| 12 | 0,6 | 7,2 | 53 | 409.103 | 72.079 | Start |
| 12 | 1,0 | 12,0 | 89 | 681.839 | 120.131 | Start |
| 40 | 0,4 | 16,0 | 119 | 909.118 | 160.175 | Start |
| 40 | 0,6 | 24,0 | 178 | 1.363.677 | 240.262 | Start |
| 40 | 1,0 | 40,0 | 296 | 2.272.795 | 400.436 | **Build** |

Las dos tablas son la salida completa del script: nueve filas por perfil, nada
recortado.

Tres cosas que leer en ellas:

- **Cuarenta desarrolladores con el perfil mediano todavía caben en Start.** Solo
  el extremo (cuarenta, todos concurrentes, con el perfil p90) pide Build, y lo que
  lo empuja ahí es el **ITPM** (2,27 M frente a 2,00 M), con el **OTPM** cruzando
  por un pelo justo detrás (400.436 frente a 400.000). El RPM no se acerca: 296
  frente a 1.000.
- **El techo de ráfaga rara vez es lo que duele.** Con `c` = 0,6 en el perfil
  mediano, los 1.000 RPM de Start cubren 120× la demanda de tres desarrolladores,
  30× la de doce y 9× la de cuarenta.
- **`c` y `N` entran en la fórmula del mismo modo**: `U_sim` es su producto, así que
  duplicar cualquiera duplica la demanda. Lo que hace que valga la pena medir `c` no
  es una palanca extra en la aritmética; es que usted ya sabe `N` con exactitud y
  está adivinando `c`. Cuarenta desarrolladores con `c` = 0,4 y doce con `c` = 1,0
  caen en el mismo tier, lo que es un hecho sobre la suposición, no sobre la
  fórmula.

## De la tabla a `PLATFORM_*`

Este es el objetivo de la página. El tier que eligió es la cima de la cadena, y
LiteLLM no tiene un campo para él, así que viene del entorno
`[FUENTE: src/litellm_rtksync/config.py, Settings.from_env]`:

```bash
PLATFORM_RPM_LIMIT=1000
PLATFORM_TPM_LIMIT=2000000
PLATFORM_MAX_BUDGET=500
```

**Pero compruebe la unidad antes de copiar el número.** El ITPM del proveedor
cuenta *entrada* no cacheada; el `tpm_limit` de LiteLLM cuenta otra cosa, y cuál
depende del proxy que ejecute. Verificado leyendo el upstream de LiteLLM
incorporado en `tmp/litellm`, commit `2618071`, que declara la versión **1.102.0**
en `pyproject.toml:3`, leído el 12/09/2026. Los números de línea de abajo son de
ese árbol, y se resuelven en el upstream en
`https://github.com/BerriAI/litellm/blob/2618071/`:

- El limitador por defecto es **v3**: el registro de hooks asocia
  `parallel_request_limiter` al manejador v3
  `[FUENTE: litellm/proxy/hooks/__init__.py:21]`. Su tipo de límite es por defecto
  `total` `[FUENTE: litellm/proxy/hooks/parallel_request_limiter_v3.py:4002]`, y
  para `input` y `total` **resta los tokens cacheados** (*"providers like AWS
  Bedrock don't count cached tokens toward rate limits"*)
  `[FUENTE: mismo archivo, líneas 3715-3761]`. Así que `tpm_limit` ≈ entrada no
  cacheada **más salida**: en el perfil medido son 4.477 tokens por petición frente
  a los 3.745 que cuenta el ITPM del proveedor, y poner el ITPM del tier en
  `PLATFORM_TPM_LIMIT` es conservador en un **20%** aproximadamente;
  `tools/sizing.py` imprime esa comparación para los dos perfiles. Está bien.
- El limitador **antiguo** cuenta `usage.total_tokens` entero, lecturas de caché
  incluidas `[FUENTE: litellm/proxy/hooks/parallel_request_limiter.py:37-41]`. Solo
  vuelve cuando `LEGACY_MULTI_INSTANCE_RATE_LIMITING` es verdadera
  `[FUENTE: litellm/proxy/hooks/__init__.py:31]`. En ese camino `tpm_limit` e ITPM
  difieren en los **23,6×** completos de la razón de caché, y un
  `PLATFORM_TPM_LIMIT` copiado directamente del tier lo estrangula en torno al 4%
  de lo que pagó.

Compruebe cuál ejecuta su proxy antes de copiar el número: su versión de LiteLLM y
esa opción, en su propio despliegue.

Después reparta hacia abajo (techos de equipo bajo la plataforma, techos de clave
bajo su equipo) y use `--status` como control:

```bash
litellmrtksync --status --url http://127.0.0.1:8083
```

**Declarar `PLATFORM_*` por encima de su tier es escribir ficción en el entorno**:
el mismo fallo que este proyecto existe para detectar, un nivel más arriba. Una
clave que declara 600 bajo un equipo con techo de 60 recibe 60; una plataforma que
declara 5.000 RPM sobre un tier Start recibe 1.000, y en los dos casos el registro
dice otra cosa y nada se queja. Los cuatro campos que se comparan están en
`CAP_FIELDS` `[FUENTE: src/litellm_rtksync/gateway.py]`.

Dejar `PLATFORM_*` vacío es una **elección, no un error**: `--status` lista una
clave sin nada encima como `[UNCAPPED  ]` y sigue comparando clave contra equipo.
Pero un nivel de plataforma vacío significa que el dimensionamiento de arriba nunca
quedó escrito en ningún sitio que la herramienta pueda comprobar. La referencia
completa de variables está en [Configuración](Configuration-es.md).

## Lo que este sincronizador le muestra sobre ello

Las preguntas de capacidad tienen una pantalla concreta: la tabla de **claves
virtuales** del [Panel](Dashboard-es.md) y el modal de detalle detrás del botón
`(i)` de cada fila. Campo a campo, con los nombres como los escribe el código:

| Pregunta | Campo | Dónde se lee | Etiqueta en el panel |
| :--- | :--- | :--- | :--- |
| ¿Qué prometió esta clave por minuto? | `rpmLimit`, `tpmLimit` | `VirtualKeyRecord.to_dict` | *Límite RPM*, *Límite TPM* (`locales/es.json`) |
| ¿Cuál es su techo en dinero? | `maxBudget` | `VirtualKeyRecord.max_budget` | *Tope de presupuesto* (`locales/es.json`) |
| ¿Cuánto ha gastado? | `spend` | `VirtualKeyRecord.spend` | *Gasto* (`locales/es.json`) |
| ¿Llegó al techo? | `healthStatus` = `over_budget` | `VirtualKeyRecord.health` | *Presupuesto agotado* (`locales/es.json`) |
| ¿Cuántas claves llegaron? | `summarize` | `models.py` | contador de la cabecera, `/api/status` |
| ¿Es coherente la cadena declarada? | `capValue`, `capLevel`, `severity` | `evaluate` (`gateway.py`) | *Incoherencias de límite* |

Cuatro lecturas fáciles de equivocar:

**`over_budget` es la señal de saturación, y es un hecho, no una previsión.** Se
activa cuando `spend >= max_budget`
`[FUENTE: src/litellm_rtksync/models.py, VirtualKeyRecord.budget_exhausted]`,
constante `HEALTH_OVER_BUDGET` `[FUENTE: src/litellm_rtksync/models.py]`, insignia
generada a partir de `HEALTH_PRESENTATION` en `render.py`. Una clave que llega ahí
cada periodo de presupuesto está subdimensionada; una clave que nunca se acerca es
holgura que puede dar a otra persona. Ese recuento, por clave y por periodo, es la
única evidencia que cierra el círculo; lo demás es proyección.

**Un presupuesto ausente se lee *no declarado*, nunca "ilimitado".** Un valor
ausente es un dato que falta, no una promesa. Un presupuesto de `0` es otra cosa:
un límite de cero, como explica *Cero es un límite de cero* en
[Coherencia de los límites](Rate-Limit-Coherence-es.md).

**`SEVERITY_UNCAPPED` dice que *esta clave* no tiene nada por encima; léalo con
precisión.** El nivel de techo de una clave es su equipo cuando tiene uno, y el
valor de la plataforma solo cuando no lo tiene
`[FUENTE: src/litellm_rtksync/gateway.py, evaluate]`; el hallazgo se activa cuando
ese nivel no declara nada para el campo
`[FUENTE: src/litellm_rtksync/gateway.py, evaluate]`. Una clave dentro de un equipo
con techo **no** lo genera, por vacío que esté `PLATFORM_*`. El coste real de un
nivel de plataforma vacío es más silencioso, y está en el segundo bucle: un equipo
solo se compara con la plataforma cuando existen **los dos** valores; en caso
contrario se omite el campo `[FUENTE: src/litellm_rtksync/gateway.py, evaluate]`.
Con `PLATFORM_*` sin definir, un equipo que declare 5.000 RPM en un tier Start
nunca llega a examinarse. Dimensionar un tier y no escribirlo en el entorno no solo
omite una advertencia: desactiva la comprobación que lo habría detectado.

**Y la frontera: el panel muestra los techos declarados y el gasto acumulado; no
muestra `R_h` ni `T_in`.** El cliente lee `/key/list`, `/team/list`, `/model/info`,
`/health`, `/router/settings` y `/health/liveliness`, y nada más
`[FUENTE: src/litellm_rtksync/gateway.py, GatewayClient]`; vea
[Arquitectura](Architecture-es.md) para saber por qué la API de administración es la
única superficie que toca. Para el ritmo por hora y los tokens por petición,
consulte el registro de gasto del propio LiteLLM agrupado por hora (cada entrada ya
lleva clave, modelo y tokens) o ejecute `tools/measure_agent_usage.py` sobre el
historial de su agente. Del mismo registro sale `c`, la única entrada de arriba que
se elige en vez de medirse: cuente **las claves distintas activas en un minuto,
divididas por `N`**, a lo largo de una semana laboral. Sustituir esa suposición por
una medición es lo más valioso que puede hacer con la tabla de arriba, porque `N` ya
lo sabe con exactitud. Es una frontera de la herramienta, no un hueco: valida lo que
se declaró, y declarar es lo que se hace después de medir.

## Dos relojes, y solo uno escala con el número de personas

| | Vigencia de la clave | Capacidad |
| :--- | :--- | :--- |
| Campo | `expiresAt`, `remainingSeconds` (`VirtualKeyRecord`) | `max_budget`, `rpm_limit`, `tpm_limit` |
| Estado | `expiring_soon`, `expired` (`models.py`) | `over_budget` (`models.py`) |
| Síntoma | la petición se rechaza como no autenticada | 429, o gasto congelado en el techo |
| Solución | volver a emitir la clave | esperar el periodo del presupuesto, o subir el techo |
| ¿Escala con el tamaño del equipo? | **No** | **Sí** |

Una clave que vence a las 2 de la madrugada no es un problema de capacidad, y
comprar tier no lo arregla. Las dos cosas viven en el mismo modal, que es
precisamente la razón por la que se confunden.

## La restricción que no debe quedar enterrada

Todo lo anterior dimensiona **capacidad técnica**. No autoriza a compartir una
suscripción, y el texto del proveedor es explícito
`[FUENTE: https://code.claude.com/docs/en/legal-and-compliance — leído el 12/09/2026]`:
*"OAuth authentication is intended exclusively for purchasers of Claude Free, Pro,
Max, Team, and Enterprise subscription plans…"* y *"Customers may not pay for,
resell, or intermediate Claude usage on their end users' behalf. Each end user
must authenticate with their own Anthropic API key, Claude subscription plan
credentials, or 3P inference provider credential."*

Para el camino de suscripción esto cierra la cuestión sin medir nada: **doce
desarrolladores, doce suscripciones**, cada una comprada y autenticada por su
titular. Es la respuesta de los gateways hermanos, y sus páginas la recogen.

**Este gateway es el camino que ese mismo texto permite explícitamente**: *"This
does not restrict how customers provision and manage their own API keys … for use
by the customer's own authorized users."* Una clave de API de la organización,
facturada a la organización, repartida en claves virtuales por equipo y por
desarrollador, es exactamente la disposición descrita, y la cadena de arriba es como
se mantiene honesto el reparto.

Una línea sobre la salida de red, porque es la forma de los hermanos y no la de
este: lo que llama la atención son muchas cuentas saliendo por una sola dirección.
Aquí la disposición es una sola clave de la organización, y en LiteLLM v1.115.0 el
proxy venía del entorno del contenedor y regía para toda la instancia: con las dos
variables de proxy definidas, toda petición a un proveedor lo usó salvo las
dirigidas a los hosts nombrados en `NO_PROXY`, y ninguno de los cinco ajustes por
modelo que se probaron lo cambió.
[Probar por dónde sale realmente el tráfico](Egress-Testing-es.md) es como se
comprueba.

## Reproducirlo todo

```bash
python3 tools/measure_agent_usage.py    # su perfil de demanda
python3 tools/sizing.py                 # las tablas de arriba, con sus constantes
```

`tools/sizing.py` separa sus entradas por procedencia, y esa separación es lo que
importa: `PROFILES` es **medido** (una instantánea copiada de la ejecución de
arriba, sellada en `PROFILE_SOURCE`), `API_TIERS` es **publicado**, y `TEAM_SIZES`,
`CONCURRENCY` y `SLACK` son **elegidos**: los mandos. Sustituya el perfil por su
propia salida y las tablas se recalculan.

Los dos scripts están versionados a propósito: un número sin un script que lo
reproduzca se convierte, con el tiempo suficiente, en un número inventado. Note lo
que eso compra y lo que no: hace reproducible el **método**, no los valores. El
perfil de demanda es una instantánea de un corpus que crece y nunca volverá igual,
por eso está fechado al segundo arriba en lugar de presentarse como una constante.
La tabla publicada de tiers y la aritmética del dimensionamiento, en cambio, se
reproducen exactamente.

`tools/measure_agent_usage.py` lee **solo** los campos numéricos de `usage`,
`message.id` y `timestamp`. No se lee, agrega ni imprime ningún contenido de las
conversaciones.

Y para inspeccionar qué se inyectó realmente en el servicio, ejecute siempre
`docker compose config` con `--no-interpolate`; sin él, el comando imprime
`LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY`, `DASHBOARD_PASSWORD` y `LITELLM_UI_PASSWORD` en su
terminal:

```bash
docker compose -f docker-compose.example.yml config --no-interpolate
```
