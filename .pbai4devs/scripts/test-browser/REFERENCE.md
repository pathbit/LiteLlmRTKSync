---
description: Running reusable scenarios in the Playwright connector.
---

# Test in the browser

Use this when the agent has `browser_run_code_unsafe` with `code` and
`filename`. The script uses the connector's page and does not require installing
Playwright in the project.
If the tool does not exist or does not share the page between calls, use the
project's Playwright tests or report the limitation.

1. Open the real URL and observe the controls through the tool's snapshot.
2. In `browser_run_code_unsafe`, pass a function like this one in `code`, with
   the observed controls and results; do not put credentials in the scenario.

   ```js
   async (page) => {
     page.__agentsRequest = {
       url: 'http://localhost:3000',
       steps: [{ action: 'visible', role: 'heading', name: 'Real title' }]
     };
     return { ready: true };
   }
   ```

3. Run `filename: '.pbai4devs/scripts/test-browser/SCRIPT.js'` in the same
   tool. Check `passed`, each viewport, and the errors; save the result in
   `.agent-tests/<task>/result.json`.
4. Capture the screen with the tool to `.agent-tests/<task>/screen.png` and
   inspect it. Close only the page or session that was opened for this task.

By default, 1280×800 and 390×844 are used. The scenario accepts `viewports`,
`timeout` (maximum 30 seconds), and `title`. Each step uses an exact `testId`,
`label`, or `role` and `name`, with one of these actions:

| Action | Data |
| --- | --- |
| `visible`, `click` | Observed control |
| `text`, `fill`, `select` | `value` |
| `press` | `key` |
| `check` | `checked` (default: `true`) |

A `visible` or `text` assertion is required. Console, page, and network errors
fail the scenario; investigate the source without suppressing failures to make
it pass. Destructive flows require appropriate test data and environment, with
cleanup.

To prove only the infrastructure, run `assets/SUCCESS.js` from this folder and
then the runner; expect `passed: true`. Repeat with `assets/FAIL.js`; expect
`passed: false` because of a console error. These fixtures do not verify the
product.
