---
name: git-diff
description: Examines and summarizes Git changes.
---

# git-diff

Examine the staged and unstaged diffs as requested, including untracked files
when relevant. Use `GIT_OPTIONAL_LOCKS=0` in queries, but do not assume that it
preserves the index bytes: `git diff` can still update it. If exact
preservation is required, do not run a query without a method proven safe for
the repository; state the limitation.
A copy of the index does not by itself prove that `sharedindex` is preserved in
split-index repositories.
