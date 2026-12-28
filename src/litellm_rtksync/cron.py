"""Background scheduling engine (CronScheduler) of this synchronizer.

The class is the same as in the sibling projects — it takes a callback and an
interval, and knows nothing about what the cycle does. What changes is the
**vocabulary of the summary**, and that difference is the reason this file is
not a literal copy.

The siblings refresh OAuth credentials, so their summary has `refreshed` and
`total`. There is nothing to refresh here: the cycle inspects virtual keys,
models and limit coherence. The translation between the two worlds happens in a
single place (`summarize_cycle`, which the dashboard also uses), so that the
rest — card, history and `/api/cron-status` — stays structurally identical to
the siblings'.
"""

import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from .identity import PRODUCT_NAME
from .logs import get_logger
from .messages import Joined, Message


def _extract_log_lines(res: Any) -> List[str]:
    """Extracts the actions the inspection engine recorded in this cycle.

    Keeps only what explains the result — error, limit finding, refused credential.
    A cycle with nothing to report returns an empty list, and the screen shows it
    as such, instead of pretending there was work.
    """
    if not isinstance(res, dict):
        return [Message("engine.unexpected_result_value", result=repr(res))]

    lines: List[str] = []
    # The summary here collects read failures in a LIST (`errors`), not in a single
    # field like the siblings': one unavailable route does not bring down the cycle,
    # so there can be more than one in the same cycle. All of them go to the log.
    for failure in res.get("errors", []) or []:
        lines.append(Message("engine.error_line", detail=failure))
    if res.get("error"):
        lines.append(Message("engine.error_line", detail=res["error"]))

    for detail in res.get("details", []) or []:
        actions = detail.get("actions") or []
        if not actions:
            continue
        # There is no "provider" in the summary here; what identifies an item is what it
        # is (key, model, limit) plus the name.
        label = f"{detail.get('kind', '?')} · {detail.get('name', '?')}"
        for action in actions:
            lines.append(Joined([label, action]))

    return lines


def summarize_cycle(res: Any) -> Tuple[int, int, Optional[str]]:
    """Translates the engine summary into (inspected, findings, error).

    This is where the two vocabularies meet, and the mapping is deliberate:

    - what the siblings call **refreshed** is, here, **what the cycle found**
      (`limit_findings + invalid_credentials`), because it is the number that
      changes from cycle to cycle and that the operator needs to see go up;
    - what they call **total** is, here, **what was inspected**
      (`keys + models`), which is the surface actually covered — teams take part in
      the limit evaluation, but are not items inspected one by one.

    The error becomes a single text because the history shows one line per cycle.
    """
    if not isinstance(res, dict):
        return 0, 0, Message("engine.unexpected_result")

    findings = int(res.get("limit_findings", 0) or 0) + int(res.get("invalid_credentials", 0) or 0)
    inspected = int(res.get("keys", 0) or 0) + int(res.get("models", 0) or 0)

    failures = list(res.get("errors") or [])
    if res.get("error"):
        failures.append(res["error"])
    return inspected, findings, Joined(failures, "; ") if failures else None


class CronScheduler:
    """Background scheduler that keeps the gateway under continuous inspection."""

    def __init__(
        self,
        sync_callback: Callable[[], Dict[str, Any]],
        interval_seconds: int = 300,
        name: str = f"{PRODUCT_NAME}-Cron",
    ):
        self.sync_callback = sync_callback
        self.interval_seconds = max(10, interval_seconds)
        self.name = name
        self.is_running = False
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        # Set to restart the wait of the loop: a manual run, or stop().
        self._wake = threading.Event()
        self._lock = threading.Lock()

        # Metrics
        self.total_runs = 0
        self.total_findings = 0
        self.last_run_at: Optional[str] = None
        self.next_run_at: Optional[str] = None
        self.last_result: Optional[Dict[str, Any]] = None
        self.history: List[Dict[str, Any]] = []

    def start(self):
        with self._lock:
            if self.is_running:
                return
            self.is_running = True
            self._stop_event.clear()
            self._wake.clear()
            self._update_next_run(self.interval_seconds)
            self._thread = threading.Thread(target=self._run_loop, name=self.name, daemon=True)
            self._thread.start()

    def stop(self):
        with self._lock:
            self.is_running = False
            self._stop_event.set()
            self.next_run_at = None
        self._wake.set()

    def trigger_now(self) -> Dict[str, Any]:
        entry = self._execute_cycle(reason="manual_trigger")
        # The dashboard shows the next run a full interval from now: the loop waits that long.
        self._wake.set()
        return entry

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "active": self.is_running,
                "intervalSeconds": self.interval_seconds,
                "totalRuns": self.total_runs,
                "totalFindings": self.total_findings,
                "lastRunAt": self.last_run_at,
                "nextRunAt": self.next_run_at,
                "lastResult": self.last_result,
                "history": list(reversed(self.history[-10:])),
            }

    def _update_next_run(self, delay_seconds: int):
        nxt = time.time() + delay_seconds
        self.next_run_at = datetime.fromtimestamp(nxt, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    def _execute_cycle(self, reason: str = "scheduled_interval") -> Dict[str, Any]:
        start_ts = time.time()
        start_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

        get_logger().info(f"[CRON] Ciclo disparado ({reason}). Inspecionando chaves, modelos e limites...")

        try:
            res = self.sync_callback()
        except Exception as e:
            # A callback failure is a cycle result, not a scheduler crash: the loop has to
            # survive a proxy that is down. The type goes along because the message of an
            # unexpected error usually says nothing.
            crash = f"{type(e).__name__}: {' '.join(str(e).split())}"
            get_logger().error(f"[CRON] Ciclo falhou com erro inesperado ({crash})")
            res = {"success": False, "errors": [crash]}

        duration_ms = int((time.time() - start_ts) * 1000)
        inspected, findings, failure = summarize_cycle(res)

        entry = {
            "timestamp": start_iso,
            "reason": reason,
            "durationMs": duration_ms,
            "totalInspected": inspected,
            "findingsCount": findings,
            "success": res.get("success", True) if isinstance(res, dict) else False,
            "error": failure,
            "log": _extract_log_lines(res),
        }

        with self._lock:
            self.total_runs += 1
            self.total_findings += findings
            self.last_run_at = start_iso
            self.last_result = entry
            self.history.append(entry)
            if len(self.history) > 50:
                self.history.pop(0)
            # Only a running scheduler has a next run to announce.
            if self.is_running:
                self._update_next_run(self.interval_seconds)

        get_logger().info(
            f"[CRON] Ciclo concluido em {duration_ms}ms: {inspected} item(ns) inspecionado(s), "
            f"{findings} achado(s)."
        )
        return entry

    def _run_loop(self):
        self._execute_cycle(reason="startup")
        while not self._stop_event.is_set():
            if self._wake.wait(timeout=self.interval_seconds):
                self._wake.clear()
                continue
            if self.is_running:
                self._execute_cycle(reason="scheduled_interval")
