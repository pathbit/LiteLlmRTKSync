---
description: Read-only inventory of the project structure and documentation.
---

# Inspect project

```sh
node .pbai4devs/scripts/inspect-project/SCRIPT.mjs
```

The JSON identifies technology, commands, structure, and existing documents.
`documentation.files` keeps paths and letter case, likely role, size, and hash
when the read fits within the limits. Valid references from the state appear in
`configured`; names suggest roles but do not prove content or approval.
For maturity, the roadmap and the specs are read from the configured paths;
statuses are declarations, and a local link does not prove approval or review.
An ambiguous or incomplete spec list does not authorize choosing an increment;
the status of the link in the roadmap is also only a hint to check.
The spec inventory reads at most 200 entries per folder, 500 entries in total,
1 MiB per spec, and 16 MiB of specs in total. If a limit is exceeded, a change
in a folder or spec is detected during the read, or a path cannot be verified,
the list is discarded and marked incomplete. Detection uses file system identity
and metadata; it is not atomic and does not guarantee detecting every
simultaneous or reverted change during the inspection.

Symbolic links are listed as opaque, without reading their targets. Document
contents and configuration values do not appear in the report. `scan` and
`warnings` report limits and incomplete reading; `scan.complete` summarizes
these conditions. A symbolic folder such as `docs` also appears, without
assuming that it is empty. Unclassified links get `role: unclassified`; while an
uninspected boundary exists, `scan.complete` is false. Do not use an incomplete
inventory as proof that documents are absent.
The inspector revalidates the identity of the paths during the read; this
detects changes, but it is not an atomic guarantee against every simultaneous
swap.
The project inventory reads up to six levels of folders. At the top level of the
report, `scan.depthLimited` counts the deeper folders that were not read, and
`warnings` lists the first five with `depth-limit`. `scan.truncated` indicates a
read interrupted by the entry limit, an unreadable folder, or a change.

`exclusions` describes client folders, artifacts, and caches left out of the
inventory. Human documents in `.github`, examples, wiki, and RFCs are included.
The inventory excludes generated pointers in `.github/skills`, agents, and
commands, as well as client directories such as `.zcode` and configuration
directories such as `.copilot`.

The script does not create or change files. Read the relevant documents before
planning additions; preserve their structure and use templates only for gaps.
`--check` verifies the technical structure and the agent roots declared in the
manifest. The canonical manifest with only the header identifies the `none`
selection and requires no client folders. Without a manifest, the check keeps
the default roots for the previous layout. The `.vscode/` folder depends on
adopting the editor. An ignore entry for it does not, by itself, require it to
exist.
`--root` accepts only the fixtures documented by the command itself, without
widening access to other projects.
