# Panel

[English](Dashboard.md) | [Português (Brasil)](Dashboard-pt-BR.md) | Español

Una sola página generada en el servidor. El HTML se arma en el servidor con los datos ya incluidos: **el
navegador nunca consulta el proxy**, y ningún endpoint sirve el estado de LiteLLM a una petición no
autenticada. Funciona con JavaScript desactivado; jQuery está para comodidad, no para la corrección.

Disponible en `http://localhost:9093` cuando `ENABLE_WEB_DASHBOARD=1` (puerto `9090` dentro del contenedor,
publicado en `9093` para que los tres paneles RTKSync puedan ejecutarse a la vez).

---

## Qué muestra la página

**Métricas operativas.** Cuatro contadores: claves virtuales, equipos, claves por vencer o vencidas e
incoherencias de límite. Un contador que el último ciclo no pudo leer aparece como un guion, nunca como
cero: tras un ciclo fallido, las claves virtuales y los equipos muestran lo que el panel puede leer ahora.
Una tabla cuya lista el proxy no entregó lo dice, en lugar de decir que no hay nada registrado.

**Claves virtuales.** Cada clave con su cuenta atrás de vencimiento. Una clave cuyo vencimiento ya pasó se
separa de una que solo está dentro del margen: requieren acciones distintas. Una clave **sin vencimiento
declarado** se informa como *no declarada*, nunca como "ilimitada": un valor ausente es un dato que falta,
no una promesa de eternidad. Una clave cuyo límite es cero aparece como bloqueada o sobre presupuesto, no
como activa.

**Identificación sin exposición.** Una clave con alias se muestra por su alias. Una clave sin alias solo
tiene su token como identificador, y el token se muestra **enmascarado hasta los últimos seis caracteres**.
Una clave es una credencial; imprimirla entera para que una tabla se lea bien cambiaría un problema por
otro peor.

**Modelos.** Lo que está registrado y si cada uno lleva una credencial: *si*, nunca cuál. La celda de
procedencia dice `Credencial con nombre` cuando el modelo está ligado a una, y
**`No expuesta por la pasarela`** en caso contrario: el `GET /model/info` del gateway ejecuta `pop("api_key", None)` antes de
responder, así que un modelo con una clave en línea perfectamente válida llega aquí indistinguible de uno
sin ninguna credencial. Llamarlo "ninguna declarada" enviaría al operador a buscar una configuración que ya
está puesta.

**El veredicto de la credencial viene del proxy.** Como el registro nunca trae la clave, la columna de estado
consulta `GET /health` en el propio proxy, que hace una llamada real a cada proveedor con la clave que de
verdad tiene, y traduce la respuesta a `Aceptada`, `Rechazada`, `Límite de tasa` o `Inaccesible`. Un modelo
que el gateway no juzgó sigue `Sin verificar`, porque inventar un veredicto es peor que admitir el vacío.
Todo ese camino depende de `CREDENTIAL_CHECK_ENABLED` y cuesta una llamada real al proveedor por modelo y
por ciclo. Para verlo con datos reales, vea el [Banco de pruebas](Test-Bench-es.md).

OpenCode Go responde a la comprobación de salud con `400 MissingSessionID`, así que sus claves aparecen como
no juzgadas. Añada `extra_headers: {"x-opencode-session": "<any fixed value>"}` a los `litellm_params` del
despliegue para obtener un veredicto.

**La columna de equipo lleva el alias, no el id en bruto.** `/key/list` devuelve `team_alias` nulo en todas
las claves, así que el nombre se cruza desde `/team/list` al generar la página. El id queda en el `title` de
la celda, y un equipo que el proxy no listó muestra el id.

**Un botón de detalle por fila.** Cada línea de las dos tablas termina en una columna estrecha `(i)` que abre
un modal con el detalle completo: para una clave virtual, su equipo, el instante de vencimiento,
`rpm_limit`, `tpm_limit`, el tope de presupuesto y los modelos a los que puede llamar; para un modelo, su
proveedor, su base de la API y de dónde viene su credencial. Es el mismo patrón que en los hermanos, por la
misma razón: un límite o una dirección apretados en una celda empujaban las columnas legibles fuera de la
pantalla. Lo que falta se lee *No declarado*, nunca "ilimitado", y la clave en sí nunca aparece.

**Coherencia de los límites.** La pantalla cuenta las incoherencias de límite y las lista en los **Logs** del
programador; `--status` imprime cada una con el campo, los dos valores y la consecuencia. Vea
[Coherencia de los límites](Rate-Limit-Coherence-es.md).

**Vida del proxy.** Una tarjeta contra `/health/liveliness`, para que "el panel está en pie" y "el proxy está
en pie" no se confundan nunca. También dice DESCONECTADO mientras la lectura más reciente de `/key/list` o
`/team/list` se rechaza, como se describe en `/healthz` en
[Solución de problemas](Troubleshooting-es.md).

**Programador de inspección.** Muestra la próxima ejecución, cuántos hallazgos se han acumulado y el
resultado del último ciclo. El botón **Logs** abre el historial: una entrada por ciclo, cada una con las
acciones que produjo ese ciclo, como un límite por encima de su techo, una clave de proveedor rechazada o
una ruta que no se pudo leer. Sin él, un contador en cero no se distingue de un ciclo que falló.
`CRON_ENABLED=0` detiene el bucle automático; el botón **Ejecutar ahora** y el historial siguen funcionando.

**Un solo disparo de ciclo.** El botón **Sincronizar ahora** de la cabecera y el **Ejecutar ahora** de la
tarjeta del programador envían la misma ruta, `/actions/cron`.

---

## Rutas

| Ruta | Método | Propósito |
| :--- | :--- | :--- |
| `/healthz` | GET | Sondeo de salud sin autenticación. `200 OK`, o `503 LITELLM_UNREACHABLE` cuando el proxy no responde o no se puede leer su API de administración |
| `/` | GET | El panel |
| `/api/status` | GET | Contadores y el resumen de claves en JSON, incluido el booleano `gatewayReachable`. Vea [JSON de estado](#json-de-estado) |
| `/api/cron-status` | GET | Estado del programador e historial de ejecuciones en JSON |
| `/actions/refresh` | POST | Recargar la página desde el último estado conocido |
| `/actions/cron` | POST | Ejecutar un ciclo ahora, a través del programador: el botón principal de la cabecera |
| `/actions/test-gateway` | POST | Sondear ahora mismo si el proxy está vivo |
| `/actions/language` | POST | Guardar el idioma de la interfaz |
| `/actions/credentials` | POST | Cambiar la contraseña del panel |
| `/credentials-updated` | GET | Página de confirmación tras cambiar la contraseña |

Solo están abiertos `/healthz`, la página de inicio de sesión, la confirmación de cambio de contraseña de
abajo, `robots.txt`, el favicon y el viaje de ida y vuelta del inicio de sesión único; todo lo demás
necesita sesión o Basic Auth. `/healthz` está abierto porque es lo que llama el `HEALTHCHECK` del contenedor,
y no revela nada más allá de si el proxy se puede leer.

`/credentials-updated` se sirve **antes** de la comprobación de autenticación a propósito: el cambio de
contraseña acaba de terminar todas las sesiones, y exigir una ahí enviaría al operador a la pantalla de
inicio de sesión sin decirle que el cambio funcionó.

### JSON de estado

`GET /api/status` responde con el último ciclo:

| Campo | Tipo | Significado |
| :--- | :--- | :--- |
| `lastCycleFailed` | booleano | El último ciclo no pudo leer todo lo que debía |
| `timestamp` | cadena o `null` | Cuándo se ejecutó ese ciclo, `null` antes del primero |
| `keys`, `teams`, `models`, `expiring`, `invalidCredentials`, `limitFindings` | entero o `null` | Los contadores de ese ciclo; `null` para lo que no pudo leer (`invalidCredentials` también cuando el `/health` del proxy no dio veredicto), y todos ellos antes del primer ciclo |
| `summary` | objeto | Claves por estado; vacío cuando no se leyeron las claves |

`null` significa desconocido, no cero: un monitor que sume estos valores tiene que distinguirlos.

---

## Idioma

Las instalaciones nuevas empiezan en inglés, con portugués y español en el selector de banderas; una
instalación actualizada desde la 1.1.0 en la que nadie había elegido idioma se queda en portugués. La
elección se guarda en el servidor, en la base de datos de preferencias del propio panel, así que sobrevive a
un cambio de navegador y a un borrado de caché.

Lo que escribe un ciclo también lo sigue: la tarjeta de desconexión, el registro del ciclo, las
incoherencias de límite y el veredicto de cada modelo. El archivo de registro, `--status` y las rutas JSON se
quedan en inglés, y lo que un proveedor o el proxy respondió se cita tal como llegó.

Los iconos de banderas vienen de `flag-icons` en jsDelivr; la Content-Security-Policy permite ese host para
imágenes precisamente para que las banderas se muestren.

---

## Seguridad de la propia página

- **Cabeceras de seguridad en cada respuesta**, incluido el `401` que reciben los scripts, con una
  **Content-Security-Policy** entre ellas.
- **El `POST` de otro origen se rechaza**: vea
  [Autenticación](Authentication-es.md#peticiones-de-otro-origen).
- **Ninguna credencial llega nunca a un cuerpo de respuesta, una línea de registro o un banner**: ni la
  master key, ni una clave virtual, ni la contraseña del panel.

---

## Cambiar la contraseña

El formulario guarda la nueva contraseña en el almacenamiento propio del panel, dentro del directorio de
datos. Pide la actual, salvo en una sesión abierta con la credencial de recuperación.

Si `DASHBOARD_PASSWORD` está definida en el entorno, el entorno es la fuente de verdad y el panel
**rechaza** el cambio con un aviso explícito: *Las credenciales de este panel se gestionan fuera de él.
Cámbielas donde se configura el servicio y reinícielo.* Aceptarlo sería peor: el cambio parecería
funcionar y se perdería en la siguiente recreación.

Vea [Autenticación](Authentication-es.md).

---

## Llegar a la interfaz de administración del propio gateway

El proxy LiteLLM trae su propia interfaz de administración, y **no** es el panel de este sincronizador. Son
dos productos distintos en dos direcciones distintas; confundirlos cuesta una tarde. En el compose de
ejemplo comparten el usuario, cada uno con su propia contraseña:

| | Dirección | Credencial |
| :--- | :--- | :--- |
| Panel de este sincronizador | `http://127.0.0.1:9093/` | `DASHBOARD_USER` / `DASHBOARD_PASSWORD` |
| Interfaz de administración de LiteLLM | `http://127.0.0.1:8083/ui/login/` | `DASHBOARD_USER` / `LITELLM_UI_PASSWORD`, que el compose de ejemplo entrega al proxy como `UI_USERNAME` / `UI_PASSWORD` |

Medido en LiteLLM 1.115.0: con esas dos variables definidas, el inicio de sesión rechazó la
`LITELLM_MASTER_KEY` y aceptó solo ese par; con ambas sin definir aceptó `admin` con la master key como
contraseña. En cualquiera de los casos el inicio de sesión entrega al navegador una clave con el rol
`proxy_admin`, así que esta contraseña administra todo el proxy: vea [Acceso remoto](Remote-Access-es.md).

**Use `/ui/login/`, con la barra final.** En LiteLLM 1.115.0 el antiguo `/sso/key/generate` ya no muestra un
formulario: respondió `303` hacia `/ui/login`, y `/ui/login` sin la barra respondió `307` hacia la dirección
de arriba.

**Una trampa que conviene conocer:** la interfaz de administración guarda la clave virtual que está usando en
el almacenamiento del propio navegador. Recree la base de datos del proxy, que es lo que hace
`docker compose down -v`, y esa clave deja de existir, mientras el navegador sigue enviándola. Toda llamada
responde entonces:

```
{"error":{"message":"Authentication Error, Invalid proxy server token passed.
 Received API Key = sk-...  Unable to find token in cache or
 `LiteLLM_VerificationTokenTable`","type":"token_not_found_in_db","code":"401"}}
```

No hay nada roto: el navegador conserva una credencial que la base de datos ya no conoce. Borre los datos del
sitio de ese origen, o abra de nuevo la página de inicio de sesión, y pedirá el usuario y la contraseña desde
cero.
