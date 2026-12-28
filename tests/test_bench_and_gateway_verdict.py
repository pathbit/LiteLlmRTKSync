"""The test bench and the verdict that comes from the gateway itself.

Two subjects, one file, because they are two halves of the same problem: the
dashboard showed "Expiry unknown", "None declared" and "Not checked" because the
other side had no data — and, in the last case, because no data would fix it.

  * `tools/seed_test_bench.py` creates the missing data, and has to be idempotent
    and surgical: running it twice must not duplicate, and `--cleanup` must not
    touch what someone else created;
  * `engine._check_models` stopped answering "not checked" for every model.
    LiteLLM's `/model/info` **removes** `api_key` from the response, so local
    validation never had anything to validate; now the verdict comes from the
    proxy's own `/health`, which is the one that holds the secret.

No container and no network: the API is mocked by an injected `opener`, the same
pattern as `test_client.py`.
"""

import contextlib
import io
import json
import os
import re
import sys
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone
import urllib.error

from litellm_rtksync.gateway import GatewayClient
from litellm_rtksync.gateway import SyncEngine, _classify_gateway_error
from litellm_rtksync.config import Settings
from litellm_rtksync.models import RegisteredModelRecord

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import register_gateways  # noqa: E402
from seed_test_bench import (  # noqa: E402
    BENCH_PREFIX,
    LEGACY_DEMO_NAMES,
    KEYS,
    PROVIDERS,
    TEAMS,
    AdminAPI,
    ephemeral_duration,
    ensure_keys,
    ensure_credentials_and_models,
    ensure_teams,
    cleanup,
    needs_rearm,
    refresh_margin,
    credential_value,
)


class FakeResponse(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
        return False


def expires_of(duration):
    """Turns a LiteLLM `duration` ("14m", "720h", "1s") into an ISO instant.

    Without `duration` the real proxy writes `expires = null`; the fake copies that,
    which is the case that makes the dashboard say "expiry not declared".
    """
    if not duration:
        return None
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    factor = units.get(str(duration)[-1])
    if factor is None:
        return None
    seconds = int(str(duration)[:-1]) * factor
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


class FakeProxyClient:
    """A fake LiteLLM with just enough memory to prove idempotence.

    Keeps what was created and returns it in later listings — without that, the
    "running twice does not duplicate" test would have no way to fail.
    """

    def __init__(self):
        self.teams = []
        self.keys = []
        self.models = []
        self.credentials = []
        self.writes = []

    def opener(self, request, timeout=None):
        path = "/" + request.full_url.split("://", 1)[1].split("/", 1)[1]
        body = json.loads(request.data.decode()) if request.data else None
        method = request.get_method()
        if method != "GET":
            self.writes.append((method, path.split("?")[0], body))
        return FakeResponse(json.dumps(self._reply(method, path, body)).encode())

    def _reply(self, method, path, body):
        if path.startswith("/team/list"):
            return {"teams": self.teams}
        if path.startswith("/key/list"):
            return {"keys": self.keys, "total_pages": 1}
        if path.startswith("/model/info"):
            return {"data": self.models}
        if path.startswith("/credentials") and method == "GET":
            return {"credentials": self.credentials}

        if path == "/team/new":
            ident = f"id-{body['team_alias']}"
            self.teams.append({**body, "team_id": ident})
            return {"team_id": ident}
        if path == "/key/generate":
            # `expires` computed from `duration`, like the real proxy does.
            # Returning a fixed expiry here would hide exactly what the bench has to
            # prove: that the ephemeral key is born inside the margin.
            self.keys.append({**body, "expires": expires_of(body.get("duration"))})
            return {"key": "sk-not-used"}
        if path == "/credentials":
            self.credentials.append(body)
            return {}
        if path == "/model/new":
            self.models.append({
                "model_name": body["model_name"],
                "litellm_params": body["litellm_params"],
                "model_info": body.get("model_info") or {},
            })
            return {}
        if path == "/model/delete":
            self.models = [m for m in self.models
                           if (m.get("model_info") or {}).get("id") != body["id"]]
            return {}
        if path == "/key/delete":
            self.keys = [k for k in self.keys if k["key_alias"] not in body["key_aliases"]]
            return {}
        if path == "/team/delete":
            self.teams = [t for t in self.teams if t["team_id"] not in body["team_ids"]]
            return {}
        if path.startswith("/credentials/"):
            name = path.rsplit("/", 1)[1]
            self.credentials = [c for c in self.credentials if c["credential_name"] != name]
            return {}
        raise urllib.error.HTTPError(path, 404, "not found", {}, None)


def popular(proxy, api):
    """Runs the whole bench against the fake proxy.

    The script output is swallowed on purpose: it is meant for the operator, and
    dumping it in the middle of the suite hides the test results.
    """
    with contextlib.redirect_stdout(io.StringIO()):
        teams = ensure_teams(api)
        ensure_keys(api, teams)
        ensure_credentials_and_models(api, env_reference=False)


class TestIdempotentBench(unittest.TestCase):
    def setUp(self):
        self.proxy = FakeProxyClient()
        self.api = AdminAPI("http://proxy:4000", "mk", opener=self.proxy.opener)
        # The bench only creates a model for a provider whose key is in the environment.
        self._env_original = {p["env_var"]: os.environ.get(p["env_var"]) for p in PROVIDERS}
        for p in PROVIDERS:
            os.environ[p["env_var"]] = "test-key"

    def tearDown(self):
        for name, value in self._env_original.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def test_running_twice_creates_nothing_the_second_time(self):
        popular(self.proxy, self.api)
        first_page = len(self.proxy.writes)
        self.assertGreater(first_page, 0, "the first run has to create something")

        popular(self.proxy, self.api)
        self.assertEqual(
            len(self.proxy.writes), first_page,
            "the second run wrote again: the bench is not idempotent",
        )
        self.assertEqual(len(self.proxy.teams), len(TEAMS))
        self.assertEqual(len(self.proxy.keys), len(KEYS))
        self.assertEqual(len(self.proxy.models), len(PROVIDERS))

    def test_the_ephemeral_key_is_rearmed_once_it_leaves_the_margin(self):
        """The only bench cell that decays on its own has to recover.

        `bench-key-renewing` lasts 14 min against a margin of 15: after that time it
        becomes "Expired" and the screen loses the intermediate state. Idempotence by
        alias alone would skip the key forever, and the bench would go silent exactly
        where it should speak.
        """
        popular(self.proxy, self.api)
        ephemeral = [d["key_alias"] for d in KEYS if d.get("ephemeral")]
        self.assertTrue(ephemeral, "the bench needs at least one ephemeral key")

        # Ages the ephemeral key in the fake proxy, as the clock would.
        expired_row = datetime.now(timezone.utc) - timedelta(minutes=1)
        for k in self.proxy.keys:
            if k.get("key_alias") in ephemeral:
                k["expires"] = expired_row.isoformat()

        before_check = len(self.proxy.writes)
        popular(self.proxy, self.api)
        fresh = self.proxy.writes[before_check:]

        self.assertIn(("POST", "/key/delete", {"key_aliases": ephemeral[:1]}), fresh,
                      "the expired key was not removed to be re-armed")
        regenerated = [c["key_alias"] for m, cam, c in fresh if cam == "/key/generate"]
        self.assertEqual(regenerated, ephemeral, "the ephemeral key was not recreated")
        self.assertEqual(len(self.proxy.keys), len(KEYS), "re-arming duplicated the key")
        # And the new key is again born inside the window.
        alive = next(k for k in self.proxy.keys if k["key_alias"] in ephemeral)
        self.assertFalse(needs_rearm(alive), "the re-armed key was already born outside the margin")

    def test_a_healthy_ephemeral_key_is_left_alone(self):
        """Re-arming is for a decayed key; touching a good key is a pointless write.

        Runs with several margins on purpose: with a hand-written duration the bench
        stopped being idempotent for any `REFRESH_MARGIN` smaller than it — the key was
        born outside the window and was recreated on every run.
        """
        for margin in (None, "600", "120", "3600"):
            with self.subTest(REFRESH_MARGIN=margin):
                previous = os.environ.get("REFRESH_MARGIN")
                if margin is None:
                    os.environ.pop("REFRESH_MARGIN", None)
                else:
                    os.environ["REFRESH_MARGIN"] = margin
                try:
                    self.proxy = FakeProxyClient()
                    self.api = AdminAPI("http://proxy:4000", "mk", opener=self.proxy.opener)
                    popular(self.proxy, self.api)
                    before_check = len(self.proxy.writes)
                    popular(self.proxy, self.api)
                    self.assertEqual(
                        len(self.proxy.writes), before_check,
                        "re-armed a key that was still inside the margin",
                    )
                finally:
                    if previous is None:
                        os.environ.pop("REFRESH_MARGIN", None)
                    else:
                        os.environ["REFRESH_MARGIN"] = previous

    def test_the_ephemeral_key_is_born_inside_the_current_margin(self):
        # The duration comes from the current margin; fixing it at "14m" would lie about
        # the window as soon as someone lowered REFRESH_MARGIN.
        for margin, expected_value in ((900, "840s"), (600, "540s"), (120, "60s"), (30, "60s")):
            with self.subTest(margin=margin):
                self.assertEqual(ephemeral_duration(margin), expected_value)
                seconds = int(ephemeral_duration(margin)[:-1])
                self.assertLessEqual(seconds, max(margin, 60))

    def test_the_margin_is_read_at_call_time_not_at_import(self):
        # The repository's .env only enters the environment after the import; a module
        # constant would make the script and the container disagree silently.
        previous = os.environ.get("REFRESH_MARGIN")
        os.environ["REFRESH_MARGIN"] = "1800"
        try:
            self.assertEqual(refresh_margin(), 1800)
        finally:
            if previous is None:
                os.environ.pop("REFRESH_MARGIN", None)
            else:
                os.environ["REFRESH_MARGIN"] = previous

    def test_a_broken_margin_falls_back_instead_of_crashing(self):
        previous = os.environ.get("REFRESH_MARGIN")
        try:
            for garbage in ("", "abc", "0", "-5"):
                with self.subTest(value=garbage):
                    os.environ["REFRESH_MARGIN"] = garbage
                    self.assertEqual(refresh_margin(), 900)
        finally:
            if previous is None:
                os.environ.pop("REFRESH_MARGIN", None)
            else:
                os.environ["REFRESH_MARGIN"] = previous

    def test_a_key_with_no_expiry_at_all_counts_as_stale(self):
        # `expires = null` is an undeclared expiry — the state the bench exists to take
        # off the screen, never an acceptable state for the bench itself.
        self.assertTrue(needs_rearm({"expires": None}))
        self.assertTrue(needs_rearm({}))

    def test_an_expiry_written_as_a_numeric_epoch_is_still_understood(self):
        # The class of bug that started these projects: an epoch stored as text.
        future = datetime.now(timezone.utc) + timedelta(minutes=10)
        epoch = int(future.timestamp())
        self.assertFalse(needs_rearm({"expires": epoch}))
        self.assertFalse(needs_rearm({"expires": str(epoch)}))
        self.assertFalse(needs_rearm({"expires": epoch * 1000}))

    def test_every_key_is_created_with_an_expiry(self):
        # It is the reason the bench exists: without `duration`, LiteLLM writes
        # `expires = null` and the screen has no expiry at all to show.
        popular(self.proxy, self.api)
        created_keys = [c for m, cam, c in self.proxy.writes if cam == "/key/generate"]
        self.assertEqual(len(created_keys), len(KEYS))
        for key in created_keys:
            self.assertTrue(key.get("duration"),
                            f"key '{key.get('key_alias')}' created without duration")

    def test_every_model_is_bound_to_a_named_credential(self):
        # A key declared directly on the model is removed from the `/model/info`
        # response; only the named credential survives and gives provenance.
        popular(self.proxy, self.api)
        for model in self.proxy.models:
            self.assertTrue(
                model["litellm_params"].get("litellm_credential_name"),
                f"model '{model['model_name']}' without a named credential",
            )

    def test_no_secret_is_written_in_the_script_file(self):
        # The credential value comes from the environment; no literal key may be in the
        # file, which is versioned. By shape, not by list: a list of known secrets only
        # catches the secret someone has already leaked.
        path = os.path.join(ROOT, "tools", "seed_test_bench.py")
        with open(path, encoding="utf-8") as f:
            source = f.read()
        key_shapes = re.compile(
            r"\b(sk-[A-Za-z0-9_\-]{12,}"       # OpenAI, LiteLLM virtual key
            r"|gsk_[A-Za-z0-9_\-]{20,}"        # Groq
            r"|AIza[A-Za-z0-9_\-]{30,}"        # Google
            r"|xai-[A-Za-z0-9_\-]{20,}"        # xAI
            r"|[0-9a-f]{48,})\b"               # long hex: salt, token, hash
        )
        found = key_shapes.search(source)
        self.assertIsNone(
            found,
            f"the bench script has something shaped like a secret: {found.group()[:12] if found else ''}…",
        )
        # And the read has to come from the environment, naming the variable — never an
        # embedded value.
        for provider in PROVIDERS:
            self.assertIn(provider["env_var"], source)

    def test_the_credential_value_comes_from_the_environment(self):
        os.environ["GROQ_API_KEY"] = "value-from-env"
        self.assertEqual(credential_value("GROQ_API_KEY", False), "value-from-env")
        self.assertEqual(credential_value("GROQ_API_KEY", True), "os.environ/GROQ_API_KEY")

    def test_cleanup_only_touches_the_bench_prefix(self):
        popular(self.proxy, self.api)
        # Someone else's object, without the prefix, in the way.
        self.proxy.keys.append({"key_alias": "operator-key", "expires": None})
        self.proxy.teams.append({"team_alias": "operator-team", "team_id": "foreign-id"})
        self.proxy.models.append({"model_name": "operator-model",
                                  "litellm_params": {}, "model_info": {"id": "foreign-id"}})

        with contextlib.redirect_stdout(io.StringIO()):
            cleanup(self.api)

        self.assertEqual([k["key_alias"] for k in self.proxy.keys], ["operator-key"])
        self.assertEqual([t["team_alias"] for t in self.proxy.teams], ["operator-team"])
        self.assertEqual([m["model_name"] for m in self.proxy.models], ["operator-model"])

    def test_the_legacy_demo_is_named_not_guessed(self):
        # Retiring the hand-made demo deletes objects this script did not create; that
        # is why it goes by name, never by rule or prefix.
        for name in LEGACY_DEMO_NAMES["key_aliases"] + LEGACY_DEMO_NAMES["model_names"]:
            self.assertFalse(name.startswith(BENCH_PREFIX))


class TestGatewayVerdict(unittest.TestCase):
    """The proxy's `/health` in place of a probe that never had anything to probe."""

    def _engine(self, health, models):
        def opener(request, timeout=None):
            path = "/" + request.full_url.split("://", 1)[1].split("/", 1)[1]
            if path.startswith("/health"):
                return FakeResponse(json.dumps(health).encode())
            raise urllib.error.HTTPError(path, 404, "not found", {}, None)

        settings = Settings(litellm_url="http://proxy:4000", master_key="mk",
                            validate_credentials=True, validation_timeout=2.0)
        engine = SyncEngine(settings)
        engine.client = GatewayClient("http://proxy:4000", "mk", opener=opener)
        digest = {"details": [], "invalid_credentials": 0}
        engine._check_models([RegisteredModelRecord(m) for m in models], digest)
        return digest

    @staticmethod
    def _model_record(name, ident):
        # Exactly how LiteLLM answers: without `api_key`, because it does
        # `pop("api_key", None)` before returning the record.
        return {"model_name": name, "model_info": {"id": ident},
                "litellm_params": {"model": "groq/openai/gpt-oss-120b"}}

    def test_a_healthy_endpoint_becomes_an_accepted_credential(self):
        digest = self._engine(
            {"healthy_endpoints": [{"model_id": "m1"}], "unhealthy_endpoints": []},
            [self._model_record("groq-oss", "m1")],
        )
        self.assertEqual(digest["details"][0]["status"], "valid")
        self.assertEqual(digest["invalid_credentials"], 0)

    def test_an_authentication_error_becomes_a_rejected_credential(self):
        digest = self._engine(
            {"healthy_endpoints": [],
             "unhealthy_endpoints": [{"model_id": "m1",
                                      "error": 'GroqException - {"code":"invalid_api_key"}'}]},
            [self._model_record("groq-oss", "m1")],
        )
        self.assertEqual(digest["details"][0]["status"], "invalid")
        self.assertEqual(digest["invalid_credentials"], 1)

    def test_a_model_the_gateway_did_not_judge_stays_not_checked(self):
        # With no verdict from anyone, making one up would be worse than admitting the gap.
        digest = self._engine(
            {"healthy_endpoints": [{"model_id": "other"}], "unhealthy_endpoints": []},
            [self._model_record("groq-oss", "m1")],
        )
        self.assertEqual(digest["details"][0]["status"], "not_checked")

    def test_the_verdict_is_matched_by_model_id_not_by_name(self):
        # Two deployments can have the same `model_name`; `/health` only identifies by
        # `model_id`, and matching by name would swap the verdicts.
        digest = self._engine(
            {"healthy_endpoints": [{"model_id": "m1"}],
             "unhealthy_endpoints": [{"model_id": "m2", "error": "AuthenticationError"}]},
            [self._model_record("same-name", "m1"), self._model_record("same-name", "m2")],
        )
        statuses = [d["status"] for d in digest["details"]]
        self.assertEqual(statuses, ["valid", "invalid"])

    def test_an_unrelated_failure_is_not_called_an_invalid_credential(self):
        # Marking a good key as invalid sends the operator to replace the wrong
        # credential; when in doubt, the state is unknown.
        digest = self._engine(
            {"healthy_endpoints": [],
             "unhealthy_endpoints": [{"model_id": "m1", "error": "ModelNotFoundError"}]},
            [self._model_record("groq-oss", "m1")],
        )
        self.assertEqual(digest["details"][0]["status"], "unknown")
        self.assertEqual(digest["invalid_credentials"], 0)


class TestGatewayErrorClassification(unittest.TestCase):
    """`/health` returns the proxy traceback along with it; the screen gets one line."""

    def test_the_error_states_are_read_conservatively(self):
        cases = [
            ("litellm.AuthenticationError: MistralException", "invalid"),
            ('GroqException - {"code":"invalid_api_key"}', "invalid"),
            ("GeminiException - API key not valid.", "invalid"),
            ("litellm.RateLimitError: 429 too many requests", "rate_limited"),
            ("litellm.APIConnectionError: connection refused", "unreachable"),
            ("litellm.Timeout: request timed out", "unreachable"),
            ("something completely different", "unknown"),
            (None, "unknown"),
        ]
        for error, expected_value in cases:
            with self.subTest(error=error):
                self.assertEqual(_classify_gateway_error(error)["state"], expected_value)

    def test_a_line_number_in_the_traceback_is_not_read_as_an_http_status(self):
        # `/health` appends the proxy traceback after the message. A trace that goes
        # through `line 401` or `line 429` must not turn into "key refused" or
        # "rate limit" — that would tell someone to replace a good credential.
        error = (
            "litellm.NotFoundError: ModelNotFoundError\n\n"
            'stack trace: Traceback (most recent call last):\n'
            '  File "/app/.venv/lib/python3.13/site-packages/litellm/main.py", line 401, in completion\n'
            '  File "/app/.venv/lib/python3.13/site-packages/litellm/router.py", line 429, in acompletion\n'
        )
        self.assertEqual(_classify_gateway_error(error)["state"], "unknown")

    def test_only_the_first_line_of_the_stack_trace_reaches_the_screen(self):
        error = "litellm.AuthenticationError: key refused\n\nstack trace:\n  File ...\n  File ..."
        detail = _classify_gateway_error(error)["detail"]
        self.assertNotIn("\n", detail)
        self.assertIn("key refused", detail)


class TestGatewayRegistration(unittest.TestCase):
    def test_a_dry_run_writes_nothing_and_a_run_creates_one_model_per_gateway(self):
        proxy = FakeProxyClient()
        api = AdminAPI("http://proxy:4000", "mk", opener=proxy.opener)
        keys = {gw["env_var"]: "test-key" for gw in register_gateways.GATEWAYS}
        with mock.patch.dict(os.environ, keys), \
                mock.patch.object(register_gateways, "check_gateway_credential", return_value=""), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(register_gateways.register_gateways(api, write=False), 0)
            self.assertEqual(proxy.writes, [])
            created = register_gateways.register_gateways(api)
        self.assertEqual(created, len(register_gateways.GATEWAYS))
        self.assertEqual([m["model_name"] for m in proxy.models],
                         [gw["model_name"] for gw in register_gateways.GATEWAYS])


if __name__ == "__main__":
    unittest.main()
