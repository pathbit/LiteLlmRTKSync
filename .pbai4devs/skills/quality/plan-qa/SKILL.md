---
name: plan-qa
description: Plans and runs QA checks guided by risks and acceptance criteria.
---

# Plan QA

Check the relevant approved product documents and record conflicts with
the scenario before treating derived criteria as approved decisions.
For each acceptance criterion, identify the observable behavior, risks,
data, prerequisites and environment. If a decision blocks the proof, clarify it;
do not invent access, data or results. Continue the checks that do not
depend on that decision.
Do not generalize the behavior of unverified inputs, even when you read the
code: record hypotheses and propose tests with representative data.

Choose relevant positive, negative, boundary, transition and regression cases.
Combine unit, integration, API, browser or desktop tests according to the
product and the risk; use existing tools and isolated fixtures. Contract tests
or mocks do not replace a real integration that was not run.

For each criterion, record the command or action, the observed result and the
status **passed**, **failed** or **not verified**, with evidence and limitations.
Mark it as passed only when the data and assertions prove the criterion;
the name and success of a test on their own do not show that coverage.
If only examples of the criterion passed, report them and keep the whole
criterion as not verified until the rest is proven.
Version the test code and save results in `.agent-tests/` or an ignored
directory. Route failure hypotheses to
[adversarial validation](../validate-adversarially/SKILL.md).
