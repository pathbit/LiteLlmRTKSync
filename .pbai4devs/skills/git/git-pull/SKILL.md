---
name: git-pull
description: Updates a local branch with changes from the remote.
---

# git-pull

Follow `.pbai4devs/rules/git/RULE.md`. Check the branch, upstream, local changes
and divergence; fetch and integrate the remote without discarding work or
rewriting history. If a merge commit is needed, check the effective identities
first. If there is a conflict, preserve the state and resolve it only within the
authorized scope.

To integrate a reviewed implementation, follow
[git-merge](../git-merge/SKILL.md) with the proof for the source commit.

Check the result of each query and report limitations. For example, an
inaccessible global ignore file can affect the listing of untracked files.
