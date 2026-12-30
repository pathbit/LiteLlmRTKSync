#!/usr/bin/env bash
# Resolve stable CPython branches once per workflow, before setup-python.
set -euo pipefail
curl -fsS --retry 2 --max-time 20 https://peps.python.org/api/release-cycle.json |
  jq -ser --arg today "$(date -u +%F)" '
    if length != 1 then error("Invalid Python release calendar") else .[0] end
    | [to_entries[]
       | select(.key | test("^3[.][1-9][0-9]*\\z"))
       | select(.value.status == "bugfix" or .value.status == "security")
       | select(.value.first_release | strings | test("^[0-9]{4}-[0-9]{2}-[0-9]{2}$") and . <= $today)
       # Future end dates may list just the month.
       | select(.value.end_of_life | strings | test("^[0-9]{4}-[0-9]{2}(-[0-9]{2})?$") and (. > $today or . == $today[:7]))
       | .key]
    | sort_by(split(".")[1] | tonumber)
    | if length < 2 then error("Expected two supported Python releases")
      else "previous=\(.[-2])", "latest=\(.[-1])" end'
