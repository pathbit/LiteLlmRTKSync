# Autenticación

[English](Authentication.md) | [Português (Brasil)](Authentication-pt-BR.md) | Español

El navegador inicia sesión en `/login` y recibe una cookie de sesión válida por 8 horas, o hasta que
se cierre la sesión, lo que la termina en el servidor; un cliente que no pide HTML (`curl`,
monitorización) usa HTTP Basic Auth con las mismas credenciales. `/healthz`, `/robots.txt`, la propia
página de inicio de sesión y las rutas de inicio de sesión único no necesitan ninguna de las dos. **No
hay contraseña de fábrica**: un valor por defecto fijo incluido en una imagen es, por definición, una
credencial pública, y la primera persona que lea el README la conoce.

---

## Dos modos y en cuál está usted

### Modo entorno — `DASHBOARD_PASSWORD` está definida

El entorno es la fuente de verdad. La contraseña es lo que diga la variable, en cada arranque.

Cambiarla en la pantalla se **rechaza**, con un aviso explícito: *Las credenciales de este panel se
gestionan fuera de él. Cámbielas donde se configura el servicio y reinícielo.* Aceptar el cambio
sería peor que rechazarlo: el panel parecería obedecer y luego lo revertiría en la siguiente
recreación, dejando al operador convencido de una contraseña que no funciona.

Para cambiarla: edite el entorno y recree el contenedor.

```bash
docker compose -f docker-compose.example.yml up -d --force-recreate litellmrtk-sync
```

### Modo almacenado — `DASHBOARD_PASSWORD` está vacía

La contraseña vive en el almacenamiento propio del panel, dentro de `DATA_DIR`, y es en la pantalla
donde se cambia. Este es el modo que permite que cada despliegue tenga su propia contraseña sin editar
la infraestructura.

---

## Primer acceso: la credencial de recuperación

En el primer arranque en modo almacenado, nadie ha definido todavía una contraseña. El panel genera
una **credencial de recuperación** y la escribe en `.dashboard_recovery` dentro del directorio de
datos, con modo `0600`.

El registro anota **el archivo, nunca el valor**:

```
[AUTH] Recovery credential generated for user 'admin'. Read it with: docker exec <container> cat /app/data/.dashboard_recovery  (or set your own with DASHBOARD_RECOVERY_HASH)
```

Esa distinción es todo el sentido. Las líneas de registro se envían a agregadores, se pegan en tickets
y las leen personas que no deberían tener la credencial.

Cuando no se puede escribir en el directorio de datos (un volumen de otro usuario, un montaje de solo
lectura), la misma línea dice en cambio que la credencial no se pudo guardar en ese archivo: entonces
vale solo hasta que termine el proceso y no se puede leer. Apunte `DATA_DIR` a una carpeta en la que el
proceso pueda escribir, o fije su propio valor con `DASHBOARD_RECOVERY_HASH`.

Léala, entre como `admin` con ella y defina su propia contraseña en la pantalla.

Cambiar la contraseña pide la actual. Una sesión abierta con la credencial de recuperación pide solo la
nueva: es el camino de vuelta después de olvidarla.

```bash
docker exec litellmrtk-sync cat /app/data/.dashboard_recovery
```

### Sigue funcionando después de definir una contraseña

La credencial de recuperación es de **emergencia**: sigue siendo válida después de que se define una
contraseña normal. Es deliberado: una credencial de emergencia que caduca al definir una contraseña no
sirve justo cuando se necesita, que es cuando se ha olvidado la contraseña.

Mantenga el directorio de datos tan privado como cualquier otro almacén de secretos. Quien pueda leer
ese archivo puede entrar en el panel.

### Proporcionar la suya

`DASHBOARD_RECOVERY_HASH` fija la credencial de recuperación usted mismo, para que nunca haya que
generarla en la máquina. El valor se compara directamente con lo que se escribe al iniciar sesión: es
la credencial, no un hash de ella, así que manténgalo en secreto. Es útil cuando el directorio de datos
se comparte o se reconstruye a menudo. El compose de ejemplo lo pasa desde `.env`.

---

## Política de contraseñas

Una contraseña nueva debe tener **de 8 a 20 caracteres**, con una letra mayúscula, una minúscula, un
número y un carácter especial. Cualquier otra se rechaza y la anterior sigue funcionando: el cambio
simplemente no ocurre, en lugar de dejar el panel en un estado en el que nadie pueda entrar.

Las contraseñas se guardan con hash (PBKDF2-SHA256), nunca en texto claro.

---

## Lo que nunca se expone

- La **master key** del proxy: se lee del entorno y se usa para llamar a la API de administración.
  Nunca aparece en una página, en una línea de registro ni en una respuesta JSON.
- **Claves virtuales**: se muestran por su alias cuando lo tienen, y enmascaradas hasta los últimos seis
  caracteres cuando no.
- La **contraseña del panel**: ni en el cuerpo del `401`, ni en un banner, ni en `--help`.

El `401` que reciben los scripts lleva las mismas cabeceras de seguridad que cualquier otra respuesta y
no dice nada sobre qué credenciales existen.

---

## Peticiones de otro origen

Un `POST` que llega desde otro origen se rechaza, así que una página de otro sitio, o de otro puerto del
mismo host, no puede disparar una acción en su panel con su sesión. Un script que reutiliza la cookie de
sesión de `/login` tiene que enviar `Origin`; con Basic Auth no necesita nada.
