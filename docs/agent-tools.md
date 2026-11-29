# Início rápido para agentes

[English](agent-tools.en.md) · [Español](agent-tools.es.md)

## Pré-requisitos

- **Obrigatório para os kits.** Instale [Node.js 24 LTS ou superior](https://nodejs.org/pt/download). A distribuição oficial inclui `npm` e `npx`. No Windows, use no mínimo 24.13.1 na série 24 LTS. Confira com `node -v` e `npx --version`.
- **Para usar os modelos.** Instale o [OpenCode 2](https://opencode.ai/docs/) e confira com `opencode --version`. A prévia do AgentModelKit pode rodar só com Node.js.
- **Para clonar ou rodar o código direto do GitHub.** Instale [Git](https://git-scm.com/downloads).

Execute os exemplos na raiz do repositório. O npmjs é o caminho principal dos dois kits e o `npx` executa a CLI sem instalação global.

## Selecionar agentes com o AgentDevKit

```console
npx --yes --ignore-scripts @pathbit/agentdevkit@0.0.42 init --lang pt --purpose agents
```

O exemplo define português e escolhe a configuração de agentes. Use as setas para navegar, **Espaço** para marcar os clientes e **Enter** para confirmar. O repositório inclui as referências do Codex e os recursos compartilhados em `.pbai4devs`. A seleção de clientes fica no checkout local.

Para mudar a seleção depois da configuração inicial, execute o primeiro comando abaixo. Confira a configuração com `doctor`. Na primeira configuração, use `@latest` para executar a versão estável atual ou fixe o número para repetir a configuração com a versão validada.

```console
npx --yes --ignore-scripts @pathbit/agentdevkit@0.0.42 agents --select
npx --yes --ignore-scripts @pathbit/agentdevkit@0.0.42 doctor
npx --yes --ignore-scripts @pathbit/agentdevkit@latest init --lang pt --purpose agents
```

Depois do `init`, rode `agents` sem opções para ver os clientes selecionados. O `doctor` verifica os recursos compartilhados e os apontamentos do checkout. Para conferir o plano antes de gravar, rode este comando.

```console
npx --yes --ignore-scripts @pathbit/agentdevkit@0.0.42 init --lang pt --purpose agents --agents codex --dry-run
```

A prévia deve listar os recursos a criar ou atualizar.

## Configurar modelos com o AgentModelKit

O exemplo configura os modelos do OpenCode Console no projeto atual. Mantenha `OPENCODE_API_KEY` no ambiente do OpenCode. A CLI grava somente a referência à variável, sem guardar a chave. Para ver o plano primeiro, acrescente `--dry-run` ao comando `npx` abaixo.

```console
npx --yes --ignore-scripts @pathbit/agentmodelkit@0.0.3 add --providers opencode --tiers payg --targets opencode --project-dir . --no-save-key --yes
```

Com `--dry-run`, a saída mostra a quantidade de modelos selecionados e o destino `.opencode/opencode.json`. Quando aplicar, o kit grava a configuração. Rode `opencode models --standalone` na raiz e confira se a seleção aparece. No OpenCode, use `/models` para escolher um modelo. A configuração e os backups do ModelKit em `.opencode` ficam no checkout local.

Com `OPENCODE_API_KEY` no ambiente, use o assistente para escolher o plano do OpenCode e os modelos no terminal. Troque `@latest` por `@0.0.3` para repetir essa seleção com a versão validada.

```console
npx --yes --ignore-scripts @pathbit/agentmodelkit@latest opencode --targets opencode --project-dir . --no-save-key
```

## Rodar com pnpm ou Yarn

Se preferir outro gerenciador, instale [pnpm](https://pnpm.io/installation) ou [Yarn moderno](https://yarnpkg.com/getting-started/install). O `dlx` executa o pacote em um ambiente temporário. Confira primeiro a versão e depois troque `--version` pelos argumentos dos exemplos acima.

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

Uma versão recém-publicada pode estar em quarentena no Yarn. Nesse intervalo, `@latest` pode selecionar uma versão anterior e um número fixo pode retornar `YN0016`. Confira a versão exibida. Use o `npx` dos exemplos acima para executar a versão recém-publicada, se a política do seu projeto permitir. [Política de idade do Yarn](https://yarnpkg.com/configuration/yarnrc#npmMinimalAgeGate)

## Executar pelo GitHub

Use o arquivo `.tgz` de uma release específica. Com Git instalado, também é possível testar o código em desenvolvimento da branch `main`. O npm 12 ou posterior precisa de `--allow-remote=root` para o arquivo remoto e de `--allow-git=root` para a origem Git. No npm 11 ou anterior, omita essas opções. [Opções de origem do npm](https://docs.npmjs.com/cli/v12/commands/npm-install/#allow-remote)

```console
npx --yes --ignore-scripts --allow-remote=root https://github.com/pathbit/AgentDevKit/releases/download/v0.0.42/agentdevkit-0.0.42.tgz --version
npx --yes --ignore-scripts --allow-remote=root https://github.com/pathbit/AgentModelKit/releases/download/v0.0.3/agentmodelkit-0.0.3.tgz --version

npx --yes --ignore-scripts --allow-git=root "git+https://github.com/pathbit/AgentDevKit.git#main" --version
npx --yes --ignore-scripts --allow-git=root "git+https://github.com/pathbit/AgentModelKit.git#main" --version
```

Pacotes no npmjs. [AgentDevKit](https://www.npmjs.com/package/@pathbit/agentdevkit) · [AgentModelKit](https://www.npmjs.com/package/@pathbit/agentmodelkit)

Releases no GitHub. [AgentDevKit](https://github.com/pathbit/AgentDevKit/releases/latest) · [AgentModelKit](https://github.com/pathbit/AgentModelKit/releases/latest)

Guias completos. [AgentDevKit](https://github.com/pathbit/AgentDevKit/blob/main/README.md) · [AgentModelKit](https://github.com/pathbit/AgentModelKit/blob/main/README.md)
