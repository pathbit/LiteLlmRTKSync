---
description: Generic entry points used by the installer and the project tests.
status: template
---

# Agent entry points

The installer generates [AGENTS](AGENTS.md), [CLAUDE](CLAUDE.md), and
[GEMINI](GEMINI.md) according to the chosen clients. Entry files written by
people are preserved; only old blocks identified as the kit's are migrated.
The templates point to the shared source. The simulator uses these entry files
to represent a real installation.
