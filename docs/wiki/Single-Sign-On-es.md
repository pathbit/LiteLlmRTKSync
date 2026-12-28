# Inicio de sesión federado: OpenID Connect y SAML 2.0

[English](Single-Sign-On.md) | [Português (Brasil)](Single-Sign-On-pt-BR.md) | Español

**Proveedores OIDC privados.** Por defecto, el panel se conecta directamente a direcciones HTTPS públicas. Para un proveedor interno, defina `OIDC_PRIVATE_ORIGINS` en el entorno del servicio con los orígenes exactos separados por comas (por ejemplo, `https://idp.interno:8443`). Incluya el protocolo y el puerto explícito, sin la ruta. Reinicie el servicio antes de la prueba. HTTP solo se permite en orígenes de bucle local indicados expresamente.

El panel siempre ha tenido una puerta: un usuario, una contraseña y una credencial de recuperación
de emergencia. El inicio de sesión único añade una **segunda** puerta al lado. Solo sustituye a la
primera si desactiva el **Inicio local**: con él activado, el formulario local sigue en la pantalla y
funciona cuando el proveedor de identidad no es accesible.

Nada de esto viene activado. Sin configuración, la página de inicio de sesión es exactamente la de
siempre, y las rutas `/sso/...` responden **404**, igual que cualquier dirección que nunca se ha
servido.

---

## Antes de empezar: la dirección pública tiene que quedarse quieta

El inicio de sesión único registra una **dirección de retorno** en el proveedor. Si esa dirección
cambia, cada inicio de sesión falla con un mensaje de error escrito por el proveedor, no por
nosotros.

Eso descarta un quick tunnel: entrega un nombre de host nuevo cada vez que arranca (vea
[Acceso remoto](Remote-Access-es.md)). Use un **túnel con nombre** o **Tailscale**, y escriba ese
origen fijo en el panel: es el primer campo de la pantalla de configuración.

---

## Cómo activarlo

Inicie sesión con la contraseña local, abra **Configuración** en la barra de la cabecera y rellene la
pestaña del proveedor que usa. Al guardar se le pide de nuevo su **contraseña actual del panel**,
además de la sesión que ya tiene.

Esa petición adicional no es ceremonia. Quien robe una sesión de ocho horas podría, sin ella, apuntar
el panel a un proveedor de identidad que controle, poner su propia dirección en la lista de permitidos y
conservar un acceso permanente. La contraseña que no tiene es lo que lo impide.

Dos reglas que la pantalla impone y en las que no cede:

- **Un emisor por protocolo.** OpenID Connect y SAML 2.0 pueden estar activos a la vez, cada uno con
  su propio proveedor. Una respuesta solo se compara con el proveedor configurado para su protocolo.
- **La lista de permitidos no puede estar vacía.** "Entrar con Google" sin filtro significa que entra
  cualquier cuenta de Google del planeta. Indique al menos un dominio o una dirección, o el panel se
  negará a activar el inicio de sesión único.

---

## OpenID Connect con Google Workspace, de principio a fin

1. En la consola de Google Cloud, abra **APIs y servicios → Credenciales** y cree un
   **ID de cliente de OAuth** del tipo *Aplicación web*.
2. En *URI de redireccionamiento autorizados*, pegue la dirección de retorno que el panel le muestra en
   la pantalla de configuración. Es su origen público seguido de `/sso/oidc/callback`, y nada más:

   ```
   https://panel.example.com/sso/oidc/callback
   ```

3. Google le da un **Client ID** y un **secreto del cliente**. Copie los dos.
4. De vuelta en el panel, en la pestaña OpenID Connect:

   | Campo | Valor |
   | --- | --- |
   | Dirección pública del panel | `https://panel.example.com` |
   | Emisor (issuer) | `https://accounts.google.com` |
   | Identificador del cliente | el que le dio Google |
   | Secreto del cliente | el que le dio Google |
   | Ámbitos | `openid email profile` |
   | Dominios autorizados | `example.com` |

5. Escriba su contraseña del panel y guarde. Cierre la sesión, y la página de inicio de sesión ahora
   tiene un botón **Entrar con accounts.google.com** junto al formulario de contraseña.

La misma forma sirve para cualquier proveedor que publique un documento de descubrimiento: Microsoft
Entra ID, Okta, Authentik, Keycloak. Solo cambia el emisor; Entra ID, por ejemplo, usa
`https://login.microsoftonline.com/<your tenant>/v2.0`.

### El secreto nunca vuelve a la pantalla

El secreto del cliente se escribe en un archivo con modo `0600` dentro de `DATA_DIR`, junto a la
credencial de recuperación. Nunca se guarda en la base de datos de preferencias, nunca se registra,
nunca se pone en una página.

La pantalla de configuración muestra `••••••••` y un campo para sustituirlo. **Guardar con ese campo
vacío conserva el secreto que ya tiene**: el campo empieza vacío en cada visita precisamente porque
nunca muestra el valor guardado, y borrar el secreto por esa razón desactivaría en silencio el inicio de
sesión único.

También puede definirlo en el entorno como `OIDC_CLIENT_SECRET`. El entorno tiene prioridad sobre el
archivo, y cuando es así la pantalla muestra el campo bloqueado, igual que ya hace
`DASHBOARD_PASSWORD`.

---

## SAML 2.0

El panel usa el extra `saml` de Python. Construya el contenedor con el extra desde la raíz del
repositorio.

```bash
docker build --build-arg ENABLE_SAML=1 -t litellmrtksync:saml .
```

En Compose, defina `image: litellmrtksync:saml` para el servicio del sincronizador. La imagen estándar
ofrece OIDC.

El [ejemplo de Keycloak en Docker](https://github.com/pathbit/9RTKSync/blob/main/examples/saml-keycloak/README.es.md) registra los tres paneles de prueba. En ese ejemplo, el descriptor del realm está en `http://localhost:19557/realms/rtksync-lab/protocol/saml/descriptor`.

En Keycloak, cree un cliente SAML con el entity ID del panel en `/sso/saml/metadata` y el endpoint POST en `/sso/saml/acs`. Active las firmas de la respuesta y de la aserción, use un NameID con formato de correo y deje la aserción sin cifrar. Desactive **Client signature required** para este cliente. El panel envía una petición HTTP-Redirect. Copie del descriptor del realm el entity ID del IdP, la URL de SSO HTTP-Redirect y el certificado de firma. Introdúzcalos en el panel junto con su URL base y la lista de correos o dominios permitidos. Los operadores autenticados pueden descargar los metadatos del SP.

---

## Cuando el proveedor de identidad se cae

Cuatro caminos independientes para volver a entrar, en el orden en que debe probarlos:

1. **El formulario local permanece mientras el Inicio local esté activado.** El usuario y la contraseña
   funcionan con el proveedor vivo o muerto.
2. **La credencial de recuperación sigue funcionando** después de definir una contraseña; vea
   [Autenticación](Authentication-es.md). En el formulario también necesita el **Inicio local**
   activado; por Basic Auth funciona siempre.
3. **`SSO_DISABLED=1` en el entorno** se impone a la base de datos sin tocarla. Recree el contenedor con
   la variable y la página de inicio de sesión vuelve al formulario simple.
4. **La puerta no HTML sigue abierta.** `curl`, cron y la monitorización usan Basic Auth y nunca pasan
   por el inicio de sesión único. Con el **Inicio local** desactivado solo acepta la credencial de
   recuperación.

```bash
docker compose -f docker-compose.example.yml up -d --force-recreate litellmrtk-sync
```

---

## Qué se comprueba antes de emitir una sesión

En este orden, deteniéndose en el primer fallo, y siempre con el mismo mensaje genérico en pantalla;
distinguir "state erróneo" de "dirección que no está en la lista" le dice al atacante hasta dónde
llegó:

1. un límite de tasa propio por dirección, del tamaño del del formulario de inicio de sesión, que
   responde **429** con `Retry-After`;
2. la cookie firmada identifica un inicio de sesión pendiente mediante un identificador aleatorio
   de un solo uso. El panel guarda el verificador PKCE, el `state` y el `nonce` en memoria hasta diez minutos.
3. el panel compara en tiempo constante el `state` de la consulta con el valor guardado.
4. el código se canjea en el endpoint de tokens con prueba de intercambio de clave, siempre S256;
5. el token de identidad dice venir del emisor configurado, lleva nuestra audiencia, está dentro de su
   ventana de validez y repite el número de un solo uso que enviamos;
6. el endpoint de información del usuario confirma el mismo sujeto, y que la dirección fue verificada;
7. la dirección está en la lista de permitidos.

Solo entonces el panel emite **la misma cookie firmada que emite el formulario de contraseña**: no
existe un segundo tipo de sesión. La página de llegada es una página sencilla con una redirección por
refresco a `/`; ningún parámetro del proveedor se convierte nunca en un destino. La lista de permitidos
se vuelve a leer en cada petición: una persona eliminada de ella, o el inicio de sesión único
desactivado, terminan de inmediato la sesión abierta de esa persona. La sesión se emite para
`sso:<e-mail>`, y un nombre de usuario local con esa forma se rechaza al guardar las credenciales del
panel.

| Ruta | Sesión | Para qué sirve |
| --- | --- | --- |
| `/sso/oidc/start` | pública | envía el navegador al proveedor |
| `/sso/oidc/callback` | pública | el proveedor devuelve el navegador |
| `/sso/saml/start` | pública | lo mismo, para SAML |
| `/sso/saml/acs` | pública | donde el proveedor envía la aserción |
| `/sso/saml/metadata` | obligatoria | descripción del servicio, se descarga con sesión iniciada |
| `/actions/sso` (POST) | obligatoria, más la contraseña local | guarda la configuración |

Las cuatro rutas públicas son públicas porque el viaje de ida y vuelta al proveedor ocurre antes de que
exista una sesión; crear una es para lo que sirven. Aun así responden 404 mientras el inicio de sesión
único está desactivado, y una página de otro sitio que incruste una de ellas recibe **403** sin que
nada se cuente.

---

## Fuera de alcance, declarado

- **Cierre de sesión federado.** Cerrar la sesión termina solo la del panel. La sesión en el proveedor
  sigue abierta, así que el siguiente clic en el botón de inicio de sesión vuelve directamente sin
  preguntar. Eso es un comportamiento, no un defecto.
- **Aserciones SAML cifradas.** El panel no guarda ninguna clave privada para descifrarlas.
- **Peticiones de autenticación firmadas** al proveedor: casi ningún proveedor las exige, y una costaría
  guardar otra clave privada.
