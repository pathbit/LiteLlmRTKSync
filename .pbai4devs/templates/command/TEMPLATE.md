---
description: Concise template for a command as a use case.
status: template
---

# Command name

Input: arguments, default values and what to ask when information is missing.
Prerequisites: required documents, runtimes or tools.

Name the responsible skill and the existing scripts or tools, with links.
Specify the order, arguments and effects. Use `run-script` to select `.mjs`
scripts on Node.js 24+; refer to inputs and outputs without copying code.

Output: verifiable result, where the artifacts go and how failures are handled.
If there is a next step, say when to follow it, who receives the result and what
must be passed on.
