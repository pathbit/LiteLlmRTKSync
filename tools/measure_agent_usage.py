#!/usr/bin/env python3
"""Measures an agent's real consumption profile from the Claude Code history.

Reads ONLY the numeric `usage` fields, `message.id` and `timestamp`. No
conversation content is read, aggregated or printed.

A caveat that changes the result: a single API response is usually written as
SEVERAL `type: "assistant"` lines (text + each tool block), all with the same
`message.id` and the same `usage` object. Counting lines inflates requests and
tokens by ~2x. Here each `message.id` counts once.

The output has TWO cuts, and confusing them gives incompatible numbers for the
same quantity:

- under `== full history ==`: everything in `~/.claude/projects`, with no filter
  at all. It is the pair of counts that measures the inflation from not
  deduplicating.
- under `== sample ==`: only the sessions that passed the two filters declared
  below (`MIN_TURNS_PER_SESSION` and `MIN_ACTIVE_SECONDS`). That is why the
  sample's turn total is several times smaller than the number of distinct
  `message.id` in the history: they are different universes, on purpose.

The number that comes out of here is a SNAPSHOT: the history grows with every
session, so running again on the same machine gives another result. What
reproduces is the method.
"""

import glob
import json
import os
import statistics
from datetime import datetime, timedelta

HISTORY_ROOT = os.path.expanduser("~/.claude/projects")
IDLE_GAP = timedelta(minutes=20)   # gap that ends an "active hour"
MIN_TURNS_PER_SESSION = 10         # a session that is too short says nothing about pace
MIN_ACTIVE_SECONDS = 300


def read_session(path):
    """Reads a session file.

    Returns `(turns, raw_lines, ids)`:

    - `turns`: the file's unique turns, ordered in time, already deduplicated by
      `message.id`;
    - `raw_lines`: how many `type: "assistant"` lines with positive `usage` the
      file has BEFORE deduplication -- the count that supports the inflation factor
      published on the sizing page;
    - `ids`: the `message.id` values seen, for the global union (a resumed session
      copies lines from the previous one, so ids do repeat across files).

    All three quantities come from the same read on purpose: it is the only way for
    the ratio between them to be reproducible by whoever runs the script.
    """
    turns = {}
    raw_lines = 0
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as handle:
            for line in handle:
                if '"usage"' not in line:
                    continue
                try:
                    record = json.loads(line)
                except Exception:
                    continue
                if record.get("type") != "assistant":
                    continue
                message = record.get("message") or {}
                usage = message.get("usage") or {}
                if not isinstance(usage, dict):
                    continue
                fresh_input = usage.get("input_tokens") or 0
                cache_write = usage.get("cache_creation_input_tokens") or 0
                cache_read = usage.get("cache_read_input_tokens") or 0
                output = usage.get("output_tokens") or 0
                if fresh_input + cache_write + cache_read + output <= 0:
                    continue
                try:
                    when = datetime.fromisoformat(
                        str(record.get("timestamp")).replace("Z", "+00:00")
                    )
                except Exception:
                    continue
                # Counted BEFORE deduplication: it is the numerator of the inflation factor.
                raw_lines += 1
                # Deduplication: one API response = one message.id, not one line.
                # Among the lines that repeat the id, the one with the largest count stays: the
                # first ones may carry a still partial `output_tokens`.
                message_id = message.get("id") or f"{path}:{when.isoformat()}"
                candidate = (when, fresh_input + cache_write, output, cache_read)
                previous = turns.get(message_id)
                if previous is None or sum(candidate[1:]) > sum(previous[1:]):
                    turns[message_id] = candidate
    except Exception:
        return [], 0, ()
    return sorted(turns.values(), key=lambda t: t[0]), raw_lines, turns.keys()


def active_seconds(turns):
    """Time the agent was actually sending requests, ignoring long pauses."""
    total = 0.0
    for previous, current in zip(turns, turns[1:]):
        delta = current[0] - previous[0]
        if timedelta(0) <= delta <= IDLE_GAP:
            total += delta.total_seconds()
    return total


def percentile(values, fraction):
    ordered = sorted(values)
    if not ordered:
        return float("nan")
    index = int(round(fraction * (len(ordered) - 1)))
    return ordered[max(0, min(len(ordered) - 1, index))]


billable_input, output_tokens, cached_input, total_input = [], [], [], []
request_rates, session_spans = [], []
grand_billable = grand_output = grand_cached = grand_turns = 0
# WHOLE history, with no session filter: the pair that measures the inflation.
history_lines = 0
history_ids = set()

for session_path in glob.glob(os.path.join(HISTORY_ROOT, "**", "*.jsonl"), recursive=True):
    turns, raw_lines, ids = read_session(session_path)
    # Accumulated before the filters: these two counts describe the whole
    # history, not the sample left after the per-session cut.
    history_lines += raw_lines
    history_ids.update(ids)
    if len(turns) < MIN_TURNS_PER_SESSION:
        continue
    elapsed = active_seconds(turns)
    if elapsed < MIN_ACTIVE_SECONDS:
        continue
    count = len(turns)
    billable_input.append(sum(t[1] for t in turns) / count)
    output_tokens.append(sum(t[2] for t in turns) / count)
    cached_input.append(sum(t[3] for t in turns) / count)
    total_input.append(sum(t[1] + t[3] for t in turns) / count)
    request_rates.append(count / (elapsed / 3600.0))
    session_spans.append((turns[0][0], turns[-1][0]))
    grand_billable += sum(t[1] for t in turns)
    grand_output += sum(t[2] for t in turns)
    grand_cached += sum(t[3] for t in turns)
    grand_turns += count

# First cut: the WHOLE history, with no filter at all. These counts, not the
# sample totals, are what measure how much counting lines inflates the number.
print("== historico inteiro (sem filtro de sessao) ==")
print(f"linhas type=assistant com usage             : {history_lines}")
print(f"message.id distintos                        : {len(history_ids)}")
print(f"fator de inflacao por contar linha          : "
      f"{history_lines / max(1, len(history_ids)):.2f}x")
# Second cut: the SAMPLE, only the sessions that passed the two filters
# (MIN_TURNS_PER_SESSION and MIN_ACTIVE_SECONDS). A short session says nothing
# about pace, and pace is what the rest of the block measures. That is why the
# turns here are several times fewer than the history's message.id: different
# universes.
print(f"\n== amostra (sessoes com >= {MIN_TURNS_PER_SESSION} turnos "
      f"e >= {MIN_ACTIVE_SECONDS}s ativos) ==")
print(f"sessoes analisadas                          : {len(request_rates)}")
print(f"turnos unicos (dedup por message.id)        : {grand_turns}")
print(f"T_in  entrada que conta p/ ITPM  mediana    : {statistics.median(billable_input):.0f}")
print(f"T_in  entrada que conta p/ ITPM  p90        : {percentile(billable_input, 0.90):.0f}")
print(f"T_out saida                      mediana    : {statistics.median(output_tokens):.0f}")
print(f"T_out saida                      p90        : {percentile(output_tokens, 0.90):.0f}")
print(f"T_cache leitura de cache         mediana    : {statistics.median(cached_input):.0f}")
print(f"T_tot entrada total (conta+cache) mediana   : {statistics.median(total_input):.0f}")
print(f"T_tot entrada total (conta+cache) p90       : {percentile(total_input, 0.90):.0f}")
print(f"R_h   requisicoes por hora ativa mediana    : {statistics.median(request_rates):.0f}")
print(f"R_h   requisicoes por hora ativa p90        : {percentile(request_rates, 0.90):.0f}")
total_all = grand_billable + grand_output + grand_cached
print(f"fracao de leitura de cache no total         : {grand_cached / total_all * 100:.1f}%")
print(f"razao entrada total / entrada que conta     : "
      f"{statistics.median(total_input) / statistics.median(billable_input):.1f}x")

# Concurrency: how many sessions overlap in time. On a single-operator machine
# this measures subagent parallelism, not team concurrency.
events = []
for start, end in session_spans:
    events.append((start, 1))
    events.append((end, -1))
events.sort()
open_sessions = peak = 0
for _, delta in events:
    open_sessions += delta
    peak = max(peak, open_sessions)
print(f"pico de sessoes simultaneas                 : {peak}")
