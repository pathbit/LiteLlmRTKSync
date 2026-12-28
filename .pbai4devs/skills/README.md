---
description: Purpose and creation of shared skills.
---

# Skills

Choose the skill by the result you need. Each source is in
`<group>/<name>/SKILL.md`. The [shared guide](../INSTRUCTIONS.md) shows the
order of work, and the local catalog `../catalog.json` lists every resource.

| I want to… | Where to start |
| --- | --- |
| Find out where the project stands | [next-steps](project/next-steps/SKILL.md) |
| Prepare a product or configure the approved technology | [configure-project](project/configure-project/SKILL.md) |
| Run or repair an existing project on the machine | [prepare-dev](project/prepare-dev/SKILL.md) |
| Define the product, the experience or the architecture | [create-prd](product/create-prd/SKILL.md), [create-ux-ui](product/create-ux-ui/SKILL.md) or [create-design-doc](product/create-design-doc/SKILL.md) |
| Specify an increment for approval or deliver an approved increment | [create-spec](specs/create-spec/SKILL.md) or [implement-spec](specs/implement-spec/SKILL.md) |
| Choose test cases or prove a finished change | [plan-qa](quality/plan-qa/SKILL.md) or [verify-work](project/verify-work/SKILL.md) |
| Review the diff or investigate a specific failure hypothesis | [review-code](quality/review-code/SKILL.md) or [validate-adversarially](quality/validate-adversarially/SKILL.md) |
| Diagnose security risks and prioritize fixes | [review-security](security/review-security/SKILL.md) |
| Check access, map threats or fix a finding | [review-authorization](security/review-authorization/SKILL.md), [model-threats](security/model-threats/SKILL.md) or [fix-vulnerability](security/fix-vulnerability/SKILL.md) |

For specific tasks, also see the `git` skills and the
[backend](development/implement-backend/SKILL.md),
[frontend](development/implement-frontend/SKILL.md),
[architecture](architecture/assess-architecture/SKILL.md) and
[performance](quality/assess-performance/SKILL.md) skills.

Use `create-skill` when a recurring task needs its own decisions.
To create another type of resource, start with `create-resource`. Keep
essential instructions in the file and optional details in references.
Use `use-external-skills` for curated references and `update-documentation`
to maintain the documents. To finish implementations, use the
[review-delivery](../commands/review-delivery/COMMAND.md) command.

The security skills are part of the kit installation. The scanners require
[explicit preparation](../commands/prepare-security/COMMAND.md).
When the inventory changes, sync the local indexes and pointers.
