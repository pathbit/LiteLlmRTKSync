"""The scheduler counts what this synchronizer actually does.

The class is the same as in the sibling projects, but the summary it receives is
different: there the cycle returns `refreshed`/`total` (renewed tokens), here it
returns `keys`, `models`, `limit_findings` and `invalid_credentials`. If the
translation between the two vocabularies gets lost, the dashboard shows
`0 evaluated · 0 renewed` forever and nobody notices — nothing breaks, the number
just stops meaning anything.

These tests pin down the translation and what it must not swallow: a failed cycle
has to reach the history with the reason written out.
"""

import threading
import time
import unittest

from litellm_rtksync.cron import CronScheduler

# A typical cycle: 2 keys and 1 model inspected, 1 limit finding and 1 refused
# credential.
SUMMARY = {
    "success": True,
    "keys": 2,
    "teams": 1,
    "models": 1,
    "expiring": 1,
    "invalid_credentials": 1,
    "limit_findings": 1,
    "details": [
        {"kind": "limit", "name": "producao", "status": "incoherent",
         "actions": ["rpm_limit: a chave declara 600, acima do teto de 60 do time"]},
        {"kind": "model", "name": "gpt-4o", "status": "invalid",
         "actions": ["chave RECUSADA pelo provedor (HTTP 401)"]},
        {"kind": "key", "name": "sem-achado", "status": "active", "actions": []},
    ],
    "errors": [],
}


class TestScheduler(unittest.TestCase):
    def test_a_cycle_counts_what_was_inspected_and_what_was_found(self):
        call_log = []

        def fake_cycle():
            call_log.append(1)
            return SUMMARY

        cron = CronScheduler(sync_callback=fake_cycle, interval_seconds=60)
        initial = cron.get_status()
        self.assertFalse(initial["active"])
        self.assertEqual(initial["totalRuns"], 0)

        entry = cron.trigger_now()
        self.assertEqual(len(call_log), 1)
        self.assertTrue(entry["success"])
        # Inspected = keys + models; teams are part of the limit evaluation, but are not
        # items walked one by one.
        self.assertEqual(entry["totalInspected"], 3)
        # Finding = incoherent limit + refused credential.
        self.assertEqual(entry["findingsCount"], 2)
        self.assertIsNone(entry["error"])

        after = cron.get_status()
        self.assertEqual(after["totalRuns"], 1)
        self.assertEqual(after["totalFindings"], 2)
        self.assertEqual(len(after["history"]), 1)

    def test_the_log_carries_the_actions_and_names_what_produced_them(self):
        cron = CronScheduler(sync_callback=lambda: SUMMARY, interval_seconds=60)
        lines = cron.trigger_now()["log"]
        # Only what has an action goes in: a key with no finding does not clutter the history.
        self.assertEqual(len(lines), 2)
        self.assertTrue(any("limit · producao" in line for line in lines), lines)
        self.assertTrue(any("model · gpt-4o" in line for line in lines), lines)
        self.assertTrue(any("acima do teto" in line for line in lines), lines)

    def test_a_partial_read_failure_reaches_the_history_with_its_reason(self):
        """`errors` is a list: one route being down does not bring down the whole cycle."""
        digest = dict(SUMMARY, success=False, errors=["modelos: HTTP 404", "times: timeout"])
        cron = CronScheduler(sync_callback=lambda: digest, interval_seconds=60)
        entry = cron.trigger_now()

        self.assertFalse(entry["success"])
        self.assertIn("modelos: HTTP 404", entry["error"])
        self.assertIn("times: timeout", entry["error"])
        self.assertTrue(any("ERRO: modelos: HTTP 404" in line for line in entry["log"]))

    def test_a_callback_that_raises_becomes_a_failed_cycle_not_a_dead_scheduler(self):
        def exploding_cycle():
            raise RuntimeError("proxy fora do ar")

        cron = CronScheduler(sync_callback=exploding_cycle, interval_seconds=60)
        entry = cron.trigger_now()

        self.assertFalse(entry["success"])
        self.assertIn("proxy fora do ar", entry["error"])
        # And the scheduler stays alive for the next cycle.
        self.assertEqual(cron.get_status()["totalRuns"], 1)

    def test_starting_the_scheduler_fires_a_cycle_on_its_own(self):
        """Without the startup cycle, the screen opens empty until the first interval elapses."""
        fired = threading.Event()

        def fake_cycle():
            fired.set()
            return SUMMARY

        cron = CronScheduler(sync_callback=fake_cycle, interval_seconds=60)
        cron.start()
        try:
            # Waits for the event instead of sleeping: the minimum interval is 10s, and a
            # fixed sleep would make the test slow or flaky.
            self.assertTrue(fired.wait(timeout=5), "o agendador não disparou o ciclo")

            # The event is set on the first line of the callback, but the counter only
            # goes up when it RETURNS. Checking the counter right here was a race that a
            # loaded machine lost: the test saw totalRuns=0 with the cycle already
            # running. It waits for the accounting, not for the start.
            deadline = time.monotonic() + 5
            while cron.get_status()["totalRuns"] < 1 and time.monotonic() < deadline:
                time.sleep(0.01)

            state = cron.get_status()
            self.assertTrue(state["active"])
            self.assertGreaterEqual(state["totalRuns"], 1)
            self.assertTrue(state["nextRunAt"])
        finally:
            cron.stop()

    def test_the_history_keeps_one_entry_per_run_newest_first(self):
        cron = CronScheduler(sync_callback=lambda: SUMMARY, interval_seconds=60)
        for _ in range(3):
            cron.trigger_now()

        state = cron.get_status()
        self.assertEqual(state["totalRuns"], 3)
        self.assertEqual(len(state["history"]), 3)
        self.assertEqual(state["lastResult"], state["history"][0])

    def test_a_too_short_interval_is_raised_to_the_floor(self):
        """A 1s interval would turn the scheduler into a hot loop over the proxy."""
        self.assertEqual(CronScheduler(sync_callback=lambda: SUMMARY, interval_seconds=1).interval_seconds, 10)


if __name__ == "__main__":
    unittest.main()
