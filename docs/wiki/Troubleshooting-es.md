# Solución de problemas

[English](Troubleshooting.md) | [Português (Brasil)](Troubleshooting-pt-BR.md) | Español

Síntomas concretos, y lo que significa cada uno en realidad.

---

## El contenedor queda `unhealthy` para siempre

**Con el panel desactivado.** La imagen trae un `HEALTHCHECK` que sondea `/healthz`, y solo el panel lo
sirve. Con `ENABLE_WEB_DASHBOARD=0` el sondeo nunca puede tener éxito, así que el contenedor se marca como
no sano de forma permanente, lo que además impide que se cumpla cualquier `depends_on: service_healthy`.
Desactive la comprobación junto con el panel:

```yaml
healthcheck:
  disable: true
```

**Con el panel activado.** Entonces `/healthz` está respondiendo `LITELLM_UNREACHABLE`: el panel está en pie
y no se pudo leer el proxy. Vea la siguiente entrada.

---

## `/healthz` responde `LITELLM_UNREACHABLE`

El panel está en ejecución y responde 503. La respuesta se guarda en caché hasta 30 s y se descarta al final
de cada ciclo, así que nunca sobrevive a lo que el ciclo acaba de leer. Tiene dos causas.

**El proxy respondió, pero la lectura más reciente de `/key/list` o `/team/list` falló**: master key
rechazada (401 o 403), ninguna API de administración en esa dirección (404 o 501), una redirección, o un 200
sin el formato de administración. El cuerpo también dice `LITELLM_UNREACHABLE` en estos casos; la causa está
en el registro (`master key refused` para la primera), y las tres entradas de abajo cubren los otros
mensajes. `/healthz` vuelve a 200 cuando esa ruta se vuelve a leer correctamente.

**El proxy no responde `/health/liveliness` con 2xx.** En orden de probabilidad:

1. **Dirección equivocada.** Dentro de Compose, `LITELLM_URL` debe ser el *nombre del servicio*
   (`http://litellmrtk-router:4000`), no `localhost`: `localhost` dentro del contenedor del sincronizador es
   el propio sincronizador.
2. **El proxy todavía está arrancando.** LiteLLM ejecuta las migraciones de Prisma en el primer arranque;
   puede tardar más de un minuto. El `start_period` de su healthcheck debe permitirlo. Medido en v1.115.0, en
   dos ejecuciones: sano entre 16 y 52 s después de arrancar, de 0,8 a 1,0 GiB de memoria en reposo (un
   límite de 1,5 GiB fue suficiente).
3. **El proxy está realmente caído.**

```bash
docker exec litellmrtk-sync /opt/venv/bin/python3 -c \
  "import urllib.request;print(urllib.request.urlopen('http://litellmrtk-router:4000/health/liveliness',timeout=5).status)"
```

---

## `... answers (HTTP 404) but does not expose the LiteLLM management API`

`LITELLM_URL` llega a un servidor que responde, pero no tiene `/key/list` ni `/team/list` (`HTTP 501` cuando
es un binario `litellm-gateway` ejecutándose solo). En un despliegue dividido en gateway y backend, apunte
`LITELLM_URL` al backend, puerto `4001`. Un gateway escrito solo en Rust no tiene esa API y no está admitido.
Vea [Variantes de gateway](Gateway-Variants-es.md).

---

## `... answers (HTTP 200), but not in the shape of the LiteLLM management API`

La dirección respondió 200 con un cuerpo vacío o con un JSON que no es una lista de claves ni de equipos, así
que el ciclo falla en vez de informar cero claves. Compruebe que `LITELLM_URL` es la dirección del propio
proxy LiteLLM.

---

## `LITELLM_URL redirected to <Location> (HTTP <status>)`

El cliente de administración no sigue redirecciones, porque la master key viajaría al destino de la
redirección. Ponga en `LITELLM_URL` la dirección final del proxy.

---

## Todas las claves aparecen como "No declarado"

`/key/list` devuelve cadenas sueltas en lugar de objetos salvo que se llame con
**`return_full_object=true`**. Sin el objeto completo no hay `rpm_limit`, `tpm_limit` ni asociación de equipo
que comparar, así que no se puede comprobar nada. El cliente siempre envía el parámetro. Contra una versión
del proxy que lo ignore, la lectura falla con
`/key/list: the proxy returned <n> key(s) as identifiers only, ...` en vez de informar cero claves, y
`/healthz` responde 503. Infórmelo: la versión importa.

---

## El ciclo informa fallos en los modelos en una instalación recién creada

`/model/info` responde **500**, no 200 con una lista vacía, cuando no hay ningún modelo registrado. Es un
estado normal en una instalación nueva. El cliente lo tolera e informa un catálogo vacío; cada sección se
degrada por su cuenta, así que las comprobaciones de claves y equipos siguen funcionando.

---

## Se informa un límite incoherente y los números me parecen bien

Lea el mensaje: nombra los dos valores y cuál se aplica. La sorpresa más común es que **una clave *por
debajo* de su equipo nunca se informa**: es un ajuste deliberado. Solo un valor *por encima* del techo
aplicable es un hallazgo.

La segunda más común: `0` es un **límite de cero**, no "sin límite". Una clave o un equipo que declare `0` en
un campo de límite se informa, porque el gateway rechaza toda petición de esa clave.

Vea [Coherencia de los límites](Rate-Limit-Coherence-es.md).

---

## `--status` sale con 1 y yo esperaba 0

Ese es el contrato: `--status` sale con `1` cuando encuentra un límite incoherente o un límite de cero, de
modo que sirve como control de CI, y con `2` ante un error operativo o de configuración. Si quiere el informe
sin el control, ignore el código de salida: `litellmrtksync --status || true`.

---

## `[ERROR] Invalid configuration: SYNC_INTERVAL='<value>' ...`

`SYNC_INTERVAL` es cero, negativo o no es un entero. El proceso se detiene al arrancar con salida `2`, en
cualquier modo. Ponga un número entero de segundos mayor que cero; `--interval` sigue la misma regla.

La misma línea con `LITELLM_MASTER_KEY contains a line break ...` significa que la master key llegó con un
salto de línea, algo común cuando un secreto se monta desde un archivo. Quítelo del valor.

---

## El panel se niega a cambiar la contraseña

`DASHBOARD_PASSWORD` está definida en el entorno, lo que convierte al entorno en la fuente de verdad. El
panel lo dice explícitamente en vez de aceptar un cambio que perdería en la siguiente recreación. Cambie la
variable y recree el contenedor:

```bash
docker compose -f docker-compose.example.yml up -d --force-recreate litellmrtk-sync
```

Vea [Autenticación](Authentication-es.md).

---

## Perdí la contraseña del panel

La **credencial de recuperación** sigue siendo válida después de definir una contraseña normal, precisamente
para esto:

```bash
docker exec litellmrtk-sync cat /app/data/.dashboard_recovery
```

Inicie sesión como `admin` con ese valor y defina una contraseña nueva en la pantalla.

Si el directorio de datos se volvió a crear, la credencial de recuperación se regeneró con él; la línea de
registro del arranque nombra el archivo.

---

## La contraseña guardada desapareció al recrear el contenedor

`DATA_DIR` apunta a algún sitio fuera del volumen. Todo lo que guarda el panel (preferencias, la contraseña
con hash, el archivo de recuperación) vive ahí. El directorio se crea al arrancar si no existe, lo que
significa que una errata produce un panel que funciona y lo olvida todo al reiniciar, en lugar de un error.

Compruebe que la ruta de `DATA_DIR` es la que monta el volumen.

---

## Todos los sondeos a proveedores fallan en una red aislada

Es lo esperado: es el proxy, no el sincronizador, quien llama a cada proveedor para preguntar si la clave
sigue siendo aceptada, y el proxy no tiene salida a la red. Desactívelo y conserve el resto:

```yaml
- CREDENTIAL_CHECK_ENABLED=0
```

La vigilancia de vencimientos y la coherencia de límites siguen funcionando; ninguna necesita internet.

---

## Falta una línea de registro que necesito

Revise `LOG_LEVEL`. Una línea `[FAILURE]` se escribe en `ERROR`; poner `LOG_LEVEL=WARNING` conserva los
fallos y las advertencias y descarta el resto.
