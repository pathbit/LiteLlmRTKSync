---
name: git-push
description: Publishes completed and verified commits to the remote.
---

# git-push

Check the branch, upstream, commits to publish, identities and messages, as well
as the check results. Push only complete and verified tasks, respecting
`.pbai4devs/rules/git/RULE.md` and the remote's protections. If a commit has an
agent as author or co-author, or identifies an agent, report it and do not
publish those commits.
Do not force push; if there is divergence or an error, report it and preserve
the work.
