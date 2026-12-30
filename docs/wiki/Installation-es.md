# Instalación

[English](Installation.md) | [Português (Brasil)](Installation-pt-BR.md) | Español

Dos caminos admitidos: Docker Compose junto a su proxy LiteLLM, o un entorno virtual local para
desarrollo. Los dos necesitan las mismas dos cosas: la dirección del proxy y su master key.
En un despliegue de LiteLLM dividido en gateway y backend, la dirección es la del backend, puerto `4001`;
[Variantes de gateway](Gateway-Variants-es.md) enumera qué funciona y qué no.
Para una guía completa sobre Docker run, Compose, Headroom, Tunnel y Tailscale, vea la [Guía de despliegue con Docker y Docker Compose](Docker-Deployment-es.md).

---

## Inicio rápido

- Para desplegar con Docker, instale [Docker con Compose](https://docs.docker.com/compose/install/). Las imágenes oficiales admiten `linux/amd64` y `linux/arm64`.
- Al conectarse a un gateway existente, tenga [LiteLLM Proxy](https://docs.litellm.ai/docs/proxy/quick_start) en ejecución y accesible para el sincronizador.
- Para desarrollo local, instale [Python 3.10 o posterior](https://www.python.org/downloads/) y use un entorno virtual. Instale [Git](https://git-scm.com/downloads) para clonar el repositorio.
- Para las herramientas opcionales de agente, instale [Node.js 24 LTS o posterior](https://nodejs.org/en/download) y siga el [inicio rápido de las herramientas de agente](https://github.com/pathbit/LiteLlmRTKSync/blob/main/docs/agent-tools.es.md).

1. Clone el repositorio con `git clone https://github.com/pathbit/LiteLlmRTKSync.git`.
2. Desde la raíz del repositorio, copie [`.env.example`](https://github.com/pathbit/LiteLlmRTKSync/blob/main/.env.example) a `.env` y complete `POSTGRES_PASSWORD`, `INITIAL_PASSWORD`, `JWT_SECRET`, `LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY`, `DASHBOARD_PASSWORD` y `LITELLM_UI_PASSWORD` (la contraseña de la interfaz del propio proxy). Inicie sesión en el panel con el usuario y la contraseña definidos en `.env`.
3. Compruebe la red compartida con `docker network inspect rtk-inference-net`. Si falta, créela una vez con `docker network create rtk-inference-net`.
4. Valide la configuración y levante los servicios con el [archivo Compose versionado](https://github.com/pathbit/LiteLlmRTKSync/blob/main/docker-compose.example.yml).

```bash
docker compose --env-file .env -f docker-compose.example.yml config --quiet
docker compose --env-file .env -f docker-compose.example.yml up -d
```

El primer comando debe terminar correctamente. Tras el arranque, abra el panel en `http://127.0.0.1:9093`. El endpoint `/healthz` debe devolver HTTP 200 cuando LiteLLM Proxy esté listo y accesible para el sincronizador.

## Docker Compose

El sincronizador guarda su estado en su volumen de datos y nunca toca el Postgres del proxy: habla con la
API de administración. Copie el servicio `litellmrtk-sync` de
[`docker-compose.example.yml`](https://github.com/pathbit/LiteLlmRTKSync/blob/main/docker-compose.example.yml)
junto a su proxy, o ejecute ese archivo tal cual: ahí el proxy es `litellmrtk-router`, con su base de datos
`litellmrtk-db`.

Si copia el servicio junto a su propio proxy, mantenga `condition: service_healthy` (LiteLLM ejecuta sus
migraciones al arrancar, y el proxy necesita su propio `healthcheck`), el `:?` en los secretos y una red con
nombre propio, para que dos stacks en el mismo daemon no puedan resolver los nombres cortos del otro.

### Ejecutar el stack de prueba incluido

El repositorio incluye un stack completo (Postgres, un proxy LiteLLM real y el sincronizador):

```bash
cp .env.example .env    # complete POSTGRES_PASSWORD, LITELLM_MASTER_KEY, LITELLM_SALT_KEY, DASHBOARD_PASSWORD, LITELLM_UI_PASSWORD
docker compose -f docker-compose.test.yml up -d
```

Todo queda ligado al loopback, y tanto el nombre del proyecto como el de la red son propios
(`litellmrtksync-test`, `litellmrtksync-test-net`), así que sus nombres nunca chocan con un stack que ya
tenga en marcha, ni siquiera con `docker-compose.example.yml`, cuyos servicios responden exactamente a los
mismos nombres de host. Los puertos en el host son los mismos en los dos archivos (`8083` y `9093`), así que
los dos stacks no pueden estar levantados a la vez.

Los contenedores de este stack se llaman de otro modo que los del ejemplo a propósito:
`litellmrtk-test-db`, `litellmrtk-test-router` y `litellmrtk-test-sync`. Todo `docker exec` en el resto de
esta wiki nombra `litellmrtk-sync`, el contenedor del stack de ejemplo; contra este, use
`litellmrtk-test-sync`.

---

## Entorno virtual local

Instale [Python 3.10 o posterior](https://www.python.org/downloads/) y [Git](https://git-scm.com/downloads) para obtener el código.
La CI prueba automáticamente las dos versiones menores estables más recientes de Python que aún tienen soporte.
La imagen Docker publicada usa la más antigua de las dos. Al crear la imagen localmente, la versión predeterminada es Python 3.14.

### 1. Clonar

```bash
git clone https://github.com/pathbit/LiteLlmRTKSync.git
cd LiteLlmRTKSync
```

### 2. Crear y activar

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e .
```

### 3. Configurar

```bash
cp .env.example .env
```

`.env` está ignorado por git y debe seguir así. El archivo de ejemplo no lleva ningún valor secreto, por
diseño; vea [Configuración](Configuration-es.md) para todas las variables.

La línea de comandos no lee `.env`: lo hace Compose. Para los comandos de abajo, exporte las variables en su
shell (`LITELLM_URL`, `LITELLM_MASTER_KEY`) o pase `--url`, y ponga `DATA_DIR` en un directorio con permiso
de escritura; cuando no se puede crear `/app/data`, el archivo de recuperación y el registro se escriben en
su directorio personal.

### 4. Ejecutar

```bash
# Inspeccionar una vez: claves, recuentos y hallazgos de límite
litellmrtksync --status --url http://127.0.0.1:8083

# Una sola pasada
DATA_DIR=./data litellmrtksync --once

# Daemon con el panel
DATA_DIR=./data litellmrtksync --daemon
```

| Código de salida | `--status` | `--once` |
| :--- | :--- | :--- |
| `0` | Los límites son coherentes | Se leyeron las claves, los equipos y los modelos |
| `1` | Un límite es incoherente, o es cero | Falló una lectura, o el ciclo se interrumpió |
| `2` | Error operativo o de configuración | Configuración no válida |

`litellmrtksync`, `litellm-rtksync`, `LiteLlmRTKSync` y `LiteLLMRTKSync` se instalan como puntos de
entrada; son el mismo comando.

---

## Primer acceso al panel

**No hay contraseña de fábrica.** En el primer arranque, si `DASHBOARD_PASSWORD` está vacía, se genera una
credencial de recuperación y se escribe con modo `0600` dentro del directorio de datos. El registro nombra el
archivo, nunca el valor. Inicie sesión con ella y después defina su propia contraseña en la pantalla.

Vea [Autenticación](Authentication-es.md) para el flujo completo, incluido el modo headless.

---

## Comprobar que funciona

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9093/healthz   # 200 = OK
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9093/          # 401 sin autenticación
```

`/healthz` no requiere autenticación a propósito (es el sondeo de salud del contenedor) y responde `OK` o
`LITELLM_UNREACHABLE`. Ninguna ruta sirve datos del proxy sin una sesión o Basic Auth.

---

## Actualizar

```bash
docker compose --env-file .env -f docker-compose.example.yml pull litellmrtk-sync
docker compose --env-file .env -f docker-compose.example.yml up -d --remove-orphans
```

El `pull` va primero: sin él, Compose sigue ejecutando el `:latest` en caché. Si usa el túnel,
añada `--profile tunnel` al segundo comando. Si actualiza desde la 1.1.0, lea también
[Actualizar a la 1.2.0](Docker-Deployment-es.md#actualizar-a-la-120).
