# Correcciones en el upstream

[English](Upstream-Fixes.md) | [Português (Brasil)](Upstream-Fixes-pt-BR.md) | Español

Lo que se encontró en LiteLLM al construir este sincronizador, y lo que se reportó de vuelta.

La regla que seguimos: describir el comportamiento, mostrar cómo reproducirlo y nunca repetir una política de
un proveedor que no podamos verificar.

---

## Un límite de clave por encima del de su equipo se acepta en silencio

**Reportado:** [BerriAI/litellm#40866](https://github.com/BerriAI/litellm/issues/40866)

**Qué ocurre.** Una clave virtual puede declarar `rpm_limit=600` perteneciendo a un equipo con techo de
`rpm_limit=60`. La clave se crea, la API la devuelve, la interfaz muestra 600. Cada petición se mide contra
60.

**Por qué importa.** El techo más restrictivo del camino siempre gana, lo cual es correcto. Lo que falta es
cualquier señal de que los dos números no concuerdan. Quien configuró la clave cree haber provisionado 600, y
la diferencia solo aparece como un estrangulamiento sin explicación; en ese momento el registro y el
comportamiento dicen cosas distintas y nadie sabe en cuál confiar.

**Reproducción**, contra un proxy real:

```bash
curl -s -X POST "$LITELLM_URL/team/new" \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"team_alias":"restricted-team","rpm_limit":60}'

curl -s -X POST "$LITELLM_URL/key/generate" \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"key_alias":"key-above-cap","team_id":"<id>","rpm_limit":600}'
```

La segunda llamada tiene éxito. Sin advertencia, sin ningún campo marcado.

**Qué hace este proyecto al respecto.** Informa del desacuerdo, campo a campo, nombrando los dos valores y
cuál se aplica. Nunca corrige el número: bajar un límite cambia lo que un usuario real puede hacer, y esa
decisión es del operador. Vea [Coherencia de los límites](Rate-Limit-Coherence-es.md).

---

## `/model/info` responde 500 en una instalación sin modelos

**Qué ocurre.** Un proxy recién creado sin ningún modelo registrado devuelve **HTTP 500** en `/model/info`,
en lugar de 200 con una lista vacía.

**Por qué importa a un cliente.** "Sin modelos" es un estado perfectamente normal para una instalación que
alguien acaba de crear. Un cliente que trate cualquier 500 como un fallo rompe todo su ciclo justo en la
instalación que con más probabilidad se inspeccionará primero.

**Qué hace este proyecto al respecto.** `list_models()` devuelve una lista vacía ante 404 y 500, y cada
sección del ciclo se degrada de forma independiente: un `/model/info` que falla no impide que las
comprobaciones de claves y equipos informen.

---

## `/key/list` devuelve cadenas salvo que se pidan objetos

**Qué ocurre.** Sin `return_full_object=true`, el endpoint devuelve los identificadores de clave como cadenas
sueltas. Con él, objetos completos que incluyen `expires`, los campos de límite y la asociación de equipo.

**Por qué importa.** Cada comprobación de este proyecto necesita el objeto. Un cliente escrito contra la
respuesta por defecto no tiene, en silencio, nada que comparar e informa una instalación sana porque no
encontró problemas, cuando no pudo buscar ninguno.

**Qué hace este proyecto al respecto.** Siempre envía el parámetro, y pagina hasta el final en vez de suponer
que la primera página es todo el conjunto.

---

## No reportado, y por qué

**No hay OAuth de consumo que renovar.** Esto no es un error; es una diferencia de diseño respecto a los
gateways hermanos, y la razón por la que este proyecto comprueba en lugar de renovar. Está documentado en
[Home](Home-es.md) para que nadie llegue esperando una reparación de `expires_at` que no puede existir aquí.

**`0` como límite.** El proxy lo aplica como un límite de cero, que es lo que dice el registro, así que no hay
nada que corregir en el upstream. El sincronizador lo informa; vea
[Coherencia de los límites](Rate-Limit-Coherence-es.md).
