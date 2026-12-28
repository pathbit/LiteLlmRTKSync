"""The next run the dashboard announces is the one the scheduler will make."""

import time
import unittest

from litellm_rtksync.cron import CronScheduler


def scheduler(interval):
    cron = CronScheduler(sync_callback=lambda: {"success": True}, interval_seconds=10)
    cron.interval_seconds = interval
    return cron


class NextRun(unittest.TestCase):
    def test_a_stopped_scheduler_announces_none(self):
        cron = scheduler(60)
        cron.trigger_now()
        self.assertIsNone(cron.get_status()["nextRunAt"])

    def test_a_manual_run_restarts_the_wait(self):
        cron = scheduler(1.0)
        cron.start()
        self.addCleanup(cron.stop)
        time.sleep(0.7)
        cron.trigger_now()
        runs = cron.total_runs
        # The old timer would fire 0.3 s from here; the announced one, a full second.
        time.sleep(0.6)
        self.assertEqual(cron.total_runs, runs)


if __name__ == "__main__":
    unittest.main()
