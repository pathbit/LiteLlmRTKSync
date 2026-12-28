# Probar por dónde sale realmente el tráfico

[English](Egress-Testing.md) | [Português (Brasil)](Egress-Testing-pt-BR.md) | Español

Vincular una cuenta a un proxy es fácil de configurar y difícil de verificar. El
panel muestra el vínculo, la prueba del pool dice OK, y nada de eso responde a la
pregunta que importa: **cuando el proxy cae, ¿el gateway se detiene, o sale en
silencio por la dirección de la propia máquina, llevando el token de la cuenta?**

La diferencia entre esas dos respuestas es la diferencia entre el aislamiento y la
apariencia de aislamiento. Esta página es un banco de pruebas que la responde de
forma empírica.

---

## El banco

```bash
docker compose -f docker-compose.egress-test.yml up -d
tools/check_egress.sh
docker compose -f docker-compose.egress-test.yml down -v
```

Tres contenedores, ninguno de los cuales toca internet:

| Contenedor | Dirección | Papel |
| :--- | :--- | :--- |
| `litellmrtk-proxy-a` | `10.77.33.11` | un proxy HTTP |
| `litellmrtk-proxy-b` | `10.77.33.12` | un segundo, para poder distinguir "salió por *un* proxy" de "salió por *este* proxy" |
| `litellmrtk-echo` | `10.77.33.20` | el árbitro: responde con la dirección de origen que vio |

El árbitro es lo que hace esto verificable. Devuelve JSON con cuatro claves. Los
valores de abajo muestran la forma; no se capturaron de una ejecución, porque la
imagen de Squid del banco no se arrancó para esta página:

```json
{"seen_from": "10.77.33.11", "path": "/via-a", "via": "1.1 squid/6.13", "forwarded_for": "10.77.33.1"}
```

`seen_from` es lo que importa: sin adivinar, sin un servicio de IP de terceros, sin
depender de la suerte de la red.

## Qué comprueba el script

1. **El banco responde** — el árbitro y los dos proxies contestan.
2. **Línea base** — sin proxy, el árbitro ve la dirección de la máquina.
3. **A través de un proxy** — el árbitro ve en cambio la dirección *del proxy*.
4. **Dos proxies, dos direcciones** — lo que hace posible una cuenta por dirección.
5. **Proxy caído** — la petición tiene que **fallar**. Si todavía tiene éxito,
   salió directa, y esa es la fuga silenciosa.
6. **Proxy de vuelta** — la salida vuelve con él.

El paso 5 es el único que separa el aislamiento de su apariencia.

## Apuntarlo a un gateway real

El script, tal como se entrega, maneja `curl`, lo que verifica el propio banco. Para
medir la decisión **del gateway**, configure el proxy en el gateway y deje que haga
la petición:

**LiteLLM no tiene API de pool de proxies.** Nada de la superficie de administración
que lee este proyecto (vea [Arquitectura](Architecture-es.md)) registra una dirección
de salida, y no hay ningún vínculo por cuenta que configurar. Lo que LiteLLM respeta
es el entorno de proxy del proceso completo del contenedor en el que se ejecuta, lo
que significa que hay un solo proxy para toda la instancia, y ningún modelo ni ninguna
clave tiene uno
propio:

```bash
# 1. declare el proxy en el compose, bajo el servicio litellmrtk-router.
#    Tiene que ir en el archivo y no en un contenedor en ejecución: el entorno
#    de un contenedor no se puede cambiar después de arrancar.
environment:
  - HTTPS_PROXY=http://10.77.33.11:3128
  - HTTP_PROXY=http://10.77.33.11:3128
  - NO_PROXY=localhost,127.0.0.1,litellmrtk-9router

# 2. recréelo
docker compose -f docker-compose.example.yml up -d --force-recreate litellmrtk-router

# 3. ponga el gateway en la red del banco. Después de recrear, no antes: el
#    contenedor nuevo solo se une a las redes que declara el archivo compose.
docker network connect litellmrtksync-egress-net litellmrtk-router

# 4. observe el registro del proxy mientras pasa tráfico
docker logs -f litellmrtk-proxy-a
```

`NO_PROXY` forma parte del ajuste. Solo con las dos variables de proxy, LiteLLM
v1.115.0 no arrancó: envió al proxy las peticiones destinadas a su propio motor de
base de datos en `127.0.0.1`, y el contenedor terminó con
`Application startup failed`. La comprobación de salud del archivo compose también
fue al proxy. `litellmrtk-9router` está en la lista porque el encadenamiento hasta él
es `http://` sin cifrar en la red propia del stack: sin el nombre ahí, el proxy
recibió esas peticiones, no pudo resolver el nombre, y el chat falló. Solo se midió
ese nombre. Un encadenamiento con el gateway de otro stack (`9rtk-router`,
`omnirtk-router`) también es `http://` sin cifrar por nombre, así que por el mismo
razonamiento su nombre debe ir en la lista; eso no se ejecutó. Ese 9Router es otro
contenedor: estas variables no dicen nada sobre por dónde salen sus propias
peticiones a los proveedores.

Una línea como `10.77.33.2 TCP_TUNNEL/200 CONNECT api.provider.com:443` es la
dirección del contenedor del gateway pasando por el proxy: el ajuste surtió efecto.
Lea el host de esa línea: LiteLLM v1.115.0 también pide al proxy
`raw.githubusercontent.com:443`, al arrancar para su mapa de precios de modelos y una
vez más en la primera petición a un modelo `anthropic/`, para un archivo de cabeceras
beta. Esas peticiones no dicen nada sobre el tráfico de proveedor. Para un destino
`http://` no hay
`CONNECT`:
el proxy recibe la propia petición, con su URL completa.

Después detenga el proxy y envíe tráfico otra vez. **Si la petición todavía tiene
éxito, el gateway recurrió a la salida directa.**

**LiteLLM v1.115.0 no recurrió a la salida directa**
(`ghcr.io/berriai/litellm:main-stable`, medido el 25/12/2026 y otra vez el
26/12/2026). Los papeles del banco se reconstruyeron en redes Docker internas, con un
proveedor falso como árbitro, que respondía en el formato del proveedor
(`litellmrtk-echo` no lo hace). El archivo compose y el script de arriba no se
ejecutaron contra el gateway, y no se llamó a ningún proveedor real. El gateway se
ejecutó con el entorno de `litellmrtk-router`, las tres variables de arriba y un
paquete de autoridades certificadoras que confía en el árbitro `https://` del banco:

- **proxy en marcha**: el árbitro vio la dirección del proxy, y el proxy registró el
  contenedor del gateway, en `/v1/chat/completions` (con o sin streaming),
  `/v1/embeddings`, `/v1/responses` y `/v1/messages`, para modelos `openai/` y
  `anthropic/`, sobre `http://` y `https://`. El rango del árbitro no marcó
  diferencia: privado (`10.77.33.0/24`) o no (`198.51.100.0/24`, reservado para
  documentación). Los nombres de variable en minúsculas dieron el mismo resultado;
- **proxy caído** (su contenedor detenido, o en ejecución con el puerto cerrado): cada
  una de esas peticiones falló con `500`, con un error de conexión en el mensaje
  (`Connection error.`, `Cannot connect to host …`). El registro del gateway cuenta
  dos reintentos; un oyente puesto en la dirección del proxy aceptó 3 conexiones por
  petición en la mayoría de las rutas, 6 en `/v1/messages` con streaming y 9 en
  embeddings. El árbitro no recibió nada, ni siquiera una conexión TCP;
- **proxy de vuelta**: el tráfico volvió a salir por él, sin reiniciar el gateway;
- **la comprobación de salud** que el sincronizador dispara en cada ciclo mientras
  `CREDENTIAL_CHECK_ENABLED=1`, el valor por defecto (`GET /health` hace que el
  gateway envíe una petición por modelo), siguió el mismo camino. Con el proxy caído
  todavía respondió `200`, con cada modelo detrás del proxy listado como no sano;
- con solo una de las dos variables definida, el esquema por sí solo no decidió. La
  primera petición a un host siguió su esquema: solo con `HTTPS_PROXY` un destino
  `http://` salió directo, y solo con `HTTP_PROXY` lo hizo un `https://`. Una petición
  posterior al mismo host por el otro esquema repitió esa primera respuesta en el
  chat de modelos `anthropic/` y en `/v1/responses`, y la comprobación de salud mostró
  la misma mezcla: solo con `HTTPS_PROXY`, un destino `https://` salió directo después
  de una petición `http://` al mismo host. El chat de modelos `openai/` y
  `/v1/messages` en modelos `anthropic/` siguieron el esquema en los dos órdenes.
  Defina las dos variables;
- en `NO_PROXY`, un nombre de host o una dirección exacta salieron directos. Un bloque
  (`198.51.100.0/24`) no en el chat, los embeddings, responses y la comprobación de
  salud, que siguieron usando el proxy, pero sí en `/v1/messages` para modelos
  `anthropic/`, que salió directo y siguió respondiendo con el proxy caído. Liste
  nombres y direcciones, no bloques.

**Una variable lo deshace todo.** Con `DISABLE_AIOHTTP_TRUST_ENV=True` en el mismo
contenedor, y las variables de proxy todavía definidas, cada una de esas peticiones
salió directa: el árbitro vio la dirección propia del gateway, el proxy no registró
ninguna petición de proveedor y tumbar el proxy no cambió nada.
`DISABLE_AIOHTTP_TRANSPORT=True`, `AIOHTTP_TRUST_ENV=True`, `LITELLM_HTTP2=True`
y `LITELLM_RUST` (`true` o `false`) no cambiaron el resultado.

No se midió: un proveedor real en internet, la imagen de Squid del banco y su línea
de registro, un proxy que pida contraseña ni las otras formas de desplegar LiteLLM
enumeradas en [Variantes de gateway](Gateway-Variants-es.md).

Un proxy para toda la instancia, y nunca uno por cuenta, es el techo de lo que le da
este ajuste: lo que deja de pasar por él lo decide el destino (los nombres y
direcciones de `NO_PROXY`), y nada en la superficie de administración que lee este
proyecto vincula una dirección por cuenta. Se probaron cinco claves en los
`litellm_params` de un modelo (`proxy`, `http_proxy`, `https_proxy`, `proxy_url`,
`proxies`), cada una apuntando al segundo proxy: ninguna cambió el camino, y en la
ruta de chat LiteLLM v1.115.0 reenvió cada una de ellas al proveedor dentro del cuerpo
de la petición. Así que dos cuentas que salgan por dos direcciones distintas no es algo
que se configure dentro de una instancia aquí, y, sea cual sea la disposición que
acabe teniendo, con esta página se comprueba que de verdad sale por donde usted cree.

## Lo que se midió contra 9Router

El pool de proxies y la opción `strictProxy` no existen en LiteLLM: pertenecen a 9Router, al que
este stack se encadena. En 9Router 0.6.5 (medido el 25/12/2026), con `strictProxy` activado y el proxy
detenido, el chat respondió `503` y el proveedor no vio ninguna petición. Con la opción desactivada, el chat
respondió `200` y salió directo: nada en la respuesta lo decía, y el único rastro fue
`[ProxyFetch] Proxy failed, falling back to direct` en el registro del gateway. Vea la
[página de pruebas de salida de red de 9RTKSync](https://github.com/pathbit/9RTKSync/blob/main/docs/wiki/Egress-Testing-es.md).

**El resultado de LiteLLM está arriba**, en *Apuntarlo a un gateway real*: v1.115.0,
medido el 25/12/2026 y otra vez el 26/12/2026. Otra versión, u otra forma de
desplegarlo, es otra medición: la respuesta vale más medida que supuesta.

Así que: **pruebe el camino que lleva su tráfico, no el que le ofrece el panel.** No
hacen la misma pregunta.
