# Registro de logs

[English](Logging.md) | [Português (Brasil)](Logging-pt-BR.md) | Español

La salida estándar del contenedor es volátil: desaparece con `docker rm`, la trunca el driver de logs y no
sobrevive a un reinicio. Los eventos que importan (ciclos que fallaron, claves encontradas expiradas,
límites incoherentes, acceso al panel) se escriben por eso también en un archivo, con rotación diaria y
purga por antigüedad.

Implementado en [`src/litellm_rtksync/logs.py`](https://github.com/pathbit/LiteLlmRTKSync/blob/main/src/litellm_rtksync/logs.py).

---

## Configuración

| Variable | Valor por defecto | Descripción |
| :--- | :--- | :--- |
| `LOG_DIR` | `<DATA_DIR>/logs` | Directorio de destino. Recurre a `~/.litellmrtksync/logs` cuando el directorio de datos no permite escribir; cuando no se puede crear `DATA_DIR`, la base pasa a ser el directorio personal y el registro va a `~/logs` |
| `LOG_RETENTION_DAYS` | `30` | Días que se conserva un archivo rotado. Mínimo `1`; un valor que no se puede interpretar cae a 30 |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `LOG_TO_STDOUT` | `1` | `0` deja de replicar en stdout. El archivo sigue recibiendo todo |

---

## Rotación y retención

- Un archivo, `litellmrtksync.log`, rotado a la **medianoche UTC**.
- Los archivos rotados se llaman `litellmrtksync.log.YYYY-MM-DD`.
- `backupCount` es igual a `LOG_RETENTION_DAYS`, así que la rotación diaria conserva exactamente esa
  cantidad de días.
- En cada arranque, `purge_expired_logs()` también borra los archivos rotados más antiguos que la ventana de
  retención. Esto recoge los archivos que dejó un contenedor que estuvo parado un tiempo, que `backupCount`
  por sí solo nunca vuelve a revisar.

---

## Niveles y etiquetas

Las líneas llevan una etiqueta: `CRON`, `FAILURE`, `limit`, `AUTH`, `LOGIN`, `SSO`, `LOG`, `DASHBOARD` y
`model · <name>`. Una línea `FAILURE` se escribe en `ERROR`; una línea cuya etiqueta solo repetiría su nivel
(`INFO`, `WARNING`, `ERROR`) no tiene etiqueta. Así, `LOG_LEVEL=WARNING` conserva los fallos y las
advertencias.

Un inicio de sesión fallido escribe dos líneas `[LOGIN]`, en inglés y con las palabras en portugués de la
1.1.0, para que los filtros escritos para la 1.1.0 sigan coincidiendo.

---

## Lo que nunca llega al registro

- La **master key** del proxy.
- Una **clave virtual** completa: una clave sin alias se identifica por los últimos seis caracteres de su
  token.
- La **contraseña del panel** o el valor de la credencial de recuperación. La línea de arranque nombra el
  *archivo* que la guarda, nunca su contenido:

```
[AUTH] Recovery credential generated for user 'admin'. Read it with: docker exec <container> cat /app/data/.dashboard_recovery  (or set your own with DASHBOARD_RECOVERY_HASH)
```

Las líneas de registro se envían a agregadores, se pegan en tickets y las leen personas que no deberían
tener la credencial. Una credencial en una línea de registro es una credencial publicada.

---

## Cómo leerlo

```bash
# Seguir la salida del contenedor
docker logs -f litellmrtk-sync

# El archivo persistente
docker exec litellmrtk-sync cat /app/data/logs/litellmrtksync.log

# Solo los hallazgos
docker exec litellmrtk-sync grep -E "\[ERROR\]|\[WARNING\]" /app/data/logs/litellmrtksync.log
```

---

## Sin versionar

Los registros no se confirman en git, ni nada más de lo que escribe el contenedor. `.gitignore` cubre
`logs/`, `tmp/`, `*.sqlite*`, `.env` y el archivo de recuperación. Un registro contiene detalles operativos
de una instalación real y pertenece al volumen, nunca al repositorio.
