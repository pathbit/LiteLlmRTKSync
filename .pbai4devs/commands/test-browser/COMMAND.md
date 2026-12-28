---
description: Verifies a real web flow with the available browser tools.
---

# Test in the browser

Input: URL, actions, and expected result. Prerequisites: a reachable
application, test data, and an available browser tool. Gather whatever is
missing.

Follow [verify-work](../../skills/project/verify-work/SKILL.md)
for the web flow. Use the project's tests, agent-browser, or the
[Playwright runner](../../scripts/test-browser/REFERENCE.md), depending on
the tools available. The MCP runner is not a Node program.

Output: assertions, console/network, viewports, and the result for each
criterion; reports and screenshots in `.agent-tests/`. Infrastructure fixtures
do not prove the product.
