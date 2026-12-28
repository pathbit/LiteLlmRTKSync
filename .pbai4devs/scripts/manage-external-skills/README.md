---
description: Installs and checks external skills from the reviewed catalog.
---

# Manage external skills

Use Node.js 24+ and set up the CLI with
`node .pbai4devs/tools/skills/SCRIPT.mjs install`. The commands take an ID from
the [catalog](../../external-skills/CATALOG.json):

```console
node .pbai4devs/scripts/manage-external-skills/SCRIPT.mjs list
node .pbai4devs/scripts/manage-external-skills/SCRIPT.mjs discover cloudflare-web-perf
node .pbai4devs/scripts/manage-external-skills/SCRIPT.mjs install cloudflare-web-perf
node .pbai4devs/scripts/manage-external-skills/SCRIPT.mjs check cloudflare-web-perf
node .pbai4devs/scripts/manage-external-skills/SCRIPT.mjs read cloudflare-web-perf
```

`list`, `check`, and `read` do not access the network. `discover` lists the
pinned source using the official CLI. `install` reuses the verified copy;
`update <id>` applies the reviewed pin from the catalog or restores locally
changed content. Review origin, license, and instructions before changing an
entry to `reviewed`.

In the CLI of the installed kit, set up the prerequisite with
`agentdevkit plugins install skills`. Use `plugins info <id>` to see the origin
and review status, and `plugins install <id>` or `plugins check <id>` to work on
the reviewed entry. Candidate entries are for evaluation.

Downloads use `skills add` with `--agent universal --copy --yes`, in an isolated
folder. The manager checks origin, SHA, path, and content; it preserves the
previous installation when setup fails. It does not call `skills update`, does
not run skill scripts, and does not change the catalog or the mirrors.
The `.agents/skills` subfolder inside the download is the format of the
universal CLI; it stays in the `.pbai4devs` cache and does not occupy the
project's `.agents` mirror.
