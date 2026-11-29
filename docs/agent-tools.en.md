# Agent tools quick start

[Português do Brasil](agent-tools.md) · [Español](agent-tools.es.md)

## Prerequisites

- **Required for both kits.** Install [Node.js 24 LTS or later](https://nodejs.org/en/download). The official distribution includes `npm` and `npx`. On Windows, use at least 24.13.1 in the 24 LTS series. Check with `node -v` and `npx --version`.
- **To use the models.** Install [OpenCode 2](https://opencode.ai/docs/) and check with `opencode --version`. You can run the AgentModelKit preview with just Node.js.
- **To clone or run the code directly from GitHub.** Install [Git](https://git-scm.com/downloads).

Run the examples from the repository root. npmjs is the primary source for both kits, and `npx` runs each CLI without a global install.

## Select agents with AgentDevKit

```console
npx --yes --ignore-scripts @pathbit/agentdevkit@0.0.42 init --lang en --purpose agents
```

The example selects English and agent setup. Use the arrow keys to navigate, **Space** to select clients, and **Enter** to confirm. The repository includes Codex references and shared resources in `.pbai4devs`. Your client selection stays in the local checkout.

To change the selection after initial setup, run the first command below. Run `doctor` to check the setup. For initial setup, use `@latest` for the current stable release or pin the version to reproduce the tested setup.

```console
npx --yes --ignore-scripts @pathbit/agentdevkit@0.0.42 agents --select
npx --yes --ignore-scripts @pathbit/agentdevkit@0.0.42 doctor
npx --yes --ignore-scripts @pathbit/agentdevkit@latest init --lang en --purpose agents
```

After `init`, run `agents` without flags to see the selected clients. `doctor` checks the shared resources and checkout references. To see the plan before applying it, run this command.

```console
npx --yes --ignore-scripts @pathbit/agentdevkit@0.0.42 init --lang en --purpose agents --agents codex --dry-run
```

The preview should list resources to create or update.

## Configure models with AgentModelKit

This example configures OpenCode Console models for the current project. Keep `OPENCODE_API_KEY` in the OpenCode environment. The CLI writes the variable reference and leaves the key in the environment. Add `--dry-run` to the `npx` command below to preview the changes.

```console
npx --yes --ignore-scripts @pathbit/agentmodelkit@0.0.3 add --providers opencode --tiers payg --targets opencode --project-dir . --no-save-key --yes
```

With `--dry-run`, the output shows the number of selected models and the destination `.opencode/opencode.json`. The kit writes the configuration when you apply the command. Run `opencode models --standalone` from the root and check that the selection appears. In OpenCode, use `/models` to select one. The ModelKit configuration and backups in `.opencode` stay in the local checkout.

With `OPENCODE_API_KEY` in the environment, run the wizard to select an OpenCode plan and models in the terminal. Replace `@latest` with `@0.0.3` to repeat the selection with the tested version.

```console
npx --yes --ignore-scripts @pathbit/agentmodelkit@latest opencode --targets opencode --project-dir . --no-save-key
```

## Run with pnpm or Yarn

If you prefer another package manager, install [pnpm](https://pnpm.io/installation) or [modern Yarn](https://yarnpkg.com/getting-started/install). `dlx` runs the package in a temporary environment. Check the version first, then replace `--version` with the arguments from the examples above.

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

Yarn may quarantine a newly published version. During that window, `@latest` can resolve to an earlier version and an exact pin can return `YN0016`. Check the version shown. Use the `npx` examples above to run the newly published version if your project policy allows it. [Yarn age policy](https://yarnpkg.com/configuration/yarnrc#npmMinimalAgeGate)

## Run from GitHub

Use the `.tgz` file from a specific release. With Git installed, you can also try the development code on `main`. npm 12 or later needs `--allow-remote=root` for the remote file and `--allow-git=root` for the Git source. With npm 11 or earlier, omit those options. [npm source options](https://docs.npmjs.com/cli/v12/commands/npm-install/#allow-remote)

```console
npx --yes --ignore-scripts --allow-remote=root https://github.com/pathbit/AgentDevKit/releases/download/v0.0.42/agentdevkit-0.0.42.tgz --version
npx --yes --ignore-scripts --allow-remote=root https://github.com/pathbit/AgentModelKit/releases/download/v0.0.3/agentmodelkit-0.0.3.tgz --version

npx --yes --ignore-scripts --allow-git=root "git+https://github.com/pathbit/AgentDevKit.git#main" --version
npx --yes --ignore-scripts --allow-git=root "git+https://github.com/pathbit/AgentModelKit.git#main" --version
```

Packages on npmjs. [AgentDevKit](https://www.npmjs.com/package/@pathbit/agentdevkit) · [AgentModelKit](https://www.npmjs.com/package/@pathbit/agentmodelkit)

GitHub Releases. [AgentDevKit](https://github.com/pathbit/AgentDevKit/releases/latest) · [AgentModelKit](https://github.com/pathbit/AgentModelKit/releases/latest)

Full guides. [AgentDevKit](https://github.com/pathbit/AgentDevKit/blob/main/README.en.md) · [AgentModelKit](https://github.com/pathbit/AgentModelKit/blob/main/README.en.md)
