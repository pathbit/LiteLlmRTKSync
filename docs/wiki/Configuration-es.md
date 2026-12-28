# Configuración

[English](Configuration.md) | [Português (Brasil)](Configuration-pt-BR.md) | Español

Todo se configura con variables de entorno. No hay ningún archivo de configuración que montar ni ningún
paso de instalación interactivo: el contenedor es totalmente headless, y el panel es una vista de esa
configuración, nunca una segunda fuente de verdad para ella.

---

## 1. Proxy LiteLLM

| Variable | Valor por defecto | Descripción |
| :--- | :--- | :--- |
| `LITELLM_URL` | `http://litellmrtk-router:4000` | Dirección final del proceso que sirve la API de administración de LiteLLM: el proxy (dentro de Compose, su nombre de servicio), o el backend en el puerto `4001` en un despliegue dividido en gateway y backend. Una redirección se rechaza, no se sigue. Vea [Variantes de gateway](Gateway-Variants-es.md) |
| `LITELLM_MASTER_KEY` | *(vacío)* | Master key usada para leer el estado administrativo. **Obligatoria, y es un secreto**. Un valor con un salto de línea detiene el arranque con salida `2` |

La master key da acceso administrativo de lectura completo al proxy. Póngala en `.env`, nunca en un
archivo de ejemplo, nunca en un valor por defecto de compose, nunca en una línea de registro.

---

## 2. Ciclo de inspección

| Variable | Valor por defecto | Descripción |
| :--- | :--- | :--- |
| `SYNC_INTERVAL` | `300` | Segundos entre ciclos: un entero mayor que cero. Cero, un número negativo o texto detienen el arranque con `[ERROR] Invalid configuration: SYNC_INTERVAL='<value>' ...` y salida `2`. Un ciclo deja de leer a los `SYNC_INTERVAL` segundos (nunca menos de 300), y una respuesta de más de 32 MiB se rechaza |
| `REFRESH_MARGIN` | `900` | Con cuánta antelación una clave virtual empieza a informarse como a punto de vencer |
| `CRON_ENABLED` | `1` | Programador interno (`1`/`0`) |
| `CRON_INTERVAL` | hereda `SYNC_INTERVAL` | Intervalo del programador, cuando debe ser distinto del ciclo |

`REFRESH_MARGIN` no renueva nada aquí: en LiteLLM no hay nada que renovar. Es la ventana en la que una
clave se informa como *por vencer* en lugar de simplemente *válida*, para que alguien tenga tiempo de
emitir la sustituta.

---

## 3. Techo de la plataforma

| Variable | Valor por defecto | Descripción |
| :--- | :--- | :--- |
| `PLATFORM_RPM_LIMIT` | *(vacío)* | Peticiones por minuto en toda la plataforma |
| `PLATFORM_TPM_LIMIT` | *(vacío)* | Tokens por minuto en toda la plataforma |
| `PLATFORM_MAX_BUDGET` | *(vacío)* | Presupuesto de toda la plataforma |

Ningún equipo ni ninguna clave puede declarar por encima de estos. LiteLLM acepta la configuración
incoherente sin quejarse, así que aquí es donde se declara el techo. Vacío significa *ningún techo
declarado*, y se informa como una elección, no como un error. Vea
[Coherencia de los límites](Rate-Limit-Coherence-es.md).

---

## 4. Panel

| Variable | Valor por defecto | Descripción |
| :--- | :--- | :--- |
| `ENABLE_WEB_DASHBOARD` | `1` | Servir el panel (`1`/`0`) |
| `WEB_HOST` | `0.0.0.0` | Interfaz de escucha |
| `WEB_PORT` | `9090` | Puerto HTTP dentro del contenedor |
| `ALLOWED_HOSTS` | *(vacío)* | Nombres adicionales a los que responde el panel, separados por comas (`*` acepta cualquiera). Las direcciones IP, los nombres sin punto y la dirección pública del inicio de sesión único siempre se aceptan; cualquier otro `Host` recibe `421`. |
| `TRUSTED_PROXIES` | *(vacío)* | Proxies inversos cuyo `X-Forwarded-For` se cree, como direcciones o redes (`172.18.0.0/16`), para que el límite de intentos cuente al visitante y no al proxy. |
| `DASHBOARD_USER` | `admin` | Usuario del panel |
| `DASHBOARD_PASSWORD` | *(vacío)* | Contraseña del panel. Vacía significa que la credencial de recuperación se usa en el primer inicio de sesión |
| `DASHBOARD_RECOVERY_HASH` | automático | Credencial de emergencia (usuario `admin`); se genera en el primer arranque si se omite |
| `OIDC_CLIENT_SECRET` | *(vacío)* | Secreto del cliente OIDC para el [inicio de sesión federado](Single-Sign-On-es.md). Cuando está definida, sustituye al valor guardado desde la pantalla de configuración |
| `SSO_DISABLED` | `0` | `1` desactiva el inicio de sesión único y recupera el formulario local |

`WEB_HOST=0.0.0.0` escucha dentro del contenedor. Lo que decide la exposición en la red es la publicación
del puerto: manténgalo en `127.0.0.1` a menos que tenga una razón para no hacerlo.

> **¿Ejecutando con `ENABLE_WEB_DASHBOARD=0`?** La imagen trae un `HEALTHCHECK` que sondea `/healthz`,
> que solo sirve el panel. Con el panel apagado, ese sondeo nunca puede tener éxito y el contenedor se
> informa como no sano para siempre, lo que además impide que se cumpla cualquier
> `depends_on: service_healthy`. Desactive la comprobación junto con el panel:
>
> ```yaml
> healthcheck:
>   disable: true
> ```

### Cuando la contraseña viene del entorno

Definir `DASHBOARD_PASSWORD` hace que el entorno sea la fuente de verdad. El panel entonces **rechaza** un
cambio de contraseña en la pantalla y lo dice, en lugar de aceptarlo y perderlo en el siguiente reinicio.
Cámbiela en el entorno y recree el contenedor.

---

## 5. Validación de credenciales

| Variable | Valor por defecto | Descripción |
| :--- | :--- | :--- |
| `CREDENTIAL_CHECK_ENABLED` | `1` | Preguntar si la credencial de cada modelo sigue siendo aceptada, mediante `GET /health` en el proxy, que es quien tiene la clave |
| `CREDENTIAL_CHECK_TIMEOUT` | `8` | Tiempo de espera en segundos de cada lectura de la API de administración. La llamada `GET /health` recibe `max(30, timeout × models)` |

**Coste.** Con `CREDENTIAL_CHECK_ENABLED=1`, cada ciclo llama a `GET /health` en el proxy, y el proxy envía
entonces una chat completion real (`max_tokens` 16) por cada modelo registrado a su proveedor. Con el
intervalo por defecto de 300 s son 288 llamadas por modelo al día, facturadas por el proveedor.

Desactivarla deja funcionando la vigilancia de vencimientos y la comprobación de coherencia de límites; solo
se detiene el sondeo en vivo. Es útil cuando el proxy no tiene salida a la red, en cuyo caso todo sondeo
fallaría por motivos que no dicen nada sobre la clave.

---

## 6. Almacenamiento y registros

| Variable | Valor por defecto | Descripción |
| :--- | :--- | :--- |
| `DATA_DIR` | `/app/data` | Base de todo lo que escribe este contenedor. **Se crea al arrancar** |
| `LOG_DIR` | `<DATA_DIR>/logs` | Directorio de registros |
| `LOG_RETENTION_DAYS` | `30` | Días de historial que se conservan |
| `LOG_LEVEL` | `INFO` | Nivel mínimo que se escribe |
| `LOG_TO_STDOUT` | `1` | Escribir también en stdout (`1`/`0`) |

---

## 7. LiteLLM incluido (stacks de ejemplo y de prueba)

| Variable | Descripción |
| :--- | :--- |
| `POSTGRES_PASSWORD` | Contraseña de la base de datos del stack incluido |
| `LITELLM_SALT_KEY` | Salt que usa el proxy para las credenciales guardadas |

Las dos son obligatorias y no tienen valor por defecto a propósito: `docker-compose.example.yml` y
`docker-compose.test.yml` se niegan a arrancar sin ellas.

---

## Ejemplo totalmente sin interfaz

Sin panel, programador cada minuto, registros conservados 90 días:

```yaml
environment:
  - LITELLM_URL=http://litellmrtk-router:4000
  - LITELLM_MASTER_KEY=${LITELLM_MASTER_KEY:?}
  - SYNC_INTERVAL=60
  - ENABLE_WEB_DASHBOARD=0
  - LOG_DIR=/app/data/logs
  - LOG_RETENTION_DAYS=90
  - LOG_TO_STDOUT=0
healthcheck:
  disable: true
```
