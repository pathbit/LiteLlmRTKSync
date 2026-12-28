#!/usr/bin/env python3
"""Seeds the LiteLlmRTKSync test bench on the LiteLLM proxy.

Why it exists: the dashboard can only show what the proxy has. A fresh install
has no key with an expiry, no named credential and no team above the cap — and
the screen, honestly, answers "expiry not declared", "none declared", "not
verified". That is not a dashboard defect: it is missing data on the other side.
This script creates the other side.

What it creates, and why each thing:

  teams      — two, one within the platform cap and one above it, so that the
               limit incoherence detector (`limits.py`) has something to find in
               both directions: key×team and team×platform;
  keys       — WITH `duration`, because without `duration` LiteLLM writes
               `expires = null` and there is no expiry for the dashboard to show.
               One active, one inside the renewal margin, one already expired,
               one incoherent with the team cap and one blocked;
  credential — named (`/credentials`), with the value read from the ENVIRONMENT.
               LiteLLM's `/model/info` REMOVES `api_key` from the response, but
               keeps `litellm_credential_name`: the named credential is the only
               provenance the dashboard can see;
  models     — pointing at real providers, tied to the named credential.

SECRET: none. Provider keys are read from the environment (or from `.env`, which
is gitignored) and sent to the proxy by value; with `--env-reference`, as
`os.environ/NAME`, which requires the variable in the proxy's environment
(compose does not put it there by default). Nothing is written to this file, and
no credential value goes to standard output.

Usage:

    python3 tools/seed_test_bench.py             # creates what is missing
    python3 tools/seed_test_bench.py --cleanup    # removes only what this script creates
    python3 tools/seed_test_bench.py --check  # only shows the state, writes nothing

Idempotent: each object is looked up by name before being created. Running twice
does not duplicate. Every bench object has the `bench-` prefix, and `--cleanup`
only touches what has that prefix — what already existed on the proxy is none of
its business.
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

# Prefix of everything this script creates. It is the contract with `--cleanup`:
# nothing without this prefix is deleted, and nothing with it is considered
# someone else's.
BENCH_PREFIX = "bench-"
# Cleanup also removes what earlier versions of this script created.
OWN_PREFIXES = (BENCH_PREFIX, "bancada-")  # legacy-name

DEFAULT_URL = "http://127.0.0.1:8083"
DEFAULT_TIMEOUT = 30.0

# Same default margin as the synchronizer (`REFRESH_MARGIN`, config.py). It is
# what defines "inside the renewal window" for the bench's ephemeral key.
DEFAULT_REFRESH_MARGIN = 900


def refresh_margin() -> int:
    """Renewal margin in seconds, read AT CALL TIME — never at import.

    The repository's `.env` only enters the environment when `main()` loads it, and
    that happens after the import. Fixing the margin in a module constant would make
    the script see 900 while the sync container uses another value from the same
    `.env` — the two disagreeing in silence, which is exactly the kind of mismatch
    this bench is built not to have.
    """
    try:
        value = int(os.environ.get("REFRESH_MARGIN") or DEFAULT_REFRESH_MARGIN)
    except ValueError:
        return DEFAULT_REFRESH_MARGIN
    return value if value > 0 else DEFAULT_REFRESH_MARGIN


def ephemeral_duration(margin: Optional[int] = None) -> str:
    """Duration of the ephemeral key, always INSIDE the current margin.

    Derived, not fixed: a hand-written duration ("14m") becomes larger than the
    margin as soon as someone lowers `REFRESH_MARGIN`, and then the key is born
    outside the window, is re-armed on every run and the dashboard never shows
    "Expiring". One minute of slack below the cap gives time for the key to be read
    while still inside the window.
    """
    margin = refresh_margin() if margin is None else margin
    return f"{max(60, margin - 60)}s"

# -- bench design -------------------------------------------------------------
# Declarative on purpose: what the screen will show is written here, not
# scattered among the HTTP calls.

TEAMS: List[Dict[str, Any]] = [
    {
        # Within any reasonable platform cap: this is the "well configured" team,
        # and it serves as a contrast to the other one.
        "team_alias": f"{BENCH_PREFIX}team-strict",
        "rpm_limit": 60,
        "tpm_limit": 20000,
        "max_budget": 5.0,
    },
    {
        # Above the platform cap in all three fields. LiteLLM accepts it without
        # complaint — exactly the incoherence the dashboard has to report.
        "team_alias": f"{BENCH_PREFIX}team-relaxed",
        "rpm_limit": 300,
        "tpm_limit": 400000,
        "max_budget": 250.0,
    },
]

KEYS: List[Dict[str, Any]] = [
    {
        "key_alias": f"{BENCH_PREFIX}key-active",
        "team_alias": f"{BENCH_PREFIX}team-strict",
        "duration": "720h",
        "rpm_limit": 30,
        "max_budget": 1.0,
        # State expected on the dashboard, for the final report to check.
        "expected_status": "Active",
    },
    {
        # Born one minute below the current margin, so it falls into "Expiring".
        # It is the only cell of the bench that decays on its own — past the margin it
        # becomes "Expired" and the screen loses the intermediate state. That is why it
        # is `ephemeral`: every run checks the live expiry and recreates the key when it
        # has already left the margin, instead of skipping because the alias exists.
        # The `duration` is not fixed here: it comes from `ephemeral_duration()`, so it
        # does not contradict the margin the day someone changes `REFRESH_MARGIN`.
        "key_alias": f"{BENCH_PREFIX}key-renewing",
        "team_alias": f"{BENCH_PREFIX}team-strict",
        "duration": None,
        "rpm_limit": 20,
        "ephemeral": True,
        "expected_status": "Expiring",
    },
    {
        # `duration` has to be positive; 1 s expires on its own while the script
        # is still running. The proxy keeps returning the expired key — which is
        # exactly the case the dashboard exists to show.
        "key_alias": f"{BENCH_PREFIX}key-expired",
        "team_alias": f"{BENCH_PREFIX}team-strict",
        "duration": "1s",
        "expected_status": "Expired",
    },
    {
        # 600 rpm inside a team whose cap is 60. 60 applies; the record says 600.
        "key_alias": f"{BENCH_PREFIX}key-incoherent",
        "team_alias": f"{BENCH_PREFIX}team-strict",
        "duration": "720h",
        "rpm_limit": 600,
        "tpm_limit": 90000,
        "expected_status": "Active (with a limit finding)",
    },
    {
        "key_alias": f"{BENCH_PREFIX}key-blocked",
        "team_alias": f"{BENCH_PREFIX}team-relaxed",
        "duration": "720h",
        "blocked": True,
        "expected_status": "Blocked",
    },
]

# Real providers. `env_var` is the variable name, NEVER the value: whoever has
# the variable set joins the bench, whoever does not is skipped with a warning.
PROVIDERS: List[Dict[str, Any]] = [
    {
        "name": "groq",
        "env_var": "GROQ_API_KEY",
        "credential_name": f"{BENCH_PREFIX}cred-groq",
        "model_name": f"{BENCH_PREFIX}groq-gpt-oss-120b",
        "model": "groq/openai/gpt-oss-120b",
        "api_base": "https://api.groq.com/openai/v1",
    },
    {
        "name": "mistral",
        "env_var": "MISTRAL_API_KEY",
        "credential_name": f"{BENCH_PREFIX}cred-mistral",
        "model_name": f"{BENCH_PREFIX}mistral-small",
        "model": "mistral/mistral-small-latest",
        "api_base": "https://api.mistral.ai/v1",
    },
    {
        "name": "gemini",
        "env_var": "GEMINI_API_KEY",
        "credential_name": f"{BENCH_PREFIX}cred-gemini",
        "model_name": f"{BENCH_PREFIX}gemini-flash",
        "model": "gemini/gemini-3.6-flash",
        # Gemini is not OpenAI-compatible: the provider's default address is the right
        # one, and declaring a wrong one here would break the health check.
        "api_base": None,
    },
]


class BenchError(RuntimeError):
    """Failure the operator needs to read in full, without a traceback."""


# -- transport ----------------------------------------------------------------


class AdminAPI:
    """The LiteLLM admin calls the bench uses.

    The `opener` is injectable for the same reason as in `LiteLLMClient`: the test
    of this tool cannot depend on a running container.
    """

    def __init__(self, base_url: str, master_key: str, timeout: float = DEFAULT_TIMEOUT,
                 opener: Optional[Any] = None):
        self.base_url = (base_url or "").rstrip("/")
        self.master_key = master_key or ""
        self.timeout = timeout
        self.opener = opener

    def request(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None) -> Any:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("User-Agent", "LiteLlmRTKSync-bench/1.0")
        req.add_header("Authorization", f"Bearer {self.master_key}")
        if data is not None:
            req.add_header("Content-Type", "application/json")

        send = self.opener or urllib.request.urlopen
        try:
            with send(req, timeout=self.timeout) as response:
                body = response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:400] if hasattr(e, "read") else str(e)
            if e.code in (401, 403):
                raise BenchError(
                    f"{method} {path}: master key refused by the proxy (HTTP {e.code}). "
                    "Check LITELLM_MASTER_KEY."
                ) from e
            raise BenchError(f"{method} {path}: HTTP {e.code} — {detail}") from e
        except (urllib.error.URLError, OSError) as e:
            raise BenchError(f"{method} {path}: proxy unreachable at {self.base_url} ({e})") from e

        if not body.strip():
            return {}
        try:
            return json.loads(body)
        except ValueError as e:
            raise BenchError(f"{method} {path}: response is not JSON ({e})") from e

    # -- reads -----------------------------------------------------------

    def list_teams(self) -> List[Dict[str, Any]]:
        data = self.request("GET", "/team/list")
        if isinstance(data, list):
            return [t for t in data if isinstance(t, dict)]
        return [t for t in (data or {}).get("teams", []) if isinstance(t, dict)]

    def list_keys(self) -> List[Dict[str, Any]]:
        keys: List[Dict[str, Any]] = []
        page = 1
        while True:
            data = self.request(
                "GET", f"/key/list?{urllib.parse.urlencode({'page': page, 'size': 100, 'return_full_object': 'true'})}"
            )
            batch = [k for k in (data or {}).get("keys", []) if isinstance(k, dict)]
            if not batch:
                break
            keys.extend(batch)
            if page >= int((data or {}).get("total_pages") or 1):
                break
            page += 1
        return keys

    def list_models(self) -> List[Dict[str, Any]]:
        try:
            data = self.request("GET", "/model/info")
        except BenchError as e:
            # An install with no model at all answers 500 on this route; that is a
            # normal state, and treating it as a failure would block the first run.
            if "HTTP 500" in str(e) or "HTTP 404" in str(e):
                return []
            raise
        return [m for m in (data or {}).get("data", []) if isinstance(m, dict)]

    def list_credentials(self) -> List[Dict[str, Any]]:
        try:
            data = self.request("GET", "/credentials")
        except BenchError as e:
            if "HTTP 404" in str(e):
                return []
            raise
        return [c for c in (data or {}).get("credentials", []) if isinstance(c, dict)]


# -- helpers ------------------------------------------------------------------


def log(message: str) -> None:
    print(message, flush=True)


def load_env_file(path: str) -> None:
    """Completes the environment with the repository's `.env`, overwriting nothing.

    The `.env` is gitignored and is where the real keys live. Reading from it avoids
    requiring the operator to export six variables by hand before running the bench.
    """
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, _, value = line.partition("=")
            name = name.strip()
            # The real environment takes precedence: whoever exported the variable wanted
            # that value, and the file cannot contradict it.
            if name and name not in os.environ:
                os.environ[name] = value.strip().strip('"').strip("'")


def credential_value(env_var: str, use_env_reference: bool) -> str:
    """What goes to the proxy as the provider key. Always from the ENVIRONMENT.

    Two forms, and the choice between them is not a preference — it is a measured
    limitation of LiteLLM 1.100.1:

      1. value read from this script's environment (DEFAULT). The proxy stores it
         encrypted with `LITELLM_SALT_KEY`. It works, and it is what makes the
         dashboard show "Named credential" instead of "None declared";
      2. `os.environ/NAME` (`--env-reference`). Inside a NAMED credential LiteLLM
         **does not resolve** that reference:
         `CredentialAccessor.get_credential_values`
         (`litellm/litellm_core_utils/credential_accessor.py:11-19`) returns the
         stored value as is, without going through `get_secret`. The provider gets
         the literal string `os.environ/GROQ_API_KEY` and answers "Invalid API Key".
         The reference is only resolved when it sits in `litellm_params.api_key`
         directly on the model — and then `/model/info` REMOVES the field from the
         response, and the dashboard again has no provenance to show.

    In neither case is the secret written to a file in the repository.
    """
    if use_env_reference:
        return f"os.environ/{env_var}"
    return os.environ.get(env_var, "")


# -- creation -----------------------------------------------------------------


def ensure_teams(api: AdminAPI, write: bool = True) -> Dict[str, str]:
    """Creates the missing teams and returns the alias → team_id map.

    LiteLLM does NOT enforce `team_alias` uniqueness: creating without checking
    first would produce a new team on every run. The check is here.
    """
    existing = {str(t.get("team_alias")): str(t.get("team_id"))
                  for t in api.list_teams() if t.get("team_alias")}
    mapping: Dict[str, str] = {}
    for spec in TEAMS:
        alias = spec["team_alias"]
        if alias in existing:
            mapping[alias] = existing[alias]
            log(f"  = team '{alias}' already exists")
            continue
        if not write:
            log(f"  + team '{alias}' would be created")
            continue
        response = api.request("POST", "/team/new", {
            "team_alias": alias,
            "rpm_limit": spec["rpm_limit"],
            "tpm_limit": spec["tpm_limit"],
            "max_budget": spec["max_budget"],
        })
        mapping[alias] = str(response.get("team_id") or "")
        log(f"  + team '{alias}' created (rpm={spec['rpm_limit']} "
            f"tpm={spec['tpm_limit']} budget={spec['max_budget']})")
    return mapping


def remaining_seconds(record: Dict[str, Any]) -> Optional[float]:
    """Seconds until the record's `expires`, or None if there is no expiry.

    Tolerates ISO-8601 and epoch (text or number) for the same reason as
    `models.parse_instant`: an epoch stored as text is the class of bug that started
    these projects, and it is not going to slip by silently here.
    """
    value = record.get("expires")
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)) or str(value).strip().isdigit():
            seconds = float(str(value).strip())
            if seconds > 1e11:  # came in milliseconds
                seconds /= 1000.0
            instant = datetime.fromtimestamp(seconds, tz=timezone.utc)
        else:
            instant = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except (ValueError, OSError, OverflowError):
        return None
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    return (instant - datetime.now(timezone.utc)).total_seconds()


def needs_rearm(record: Dict[str, Any], margin: Optional[int] = None) -> bool:
    """The ephemeral key left the renewal window and no longer works as an example.

    Outside the window means both already expired (remaining <= 0) and still too far
    away (remaining > margin) — the second case only happens if someone changes the
    margin, but it costs one comparison and avoids a mute bench.
    """
    margin = refresh_margin() if margin is None else margin
    remaining = remaining_seconds(record)
    return remaining is None or remaining <= 0 or remaining > margin


def ensure_keys(api: AdminAPI, teams: Dict[str, str], write: bool = True) -> int:
    """Creates the missing virtual keys. The generated token is NEVER printed."""
    existing = {str(k.get("key_alias")): k for k in api.list_keys() if k.get("key_alias")}
    created_keys = 0
    for spec in KEYS:
        alias = spec["key_alias"]
        # The ephemeral key declares no fixed expiry: it comes from the current margin.
        duration = ephemeral_duration() if spec.get("ephemeral") else spec["duration"]
        current_record = existing.get(alias)
        if current_record is not None:
            # Only the ephemeral key is re-evaluated; the others count while they exist.
            if not spec.get("ephemeral") or not needs_rearm(current_record):
                log(f"  = key '{alias}' already exists")
                continue
            if not write:
                log(f"  ~ key '{alias}' would be re-armed (left the renewal window)")
                continue
            api.request("POST", "/key/delete", {"key_aliases": [alias]})
            log(f"  ~ key '{alias}' left the renewal window: removed to re-arm")
        elif not write:
            log(f"  + key '{alias}' would be created (duration={duration})")
            continue
        payload: Dict[str, Any] = {
            "key_alias": alias,
            # Without `duration` LiteLLM writes `expires = null`, and the dashboard says
            # "expiry not declared" — which is true, and is what this bench exists to stop
            # being the case.
            "duration": duration,
        }
        team_id = teams.get(spec.get("team_alias", ""))
        if team_id:
            payload["team_id"] = team_id
        for field_name in ("rpm_limit", "tpm_limit", "max_budget", "blocked"):
            if field_name in spec:
                payload[field_name] = spec[field_name]
        api.request("POST", "/key/generate", payload)
        created_keys += 1
        log(f"  + key '{alias}' created (ttl={duration}, "
            f"expected status: {spec['expected_status']})")
    return created_keys


def ensure_credentials_and_models(api: AdminAPI, env_reference: bool,
                                   write: bool = True) -> int:
    """Creates a named credential + model for each provider with a key in the env.

    The named credential is not a whim: LiteLLM's `/model/info` removes `api_key`
    from the response (`remove_sensitive_info_from_deployment`), but keeps
    `litellm_credential_name` on the exception list. A key declared directly on the
    model is INVISIBLE to whoever reads the API — and the dashboard, correctly, has
    nothing to show. The named credential is the only readable provenance.
    """
    creds = {str(c.get("credential_name")) for c in api.list_credentials()
             if c.get("credential_name")}
    models = {str(m.get("model_name")) for m in api.list_models() if m.get("model_name")}
    created = 0

    for provider in PROVIDERS:
        env_var = provider["env_var"]
        if not os.environ.get(env_var):
            log(f"  ! provider '{provider['name']}' skipped: {env_var} is not in the environment")
            continue

        cred_name = provider["credential_name"]
        if cred_name in creds:
            log(f"  = credential '{cred_name}' already exists")
        elif not write:
            log(f"  + credential '{cred_name}' would be created from {env_var}")
        else:
            api.request("POST", "/credentials", {
                "credential_name": cred_name,
                "credential_info": {"custom_llm_provider": provider["name"]},
                # The value leaves the environment and goes into the proxy encrypted. It
                # does not show up in a log, in this script's output or in the repository.
                "credential_values": {
                    "api_key": credential_value(env_var, env_reference)
                },
            })
            log(f"  + credential '{cred_name}' created from {env_var}"
                + (" (by os.environ reference)" if env_reference else ""))

        model_name = provider["model_name"]
        if model_name in models:
            log(f"  = model '{model_name}' already exists")
            continue
        if not write:
            log(f"  + model '{model_name}' would be created pointing at {provider['model']}")
            continue
        params: Dict[str, Any] = {
            "model": provider["model"],
            "litellm_credential_name": cred_name,
        }
        if provider.get("api_base"):
            params["api_base"] = provider["api_base"]
        api.request("POST", "/model/new", {
            "model_name": model_name,
            "litellm_params": params,
            "model_info": {"id": f"{BENCH_PREFIX}{provider['name']}"},
        })
        created += 1
        log(f"  + model '{model_name}' created → {provider['model']}")
    return created


# -- retiring the hand-made demo ----------------------------------------------

# What existed on the proxy before this bench: objects created by hand in an
# earlier session, with no expiry and no named credential. They are EXACTLY what
# makes the dashboard say "Expiry unknown" and "Not exposed by the gateway",
# because the data does not exist on the other side. The bench replaces them --
# but only when asked, and naming each one: guessing which objects someone else
# created and deleting them is not a script's job.
LEGACY_DEMO_NAMES = {
    # legacy-name: these objects already exist on proxies under these names
    "key_aliases": ["chave-incoerente-rpm600", "chave-coerente-rpm30"],
    # legacy-name: same
    "team_aliases": ["time-demo-teto60"],
    "model_names": ["mistral-small", "groq-gpt-oss-120b", "gemini-3.6-flash"],
}


def retire_demo(api: AdminAPI) -> None:
    """Removes the hand-made demo, by name. Nothing by prefix, nothing by rule."""
    models = {str(m.get("model_name")): (m.get("model_info") or {}).get("id")
               for m in api.list_models()}
    for name in LEGACY_DEMO_NAMES["model_names"]:
        ident = models.get(name)
        if ident:
            api.request("POST", "/model/delete", {"id": str(ident)})
            log(f"  - legacy model '{name}' removed")

    aliases = {str(k.get("key_alias")) for k in api.list_keys()}
    targets = [a for a in LEGACY_DEMO_NAMES["key_aliases"] if a in aliases]
    if targets:
        api.request("POST", "/key/delete", {"key_aliases": targets})
        for a in targets:
            log(f"  - legacy key '{a}' removed")

    teams = {str(t.get("team_alias")): str(t.get("team_id")) for t in api.list_teams()}
    ids = [teams[a] for a in LEGACY_DEMO_NAMES["team_aliases"] if a in teams]
    if ids:
        api.request("POST", "/team/delete", {"team_ids": ids})
        for a in LEGACY_DEMO_NAMES["team_aliases"]:
            if a in teams:
                log(f"  - legacy team '{a}' removed")


# -- cleanup ------------------------------------------------------------------


def cleanup(api: AdminAPI) -> None:
    """Removes ONLY what has the bench prefix, in the order the proxy accepts.

    Models before credentials (a model tied to a deleted credential is orphaned),
    keys before teams (LiteLLM refuses to delete a team with a live key).
    """
    models = [m for m in api.list_models()
               if str(m.get("model_name", "")).startswith(OWN_PREFIXES)]
    for model in models:
        ident = (model.get("model_info") or {}).get("id")
        if not ident:
            continue
        api.request("POST", "/model/delete", {"id": str(ident)})
        log(f"  - model '{model.get('model_name')}' removed")

    for cred in api.list_credentials():
        name = str(cred.get("credential_name") or "")
        if name.startswith(OWN_PREFIXES):
            api.request("DELETE", f"/credentials/{urllib.parse.quote(name)}")
            log(f"  - credential '{name}' removed")

    aliases = [str(k.get("key_alias")) for k in api.list_keys()
               if str(k.get("key_alias") or "").startswith(OWN_PREFIXES)]
    if aliases:
        # By alias, not by token: the token only exists at the moment of creation,
        # and keeping it somewhere to be able to delete later would mean creating a
        # secret file that does not need to exist.
        api.request("POST", "/key/delete", {"key_aliases": aliases})
        for alias in aliases:
            log(f"  - key '{alias}' removed")

    ids = [str(t.get("team_id")) for t in api.list_teams()
           if str(t.get("team_alias") or "").startswith(OWN_PREFIXES)]
    if ids:
        api.request("POST", "/team/delete", {"team_ids": ids})
        for t in ids:
            log(f"  - team {t} removed")


# -- check --------------------------------------------------------------------


def check(api: AdminAPI) -> Dict[str, int]:
    """Bench state as the dashboard will read it. No secret leaves from here."""
    keys = [k for k in api.list_keys()
              if str(k.get("key_alias") or "").startswith(BENCH_PREFIX)]
    models = [m for m in api.list_models()
               if str(m.get("model_name") or "").startswith(BENCH_PREFIX)]
    teams = [t for t in api.list_teams()
             if str(t.get("team_alias") or "").startswith(BENCH_PREFIX)]

    log("")
    log("Bench state, through the admin API:")
    log(f"  teams   : {len(teams)}")
    for t in teams:
        log(f"            {t.get('team_alias')} — rpm={t.get('rpm_limit')} "
            f"tpm={t.get('tpm_limit')} budget={t.get('max_budget')}")
    log(f"  keys    : {len(keys)}")
    with_expiry = 0
    for k in keys:
        expires = k.get("expires")
        if expires:
            with_expiry += 1
        log(f"            {k.get('key_alias')} — expires={expires or 'null'} "
            f"rpm={k.get('rpm_limit')} blocked={bool(k.get('blocked'))}")
    log(f"  models  : {len(models)}")
    without_credential = 0
    for m in models:
        params = m.get("litellm_params") or {}
        cred = params.get("litellm_credential_name")
        if not cred:
            without_credential += 1
        log(f"            {m.get('model_name')} — named credential="
            f"{cred or '(none)'} api_base={params.get('api_base') or '(default)'}")

    return {
        "teams": len(teams),
        "keys": len(keys),
        "keys_with_expiry": with_expiry,
        "models": len(models),
        "models_without_credential": without_credential,
    }


# -- entry point --------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Seeds (or cleans up) the LiteLlmRTKSync test bench.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--url", default=os.environ.get("BENCH_LITELLM_URL", DEFAULT_URL),
                   help=f"LiteLLM proxy URL (default: {DEFAULT_URL})")
    p.add_argument("--cleanup", "--limpar", dest="cleanup", action="store_true",  # legacy-name
                   help=f"removes everything that starts with {' or '.join(OWN_PREFIXES)} and exits")
    p.add_argument("--check", "--conferir", dest="check", action="store_true",  # legacy-name
                   help="only shows the current state, without writing anything")
    p.add_argument("--retire-demo", "--aposentar-demo", dest="retire_demo", action="store_true",  # legacy-name
                   help="also removes the hand-made demo that the bench replaces "
                        f"({', '.join(LEGACY_DEMO_NAMES['key_aliases'] + LEGACY_DEMO_NAMES['model_names'])}). "
                        "Opt-in on purpose: these are objects this script did not create.")
    p.add_argument("--env-reference", "--referencia-ambiente", dest="env_reference", action="store_true",  # legacy-name
                   help="stores the credential as 'os.environ/NAME' instead of the value. "
                        "LiteLLM 1.100.1 does NOT resolve that reference inside a named "
                        "credential — the model comes up with an invalid key. "
                        "It exists for the day upstream resolves it.")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    load_env_file(os.path.join(root, ".env"))

    master_key = os.environ.get("LITELLM_MASTER_KEY", "")
    if not master_key:
        log("ERROR: LITELLM_MASTER_KEY is not in the environment or in the repository's .env.")
        return 2

    api = AdminAPI(args.url, master_key)

    try:
        if args.cleanup:
            log(f"Cleaning up the bench at {args.url} (only the prefixes {', '.join(OWN_PREFIXES)})…")
            cleanup(api)
            check(api)
            return 0

        write = not args.check
        if args.retire_demo and write:
            log("Retiring the hand-made demo that this bench replaces:")
            retire_demo(api)
        if args.check:
            log(f"Checking the bench at {args.url} (nothing will be written)…")
        else:
            log(f"Seeding the bench at {args.url}…")

        # The value coming from the environment is the default because it is the only
        # form LiteLLM 1.100.1 actually honors in a named credential; see the
        # comment on `credential_value`.
        reference = args.env_reference

        log("Teams:")
        teams = ensure_teams(api, write)
        if not teams:
            # In check mode the map comes back empty; reading again solves it.
            teams = {str(t.get("team_alias")): str(t.get("team_id"))
                     for t in api.list_teams() if t.get("team_alias")}
        log("Virtual keys:")
        ensure_keys(api, teams, write)
        log("Credentials and models:")
        ensure_credentials_and_models(api, reference, write)

        if write:
            # The 1 s key has to expire before the check, or it shows up as active and
            # the report lies about its own state.
            time.sleep(2)
        digest = check(api)

        log("")
        if digest["keys"] and digest["keys_with_expiry"] < len(KEYS):
            log("WARNING: not every bench key has an expiry — the dashboard will "
                "keep showing 'Expiry unknown' for the ones missing it.")
        if digest["models_without_credential"]:
            log("WARNING: some bench model has no named credential — the "
                "Credential column will still have no readable provenance.")
        log("Done. The synchronizer dashboard reads the keys live; the model "
            "table only changes after a cycle (restart the sync container or "
            "wait SYNC_INTERVAL).")
        return 0
    except BenchError as e:
        log(f"ERROR: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
