---
name: create-resource
description: Routes creation requests and creates documents, templates or new resources.
---

# Create resource

If the request is for a template, work in `.pbai4devs/templates/` without
starting the product definition. Route real documents to the matching skill.
For documents, start with the inventory and plan from `update-documentation`.

Check whether the resource already exists and use the specific skill when one is
available: `create-skill`, `create-agent`, `create-command`, `create-rule`,
`create-prd`, `create-ux-ui`, `create-design-doc` or `create-spec`. Keep their
prerequisites.
For vendor knowledge, see `use-external-skills` and reuse the curated catalog,
keeping downloads out of the versioned instructions.

For other types, clarify the purpose, audience, output and the questions that
affect decisions. Create only what is needed:
`.pbai4devs/<type>/<name>/<TYPE>.md` for agent resources;
`.pbai4devs/templates/<name>/TEMPLATE.md` for templates; real documents in the
agreed destination, only when the project starts.
In every new Markdown file, templates included, add suitable YAML frontmatter
and an H1. Scripts and configurations use their own format, organized by name in
the same way.
Support scripts follow `run-script`: write `.mjs` for Node.js 24+,
reusing the common code, with no variants per operating system.
Application code follows `implement-spec`.

Tools use `.pbai4devs/tools/<name>/TOOL.json` and a thin `SCRIPT.mjs` that
delegates to `prepare-tools`. Define the official source, download method,
update, platforms and probe; do not duplicate the installer. Only definitions,
scripts and guides are versioned; packages and records stay in `.local/`.
Use `envPaths` only for directories that the application supports, without
changing `HOME`.

Keep instructions short and use references for optional details. Use
`verify-work` to choose and run the applicable proof. Follow the
structure and quality rules; update the indexes if the inventory changes.
When you create a top-level folder in `.pbai4devs`, include a short README about
its purpose, items and when to use it. Mirror only skills, agents, commands and
rules; templates, scripts, local tools, state and guides stay in `.pbai4devs`.
Check that the local `.gitignore` files allow the new sources. For new types or
native files, update the [templates](../../../templates/gitignore/TEMPLATE.md).
Finish with `sync-agents` and `--check`. Documents and auxiliary resources are
never mirrored. Report the file and the pending items.
