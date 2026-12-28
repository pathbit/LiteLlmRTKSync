# Coherencia de los límites

[English](Rate-Limit-Coherence.md) | [Português (Brasil)](Rate-Limit-Coherence-pt-BR.md) | Español

Esta es la regla por la que existe el proyecto.

LiteLLM aplica límites en tres niveles: la **clave**, el **equipo** al que pertenece y el techo que
declare la propia plataforma. En el momento de la petición gana el **más restrictivo** de ellos. Lo que
*no* hace es comprobar que concuerden cuando los configura.

## Lo que se verificó

Contra un proxy real, no un mock:

```
team 'restricted-team'  rpm_limit = 60
key  'key-above-cap'     rpm_limit = 600   ← aceptada sin quejarse
```

La clave se crea, el registro dice 600 y el operador cree que tiene 600. Cada petición se mide contra
60. Nada en el proxy, en la interfaz ni en la API dice lo contrario. El número del registro es
simplemente ficción.

Reportado en el upstream: [BerriAI/litellm#40866](https://github.com/BerriAI/litellm/issues/40866).

## La regla

Una frase, aplicada campo a campo:

> **Ningún nivel puede declarar un valor mayor que el del nivel superior.**
> **clave ≤ equipo ≤ valor por defecto de la plataforma.**

Una clave que pertenece a un equipo se compara solo con su equipo, y el equipo con la plataforma. Una
clave sin equipo se compara con la plataforma. Cuando el nivel superior no declara ningún valor para un
campo, la clave se lista como sin techo para él, incluso cuando `PLATFORM_*` está definida y es el
equipo el que dejó el campo vacío.

Cuatro campos llevan un techo, y cada uno se comprueba por separado:

| Campo | Qué limita |
| :--- | :--- |
| `rpm_limit` | Peticiones por minuto |
| `tpm_limit` | Tokens por minuto |
| `max_parallel_requests` | Peticiones simultáneas |
| `max_budget` | Gasto en el periodo del presupuesto |

Una clave puede declarar un valor *menor* que el de su equipo: es un ajuste deliberado, y nunca se
informa. El hallazgo solo se genera cuando el valor declarado es **mayor** que el techo que realmente
se aplicará, o cuando es cero.

## Cero es un límite de cero

Un `0` en `max_budget`, `rpm_limit`, `tpm_limit` o `max_parallel_requests` de una clave o un equipo es
un límite de cero, no la ausencia de límite. Medido en LiteLLM 1.115.0: una clave con `max_budget: 0`
recibe HTTP 422 "Budget has been exceeded", y una clave con `rpm_limit: 0` recibe HTTP 429 en cada
petición. `tpm_limit`, `max_parallel_requests` y un cero en un equipo siguen aquí la misma regla, pero
no se midieron en vivo.

Por eso un cero se informa como un hallazgo de severidad `incoherent`:

```
[limit] max_budget: key 'zeroed-key' declares 0 — a limit of zero: the gateway refuses every request of this key
```

Un campo ausente o nulo sigue como *no declarado*. Un cero en `PLATFORM_RPM_LIMIT`,
`PLATFORM_TPM_LIMIT` o `PLATFORM_MAX_BUDGET` sigue significando *ningún techo declarado*: son ajustes
del sincronizador, no campos del gateway.

## El techo de la plataforma

El nivel superior viene del entorno, porque LiteLLM no tiene un campo para él:

```bash
PLATFORM_RPM_LIMIT=600
PLATFORM_TPM_LIMIT=200000
PLATFORM_MAX_BUDGET=500
```

Dejarlas vacías es **una elección, no un error**. `--status` lista una clave sin nada encima como
`[UNCAPPED  ]` para ese campo, el código de salida sigue siendo `0` y la clave se sigue comparando con
su equipo.

Aquí es donde aterriza el requisito de inquilino frente a plataforma: el valor por inquilino es el techo
del equipo, el de toda la plataforma es `PLATFORM_*`, y a un inquilino nunca se le permite declarar por
encima de la plataforma. Ningún gateway aplica `PLATFORM_*`: un hallazgo contra él significa que el
valor declarado incumple esta política y sigue siendo el que rige.

## Cómo es un hallazgo

Cada hallazgo nombra el campo, los dos valores y la consecuencia, nunca solo "incoherente":

```
[limit] rpm_limit: key 'key-above-cap' declares 600, above the cap of 60
of team 'restricted-team' — in practice the cap applies, not what the key says
```

Una clave sin alias se identifica por su token, **enmascarado** hasta los últimos seis caracteres. Una
clave es una credencial; imprimirla entera para diagnosticar un límite cambiaría un problema por otro
peor.

## En CI

`--status` sale con `1` cuando encuentra un límite incoherente o un límite de cero, y con `2` cuando no
se pudo leer el proxy o la configuración no es válida:

```bash
litellmrtksync --status --url http://127.0.0.1:8083
```

Eso lo hace utilizable como control: un pull request que introduce una clave por encima del techo de su
equipo falla en el pipeline en lugar de descubrirse en producción.

## Lo que no hace

Nunca corrige el número. Bajar el límite de una clave cambia lo que un usuario real puede hacer, y esa
decisión es de quien opera la plataforma, a través de las pantallas del propio LiteLLM.
