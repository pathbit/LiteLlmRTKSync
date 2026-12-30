# LiteLlmRTKSync · LiteLLM Universal Token & Connection Synchronizer

[English](README.md) | [Português (Brasil)](README.pt-BR.md) | Español

[![CI](https://github.com/pathbit/LiteLlmRTKSync/actions/workflows/ci.yml/badge.svg)](https://github.com/pathbit/LiteLlmRTKSync/actions/workflows/ci.yml)
[![Release and Docker Package](https://github.com/pathbit/LiteLlmRTKSync/actions/workflows/release.yml/badge.svg)](https://github.com/pathbit/LiteLlmRTKSync/actions/workflows/release.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python Version](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Docker Package](https://img.shields.io/badge/docker-ghcr.io%2Fpathbit%2Flitellmrtksync-blue)](https://github.com/pathbit/LiteLlmRTKSync/pkgs/container/litellmrtksync)

**LiteLlmRTKSync** revisa un proxy [LiteLLM](https://github.com/BerriAI/litellm) e informa claves
virtuales a punto de vencer, claves de proveedor que el proveedor revocó y límites de tasa que se
contradicen. Es de **solo lectura**: LiteLLM guarda su estado en Postgres y no tiene OAuth que
renovar, así que cambiar un límite, una clave o un modelo se sigue haciendo en las pantallas del
propio LiteLLM.

Proyectos hermanos: [9RTKSync](https://github.com/pathbit/9RTKSync) para 9Router y
[OmniRTKSync](https://github.com/pathbit/OmniRTKSync) para OmniRoute.

## Funciones

- **Vencimiento de claves.** Las claves vencidas y las que están dentro de `REFRESH_MARGIN` se listan
  aparte. Una clave sin vencimiento aparece como *no declarada*, no como ilimitada.
- **Credenciales de proveedor.** Se le pregunta al proxy si la clave de cada modelo sigue siendo
  aceptada. Cada comprobación es una llamada real al proveedor; `CREDENTIAL_CHECK_ENABLED=0` la
  desactiva.
- **Coherencia de límites.** En `tpm_limit`, `rpm_limit`, `max_parallel_requests` y `max_budget`:
  clave ≤ equipo ≤ plataforma. LiteLLM acepta sin quejarse una clave por encima del límite de su
  equipo ([BerriAI/litellm#40866](https://github.com/BerriAI/litellm/issues/40866)). Vea
  [Coherencia de los límites](docs/wiki/Rate-Limit-Coherence-es.md).
- **Solo la API de administración.** Sin acceso a la base de datos y sin escrituras.
- **Panel.** Se renderiza en el servidor, en el puerto `9090` del contenedor, publicado en
  `127.0.0.1:9093`.

## Inicio rápido

Necesita [Docker con Compose](https://docs.docker.com/compose/install/) y [Git](https://git-scm.com/downloads).

```bash
git clone https://github.com/pathbit/LiteLlmRTKSync.git
cd LiteLlmRTKSync
cp .env.example .env    # complete las variables de abajo
docker network create rtk-inference-net    # una vez; omítalo si ya existe
docker compose --env-file .env -f docker-compose.example.yml up -d
```

Obligatorias en `.env`: `POSTGRES_PASSWORD`, `INITIAL_PASSWORD`, `JWT_SECRET`, `LITELLM_MASTER_KEY`,
`LITELLM_SALT_KEY`, `DASHBOARD_PASSWORD` y `LITELLM_UI_PASSWORD`.

Abra `http://127.0.0.1:9093`. `/healthz` responde 200 cuando el proxy LiteLLM está listo y accesible.

Qué despliegues de LiteLLM y gateways en Rust funcionan: [Variantes de gateway](docs/wiki/Gateway-Variants-es.md).

## Cómo entrar

Usuario `admin` (o `DASHBOARD_USER`), contraseña `DASHBOARD_PASSWORD` de `.env`. No hay contraseña
de fábrica: si está vacía, lea la credencial de recuperación y defina una contraseña en la pantalla
([Autenticación](docs/wiki/Authentication-es.md)):

```bash
docker exec litellmrtk-sync cat /app/data/.dashboard_recovery
```

## Imágenes

```bash
docker pull ghcr.io/pathbit/litellmrtksync:1.2.2
docker pull ghcr.io/pathbit/litellmrtksync:latest
```

Una etiqueta numérica fija una versión; `:latest` sigue a la versión estable más reciente. La
[última release en GitHub](https://github.com/pathbit/LiteLlmRTKSync/releases/latest) indica la versión y el
digest. [`docker-compose.example.yml`](docker-compose.example.yml) es el stack para copiar. Para
añadir el sincronizador a un gateway que ya tiene funcionando, copie su servicio `litellmrtk-sync`: necesita `LITELLM_URL` y `LITELLM_MASTER_KEY`.

## Documentación

Empiece por la [portada de la wiki](docs/wiki/Home-es.md): instalación, todas las variables de
entorno, el panel, el inicio de sesión, los registros y la solución de problemas. Si viene de la 1.1.0,
descargue la imagen nueva (`pull`) antes de `up -d --remove-orphans` y lea
[Actualizar a la 1.2.0](docs/wiki/Docker-Deployment-es.md#actualizar-a-la-120).

## Desarrollo

Requiere Python 3.10 o posterior. La CI prueba automáticamente las dos versiones menores estables más recientes de Python que aún tienen soporte.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
make test
```

Para una ejecución local, exporte `LITELLM_URL` y `LITELLM_MASTER_KEY` (la línea de comandos no lee `.env`; Compose sí) y apunte `DATA_DIR` a una carpeta con permiso de escritura. Luego:

```bash
litellmrtksync --status --url http://127.0.0.1:8083
DATA_DIR=./data litellmrtksync --once
DATA_DIR=./data litellmrtksync --daemon
```

`--status` sale con `0` cuando los límites son coherentes, `1` cuando un límite es incoherente o
cero y `2` ante un error de operación o de configuración.

`docker-compose.test.yml` es un stack real (LiteLLM, Postgres y el sincronizador). Para comprobar una imagen construida: `pip install ".[test]"`, `docker build -t litellmrtksync:test .` y luego
`TEST_DOCKER_IMAGE=litellmrtksync:test python3 -m unittest tests/test_container.py`.

Herramientas para agentes: [recursos de AgentDevKit](.pbai4devs/README.md),
[selección del proyecto](.pbai4devs/project.json), [guía](docs/agent-tools.es.md).

## Cómo contribuir

- `main` es la única rama y está protegida: abra un pull request desde un fork y espere a CI.
- Los commits llevan la identidad de la persona que contribuye. Los agentes de código nunca firman
  commits ni añaden atribución de agente.
- Informe errores y pida proveedores en las [Issues de GitHub](https://github.com/pathbit/LiteLlmRTKSync/issues).
- Gateway original: [LiteLLM en GitHub](https://github.com/BerriAI/litellm).

## Licencia

MIT. Vea [LICENSE](https://github.com/pathbit/LiteLlmRTKSync/blob/main/LICENSE).

Desarrollado con ❤️ por [Pathbit](https://www.pathbit.com.br/)
