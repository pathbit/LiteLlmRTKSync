---
name: create-rule
description: Creates or updates shared rules and their pointers.
---

# Create rule

Define the purpose, context and activation. Create or update
`.pbai4devs/rules/<name>/RULE.md` with `description` and explicit activation.
Preserve scopes and map differences without silently widening activation.
Choose the `trigger` of the shared source to fit its scope:
`always_on`, `model_decision`, `glob` or `manual`. The description guides
`model_decision`, and `glob` requires `globs`.
Keep adaptations for other clients in YAML files next to the source. The
manifest is generated; do not edit it by hand. Check the values in the
[compatibility guide](../../../COMPATIBILITY.md).

Update the index and guide, follow the quality rule, and finish with
`sync-agents`, including after renaming or removing rules. Check
activation when possible and say when the source has to be read explicitly.
