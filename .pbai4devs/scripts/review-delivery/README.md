---
description: Verification of the documents, review, and evidence of a delivery.
---

# Review delivery

Script reference. The usage sequence is in the
[command](../../commands/review-delivery/COMMAND.md) and the report fields are
in the [template](../../templates/delivery-review/TEMPLATE.md).

```sh
node .pbai4devs/scripts/review-delivery/SCRIPT.mjs prepare --id my-change
```

## `prepare`

- `--spec path/SPEC.md` extracts the `AC-001` criteria from the spec.
- `--scope file` limits the review; without it, the snapshot collects the Git
  changes.
- `--document file` includes a PRD, design, and other documents.
- Versionable README, AGENTS, CLAUDE, and GEMINI files at the root are part of
  the review, even without changes. Ignored local outputs outside the index are
  not required documents; tracked documents remain covered even when an ignore
  rule matches their name.
- Automatic collection blocks submodules, sparse index, flags that hide
  changes, and applied Git filters; use `--scope` when the scope is known. Split
  index and partial clone are refused in any mode.
- Git queries disable fsmonitor only in the subprocess; no configuration is
  changed.
- The report is in `.agent-tests/<id>/<execution>/`, with the scope preserved
  in `baseline.json`.

## `seal` and `check`

- `seal <path/review.json>` records the hashes of the report and of the proof
  in `seal.json`.
- `check <path/review.json>` validates only the scope of the reports. It
  refuses pending results, missing or versioned evidence, and files changed
  after the review.
- Later changes require a new run, preserving the earlier evidence.
- A staged deletion of a file that is still present and ignored is recorded as
  `indexAction: untrack`. The snapshot preserves its physical hash; changes to
  the file, to the ignore rule, or to that index action invalidate the review.
  Differences between the index and the tested content stay blocked, even with
  `--scope`.
- Successful outputs carry `reviewVerification: "not-verified"`: the script
  checks the record; it does not authenticate the reviewer or confirm that the
  review happened. The semantic review stays with the reviewer.

## `check-commit` and `check-merge`

- `check-commit <report> [other-reports...]`: the union of the sealed reviews
  must cover all staged files, including both ends of renames. It accepts only
  regular files with Git mode `100644` and compares the staged bytes with the
  reviewed ones; normalizations by filters or CRLF that change the bytes are
  blocked. Each staged blob is limited to 64 MiB. It is not atomic.
- `check-merge --target-branch refs/heads/<branch> <report>
  [other-reports...]`, on the source side, before a fast-forward merge: compares
  the commit and the whole diff with the sealed reviews. It blocks diverged
  histories, links, submodules, executable files, and Git operations over
  64 MiB.
