# Início rápido para agentes

[English](agent-tools.md) | Português (Brasil) | [Español](agent-tools.es.md)

## Pré-requisitos

- **Obrigatório para os kits.** Instale [Node.js 24 LTS ou superior](https://nodejs.org/pt/download). A distribuição oficial inclui `npm` e `npx`. No Windows, use no mínimo 24.13.1 na série 24 LTS. Confira com `node -v` e `npx --version`.
- **Para usar os modelos.** Instale o [OpenCode 2](https://opencode.ai/docs/) e confira com `opencode --version`. A prévia do AgentModelKit pode rodar só com Node.js.
- **Para clonar ou rodar o código direto do GitHub.** Instale [Git](https://git-scm.com/downloads).

Execute os exemplos na raiz do repositório. As receitas de modelos usam o pacote npmjs e o `npx` executa a CLI sem instalação global.

## Restaurar os apontamentos do AgentDevKit

O arquivo [.pbai4devs/project.json](../.pbai4devs/project.json) registra o idioma português e o cliente Codex. Com [Node.js 24 LTS ou posterior](https://nodejs.org/pt/download), execute na raiz do clone:

```console
node .pbai4devs/scripts/sync-agents/SCRIPT.mjs
node .pbai4devs/scripts/sync-agents/SCRIPT.mjs --check
git status -s
```

Em um clone limpo, `git status -s` deve ficar sem saída. Para verificar os apontamentos, siga o [guia oficial de sincronização do AgentDevKit](https://github.com/pathbit/AgentDevKit/blob/main/.pbai4devs/scripts/sync-agents/README.md).

A sincronização recria `AGENTS.md`, `.agents/` e `.codex/` no checkout. O Git ignora esses arquivos. As referências locais do Copilot em `.github` também ficam ignoradas, e a infraestrutura do GitHub fica versionada. Para mudar a seleção compartilhada, revise o manifesto e repita a sincronização.

## Configurar modelos com o AgentModelKit

O exemplo configura os modelos do OpenCode Console no projeto atual. Mantenha `OPENCODE_API_KEY` no ambiente do OpenCode. A CLI grava somente a referência à variável, sem guardar a chave. Para ver o plano primeiro, acrescente `--dry-run` ao comando `npx` abaixo.

```console
npx --yes --ignore-scripts @pathbit/agentmodelkit@0.0.4 add --providers opencode --tiers payg --targets opencode --project-dir . --no-save-key --yes
```

Com `--dry-run`, a saída mostra a quantidade de modelos selecionados e o destino `.opencode/opencode.json`. Quando aplicar, o kit grava a configuração. Rode `opencode models --standalone` na raiz e confira se a seleção aparece. No OpenCode, use `/models` para escolher um modelo. A configuração e os backups do ModelKit em `.opencode` ficam no checkout local.

Com `OPENCODE_API_KEY` no ambiente, use o assistente para escolher o plano do OpenCode e os modelos no terminal. Troque `@latest` por `@0.0.4` para repetir essa seleção com a versão validada.

```console
npx --yes --ignore-scripts @pathbit/agentmodelkit@latest opencode --targets opencode --project-dir . --no-save-key
```

## Rodar com pnpm ou Yarn

Se preferir outro gerenciador, instale [pnpm](https://pnpm.io/installation) ou [Yarn moderno](https://yarnpkg.com/getting-started/install). O `dlx` executa o pacote em um ambiente temporário. Confira a versão antes de usar os argumentos do exemplo de modelos. Para restaurar os apontamentos do projeto, use o comando local acima.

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

Uma versão recém-publicada pode estar em quarentena no Yarn. Nesse intervalo, `@latest` pode selecionar uma versão anterior e um número fixo pode retornar `YN0016`. Confira a versão exibida. Use o `npx` dos exemplos acima para executar a versão recém-publicada, se a política do seu projeto permitir. [Política de idade do Yarn](https://yarnpkg.com/configuration/yarnrc#npmMinimalAgeGate)

## Executar pelo GitHub

Use o arquivo `.tgz` de uma release específica. Com Git instalado, também é possível testar o código em desenvolvimento da branch `main`. O npm 12 ou posterior precisa de `--allow-remote=root` para o arquivo remoto e de `--allow-git=root` para a origem Git. No npm 11 ou anterior, omita essas opções. [Opções de origem do npm](https://docs.npmjs.com/cli/v12/commands/npm-install/#allow-remote)

```console
npx --yes --ignore-scripts --allow-remote=root https://github.com/pathbit/AgentDevKit/releases/download/v0.1.0/agentdevkit-0.1.0.tgz --version
npx --yes --ignore-scripts --allow-remote=root https://github.com/pathbit/AgentModelKit/releases/download/v0.0.4/agentmodelkit-0.0.4.tgz --version

npx --yes --ignore-scripts --allow-git=root "git+https://github.com/pathbit/AgentDevKit.git#main" --version
npx --yes --ignore-scripts --allow-git=root "git+https://github.com/pathbit/AgentModelKit.git#main" --version
```

Pacotes no npmjs. [AgentDevKit](https://www.npmjs.com/package/@pathbit/agentdevkit) · [AgentModelKit](https://www.npmjs.com/package/@pathbit/agentmodelkit)

Releases no GitHub. [AgentDevKit](https://github.com/pathbit/AgentDevKit/releases/latest) · [AgentModelKit](https://github.com/pathbit/AgentModelKit/releases/latest)

Guias completos. [AgentDevKit](https://github.com/pathbit/AgentDevKit/blob/main/README.pt-BR.md) · [AgentModelKit](https://github.com/pathbit/AgentModelKit/blob/main/README.pt-BR.md)
