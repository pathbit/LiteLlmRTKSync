---
description: Templates for each phase and upkeep of the project documents.
---

# Templates

Order: preparation → PRD → UX/UI → design → roadmap → approved spec and plan →
technical setup → implementation and review → release.
Use the matching skills to gather answers and fill in the templates.
The files in this folder are starting points, not approved documents. Do not
create `docs/` while the user is preparing only the agent structure.

| Template | Start at | Update when |
| --- | --- | --- |
| [Root README][readme] | Preparation | Phase, usage or capability changes. |
| [Folder README][folder] | Folder creation | Purpose or entry points change. |
| [AGENTS][agents], [CLAUDE][claude] when selected | Preparation | Structure or client changes. |
| [Root entry files][entrypoints] | Installation | The client changes. |
| [Configuration][config] | Preparation | Product and stack are defined. |
| [Root files][root] | Configuration | Contracts change. |
| [Gitignore][ignore] | Preparation | Ignored artifacts change. |
| [PRD][prd] | Product | Scope or success criteria change. |
| [UX/UI][ux], [design][design] | After the PRD, in work order | Architecture or journeys change. |
| [Roadmap][roadmap] | After design | Increments or priorities change. |
| [ADR][adr] | Design | A structural decision is accepted or superseded. |
| [Local environment][environment] | Configuration | Stack or setup changes. |
| [Legacy survey][survey] | Documenting a system in use | New evidence or questions appear. |
| [Contributing][contributing] | Configuration | The development workflow changes. |
| [Spec][spec], [plan][plan] | Delivery planning | Scope, execution or criteria change. |
| [Tasks][tasks] | Approved implementation | Execution or proof changes. |
| [Delivery review][review] | Implementation | Before commit/merge. |
| [Release][release], [CHANGELOG][changelog] | First delivery | Publishing. |
| [SECURITY][security] | Public support | Policy or support changes. |
| [Security review][security-review] | Authorized analysis | Threats and proof change. |
| [Command][command] | Agent resource | Input or workflow changes. |

First, inventory and read the existing documents with `update-documentation`.
Use the templates as a list of gaps. Copy only applicable artifacts that are
still missing; never replace existing documents. Remove placeholders and confirm
facts in the new files; preserve names, formats, sections and earlier decisions.
The README follows the project from preparation on; product documents appear
after discovery. Security depends on support and a channel that are actually
defined.

Spec criteria use AC-001 IDs. Test code is versioned; results stay in
`.agent-tests/<reference>/<execution>/`. The only review report is the JSON that
the script generates; the template explains the contract without duplicating it
in Markdown. The baseline and the seal are generated metadata that detect later
changes. Templates, configuration files and reports are not mirrored into the
agent folders.

[readme]: project-readme/TEMPLATE.md
[folder]: folder-readme/TEMPLATE.md
[agents]: agent-instructions/TEMPLATE.md
[claude]: claude/TEMPLATE.md
[entrypoints]: entrypoints/
[config]: configuration/TEMPLATE.md
[root]: root-config/TEMPLATE.md
[ignore]: gitignore/TEMPLATE.md
[prd]: prd/TEMPLATE.md
[roadmap]: roadmap/TEMPLATE.md
[ux]: ux-ui/TEMPLATE.md
[design]: design/TEMPLATE.md
[adr]: adr/TEMPLATE.md
[environment]: local-environment/TEMPLATE.md
[survey]: legacy-survey/TEMPLATE.md
[contributing]: contributing/TEMPLATE.md
[spec]: spec/TEMPLATE.md
[plan]: implementation-plan/TEMPLATE.md
[tasks]: tasks/TEMPLATE.md
[review]: delivery-review/TEMPLATE.md
[release]: release/TEMPLATE.md
[changelog]: changelog/TEMPLATE.md
[security]: security/TEMPLATE.md
[security-review]: security-review/TEMPLATE.md
[command]: command/TEMPLATE.md
