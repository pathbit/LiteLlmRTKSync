---
description: Keeps documents and examples consistent with a verified change.
---

# Update documentation

Input: the change, evidence, and related documents.
Invoke the [documenter](../../agents/documenter/AGENT.md) with the
matching [skill](../../skills/project/update-documentation/SKILL.md).

It inventories and reads the material, proposes additions for each path, updates
only confirmed facts, and verifies links and examples. Scripts go through
[run-script](../../skills/project/run-script/SKILL.md).

Output: decisions for each document, diff, and local proof for the main agent.
If a delivery or review is already in progress, return the result to that
flow. For a standalone documentation task, use the
[delivery gate](../review-delivery/COMMAND.md) for the independent review.
