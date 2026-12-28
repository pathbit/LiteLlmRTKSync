# LiteLlmRTKSync

[English](Home.md) | [Português (Brasil)](Home-pt-BR.md) | Español

**LiteLLM Universal Token & Connection Synchronizer** — el guardián de salud de solo lectura para proxies
[LiteLLM](https://github.com/BerriAI/litellm). Informa de claves virtuales a punto de expirar, claves de
proveedor en las que el catálogo todavía confía pero que el proveedor ya revocó, y techos de límites de tasa
que se contradicen entre sí.

El origen de estas guías es [`docs/wiki/`](https://github.com/pathbit/LiteLlmRTKSync/tree/main/docs/wiki) en el repositorio principal. Abra un pull request allí para actualizar las guías. GitHub Actions las vuelve a publicar cuando los cambios llegan a `main`, una vez inicializada la Wiki.

---

## Páginas

| Página | Qué cubre |
| :--- | :--- |
| [Instalación](Installation-es.md) | Docker Compose y entorno virtual local |
| [Despliegue con Docker](Docker-Deployment-es.md) | Docker run, Compose, Headroom, Tunnel, Tailscale |
| [Configuración](Configuration-es.md) | Todas las variables de entorno |
| [Variantes de gateway](Gateway-Variants-es.md) | Qué despliegues de LiteLLM y gateways en Rust funcionan, y qué definir para cada uno |
| [Panel](Dashboard-es.md) | El panel generado en el servidor, selector de idioma, hallazgos |
| [Autenticación](Authentication-es.md) | Credenciales, modo headless, recuperación de emergencia |
| [Inicio de sesión único](Single-Sign-On-es.md) | OpenID Connect y SAML 2.0 para el panel |
| [Registro de logs](Logging-es.md) | Registro persistente en archivo, rotación, retención de 30 días |
| [Arquitectura](Architecture-es.md) | Cómo habla el motor de inspección con la API de administración de LiteLLM |
| [Acceso remoto](Remote-Access-es.md) | Túnel, Tailscale y lo que tiene que estar activado antes de cualquiera de los dos |
| [Pruebas de salida de red](Egress-Testing-es.md) | Un banco que demuestra por dónde sale realmente el tráfico |
| [Encadenar gateways](Chaining-Gateways-es.md) | Usar LiteLLM delante de 9Router u OmniRoute |
| [Coherencia de los límites](Rate-Limit-Coherence-es.md) | La regla por la que existe este proyecto: clave ≤ equipo ≤ plataforma |
| [Banco de pruebas](Test-Bench-es.md) | Llenar un proxy vacío con datos reales, para que el panel tenga algo que informar |
| [Licenciamiento y capacidad](Licensing-And-Capacity-es.md) | Dimensionar un equipo frente a un tier, y por qué "licencia" es aquí la palabra equivocada |
| [Solución de problemas](Troubleshooting-es.md) | Síntomas concretos y lo que significan en realidad |
| [Correcciones en el upstream](Upstream-Fixes-es.md) | Lo que se encontró en LiteLLM y se reportó al upstream |

---

## Por qué este es distinto de sus hermanos

9RTKSync y OmniRTKSync **renuevan** credenciales OAuth: su gateway guarda tokens que expiran en un archivo
SQLite en disco, y nadie se da cuenta cuando uno muere hasta que falla una petición.

LiteLLM no tiene OAuth de consumo. Sus credenciales son claves de API de proveedor en el catálogo de modelos y
claves virtuales que emite el propio proxy, y su estado vive en **Postgres detrás de Prisma**: no hay ningún
archivo que leer ni ningún `expires_at` que reparar. Así que aquí no hay nada que renovar.

Lo que hay, en cambio, son tres estados que nadie comprueba por su cuenta:

**Una clave virtual expira en silencio.** Pasa `LiteLLM_VerificationToken.expires`, y la primera señal es una
petición que falla. Las claves ya expiradas y las que están dentro del margen se informan por separado.

**Una clave de proveedor del catálogo puede haber sido revocada ya.** El proxy solo se entera cuando intenta
usarla. Cada clave se consulta a su propio proveedor en lugar de darla por sana.

**Un límite incoherente se acepta sin queja.** Un equipo con techo de `rpm_limit=60` acepta una clave que
declara `rpm_limit=600`, verificado contra un proxy real. El límite efectivo es siempre el más restrictivo del
camino, así que el número mayor solo existe en el registro. Vea
[Coherencia de los límites](Rate-Limit-Coherence-es.md).

---

## Solo lectura, a propósito

La herramienta informa y valida. Nunca escribe un límite, una clave ni un modelo: esa decisión es del
operador, a través de las pantallas del propio LiteLLM. Lee exclusivamente a través de la **API de
administración**, nunca de la base de datos: el esquema de Prisma cambia entre versiones, y escribir en la
tabla saltaría las invariantes que impone el proxy.

---

## Los proyectos hermanos

| Proyecto | Gateway | Puerto del panel (host) |
| :--- | :--- | :--- |
| [9RTKSync](https://github.com/pathbit/9RTKSync) | [9Router](https://github.com/decolua/9router) | `9091` |
| [OmniRTKSync](https://github.com/pathbit/OmniRTKSync) | [OmniRoute](https://github.com/cheaper-inference/OmniRoute) | `9092` |
| **LiteLlmRTKSync** | [LiteLLM](https://github.com/BerriAI/litellm) | `9093` |

Los tres escuchan en el **puerto 9090 dentro de su contenedor**; los puertos publicados en el host son
distintos para que los tres puedan ejecutarse a la vez. Comparten el contrato de panel, registro,
autenticación y configuración; la capa de datos y lo que comprueba cada uno son lo que difiere.

---

## Licencia

MIT — vea [LICENSE](https://github.com/pathbit/LiteLlmRTKSync/blob/main/LICENSE).

Creado por [Pathbit](https://www.pathbit.com.br/).
