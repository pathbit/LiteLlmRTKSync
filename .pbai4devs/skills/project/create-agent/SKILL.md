---
name: create-agent
description: Creates or updates shared agent profiles and pointers.
---

# Create agent

Define the role, when to delegate, the input, the result, the tools and the
limits. Create or update `.pbai4devs/agents/<name>/AGENT.md`, with appropriate
metadata and a concise profile. Preserve existing instructions and permissions.
Link the relevant skills and tell the profile whom to return results to.

Map mode and permissions in the native YAML files next to the source; keep the
shared header portable. Where they are supported,
validate them and report differences in discovery. When a format is not
recognized, ask for the source to be read explicitly.
For Antigravity, keep its specific YAML files next to `AGENT.md`.
The manifest is generated: do not edit it by hand. Sync generates pointers.

Update the index and guide, follow the structure and quality rules, and finish
with `sync-agents` through the CLI, including after renaming or removing
profiles; check the native metadata generated for each selected client.
