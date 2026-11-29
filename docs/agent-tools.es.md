# Inicio rápido para agentes

[Português do Brasil](agent-tools.md) · [English](agent-tools.en.md)

## Requisitos previos

- **Obligatorio para ambos kits.** Instala [Node.js 24 LTS o posterior](https://nodejs.org/es/download). La distribución oficial incluye `npm` y `npx`. En Windows, usa como mínimo 24.13.1 en la serie 24 LTS. Comprueba con `node -v` y `npx --version`.
- **Para usar los modelos.** Instala [OpenCode 2](https://opencode.ai/docs/) y comprueba con `opencode --version`. Puedes ejecutar la vista previa de AgentModelKit solo con Node.js.
- **Para clonar o ejecutar el código directamente desde GitHub.** Instala [Git](https://git-scm.com/downloads).

Ejecuta los ejemplos desde la raíz del repositorio. npmjs es la fuente principal de ambos kits y `npx` ejecuta cada CLI sin instalación global.

## Seleccionar agentes con AgentDevKit

```console
npx --yes --ignore-scripts @pathbit/agentdevkit@0.0.42 init --lang es --purpose agents
```

El ejemplo selecciona español y la configuración de agentes. Usa las flechas para navegar, **Espacio** para seleccionar clientes y **Enter** para confirmar. El repositorio incluye las referencias de Codex y los recursos compartidos en `.pbai4devs`. La selección de clientes se guarda en la copia local.

Para cambiar la selección después de la configuración inicial, ejecuta el primer comando de abajo. Ejecuta `doctor` para comprobar la configuración. En la configuración inicial, usa `@latest` para ejecutar la versión estable actual o indica el número para reproducir la configuración con la versión probada.

```console
npx --yes --ignore-scripts @pathbit/agentdevkit@0.0.42 agents --select
npx --yes --ignore-scripts @pathbit/agentdevkit@0.0.42 doctor
npx --yes --ignore-scripts @pathbit/agentdevkit@latest init --lang es --purpose agents
```

Después de `init`, ejecuta `agents` sin opciones para ver los clientes seleccionados. `doctor` comprueba los recursos compartidos y las referencias de la copia local. Para ver el plan antes de aplicarlo, ejecuta este comando.

```console
npx --yes --ignore-scripts @pathbit/agentdevkit@0.0.42 init --lang es --purpose agents --agents codex --dry-run
```

La vista previa debe listar los recursos que se van a crear o actualizar.

## Configurar modelos con AgentModelKit

El ejemplo configura los modelos de OpenCode Console para el proyecto actual. Mantén `OPENCODE_API_KEY` en el entorno de OpenCode. La CLI guarda la referencia a la variable y la clave permanece en el entorno. Añade `--dry-run` al comando `npx` de abajo para ver los cambios previstos.

```console
npx --yes --ignore-scripts @pathbit/agentmodelkit@0.0.3 add --providers opencode --tiers payg --targets opencode --project-dir . --no-save-key --yes
```

Con `--dry-run`, la salida muestra la cantidad de modelos seleccionados y el destino `.opencode/opencode.json`. El kit escribe la configuración cuando aplicas el comando. Ejecuta `opencode models --standalone` desde la raíz y comprueba que aparezca la selección. En OpenCode, usa `/models` para elegir un modelo. La configuración y las copias de seguridad de ModelKit en `.opencode` se guardan en la copia local.

Con `OPENCODE_API_KEY` en el entorno, ejecuta el asistente para elegir un plan de OpenCode y los modelos en la terminal. Sustituye `@latest` por `@0.0.3` para repetir la selección con la versión probada.

```console
npx --yes --ignore-scripts @pathbit/agentmodelkit@latest opencode --targets opencode --project-dir . --no-save-key
```

## Ejecutar con pnpm o Yarn

Si prefieres otro gestor de paquetes, instala [pnpm](https://pnpm.io/installation) o [Yarn moderno](https://yarnpkg.com/getting-started/install). `dlx` ejecuta el paquete en un entorno temporal. Comprueba primero la versión y luego sustituye `--version` por los argumentos de los ejemplos anteriores.

### pnpm

```console
pnpm dlx @pathbit/agentdevkit@0.0.42 --version
pnpm dlx @pathbit/agentmodelkit@0.0.3 --version
```

### Yarn

```console
yarn dlx -p @pathbit/agentdevkit@latest agentdevkit --version
yarn dlx -p @pathbit/agentmodelkit@latest agentmodelkit --version
```

Yarn puede poner en cuarentena una versión recién publicada. Durante ese intervalo, `@latest` puede resolver una versión anterior y un número fijo puede devolver `YN0016`. Comprueba la versión que se muestra. Usa los ejemplos de `npx` anteriores para ejecutar la versión recién publicada si la política de tu proyecto lo permite. [Política de antigüedad de Yarn](https://yarnpkg.com/configuration/yarnrc#npmMinimalAgeGate)

## Ejecutar desde GitHub

Usa el archivo `.tgz` de una versión concreta. Si tienes Git instalado, también puedes probar el código en desarrollo de la rama `main`. npm 12 o posterior necesita `--allow-remote=root` para el archivo remoto y `--allow-git=root` para el origen Git. Con npm 11 o anterior, omite esas opciones. [Opciones de origen de npm](https://docs.npmjs.com/cli/v12/commands/npm-install/#allow-remote)

```console
npx --yes --ignore-scripts --allow-remote=root https://github.com/pathbit/AgentDevKit/releases/download/v0.0.42/agentdevkit-0.0.42.tgz --version
npx --yes --ignore-scripts --allow-remote=root https://github.com/pathbit/AgentModelKit/releases/download/v0.0.3/agentmodelkit-0.0.3.tgz --version

npx --yes --ignore-scripts --allow-git=root "git+https://github.com/pathbit/AgentDevKit.git#main" --version
npx --yes --ignore-scripts --allow-git=root "git+https://github.com/pathbit/AgentModelKit.git#main" --version
```

Paquetes en npmjs. [AgentDevKit](https://www.npmjs.com/package/@pathbit/agentdevkit) · [AgentModelKit](https://www.npmjs.com/package/@pathbit/agentmodelkit)

Versiones en GitHub. [AgentDevKit](https://github.com/pathbit/AgentDevKit/releases/latest) · [AgentModelKit](https://github.com/pathbit/AgentModelKit/releases/latest)

Guías completas. [AgentDevKit](https://github.com/pathbit/AgentDevKit/blob/main/README.es.md) · [AgentModelKit](https://github.com/pathbit/AgentModelKit/blob/main/README.es.md)
