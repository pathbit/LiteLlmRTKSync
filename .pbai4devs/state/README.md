---
description: Local kit state and shared project decisions.
---

# State

`agentdevkit.json` and `derived.json` record selection, ownership, and files
generated on this machine. They are local and ignored; do not edit them by hand.

The product decisions in `configuration/STATE.md`, when the project flow creates
them, are shared sources and can be versioned. Start from the
[configuration template](../templates/configuration/TEMPLATE.md).

An installation upgraded from an earlier version keeps using
`.pbai4devs/state/configuracao/ESTADO.md` when that file exists; never create
both files.
