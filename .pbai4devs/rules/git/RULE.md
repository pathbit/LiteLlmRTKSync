---
trigger: model_decision
description: Apply when inspecting, preparing, integrating, or publishing Git changes.
---

# Git rules

For queries that change nothing, set `GIT_OPTIONAL_LOCKS=0` in the subprocess
environment to reduce optional updates. This does not guarantee that the index
is preserved exactly: even `git diff` can update it. When that preservation is
required, use only methods proven safe for the repository; without them, do not
run the query and report the limitation. The variable does not replace the locks
needed by operations that change Git.

Use Conventional Commits (`type(scope): description`, scope optional), including
for checkpoints and merges; mark breaking changes with `!` or
`BREAKING CHANGE:`. Author and committer must be the user, never an agent;
check the effective identities and do not add co-authorship or agent
identification. If the user's identity is unclear, ask. Do not change the
Git configuration or rewrite existing human authors. Coding agents
never sign commits with GPG, SSH, or a trailer. When a cryptographic signature
is required, the responsible human must sign.

Before you publish, review the content, the check results, and the remote state;
do not push incomplete tasks, and do not force push. See the matching skill
in `.pbai4devs/skills/git/`.
