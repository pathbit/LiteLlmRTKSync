---
name: assess-performance
description: Measures and investigates performance with load, comparison and explicit limits.
---

# Assess performance

Define the authorized flow, metric and environment. Identify an existing target
or record that there is none; do not invent a performance budget, and do not
simulate load in production without authorization. Gather data volume,
concurrency and reproducible conditions.
Before optimizing, agree on typical and peak load, metric, limit and protocol;
include cache, request arrival and warm-up when relevant. Also define
tolerances for errors, resources and functional correctness.

Measure a baseline and compare the change under the same conditions; record
commands, repetitions, latency, errors, throughput and resources as the case
requires. Record absolute values before and after and, when applicable, the
uncertainty of the difference. Choose percentiles and samples to suit the metric
and the load; do not treat a fixed number of runs as a guarantee of precision.
Investigate the bottleneck before optimizing and prove that behavior is
preserved. Keep what you infer from the code separate from measurements, and do
not generalize behavior to unverified inputs; record hypotheses and their
limits.
Without a defined measurement and load, do not classify the cost as negligible,
fast or slow; describe only the behavior observed in the code.
For web, use relevant metrics such as LCP, INP and CLS and distinguish local
measurements from real user data: see
[Core Web Vitals](https://web.dev/articles/vitals).

Report variation, limitations and the result against the target. Without a
suitable environment, load or data, mark it as not verified; do not extrapolate
a local measurement to production. Save reports in an ignored directory.
