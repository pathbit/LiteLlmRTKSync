# Arquitectura

[English](Architecture.md) | [Português (Brasil)](Architecture-pt-BR.md) | Español

Un proceso. Un ciclo que lee la API de administración del proxy, un conjunto de comprobaciones sobre
lo que volvió y una página generada en el servidor que muestra el resultado. Sin copia de los datos
del proxy, sin cola, sin agente en el proxy.

```
        ┌──────────────────────┐
        │  Proxy LiteLLM       │
        │  (Postgres/Prisma)   │
        └──────────┬───────────┘
                   │  API de administración, solo GET
                   ▼
   ┌───────────────────────────────────────────┐
   │ gateway.py  — la API de administración,   │
   │               el ciclo y lo que este      │
   │               gateway guarda y dónde      │
   │ models.py   — da forma a las filas        │
   │ credential_check.py — sondeo en vivo      │
   └───────────────┬───────────────────────────┘
                   │ hallazgos
                   ▼
   ┌───────────────────────────────────────────┐
   │ web.py  — página generada en el servidor  │
   │ logs.py — registro persistente            │
   └───────────────────────────────────────────┘
```

---

## Por qué la API y nunca la base de datos

LiteLLM guarda su estado en Postgres, detrás de Prisma. Leerlo directamente sería posible y es la
decisión equivocada por dos razones:

**El esquema cambia entre releases.** Una columna renombrada en upstream rompe a un lector que se
saltó la API, en silencio y en el peor momento.

**Escribir se saltaría las invariantes.** El proxy aplica reglas cuando se emite una clave o se fija
un límite. Una escritura directa en la tabla no recibe ninguna. Este proyecto es de solo lectura de
todos modos, pero el razonamiento es el mismo: la API es el contrato, la tabla es un detalle de
implementación.

### Qué llama

| Ruta | Qué devuelve |
| :--- | :--- |
| `/health/liveliness` | Si el proxy está en pie |
| `/key/list` | Claves virtuales, paginadas hasta el final |
| `/team/list` | Equipos y sus techos |
| `/model/info` | Modelos registrados y sus `litellm_params` |
| `/router/settings` | Cadenas de fallback, que el panel muestra como combos de resiliencia |
| `/health` | El veredicto del proxy sobre la credencial de cada modelo, cuando `CREDENTIAL_CHECK_ENABLED=1` |

Todo GET. El sincronizador nunca escribe en el proxy.

Dos detalles:

- `/key/list` necesita **`return_full_object=true`**; si no, devuelve cadenas sueltas y ninguna
  comprobación de límites tiene con qué comparar.
- `/model/info` responde **500**, no 200 con una lista vacía, en una instalación sin ningún modelo
  registrado. Ese es un estado normal en una instalación nueva; tratarlo como fallo rompería el ciclo
  justamente en la instalación que alguien acaba de crear. Cada sección se degrada por separado: un
  `/model/info` que falla no impide que las comprobaciones de claves y equipos informen.

---

## El ciclo

1. **Recoger.** Claves, equipos y modelos, cada uno leído de forma independiente, para que un endpoint
   que falla no silencie a los demás. Una lectura que falla se anota en el registro con su causa y
   figura entre los errores del ciclo, y `--once` sale entonces con `1`.
2. **Detenerse cuando nada respondió.** Sin ninguna de las tres lecturas, no hay nada que comprobar.
3. **Comprobar el vencimiento.** `LiteLLM_VerificationToken.expires` contra el momento actual y contra
   `REFRESH_MARGIN`. Las ya vencidas y las que vencen pronto se informan por separado. Un vencimiento
   ausente es *no declarado*, no "ilimitado"; uno que no se puede leer aparece como
   `Validez ilegible`.
4. **Sondear las credenciales.** Se le pide al proxy (`GET /health`) un veredicto por modelo, cuando
   `CREDENTIAL_CHECK_ENABLED=1`.
5. **Comprobar la coherencia.** Campo por campo, clave ≤ equipo ≤ plataforma. Vea
   [Coherencia de los límites](Rate-Limit-Coherence-es.md).
6. **Informar.** Al panel, al registro y, con `--status`, al código de salida.

---

## Módulos

| Módulo | Responsabilidad |
| :--- | :--- |
| `gateway.py` | Todo lo que sabe qué guarda este gateway y dónde: la API de administración (solo GET; tolera 404 y 500 donde son estados normales) y `SyncEngine`, que orquesta el ciclo. |
| `identity.py` | Nombre, gateway, paleta, icono, puertos y nombres de cookie de este producto. |
| `models.py` | Convierte las filas de la API en objetos con las propiedades derivadas que necesita la pantalla |
| `credential_check.py` | Sondeo en vivo de una clave de proveedor |
| `config.py` | El contrato de entorno y el directorio de datos que se crea al arrancar |
| `cli.py` | `--status`, `--once`, `--daemon` y el código de salida |
| `cron.py` | Programador en segundo plano; guarda el historial por ciclo con las acciones que produjo cada uno. |
| `web.py` | La página generada en el servidor y sus rutas |
| `boundary.py` | Comprobaciones sobre lo que llega de la red: conexiones abiertas, tiempo de petición, nombres de host, orígenes, direcciones de proxy |
| `render.py`, `resources.py` | Generación de HTML en el servidor y los archivos y scripts que carga la página |
| `pagination.py` | La ventana de 10 por página que comparten todas las tablas y ventanas de registro. |
| `sso.py` | Inicio de sesión OIDC y SAML2, y la pantalla de configuración que hay detrás. |
| `session.py`, `protection.py` | Cookie de sesión firmada; límite de intentos, 429 y un desafío interactivo contra bots. |
| `auth.py` | Hash de contraseñas y recuperación de emergencia |
| `logs.py` | Registro persistente con rotación y retención |
| `prefs.py` | Preferencias del panel (idioma, credencial guardada) |
| `messages.py`, `i18n.py` | Mensajes que escribe el motor, traducidos cuando la página los muestra (inglés, portugués, español) |
| `legacy.py` | Rutas, campos de formulario, parámetros de consulta y etiquetas de registro antiguos que todavía se aceptan |

`gateway.py` es lo que añade este proyecto: es el único lugar que sabe que esto es LiteLLM y no
9Router ni OmniRoute.

---

## Almacenamiento

Lo único que se escribe queda dentro de `DATA_DIR`: las preferencias del panel, la credencial
guardada, el archivo de recuperación y los registros. **El directorio se crea al arrancar**, así que
la credencial guardada nunca queda fuera del volumen.

Nada del proxy se guarda en caché en disco. Cada ciclo lee de nuevo.
