---
description: Reviews documentation, criteria, and proof before commit or merge.
---

# Review delivery

Required after any implementation, with or without a spec. It requires a
finished change, Node.js 24+, and `.agent-tests/` ignored by Git and not in the
index; if the ignore rule is missing, use the [ignore template][ignore]. Without
a spec (documentation or an authorized one-off change), define your own criteria,
such as AC-001, and record the reason. New features follow the approved-spec
flow.

1. Gather the diff, documentation decisions, and proof for each criterion. To
   fill gaps, use [update-documentation][documentation] and
   [verify-work](../../skills/project/verify-work/SKILL.md).
2. Generate the report with the [script](../../scripts/review-delivery/README.md):
   `prepare --id <reference>`, with `--spec`, `--scope`, and `--output` when
   applicable. If automatic collection refuses the repository, run it again with
   `--scope <paths>`.
3. Complete the JSON according to the
   [template](../../templates/delivery-review/TEMPLATE.md), with real proof and
   justified documentation decisions.
4. Invoke the [reviewer](../../agents/reviewer/AGENT.md), or another independent
   person or agent, in read-only mode, on the same snapshot. Ask them to
   challenge assumptions and look for regressions, failures, and gaps in the
   proof. Record the findings with evidence and location, and apply the relevant
   ones. If any file changes, generate a new snapshot, repeat the affected
   checks, and review again.
5. Record `review.status: approved` only after you read the reviewer's actual
   response: the script does not check who approved
   (`reviewVerification: "not-verified"`). If no independent review is
   available, delegation fails, or there is no response, report the limitation
   and keep the review pending.
6. Run `seal <report>` and then `check <report>`. A failure, a criterion
   without proof, or a pending review blocks commit and merge.
7. Before commit, run `check-commit <report> [other-reports...]` and run it
   again if the index or the files change. Before a fast-forward merge, on the
   source branch, run `check-merge --target-branch
   refs/heads/<branch> <report> [other-reports...]` and confirm the returned
   hashes before you integrate.

Output: the result for each criterion, pending items, and the path of the single
`review.json` in `.agent-tests/<reference>/<execution>/`. Do not edit
`baseline.json` or `seal.json`.

[documentation]: ../../skills/project/update-documentation/SKILL.md
[ignore]: ../../templates/gitignore/TEMPLATE.md
