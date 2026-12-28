# Acceso remoto: túnel, Tailscale y lo que va primero

[English](Remote-Access.md) | [Português (Brasil)](Remote-Access-pt-BR.md) | Español

Llegar al gateway desde otra máquina (su portátil fuera de casa, un compañero de
equipo, un teléfono) tiene tres respuestas habituales. Se diferencian en quién
puede llegar hasta usted, y el orden en que activa las cosas decide si es seguro.

> **Esta página trata de ENTRAR.** Hacer que el tráfico SALGA por una dirección
> elegida, para que cada cuenta tenga su propia IP de origen, es un problema distinto
> con una respuesta distinta: vea [Probar por dónde sale realmente el tráfico](Egress-Testing-es.md).
> Tailscale aparece en las dos páginas haciendo dos trabajos sin relación.

---

## Léalo antes de activar cualquier cosa

LiteLLM no tiene ninguna opción de inicio de sesión del panel que activar. Lo que
sigue se midió en LiteLLM 1.115.0, arrancado con las variables que le da el compose
de ejemplo, desde un segundo contenedor en la red del proxy:

- Sin clave, y con una inválida, todas las rutas de inferencia y todas las rutas de
  administración que se probaron respondieron `401`.
- Una clave virtual consiguió que se atendieran chat, responses, embeddings y
  messages. También leyó `/model/info` (nombres de los modelos y la dirección del
  upstream) y `/health`, que hizo que el proxy llamara al upstream. Las rutas que
  listan o crean claves, usuarios, equipos, credenciales y configuración la
  rechazaron. Limitada a un modelo, todavía pasó por la ruta de reenvío `/mistral`
  del proxy: con `MISTRAL_API_KEY` en el entorno del proxy (el compose de ejemplo
  no la pone ahí), una petición cuyo cuerpo no nombraba ningún modelo, y un `GET`,
  se reenviaron con esa clave del proveedor (la dirección del proveedor se apuntó a
  un upstream falso para esto). Un cuerpo que nombraba otro modelo recibió `403`.
- La master key se aceptó en las rutas de inferencia además de en las de
  administración.

Una master key que lo abre todo es **segura mientras el puerto está ligado a
`127.0.0.1`**, que es como lo publica cada compose de aquí: solo su propia máquina
puede alcanzarlo.

En el momento en que expone el gateway, ese razonamiento se invierte. Dos cosas lo
hacen más delicado de lo que parece:

1. **La master key es el llavero entero.** Emite claves virtuales, lee todos los
   equipos, presupuestos y modelos, y registra nuevos. Así que se queda en el host,
   y cada herramienta recibe su propia clave virtual: una clave virtual que puede
   revocar es la diferencia entre un incidente y una rotación.
2. **La interfaz del propio proxy es una segunda entrada.** Con `UI_USERNAME` y
   `UI_PASSWORD` sin definir, el inicio de sesión aceptó el usuario `admin` con
   `LITELLM_MASTER_KEY` como contraseña. Con las dos definidas rechazó la master
   key, con `admin` y con el usuario configurado, y aceptó solo el par
   configurado. En cualquiera de los casos un inicio de sesión correcto devolvió un
   token con una clave con el rol `proxy_admin`: esa clave listó y creó claves,
   registró un modelo, cambió la configuración y consiguió que se atendiera chat.
   Se emite para vencer 24 horas después del inicio de sesión, y un proxy
   reiniciado con otra `UI_PASSWORD` seguía aceptándola. Así que la contraseña de la
   interfaz también administra toda la instalación, y en una URL pública se escribe
   en un formulario que cualquiera puede alcanzar. El compose de ejemplo rellena las
   dos variables con `DASHBOARD_USER` y `LITELLM_UI_PASSWORD`, así que la contraseña
   del panel no abre el proxy.

El inicio de sesión cuenta las contraseñas erróneas. Tras seis seguidas para un
nombre de usuario desde una dirección, respondió `429` con `Retry-After: 300` a ese
nombre de usuario desde esa dirección, incluida la contraseña correcta, hasta que
pasaron cinco minutos. Otra dirección siguió entrando, la master key por la API no se
vio afectada, y `X-Forwarded-For` no cambió qué dirección se contaba. A través de un
relé que reenviaba conexiones al proxy, como hace un túnel o un proxy inverso, todos
los clientes llegaron con la dirección del relé: seis contraseñas erróneas de un
cliente dieron `429` a otro cliente que envió la correcta.

Así que el orden no es una preferencia:

```
1. una LITELLM_MASTER_KEY larga y aleatoria — no una palabra que haya elegido
2. UI_USERNAME y UI_PASSWORD definidas, la contraseña tan aleatoria como la master key
3. una clave virtual por herramienta, para que la master key nunca salga del host
4. solo entonces, el túnel o Tailscale
```

LiteLLM 1.115.0 se negó a arrancar sin master key, con ella vacía y con `sk-1234`.
Arrancó con una palabra de cinco letras como master key, así que la fortaleza de lo
que elija en los pasos 1 y 2 le toca comprobarla a usted.

Este stack también ejecuta un 9Router propio (`litellmrtk-9router`, imagen
`decolua/9router:0.6.5`, publicado en `127.0.0.1:8383`), en la misma red Docker que
los contenedores del túnel y de la tailnet. No apunte ninguna de las opciones de
abajo hacia él: por la red solo el proxy necesita alcanzarlo, y su panel se usa en
`127.0.0.1:8383`. Lo que sigue se midió en 9Router 0.6.5, para la
[página de acceso remoto de 9RTKSync](https://github.com/pathbit/9RTKSync/blob/main/docs/wiki/Remote-Access-es.md);
el 9Router de este stack no se arrancó en las pruebas de esta página. En esa versión
las variables `REQUIRE_LOGIN` y `REQUIRE_API_KEY` no cambian nada. Lo que lo
protegió fue su contraseña de inicio de sesión (el valor de `INITIAL_PASSWORD` hasta
que guarde una en su página Profile, que entonces la sustituye) y sus propios
ajustes `Require login` y `Require API key`, ambos activados en un volumen nuevo; con
cualquiera de los dos desactivado, un cliente que lo alcanzara podía gastar sus
cuentas.

---

## Ejecútelos como perfiles de Compose

El compose de ejemplo declara el túnel y la tailnet como servicios opcionales, así que arrancan y se
detienen con el resto y dejan rastro en un archivo. Ningún perfil se ejecutó para esta página: lo que sigue
describe lo que declara el compose.

```bash
docker compose -f docker-compose.example.yml --profile tunnel up -d    # URL pública a través de Cloudflare
docker compose -f docker-compose.example.yml --profile tailnet up -d   # solo su tailnet
```

Sin `--profile` no arranca ninguno. Siga antes el orden de arriba.

**Cloudflare.** Sin `TUNNEL_TOKEN` en `.env` el servicio ejecuta `cloudflared` con
`--url http://litellmrtk-router:4000`, un quick tunnel al proxy, y la dirección está en el registro:

```bash
docker logs litellmrtk-tunnel 2>&1 | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com'
```

Esa dirección es nueva en cada arranque y pública para quien la tenga: sirve para una demostración, no para
el uso diario. Con `TUNNEL_TOKEN` (un túnel con nombre creado en Cloudflare) el compose ejecuta
`cloudflared tunnel run`, y el destino es el configurado en el túnel (desde el contenedor del túnel el proxy
es `http://litellmrtk-router:4000`). La dirección es entonces estable, y puede poner Cloudflare Access
delante, configurado en Cloudflare, que autentica antes de que la petición llegue al gateway. Este modo no
se ejecutó contra Cloudflare aquí.

**Tailscale.** Cree una clave efímera en <https://login.tailscale.com/admin/settings/keys>, para que el
nodo salga de su tailnet cuando el contenedor muera, póngala en `.env` como `TS_AUTHKEY`, arranque el
perfil y lea el nombre del nodo:

```bash
docker exec litellmrtk-tailnet tailscale status
```

El nodo `litellmrtk` se une a la tailnet y no publica en ella ni el proxy ni el panel. Para tener una
dirección ahí, use la [Opción 2](#opción-2--tailscale-la-preferible).

---

## Opción 1 — túnel de Cloudflare

LiteLLM 1.115.0 no tiene una función de túnel propia: ninguna ruta así, nada en su interfaz de administración
y ningún `cloudflared` en su imagen. Use el [perfil de compose](#ejecútelos-como-perfiles-de-compose), o
ejecute `cloudflared` usted mismo contra el puerto publicado:

```bash
cloudflared tunnel --url http://127.0.0.1:8083
```

Imprime una dirección pública `https://…trycloudflare.com` que alcanza su gateway sin abrir ningún puerto en
su router. No se arrancó ningún túnel para esta página, ni a mano ni con el perfil: eso es lo que
`cloudflared` documenta.

**Cuándo encaja:** necesita una URL accesible desde cualquier parte, incluidos dispositivos que no controla, y
acepta que la dirección sea pública para quien la tenga.

**Qué conviene saber:**

- La URL es **pública**. No hay lista de permitidos: lo único que se interpone entre
  internet y sus cuentas es la master key, las claves virtuales y la contraseña de la
  interfaz.
- La dirección cambia cada vez que se vuelve a activar el túnel, salvo que aporte su
  propio túnel de Cloudflare con nombre.
- Nada comprueba por usted el orden de arriba. Tanto si el túnel es un comando como
  un perfil que arranca usted mismo, ninguna pantalla se negará a abrirlo mientras la
  master key o la contraseña de la interfaz sean débiles. Defínalas antes y la
  cuestión no se plantea.

---

## Opción 2 — Tailscale (la preferible)

Su máquina se une a su tailnet privada y el gateway pasa a ser accesible en una
dirección `100.x.y.z`, o en un nombre MagicDNS como `http://your-host:8083`.

**Cuándo encaja:** casi siempre. Solo los dispositivos que inscribió en su tailnet
pueden alcanzar el gateway: la dirección no es pública y no hay nada que un extraño
pueda encontrar.

**Configurarlo a mano.** LiteLLM 1.115.0 no tiene función de Tailscale, y el panel de
este sincronizador tampoco. El perfil `tailnet` del compose de ejemplo solo une un
nodo a su tailnet, sin publicar nada en ella, y no se ejecutó aquí (vea
[Ejecútelos como perfiles de Compose](#ejecútelos-como-perfiles-de-compose)), así que
estos son los pasos que le dan una dirección:

```bash
# 1. En el host que ejecuta el gateway
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up

# 2. Averigüe la dirección que recibió
tailscale ip -4        # p. ej. 100.101.102.103

# 3. Publique el gateway en la interfaz de la tailnet en lugar del loopback
#    (en el compose, sustituya 127.0.0.1 por la dirección de la tailnet)
ports:
  - "100.101.102.103:8083:4000"

# 4. Desde otro dispositivo que ya esté en la tailnet (sin la clave: 401)
curl -H "Authorization: Bearer <a virtual key>" http://100.101.102.103:8083/v1/models
```

Ligarlo a la dirección de la tailnet en lugar de `0.0.0.0` importa: `0.0.0.0` también
expone el gateway a la red local (el wifi de la cafetería, la VLAN de la oficina), que
es exactamente lo que quería evitar.

**MagicDNS** lo hace legible: con él activado, `http://your-host:8083` funciona desde
cualquier dispositivo de la tailnet, y la dirección sobrevive a un cambio de IP.

---

## Opción 3 — su propio proxy inverso

Un VPS con Caddy o nginx delante, TLS terminado ahí, Basic Auth o mTLS por encima.
Más trabajo, y la única opción que le permite poner su propia capa de autenticación
delante del gateway en lugar de depender de sus claves.

Vale la pena cuando varias personas comparten un gateway y quiere registros de acceso y
revocación por persona, cosas que una master key compartida no le da.

---

## Cuál elegir

| | Túnel | Tailscale | Proxy inverso |
| :--- | :--- | :--- | :--- |
| Quién puede alcanzarlo | cualquiera con la URL | solo su tailnet | quien usted deje pasar |
| Configuración | un comando | 3 comandos | trabajo de verdad |
| Dirección estable | no (salvo con nombre) | sí (MagicDNS) | sí |
| En el compose de ejemplo | perfil `tunnel` | perfil `tailnet` (no publica nada) | — |
| Valor sensato por defecto | para una demostración puntual | **para el uso diario** | montajes compartidos o auditados |

---

## Después de exponerlo, compruebe qué expuso

```bash
# Desde otro dispositivo, SIN credenciales — ambos deben rechazar
curl -si https://<your-address>/v1/models | head -1     # se espera 401
curl -si https://<your-address>/key/list  | head -1     # se espera 401

# El panel del sincronizador no debe estar expuesto en absoluto
curl -si -m 10 http://<your-address>:9093/ | head -1    # se espera que no salga nada
```

En LiteLLM 1.115.0, tras los cuatro pasos de arriba, los dos primeros respondieron `401`,
igual que el chat, las demás rutas de inferencia y las rutas que leen o cambian claves,
modelos y configuración. La segunda comprobación pregunta por una ruta de administración
porque `/` respondió `200` con la página de referencia de la API en ese mismo proxy, ni
`401` ni una página de inicio de sesión. Ninguna de las comprobaciones dice si la master
key o la contraseña de la interfaz son fuertes: la primera respondió `401` en un proxy
cuya master key era una palabra de cinco letras.

Ese proxy seguía respondiendo algunas rutas a cualquiera, entre ellas: la referencia de la
API en `/` y `/swagger`, su documento OpenAPI y `/routes` (todas las rutas que tiene), la
interfaz de administración y su página de inicio de sesión bajo `/ui`, `/get/ui_settings`,
`/health/liveliness`, `/health/readiness`, `/mcp/docs`, y un conjunto de rutas `/public`
y `/.well-known`. Tres rutas `POST` del proxy respondieron además `200`
sin clave: `/register`, `/sso/cli/start` y
`/api/event_logging/batch`. Por ellas un visitante averigua que esto es LiteLLM, su
versión (`/public/model_hub/info`) y si el inicio de sesión único está configurado.
`/public/litellm_model_cost_map` listó, entre sus entradas incorporadas, el identificador
de upstream de cada modelo que habíamos registrado y el id interno que el proxy le dio. El
nombre que ese modelo tiene en el proxy, la dirección del upstream, las claves y las
contraseñas no aparecieron en ninguna de las respuestas.

La comprobación del panel usa `http://` porque el panel habla HTTP sin cifrar: sobre
`https://` su puerto no completó ningún handshake de TLS, así que esa forma de la
comprobación no distingue un panel accesible de un puerto cerrado. Si es accesible,
responde `HTTP/1.0 401 Unauthorized`, o `421` a un nombre que no está en `ALLOWED_HOSTS`.

El panel de este sincronizador no tiene motivo para salir de la máquina: lee la API de
administración del proxy y muestra la salud de las credenciales. Mantenga su puerto en
`127.0.0.1`. El perfil `tunnel`, sin `TUNNEL_TOKEN`, apunta al proxy y no al panel; el
panel solo necesita una dirección pública estable para el
[inicio de sesión federado](Single-Sign-On-es.md).

Si lo expone de todos modos, el inicio de sesión está preparado para ello: su propio
formulario con cookie de sesión, un tope de diez intentos por dirección cada cinco minutos
(**429** con `Retry-After`), una espera que se duplica con cada fallo y un desafío de clic
en el formulario, que tras tres fallos ningún cliente puede omitir. El formulario, el Basic
Auth que usan los scripts y el inicio de sesión único tienen cada uno su propia ventana de
diez. Cada credencial rechazada deja una línea `[LOGIN]` en el registro con la dirección,
nunca el usuario ni la contraseña.

Cuando una dirección llena una ventana, esa puerta responde **429** a todo lo que viene de
ella, incluidas la contraseña correcta y la credencial de recuperación, hasta que menos de
diez de sus intentos tengan menos de cinco minutos. Un intento rechazado no cuenta. Una
sesión que ya está abierta sigue funcionando. Detrás de un proxy inverso todos los
visitantes llegan con la dirección del proxy: liste el proxy en `TRUSTED_PROXIES` y el
panel cuenta la dirección que el proxy declara en `X-Forwarded-For`.

Un proxy tiene dos cosas más que hacer. Si termina TLS, haga que envíe
`X-Forwarded-Proto: https`: sin ello la cookie de sesión sale sin `Secure`, salvo que el
inicio de sesión único esté activado y la petición llegue con el `Host` de su dirección
pública. Y el panel solo responde a nombres que conoce: ponga el nombre público en
`ALLOWED_HOSTS`, o responderá **421** (las direcciones IP, los nombres sin punto y la
dirección pública del inicio de sesión único ya se aceptan).
