---
name: assess-architecture
description: Assesses and guides architecture decisions according to the software's requirements and constraints.
---

# Assess architecture

Examine the product, the flows, the design and the existing system. Gather the
questions that would change decisions; when a definition is missing, route to
[technical design](../../product/create-design-doc/SKILL.md). Do not impose a
stack.

Identify components, responsibilities, contracts, data and trust boundaries.
Assess operations, evolution, failures, security, performance and costs
according to the context. Compare alternatives and consequences; record
decisions, trade-offs and migration when necessary. Use diagrams only when they
clarify.
Do not attribute behavior to the whole system from reading one component;
record the conditions and the parts of each solution not yet verified.
For durability and idempotency, check the mechanism, atomicity and effects;
do not treat a key or a type of storage as a guarantee on its own.

Probe coupling, data loss, dependencies and simultaneous failures with
concrete scenarios. Delegate an independent analysis when available and
allowed. Deliver the proposed decision, evidence, risks and open checks;
do not present hypotheses as facts. See [C4](https://c4model.com/diagrams)
when a diagram helps.
