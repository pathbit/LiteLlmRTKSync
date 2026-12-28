---
name: verify-work
description: Validates a finished change against each acceptance criterion, with tests, real execution and evidence.
---

# Verify work

Map the criteria, risks and available proof. Reuse evidence from the same
state and environment that covers the criterion. Use [plan-qa][qa] to choose
cases and [validate-adversarially][adversarial] to investigate a specific
failure.
[run-script][execution] identifies the project's real commands.

- **Behavior.** Run the project tests that cover the acceptance criteria.
  Check lint, types and build when applicable.
- **Agent resources.** Run [check-resources][resources]. If they diverge,
  [review the plan][sync] and apply it only if the fix is in scope.
- **Hub automations.** With test suites in `scripts/<name>/tests/`, run
  [test-infrastructure][infra]. For catalog, sync, installation or copying,
  also run [`test-maturity run`][maturity].
- **Web interface.** [Open the real application][browser], go through the
  affected flows and check the screen, console and network in the project's
  matrix.
- **Desktop or artifact.** Open or render the result and inspect it.
  Run the affected flow when there is an application.
- **Vercel catalog.** Run the [functional test and check its limits][vercel].

Confirm results and exit codes. Mark each criterion **passed**,
**failed** or **not verified**. A behavior acceptance criterion requires a run
that covers the whole criterion. Record the environment, command, evidence and
gaps. When a tool or access is missing, name the prerequisite and continue with
the proof that is feasible.

Archive outputs in `.agent-tests/<reference>/<execution>/` and link them to
IDs such as AC-001. Tests and fixtures can be versioned. Return failures to the
implementer and send the proof to the workflow that requested the
verification. A pending criterion or an open independent review blocks
completing the delivery.

[execution]: ../run-script/SKILL.md
[qa]: ../../quality/plan-qa/SKILL.md
[adversarial]: ../../quality/validate-adversarially/SKILL.md
[resources]: ../../../scripts/check-resources/README.md
[sync]: ../../../commands/sync/COMMAND.md
[infra]: ../../../scripts/README.md#infrastructure-script
[maturity]: ../../../scripts/test-maturity/README.md
[browser]: ../../../commands/test-browser/COMMAND.md
[vercel]: ../../../scripts/prepare-tools/README.md#individual-operations
