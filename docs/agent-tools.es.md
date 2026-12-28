# Inicio rápido para agentes

[English](agent-tools.md) | [Português (Brasil)](agent-tools.pt-BR.md) | Español

## Requisitos previos

- **Obligatorio para ambos kits.** Instala [Node.js 24 LTS o posterior](https://nodejs.org/es/download). La distribución oficial incluye `npm` y `npx`. En Windows, usa como mínimo 24.13.1 en la serie 24 LTS. Comprueba con `node -v` y `npx --version`.
- **Para usar los modelos.** Instala [OpenCode 2](https://opencode.ai/docs/) y comprueba con `opencode --version`. Puedes ejecutar la vista previa de AgentModelKit solo con Node.js.
- **Para clonar o ejecutar el código directamente desde GitHub.** Instala [Git](https://git-scm.com/downloads).

Ejecuta los ejemplos desde la raíz del repositorio. La configuración de modelos usa el paquete de npmjs y `npx` ejecuta la CLI sin instalación global.

## Restaurar las referencias de AgentDevKit

El archivo [.pbai4devs/project.json](../.pbai4devs/project.json) selecciona portugués y el cliente Codex. Con [Node.js 24 LTS o posterior](https://nodejs.org/es/download), ejecuta estos comandos desde la raíz del clon:

```console
node .pbai4devs/scripts/sync-agents/SCRIPT.mjs
node .pbai4devs/scripts/sync-agents/SCRIPT.mjs --check
git status -s
```

En un clon limpio, `git status -s` debe terminar sin mostrar cambios. Para verificar las referencias generadas, sigue la [guía oficial de sincronización de AgentDevKit](https://github.com/pathbit/AgentDevKit/blob/main/.pbai4devs/scripts/sync-agents/README.md).

La sincronización restaura `AGENTS.md`, `.agents/` y `.codex/` en la copia de trabajo. Git ignora esos archivos. Git también ignora las referencias locales de Copilot en `.github` y versiona la infraestructura de GitHub. Para cambiar la selección compartida, revisa el manifiesto y sincroniza de nuevo.

## Configurar modelos con AgentModelKit

El ejemplo configura los modelos de OpenCode Console para el proyecto actual. Mantén `OPENCODE_API_KEY` en el entorno de OpenCode. La CLI guarda la referencia a la variable y la clave permanece en el entorno. Añade `--dry-run` al comando `npx` de abajo para ver los cambios previstos.

```console
npx --yes --ignore-scripts @pathbit/agentmodelkit@0.0.4 add --providers opencode --tiers payg --targets opencode --project-dir . --no-save-key --yes
```

Con `--dry-run`, la salida muestra la cantidad de modelos seleccionados y el destino `.opencode/opencode.json`. El kit escribe la configuración cuando aplicas el comando. Ejecuta `opencode models --standalone` desde la raíz y comprueba que aparezca la selección. En OpenCode, usa `/models` para elegir un modelo. La configuración y las copias de seguridad de ModelKit en `.opencode` se guardan en la copia local.

Con `OPENCODE_API_KEY` en el entorno, ejecuta el asistente para elegir un plan de OpenCode y los modelos en la terminal. Sustituye `@latest` por `@0.0.4` para repetir la selección con la versión probada.

```console
npx --yes --ignore-scripts @pathbit/agentmodelkit@latest opencode --targets opencode --project-dir . --no-save-key
```

## Ejecutar con pnpm o Yarn

Si prefieres otro gestor de paquetes, instala [pnpm](https://pnpm.io/installation) o [Yarn moderno](https://yarnpkg.com/getting-started/install). El comando `dlx` ejecuta el paquete en un entorno temporal. Comprueba la versión antes de usar los argumentos del ejemplo de modelos. Para restaurar las referencias del proyecto, usa el comando local anterior.

### pnpm

```console
pnpm dlx @pathbit/agentdevkit@0.1.0 --version
pnpm dlx @pathbit/agentmodelkit@0.0.4 --version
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
npx --yes --ignore-scripts --allow-remote=root https://github.com/pathbit/AgentDevKit/releases/download/v0.1.0/agentdevkit-0.1.0.tgz --version
npx --yes --ignore-scripts --allow-remote=root https://github.com/pathbit/AgentModelKit/releases/download/v0.0.4/agentmodelkit-0.0.4.tgz --version

npx --yes --ignore-scripts --allow-git=root "git+https://github.com/pathbit/AgentDevKit.git#main" --version
npx --yes --ignore-scripts --allow-git=root "git+https://github.com/pathbit/AgentModelKit.git#main" --version
```

Paquetes en npmjs. [AgentDevKit](https://www.npmjs.com/package/@pathbit/agentdevkit) · [AgentModelKit](https://www.npmjs.com/package/@pathbit/agentmodelkit)

Versiones en GitHub. [AgentDevKit](https://github.com/pathbit/AgentDevKit/releases/latest) · [AgentModelKit](https://github.com/pathbit/AgentModelKit/releases/latest)

Guías completas. [AgentDevKit](https://github.com/pathbit/AgentDevKit/blob/main/README.es.md) · [AgentModelKit](https://github.com/pathbit/AgentModelKit/blob/main/README.es.md)
