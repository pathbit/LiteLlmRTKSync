# Guía de despliegue con Docker y Docker Compose

[English](Docker-Deployment.md) | [Português (Brasil)](Docker-Deployment-pt-BR.md) | Español

Cómo ejecutar **LiteLlmRTKSync** y **LiteLLM Proxy** con Docker y Docker Compose.

---

## 1. Paquetes oficiales y versiones de imagen

Las imágenes Docker oficiales multiarquitectura (`linux/amd64` y `linux/arm64`) se publican en GitHub Container Registry (GHCR):

Use una etiqueta numérica para fijar una release o `:latest` para seguir la release estable más reciente. Encontrará la etiqueta de la release actual en la [última release en GitHub](https://github.com/pathbit/LiteLlmRTKSync/releases/latest). Para fijarla en Compose, use la misma etiqueta numérica en su campo `image`.

```bash
docker pull ghcr.io/pathbit/litellmrtksync:1.2.1
docker pull ghcr.io/pathbit/litellmrtksync:latest
docker buildx imagetools inspect ghcr.io/pathbit/litellmrtksync:1.2.1
```

El manifiesto lista `linux/amd64` y `linux/arm64`. Su `Digest` debe coincidir con el valor de las notas de la release en GitHub.

Para volver atrás, descargue la etiqueta numérica que estaba desplegada antes.

---

## Actualizar a la 1.2.1

La versión 1.2.1 actualiza las acciones de GitHub que ejecutan las pruebas y publican las imágenes Docker.

Si usa la 1.2.0, conserve la configuración y los volúmenes de datos. Si usa una etiqueta numérica,
cámbiela por `1.2.1`. Después, descargue la nueva imagen y vuelva a crear el sincronizador.

---

## Actualizar a la 1.2.0

La 1.2.0 pasa al inglés los nombres de archivos, identificadores, rutas y herramientas. Las rutas, los
campos de formulario, los parámetros de consulta y las opciones de herramientas antiguos y el perfil
`tunel` de compose siguen funcionando. Lo que puede requerir una acción suya:

- **Ejecute esto una vez, en este orden:** descargue la imagen nueva y después recree. Si usa el
  túnel, añada `--profile tunnel` al segundo comando.

  ```bash
  docker compose -f docker-compose.example.yml pull litellmrtk-sync
  docker compose -f docker-compose.example.yml up -d --remove-orphans
  ```

  Sin el `pull`, Compose sigue ejecutando el `:latest` en caché, todavía la 1.1.0. Si fijó una
  etiqueta numérica, cámbiela antes a `1.2.0`. El servicio del túnel ahora es `litellmrtk-tunnel`:
  `--remove-orphans` elimina el que se inició con el nombre antiguo, que si no mantendría el proxy
  público.
- **Vuelva a iniciar sesión.** Las sesiones abiertas terminan cuando el contenedor se reinicia.
- **Cambiaron las etiquetas del registro.** `[FALHA]` ahora es `[FAILURE]`, `[limite]` es `[limit]`,
  `[modelo · …]` es `[model · …]`, `[PAINEL]` es `[DASHBOARD]`, y las advertencias llevan solo el nivel
  `[WARNING]` en lugar de `[AVISO]`. `--status` imprime `[INCOHERENT]`, `[UNCAPPED  ]` y `[ERROR]` en lugar
  de `[INCOERENTE]`, `[SEM TETO  ]` y `[ERRO]`. Actualice cualquier alerta o pipeline que busque las
  etiquetas antiguas.
- **Herramientas renombradas, sin atajo:** `tools/popula_bancada` ahora es `tools/seed_test_bench.py`,
  `tools/registra_gateways` es `tools/register_gateways.py`, `tools/testa_saida_de_rede` es
  `tools/check_egress.sh` y `tools/valida_docs` es `tools/validate_docs.py`.
- **Los objetos del banco de pruebas** ahora se llaman `bench-*`, y `seed_test_bench.py --check` cuenta
  solo esos. `--cleanup` elimina tanto `bench-*` como `bancada-*`: ejecútelo antes de volver a poblar, o el
  conjunto antiguo queda junto al nuevo.
- **Los mensajes de registro y la salida de los comandos están en inglés.** La 1.1.0 los escribía en
  portugués: actualice las alertas y los scripts que comparen el texto.
- **Los inicios de sesión fallidos se registran dos veces,** con las palabras nuevas y con las de la 1.1.0
  (`[LOGIN] credential refused on the form, from …` y
  `[LOGIN] credencial recusada no formulário, de …`), para que filtros como fail2ban sigan coincidiendo. Un
  filtro que coincida con cualquier línea `[LOGIN]` cuenta cada fallo dos veces.
- **Idioma.** Las instalaciones nuevas empiezan en inglés. Una instalación existente en la que nadie eligió
  idioma se queda en portugués. La actualización se reconoce por los archivos
  que dejó la 1.1.0, que pueden ser solo su log: conserve las carpetas de datos y de logs, o
  puede empezar en inglés.

---

## Actualizar a la 1.1.0

Lo que puede requerir una acción suya:

- **`LITELLM_UI_PASSWORD`** ahora es obligatoria en `.env`: es la contraseña de la interfaz del proxy, que antes era `DASHBOARD_PASSWORD`.
- **Las claves de proveedor** ya no se entregan al proxy: un modelo que lee `os.environ/NAME` necesita una línea `- NAME` en el `environment` del servicio del proxy.
- **Imágenes fijadas**: el compose de ejemplo ejecuta `decolua/9router:0.6.5` y `headroom:0.46.0` en lugar de `latest`. Si el suyo ya ejecuta una release más reciente, conserve su etiqueta.
- **Nombre de host del panel.** Un panel al que se accede por un nombre con punto (`panel.example.com`) necesita ese nombre en `ALLOWED_HOSTS`. Las direcciones IP, los nombres sin punto y la dirección pública del inicio de sesión único se siguen aceptando.
- **Los scripts que reutilizan una cookie de sesión** deben enviar `Origin` en sus POST, y un cambio de contraseña hecho con una sesión pide la contraseña actual. Los scripts que usan Basic Auth no necesitan nada.
- **Inicio local desactivado** (inicio de sesión único): Basic Auth acepta solo la credencial de recuperación, ya no la contraseña local.
- **`/api/status`** responde `null`, no `0`, para lo que el último ciclo no pudo contar, y añade `lastCycleFailed`.

---

## 2. Inicio rápido con Docker independiente

Si ya tiene una instancia del proxy LiteLLM en ejecución en su máquina o en su red:

```bash
docker run -d \
  --name litellmrtk-sync \
  --restart unless-stopped \
  -p 127.0.0.1:9093:9090 \
  -v litellmrtksync_data:/app/data \
  -e LITELLM_URL=http://host.docker.internal:4000 \
  -e LITELLM_MASTER_KEY=sk-your-master-key \
  -e DASHBOARD_USER=admin \
  -e DASHBOARD_PASSWORD=your-secure-password \
  ghcr.io/pathbit/litellmrtksync:latest
```

`LITELLM_URL` es la dirección que sirve la API de administración de LiteLLM: el proxy, o el backend en el
puerto `4001` cuando LiteLLM está desplegado como gateway y backend separados. Vea
[Variantes de gateway](Gateway-Variants-es.md).

---

## 3. Despliegue en producción con Docker Compose

La configuración estándar de producción ejecuta LiteLLM (proxy gateway), PostgreSQL (estado y almacenamiento) y LiteLlmRTKSync (sincronizador) en una red de gestión aislada (`litellmrtksync-net`), más una instancia de 9Router (`litellmrtk-9router`) y la red externa `rtk-inference-net`, que debe existir antes del `up`.

### Paso 1: Preparar la configuración

```bash
cp .env.example .env
# Edite .env: POSTGRES_PASSWORD, INITIAL_PASSWORD, JWT_SECRET, LITELLM_MASTER_KEY, LITELLM_SALT_KEY, DASHBOARD_PASSWORD, LITELLM_UI_PASSWORD
```

### Paso 2: Levantar el stack

```bash
docker network inspect rtk-inference-net >/dev/null 2>&1 || docker network create rtk-inference-net
docker compose -f docker-compose.example.yml up -d
```

### Mapa de servicios y puertos

| Servicio | Nombre del contenedor | Puerto interno | Puerto publicado en el host | Propósito |
| :--- | :--- | :--- | :--- | :--- |
| **LiteLLM** | `litellmrtk-router` | `4000` | `127.0.0.1:8083` | Proxy gateway compatible con OpenAI |
| **LiteLlmRTKSync** | `litellmrtk-sync` | `9090` | `127.0.0.1:9093` | Panel del guardián y healthz |
| **PostgreSQL** | `litellmrtk-db` | `5432` | no publicado | Estado de LiteLLM |
| **9Router** | `litellmrtk-9router` | `20128` | `127.0.0.1:8383` | Gateway al que se encadena este proxy |
| **Headroom** *(opcional)* | `litellmrtk-headroom` | `8787` | `127.0.0.1:8787` | Proxy de compresión de tokens |

Acceso al panel: **http://localhost:9093**

---

## 4. Headroom (opcional)

Headroom es un proxy que comprime lo que su herramienta de código envía a LiteLLM. Levante su perfil y
apunte la herramienta a `http://127.0.0.1:8787/v1` con una clave virtual de LiteLLM:

```bash
docker compose -f docker-compose.example.yml --profile headroom up -d
```

---

## 5. Acceso remoto

Los puertos están ligados a `127.0.0.1`. Lea [Acceso remoto](Remote-Access-es.md) antes de activar
cualquiera de los perfiles: el túnel pone al alcance de cualquiera la pantalla de inicio de sesión del
proxy, donde una contraseña débil entrega el proxy entero.

```bash
# Cloudflare: sin TUNNEL_TOKEN, un quick tunnel; `docker logs litellmrtk-tunnel` muestra la dirección.
# Con TUNNEL_TOKEN, configure el destino del túnel en Cloudflare como http://litellmrtk-router:4000
docker compose -f docker-compose.example.yml --profile tunnel up -d

# Tailscale: se une a su tailnet con TS_AUTHKEY y no publica nada en ella
docker compose -f docker-compose.example.yml --profile tailnet up -d
```

Ninguno de los dos perfiles se ejecutó para esta página.

---

## 6. Healthchecks y monitorización de contenedores

Verifique el estado de todos los servicios:

```bash
docker compose -f docker-compose.example.yml ps
```

El sincronizador expone `/healthz` en el puerto 9090 (9093 en el host):
- `OK` (HTTP 200): sincronizador activo y LiteLLM legible.
- `LITELLM_UNREACHABLE` (HTTP 503): el proxy no responde, o responde y no se puede leer su API de
  administración. Vea [Solución de problemas](Troubleshooting-es.md).
