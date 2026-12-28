---
name: git-commit
description: Creates a commit with the user's selected changes.
---

# git-commit

Check the status, the diff, the staged changes and the effective identities
with `git var GIT_AUTHOR_IDENT` and `git var GIT_COMMITTER_IDENT`. For a
read-only query that must preserve the index bytes exactly, do not assume that
status or diff are safe: use a method proven for the repository or state the
limitation. Do not run write commands when the request is only a query.
Follow the shared rule
`.pbai4devs/rules/git/RULE.md` for identity, message and signing.
Author and committer must be the user; do not attribute authorship or
co-authorship to coding agents or add their identification to the message.
Stage only files that are authorized and were assessed in the delivery review;
do not remove changes from the index without authorization. An unstaged edit can
stay out of the commit without removing the staged version. See the command
`.pbai4devs/commands/review-delivery/COMMAND.md` and, after staging, run
`review-delivery check-commit <report> [other-reports...]` through the selector:

```sh
node .pbai4devs/scripts/review-delivery/SCRIPT.mjs check-commit <report>
```

Replace `<report>` with the file path and add other reports as arguments. Every
staged file must have a sealed review.
If you have not consulted reports or history, say that they were not verified.
If it fails or the index changes, stop and repeat the verification. Create the
commit only with approved criteria, documentation and review. Check the author,
committer and message; do not include incomplete work or other people's changes.
