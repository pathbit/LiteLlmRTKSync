---
name: git-worktree
description: Creates or inspects worktrees for parallel work.
---

# git-worktree

Check the existing worktrees and branches. For parallel agents, create worktrees
with separate helper branches; preserve changes and integrate only work that is
complete and verified.

Inspect without editing content and follow the
[Git rule](../../../rules/git/RULE.md): even queries can change the index.
Creating another worktree in a suitable directory on an available branch does
not require committing, stashing or generating patches of existing changes.
Plain diffs do not include untracked files.
Preserve the index and content, and do not recommend those actions without
assessing the intent.
In `git status --short`, `AM` means a file added to the index and then modified
in the working tree.
