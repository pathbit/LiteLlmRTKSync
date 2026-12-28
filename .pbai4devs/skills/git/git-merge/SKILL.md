---
name: git-merge
description: Integrates branches whose work is complete and verified.
---

# git-merge

Check the source, target, history, identities, messages, local changes and
check results; integrate only complete tasks according to AGENTS.md. If the
commits to integrate name agents as authors or co-authors, report it and do not
integrate them.

When there is an implementation or a required gate, run this by itself on the
source branch:

```sh
node .pbai4devs/scripts/review-delivery/SCRIPT.mjs check-merge \
  --target-branch refs/heads/<branch> <review.json> [others...]
```

The check requires a fast-forward, coverage of the whole diff and snapshots that
match the source commit; any failure blocks the integration. Record the returned
source and target hashes and confirm both immediately before the merge,
with commands that stop execution on any failure; do not mask the status.
Also confirm that `git symbolic-ref HEAD` is the target ref and that HEAD
matches the validated target hash. If any confirmation fails, stop; if the
hashes change, repeat the review and the check. Integrate with
`git merge --ff-only <validated-source-hash>`. These checks are not
atomic. The check refuses links, submodules, executable files and Git output
larger than 64 MiB; report blockers without working around them. Preserve work
outside the scope.
If the integrated result differs from the reviewed content, do a new review and
new checks before finishing. Without an implementation, follow the
applicable criteria.

If a merge commit is created, check the effective identities and follow
`.pbai4devs/rules/git/RULE.md` for identity, message and signing. Preserve
changes, resolve conflicts within the authorized scope and respect branch
protections.
