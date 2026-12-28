---
description: Routes the survey of an existing system and its documentation.
---

# Document an existing system

Receive the goal, the repository, and the relevant flows or modules. Clarify
only questions that change the scope. Start with the local inventory from
`agentdevkit document --json`, or with the draft output from
`agentdevkit document --markdown`.

Invoke the [documenter][profile] with the [document-legacy skill][skill]. Pass the
inventory and the existing documents. For a read-only request, return the
survey and its limitations in your answer. When the request includes editing,
complete the authorized documents and verify the links and evidence.

Give the person responsible the draft survey, the references for each flow,
the gaps, and, if anything changed, the diff and the proof for
[review-delivery][review].

[profile]: ../../agents/documenter/AGENT.md
[skill]: ../../skills/project/document-legacy/SKILL.md
[review]: ../review-delivery/COMMAND.md
