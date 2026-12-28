#!/usr/bin/env python3
"""Registers the chained gateways — 9Router and OmniRoute — as LiteLLM providers.

The 9Router is `litellmrtk-9router`, which comes up in this same stack;
OmniRoute is still the gateway of a neighbor stack.

WHAT THIS SOLVES

A request arriving at LiteLLM leaves through one of the two gateways, and the
gateway picks the account and the final provider. For that the proxy needs two
things that do not come for free:

  1. REACH. 9Router is one of ours: `litellmrtk-9router` comes up in the same
     compose as this stack and is reached over the stack's own management
     network, depending on nothing else. That change made the stack
     self-sufficient — before, this script pointed at `9rtk-router`, which
     belongs to the 9RTKSync stack, and chaining only worked with the neighbor
     up.

     OmniRoute still belongs to ANOTHER stack, and for it the meeting happens on
     a second network, `rtk-inference-net`, declared as external in the composes
     and shared only by the gateways and this proxy. Without it, `omnirtk-router`
     does not even resolve from inside the LiteLLM container.

         docker network create rtk-inference-net

  2. CREDENTIAL. Both gateways require their own key on `/v1/*`, issued by each
     one's dashboard (`POST /api/keys`). The 9Router one and the OmniRoute one
     are validated against each gateway's local SQLite: they are not
     interchangeable, which is why they are two separate variables.

WHERE THE KEYS COME FROM

From the environment, never from argv — a command-line argument shows up in `ps`
and in shell history. `NINEROUTER_API_KEY` and `OMNIROUTE_API_KEY` live in the
repository's `.env`, which is gitignored. This script reads them, sends them to
the proxy once (which stores them encrypted in Postgres, with
`LITELLM_SALT_KEY`) and never prints the value — only prefix and length.

WHY A NAMED CREDENTIAL, NOT A LOOSE `api_key` ON THE MODEL

`/model/info` erases the `api_key` field from the response. Whoever later debugs
"which credential does this model use?" gets no answer. The API does keep
`litellm_credential_name`, so the provenance stays readable without the secret
leaking. And the `os.environ/NAME` reference does NOT work here: inside a named
credential LiteLLM stores the literal string, and the gateway answers
"Invalid API Key" (measured, and documented in `seed_test_bench.py`).

IDEMPOTENT

Run it as many times as you like: it looks up `/credentials` and `/model/info`
by name before creating, and reports what already existed.

USAGE

This repository has no `.venv` (unlike the siblings): the script only uses the
standard library, so the system `python3` is enough.

    python3 tools/register_gateways.py             # register (idempotent)
    python3 tools/register_gateways.py --dry-run   # only show what it would do
    python3 tools/register_gateways.py --check  # what is already registered
    python3 tools/register_gateways.py --probe    # real call on each gateway
"""

import argparse
import os
import sys
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

# The admin HTTP pieces already exist in the test bench; reusing them avoids a
# second client with different 401 handling and a different error message.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from seed_test_bench import (  # noqa: E402
    AdminAPI,
    BenchError,
    load_env_file,
    log,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_URL = "http://127.0.0.1:8083"

# Its own prefix, to tell it apart from what the test bench (`bench-`) creates
# and so that cleaning up one never takes the other along.
PREFIX = "gateway-"

# The two sibling gateways.
#
# `api_base` WITH `/v1`: LiteLLM appends "chat/completions" to whatever it gets.
# Without `/v1` the request would go to
# `http://litellmrtk-9router:20128/chat/completions` and the gateway would return
# 404 — which the proxy reports as a provider error, not a configuration error,
# and the clue is lost.
#
# `api_base` by SERVICE NAME, never `127.0.0.1:8383`: inside the LiteLLM
# container the loopback is LiteLLM itself.
#
# The double prefix in `model` is not a mistake. LiteLLM consumes only the first
# segment (`openai/`, which picks the dialect) and sends the rest intact in the
# body. So `openai/ag/gemini-3.8-flash` reaches 9Router as `ag/gemini-3.8-flash`,
# which is how it names a model: `provider/model`.
#
# The two models below are the ones that answered 200 with text when measured
# directly on the gateway, and both use an API KEY provider on purpose.
#
# `ag/...` (Antigravity) was the first choice and is the wrong one here:
# Antigravity joins 9Router through OAuth, and an OAuth account lives in the
# gateway database, which sits in a volume. Whoever follows the documented way to
# start from scratch (`docker compose down -v`) deletes the account too, and the
# call starts failing with `No active credentials for provider: antigravity` --
# which looks like a defect in the integration and is just an account that has to
# be reconnected by hand, on the screen. An API key provider is re-registered by
# script, and so serves as a test.
#
# And "measured directly on the gateway" is literal: being in `/v1/models` is NOT
# enough. The OmniRoute catalog advertises 1749 ids, and
# `groq/llama-3.3-70b-versatile` is one of them — but the inference path refuses
# that same id with 400 "not available in the active live catalog for provider
# 'groq'". What is advertised and what is served are different lists; only the
# real call decides. See docs/wiki/Chaining-Gateways.md.
#
# Why NOT a combo here: `auto/best-fast` lets OmniRoute itself pick account and
# provider, which is great in production and terrible for a test. Measured on
# four consecutive calls, the combo always landed on an EXTRACTION model, which
# returned `{"answer":"..."}`, `{"response":"..."}`, an unrelated date and a
# rambling text before getting the requested echo right. A test that fails like
# this is not measuring the integration -- it is measuring which model the combo
# drew, and yields both false negatives (transport right, text different) and
# false positives (text similar by chance). The concrete model isolates what we
# want to prove: that the request crossed the network, was authenticated and
# came back. The combo is still available for real use -- see
# docs/wiki/Chaining-Gateways.md.
GATEWAYS: List[Dict[str, Any]] = [
    {
        "name": "9router",
        "model_name": f"{PREFIX}9router-gemini",
        "model": "openai/gemini/gemini-3.8-flash",
        # THIS stack's 9Router, reached over its own management network. It used to
        # point at `http://9rtk-router:20128/v1`, which belongs to the 9RTKSync stack:
        # it worked but was fragile -- taking down the neighbor's stack broke inference
        # here, and bringing up only this stack gave a proxy with nothing to chain to.
        # See docs/wiki/Chaining-Gateways.md.
        "api_base": "http://litellmrtk-9router:20128/v1",
        # Address published on the host: the key check runs from here, from outside
        # the Docker networks, where the internal name does not resolve.
        "api_base_host": "http://127.0.0.1:8383/v1",
        "env_var": "NINEROUTER_API_KEY",
        "credential_name": f"{PREFIX}cred-9router",
        # Only to tell the operator where to check the trace of the call.
        "container": "litellmrtk-9router",
    },
    {
        "name": "omniroute",
        "model_name": f"{PREFIX}omniroute-granite",
        "model": "openai/openrouter/ibm-granite/granite-4.2-8b",
        "api_base": "http://omnirtk-router:20128/v1",
        "api_base_host": "http://127.0.0.1:8082/v1",
        "env_var": "OMNIROUTE_API_KEY",
        "credential_name": f"{PREFIX}cred-omniroute",
        "container": "omnirtk-router",
    },
]


def mask(value: str) -> str:
    """Prefix and length. A credential's value never goes to the output."""
    if not value:
        return "(empty)"
    return f"{value[:6]}*** (len={len(value)})"


def existing_credentials(api: AdminAPI) -> set:
    return {
        str(c.get("credential_name"))
        for c in api.list_credentials()
        if c.get("credential_name")
    }


def existing_models(api: AdminAPI) -> Dict[str, Dict[str, Any]]:
    """Model name -> what the proxy has registered on it.

    Returns a map, not a set of names, because "already exists" is not the whole
    question: the model may exist pointing at the WRONG gateway. That is what
    happened when chaining moved from `9rtk-router` (neighbor stack) to
    `litellmrtk-9router` (this stack) -- the name did not change, so the check by
    name said "already exists" and the old `api_base` survived in Postgres.
    """
    mapping: Dict[str, Dict[str, Any]] = {}
    for model in api.list_models():
        name = model.get("model_name")
        if not name:
            continue
        params = model.get("litellm_params") or {}
        mapping[str(name)] = {
            "api_base": params.get("api_base"),
            "model": params.get("model"),
            "credential_name": params.get("litellm_credential_name"),
        }
    return mapping


def register_gateways(api: AdminAPI, write: bool = True) -> int:
    """Ensures each gateway's credential and model. Returns how many it created."""
    creds = existing_credentials(api)
    models = existing_models(api)
    created = 0

    for gw in GATEWAYS:
        log(f"\n[{gw['name']}] → {gw['api_base']}")
        key = os.environ.get(gw["env_var"], "")
        if not key:
            log(f"  ! {gw['env_var']} is not in the environment — this gateway is left out.")
            log("    The key comes from the gateway dashboard (POST /api/keys) and lives in .env.")
            continue
        log(f"  key {gw['env_var']} = {mask(key)}")

        # The key in .env may be dead. It lives in the gateway database, and that
        # database sits in a volume: deleting the volume -- which is the documented way
        # to start from scratch -- takes the key along, while .env keeps the old value.
        # Without this check the script would register everything with a credential that
        # is no longer valid, and the error would only show up later, at inference,
        # saying the wrong thing.
        refusal = check_gateway_credential(gw)
        if refusal:
            log(f"  ! {refusal}")
            log(f"    Create a new key in the {gw['name']} dashboard and save it in {gw['env_var']}.")
            continue

        cred_name = gw["credential_name"]
        if cred_name in creds:
            # "Already exists" is not enough: it may hold the PREVIOUS key. The proxy
            # encrypts the value and never returns it, so there is no way to compare --
            # it can be recreated, and that is all. That is exactly what happened when the
            # stacks were recreated: the credential survived in LiteLLM's Postgres with the
            # key that died along with the gateway volume, and inference answered 401
            # saying the problem was the proxy's master key.
            if not write:
                log(f"  ~ credential '{cred_name}' would be recreated with the current key")
            else:
                try:
                    api.request("DELETE", f"/credentials/{cred_name}", None)
                except BenchError:
                    # Different versions expose different delete routes;
                    # if it failed, the POST below can still overwrite.
                    pass
                api.request("POST", "/credentials", {
                    "credential_name": cred_name,
                    "credential_info": {"custom_llm_provider": "openai"},
                    "credential_values": {"api_key": key},
                })
                log(f"  ~ credential '{cred_name}' updated with the current key")
        elif not write:
            log(f"  + credential '{cred_name}' would be created from {gw['env_var']}")
        else:
            api.request("POST", "/credentials", {
                "credential_name": cred_name,
                "credential_info": {"custom_llm_provider": "openai"},
                # Literal value: inside a named credential the `os.environ/NAME` reference
                # would be stored as a string and refused by the gateway. The proxy encrypts
                # this in Postgres.
                "credential_values": {"api_key": key},
            })
            log(f"  + credential '{cred_name}' created from {gw['env_var']}")

        model_name = gw["model_name"]
        registered = models.get(model_name)
        if registered is not None:
            # Check the DESTINATION, not just the name. A stale `api_base` is
            # silent: the model shows up in the list, `--probe` even answers
            # 200, and the call leaves through the old gateway -- the proof line
            # shows up in the neighbor's log, not in this stack's gateway log.
            current = registered.get("api_base")
            if current == gw["api_base"]:
                log(f"  = model '{model_name}' already exists → {current}")
                continue
            if not write:
                log(f"  ~ model '{model_name}' would be repointed: {current} → {gw['api_base']}")
                continue
            # Recreate instead of update: `/model/update` does not exist in every
            # proxy version, and delete-then-create gives the same result with a
            # single route. The id derives from the name, so it comes back the same.
            try:
                api.request("POST", "/model/delete", {"id": gw["model_name"]})
            except BenchError:
                # Different versions expose different delete routes; if it
                # failed, the POST below still tries to overwrite.
                pass
        elif not write:
            log(f"  + model '{model_name}' would be created → {gw['model']}")
            continue
        api.request("POST", "/model/new", {
            "model_name": model_name,
            "litellm_params": {
                "model": gw["model"],
                "api_base": gw["api_base"],
                "litellm_credential_name": cred_name,
            },
            # The id derives from the model NAME, not from the gateway. While it was
            # fixed per gateway, changing the model name collided with the id already
            # in the database and the proxy returned
            # `HTTP 500 Failed to add model to db` -- naming neither the id nor the
            # model, which sends the reader looking for a defect anywhere else.
            # Stable id for the same name (idempotency holds), different for a
            # different name.
            "model_info": {"id": gw["model_name"]},
        })
        # Success is announced AFTER the POST, never before. When repointing, the
        # old model has already been deleted when this line runs: announcing first
        # would make a failed POST print "repointed" followed by "failed", with
        # the model gone from the proxy and the output saying the opposite.
        if registered is None:
            created += 1
            log(f"  + model '{model_name}' created → {gw['model']}")
        else:
            log(f"  ~ model '{model_name}' repointed: "
                f"{registered.get('api_base')} → {gw['api_base']}")

    return created


def check(api: AdminAPI) -> None:
    """Shows how each gateway model ended up registered."""
    log("\ngateway models registered on this proxy:")
    found = False
    for m in api.list_models():
        name = str(m.get("model_name") or "")
        if not name.startswith(PREFIX):
            continue
        found = True
        params = m.get("litellm_params") or {}
        log(f"  {name}")
        log(f"    model      = {params.get('model')}")
        log(f"    api_base   = {params.get('api_base')}")
        log(f"    credential = {params.get('litellm_credential_name') or '(none)'}")
        # `api_key` is left out of the /model/info response on purpose; if it showed up
        # here, it would be a secret leaking in a check command.
        log(f"    api_key in the response = {'yes' if params.get('api_key') else 'no (expected)'}")
    if not found:
        log("  (none — run without --check to register)")


def check_gateway_credential(gw: Dict[str, Any]) -> str:
    """Asks the gateway ITSELF whether the credential is still valid.

    Returns "" when the key is accepted, or the reason for the refusal. It goes
    straight to the gateway, bypassing LiteLLM: a 401 from the proxy is ambiguous --
    it can be about LiteLLM's master key or the gateway key, and the message the
    proxy returns blames the former even when the problem is the latter.
    """
    key = os.environ.get(gw["env_var"], "")
    if not key:
        return f"{gw['env_var']} is empty in the environment"

    # The internal address only resolves from inside the inference network; from
    # here, on the host, use the published port.
    base = gw.get("api_base_host") or gw["api_base"]
    url = base.rstrip("/") + "/models"
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            if response.status == 200:
                return ""
            return f"{gw['env_var']}: got HTTP {response.status} from {url}"
    except urllib.error.HTTPError as error:
        if error.code == 401:
            return (f"{gw['env_var']} was REFUSED by {gw['name']} (HTTP 401). "
                    f"The key probably died with the gateway volume: "
                    f"run this script without --probe to create a new one.")
        return f"{gw['env_var']}: got HTTP {error.code} from {url}"
    except Exception as error:  # network, DNS, gateway down
        return f"could not reach {gw['name']} at {url}: {type(error).__name__}"


def probe_gateways(api: AdminAPI) -> int:
    """Really calls each gateway model and says how to check it on the gateway.

    A nice answer proves nothing by itself: it could have come from somewhere else.
    So every call carries a marker word, and the command that shows the matching
    line IN THE GATEWAY LOG is printed along with it — it is the match of the two
    that proves the request really went through there.
    """
    failures = 0
    for gw in GATEWAYS:
        mark = f"PROOF-{gw['name'].upper()}"
        log(f"\n[{gw['name']}] calling '{gw['model_name']}' …")

        # The key FIRST, inference SECOND. The order is not cosmetic.
        #
        # OmniRoute inference answers 200 with no credential at all
        # (fall-through in clientApi.ts:89-95), so a successful chat there
        # does NOT prove the key is valid -- it only proves the path exists. That is
        # exactly what happened after recreating the stacks: the keys had died
        # with the volumes, 9Router refused and OmniRoute cheerfully answered
        # "PROOF-OMNIROUTE" with an invalid credential.
        #
        # `/v1/models` is the route BOTH protect, and so it is the one that
        # tells "the key is valid" apart from "the path exists".
        key_status = check_gateway_credential(gw)
        if key_status:
            log(f"  ✗ CREDENTIAL: {key_status}")
            failures += 1
            continue
        log("  ✓ credential accepted by the gateway (/v1/models)")
        try:
            r = api.request("POST", "/v1/chat/completions", {
                "model": gw["model_name"],
                "messages": [{"role": "user",
                              "content": f"Answer with exactly this word: {mark}"}],
                # 200, not 40: `max_tokens` is the TOTAL output budget, and on a
                # reasoning model thinking eats that budget before any text is
                # left. With 40, granite spent 41 reasoning tokens and returned
                # EMPTY `content` with `finish_reason: length` -- which reads like
                # an integration failure without being one. With 200 (86 of
                # reasoning) the word comes out whole.
                "max_tokens": 200,
            })
        except BenchError as e:
            log(f"  ✗ FAILED: {e}")
            failures += 1
            continue
        choices = r.get("choices") or [{}]
        content = ((choices[0].get("message") or {}).get("content") or "").strip()
        usage = r.get("usage") or {}
        log(f"  ✓ HTTP 200 · content: {content!r}")
        log(f"    tokens: input={usage.get('prompt_tokens')} output={usage.get('completion_tokens')}")
        # Exact comparison, not `in`: a model that echoes the whole prompt has the
        # marker inside its answer and would pass without having answered anything.
        if content != mark:
            # Not a connection error: the path closed and the gateway answered. It is
            # the model the gateway picked that did not follow the instruction — in a
            # combo the gateway does the picking, and the pick changes between calls.
            log(f"    ! the text does not contain '{mark}' — the path worked, but the model "
                f"the gateway picked answered something else.")
        log(f"    check on the gateway:  docker logs {gw['container']} --since 2m | tail -20")
    return failures


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Registers 9Router and OmniRoute as LiteLLM providers.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--url", default=os.environ.get("BENCH_LITELLM_URL", DEFAULT_URL),
                   help=f"LiteLLM proxy address (default: {DEFAULT_URL})")
    p.add_argument("--dry-run", action="store_true",
                   help="shows what it would do, without writing anything to the proxy")
    p.add_argument("--check", "--conferir", dest="check", action="store_true",  # legacy-name
                   help="only lists the gateway models already registered")
    p.add_argument("--probe", "--testar", dest="probe_gateways", action="store_true",  # legacy-name
                   help="makes a real chat call on each gateway and shows "
                        "the command that displays the trace in the gateway log")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    # The repository's `.env` completes the environment without overwriting what is
    # already exported. The master key and the gateway keys come from there.
    load_env_file(os.path.join(ROOT, ".env"))

    master_key = os.environ.get("LITELLM_MASTER_KEY", "")
    if not master_key:
        log("LITELLM_MASTER_KEY is not in the environment or in the repository's .env.")
        return 2

    api = AdminAPI(args.url, master_key)
    try:
        if args.check:
            check(api)
            return 0
        if args.probe_gateways:
            return 1 if probe_gateways(api) else 0
        created = register_gateways(api, write=not args.dry_run)
        if args.dry_run:
            log("\n(--dry-run: nothing was written to the proxy)")
        else:
            log(f"\n{created} model(s) created in this run.")
            check(api)
    except BenchError as e:
        log(f"failed: {e}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
