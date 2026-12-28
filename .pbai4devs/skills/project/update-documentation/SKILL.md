---
name: update-documentation
description: Updates affected documents and their consistency with the delivery.
---

# Update documentation

Before writing, run the [hub inventory][inventory] and check
`documentation`. If the runtime is not available, map the documents
by reading and report the limits. Open the relevant files and check
approvals, the diff and the task criteria.
At the start, gather only the questions that the files do not answer.

For each path, propose to keep it, add to a section or create a missing file.
Reuse existing names, formats, decisions, links and structure; a document
such as `ARCHITECTURE.md` can serve as the design without being renamed.
Organize through indexes and links first. Do not delete, move or replace files
to standardize them. Add only proven facts and preserve the previous
content. If there is a relevant contradiction that the available instructions
or evidence do not resolve, present the facts and ask the user; wait for the
answer before editing the affected document. Continue independent tasks.
Diverging commands do not justify creating a script: confirm the intent and the
available behavior before deciding what to document.

Use the [catalog](../../../templates/README.md) as a list of gaps, never as a
replacement for an existing document. Create only what the phase and the request
require; missing answers do not authorize inventing a PRD, design or approval.

Check the root and folder READMEs, AGENTS/CLAUDE/GEMINI, contributing, release
notes, product/design/specs, ADRs, configuration/examples and relevant
comments/docstrings. Update only what the change affects; document actual
behavior, prerequisites, commands, compatibility and limits. Avoid repeating
instructions.
Public security information depends on confirmed support and a confirmed
channel, with no made-up data.

In the main README, keep a **Prerequisites** section near the top.
State what to install for each way of using the project, the verified minimum
version and the official download link. Identify optional or development-only
tools. Keep the section when the stack or the versions change.

For each path, record the decision `updated`, `no-impact` or `not-applicable`,
with a justification, in the delivery report or in the task result. Verify
links and examples; compare the previous content and confirm that files outside
the plan remain intact. Repeating the task must not duplicate sections.
Test code is versioned; evidence stays ignored.

When delegated, return to the main agent the diff, the decisions per document
and the proof. In a delivery or review that is already open, include the result
in the final diff. If you are the main agent and documentation is the whole
delivery, open the review, if it is not already in progress, through
[review-delivery](../../../commands/review-delivery/COMMAND.md) to bring in
the [reviewer](../../../agents/reviewer/AGENT.md) in read-only mode. Fix the
findings and confirm the final state before recording approval in the report.

[inventory]: ../../../scripts/inspect-project/README.md
