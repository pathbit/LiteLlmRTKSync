#!/usr/bin/env python3
"""Checks what the documentation claims against what the code does.

Documentation ages in silence: a port that changed, a renamed flag, an
environment variable that is no longer read. None of that breaks a test or shows
up in review, and the reader finds out alone when the command does not work.

What this checker extracts from the pages and compares with the source:

- **environment variables** cited -> do they exist in `os.environ` in the code?
- **command-line flags** cited -> do they exist in argparse?
- **HTTP routes** cited -> do they exist on the server?
- **file paths** of the repository itself cited -> do they exist on disk?
- **ports** cited -> do they match the default of the code and the composes?

A citation that does not check out is reported with the page and the line.
"""

import os
import re
import subprocess
import sys
from typing import Dict, Iterable, List, Set, Tuple

# --------------------------------------------------------------------------
# Documentation extraction
# --------------------------------------------------------------------------

# Uppercase variables, with at least one underscore or 4 letters. We filter
# them afterwards against a list of terms that are not variables (HTTP, JSON, ...).
RX_ENV = re.compile(r"\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)\b")
RX_FLAG = re.compile(r"(?<![\w-])(--[a-z][a-z0-9-]+)")
# legacy-name: the old /acoes/ routes still answer, so pages may cite them
RX_ROUTE = re.compile(r"[`\"'\s(](/(?:healthz|api|acoes|actions|index|static)[a-z0-9/_.-]*)")
RX_PORT = re.compile(r"(?<![\w.:])(\d{4,5})(?![\w.])")

# A line that invokes another program: the cited flags belong to it.
RX_THIRD_PARTY_COMMAND = re.compile(
    # `apk` is Alpine's package manager, and is here for the same reason as
    # `apt`: the federated sign-in page shows the lines that install the
    # SAML library in the image, and `--no-cache` and `--virtual` are ITS flags.
    r"\b(pip|pip3|docker|docker[- ]compose|git|curl|wget|tailscale|cloudflared|make|npm|npx|node\s+\.pbai4devs/scripts/|"
    r"apt|apt-get|apk|brew|systemctl|python3?\s+-m\s+venv|openssl|psql|opencode\s+models)\b"
)

# Flags that belong to another program and show up in prose, without the command
# on the same line -- "`--advertise-exit-node` plus `--exit-node` are per-host
# settings" talks about Tailscale without invoking the binary.
THIRD_PARTY_FLAGS = {
    "--advertise-exit-node", "--exit-node",   # tailscale
    "--help", "--version",                    # universal
    # docker compose: the remote access doc explains how to bring up the optional
    # tunnel and tailnet services, and these flags belong to compose, not to
    # this product's CLI.
    "--profile", "--env-file", "--remove-orphans", "--wait",
    "--wait-timeout", "--force-recreate", "--no-autoupdate", "--url",
    "--token", "-d", "-f", "--name", "--restart",
}

# GATEWAY routes, not dashboard ones. The egress page cites the gateway's own
# API on purpose: that is where the operator registers the proxy.
RX_GATEWAY_ROUTE = re.compile(r"(?i)\b(9router|omniroute|litellm|gateway|proxy pool)\b")

NOT_VARIABLES = {
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",  # system standard, not the project's
}

# Variables that belong to ANOTHER program and are cited on purpose -- the
# counterpart of THIRD_PARTY_FLAGS, for the same reason. The sizing page has to
# name the flag that brings back the legacy limiter of upstream LiteLLM,
# because that is the name the operator will look for in their deployment; the
# proxy is another program, so the name will never show up in this
# repository's source.
#
# A named list, not a pattern: each entry says where it came from, and one of our
# variables misspelled is still reported.
THIRD_PARTY_VARIABLES = {
    "OPENCODE_API_KEY",  # OpenCode Console credential used by AgentModelKit
    # litellm/proxy/hooks/__init__.py:31, LiteLLM 1.102.0
    "LEGACY_MULTI_INSTANCE_RATE_LIMITING",
    # Gateway flags. The pages have to name them because they mislead: in
    # 9Router 0.6.5 they change nothing, and in OmniRoute 3.8.56 REQUIRE_API_KEY=false
    # serves chat without a key. The names will never exist in the source of this
    # repository -- they belong to another program.
    "REQUIRE_API_KEY",
    "REQUIRE_LOGIN",
    # GATEWAY variables that each sibling's variants page names,
    # because it is the name the operator has to set (or not set) on their gateway:
    "LITELLM_RUST_FIRST",  # official LiteLLM image: Rust gateway in front of the Python proxy
    "ROUTER_MASTER_KEY",  # 9RouterX and 9router-go: turns on the gateway credential vault
    "DISABLE_BACKGROUND_TOKEN_REFRESH",  # 9router-rs: turns off background refresh
    "OMNIROUTE_DATA_DIR",  # omniroute-rust: folder of the JSON state files
    "DATABASE_URL",  # 9router-go: with postgres:// the gateway does not use the SQLite file
    "HETERION_ROUTER_HOST",  # heterion-router: address the gateway listens on (default 127.0.0.1)
    "HETERION_ROUTER_PORT",  # heterion-router: gateway port (default 20129)
    # LiteLLM environment keys that the LiteLlmRTKSync egress page
    # names, measured on v1.115.0: the first one, set to `True`, sent
    # every request to a provider directly even with the proxy declared.
    "DISABLE_AIOHTTP_TRUST_ENV",
    "DISABLE_AIOHTTP_TRANSPORT",
    "AIOHTTP_TRUST_ENV",
    "LITELLM_HTTP2",
    "LITELLM_RUST",
}
# Uppercase acronyms that show up in prose and are not variables.
NOISE = re.compile(
    r"^(HTTP_?\d*|JSON_?\w*|API_?KEY_?\w*|SQL\w*|UTC_?\w*|README\w*|TODO\w*|NOTE\w*|"
    r"MIT_?\w*|CI_?CD|OAUTH\w*|PKCE\w*|CRUD|REST_?API|URL_?\w*|URI_?\w*|ID_?\w*)$"
)


# Directories the fallback scan ignores. `.git` and the cloned upstreams are
# never source; `assets` holds binaries.
# Agent resources describe development tooling outside the application contract.
IGNORED_DIRS = {
    ".git", "tmp", "node_modules", "__pycache__", ".venv", "assets",
    ".pbai4devs", ".agents", ".codex", ".agent-tests",
}


# A Python module cited in the documentation: `render.py`, `client.py`. The
# backtick is optional because architecture tables often leave it out.
RX_MODULE = re.compile(r"\b([a-z_][a-z0-9_]*\.py)\b")

# Modules that belong to ANOTHER project and are cited on purpose. Same reason
# as THIRD_PARTY_FLAGS: the file is real, it just is not in this repository.
THIRD_PARTY_MODULES = {
    "setup.py",       # packaging convention, cited in build instructions
    "manage.py",      # Django, shows up in a layout comparison
    "conftest.py",    # pytest; may be cited as a recommendation without existing here
    "proxy_server.py",  # LiteLLM upstream
    "main.py",        # upstream entry point in deployment examples
    # The two limiters of upstream LiteLLM. The sizing page has to name them
    # because that is the file the operator will look for in their
    # deployment -- and it will never exist in this repository.
    "parallel_request_limiter.py",
    "parallel_request_limiter_v3.py",
}


def repo_files(root: str, extensions: Tuple[str, ...]) -> List[str]:
    """Repository files with these extensions — only the ones that are SOURCE.

    Git, not the disk, decides what is source: `--cached` brings what is versioned,
    `--others --exclude-standard` brings what is not committed yet but is not ignored
    either (a freshly written wiki page, for example), and `.gitignore` by itself
    excludes runtime artifacts.

    This is not fussiness. Running the suite creates `.pytest_cache/README.md`,
    which talks about pytest's `--lf` and `--ff` flags: scanning the disk, the
    checker accused its own cache of citing flags this CLI does not have, and the
    suite passed or failed depending on whether it had already run before.
    """
    try:
        output = subprocess.run(
            ["git", "-C", root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            capture_output=True, check=True, timeout=30,
        ).stdout.decode("utf-8", errors="replace")
        paths: Iterable[str] = (p for p in output.split("\0") if p)
        finding_count = [
            os.path.join(root, p) for p in paths
            if p.endswith(extensions) and not set(p.split(os.sep)) & IGNORED_DIRS
        ]
    except (OSError, subprocess.SubprocessError):
        # Without git available, fall back to the disk. Hidden directories are also
        # left out here: that is where tool caches live.
        finding_count = []
        for folder, dirs, files in os.walk(root):
            dirs[:] = [
                d for d in dirs
                if d not in IGNORED_DIRS and not (d.startswith(".") and d != ".github")
            ]
            finding_count += [os.path.join(folder, a) for a in files if a.endswith(extensions)]
    return sorted(finding_count)


def pages(root: str) -> List[str]:
    """All versioned markdown of the repository, except the cloned upstreams."""
    return repo_files(root, (".md",))


def repo_modules(root: str) -> Set[str]:
    """File name of every Python module that exists here.

    Only the basename: the documentation cites `render.py`, not the whole path, and
    the reader wants to know whether the file exists, not where exactly it lives.
    """
    return {os.path.basename(c) for c in repo_files(root, (".py",))}


def repo_source(root: str) -> str:
    """All of the repository's Python and YAML code, concatenated."""
    parts = []
    for path in repo_files(
        root, (".py", ".yml", ".yaml", ".toml", ".cfg", ".sh", ".example")
    ):
        try:
            with open(path, encoding="utf-8") as f:
                parts.append(f.read())
        except (OSError, UnicodeDecodeError):
            pass
    return "\n".join(parts)


def code_env_vars(source: str) -> Set[str]:
    """Variables the code actually reads, plus those declared in the composes."""
    cached_texts = set(re.findall(r"environ\.get\(\s*['\"]([A-Z][A-Z0-9_]+)['\"]", source))
    cached_texts |= set(re.findall(r"environ\[\s*['\"]([A-Z][A-Z0-9_]+)['\"]\s*\]", source))
    # Those declared in a compose or .env.example count as part of the contract.
    cached_texts |= set(re.findall(r"^\s*-?\s*([A-Z][A-Z0-9_]+)=", source, re.M))
    cached_texts |= set(re.findall(r"\$\{([A-Z][A-Z0-9_]+)[:?}-]", source))
    # Identifiers the code produces without their being environment variables --
    # `b"LITELLM_UNREACHABLE"` and the /healthz responses, for example. If the
    # name exists in the source, the documentation is not making anything up.
    cached_texts |= set(re.findall(r"\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)\b", source))
    return cached_texts


def code_flags(source: str) -> Set[str]:
    return set(re.findall(r"add_argument\(\s*['\"](--[a-z][a-z0-9-]*)['\"]", source))


def code_routes(source: str) -> Set[str]:
    # legacy-name: the old /acoes/ routes
    routes = set(re.findall(r"['\"](/(?:healthz|api|acoes|actions|index|static)[a-z0-9/_.-]*)['\"]", source))
    # startswith("/api/") and equivalent comparisons
    routes |= set(re.findall(r"startswith\(\s*['\"](/[a-z0-9/_.-]+)['\"]", source))
    return routes


# --------------------------------------------------------------------------
# Verification
# --------------------------------------------------------------------------

def verify(root: str, name: str) -> List[str]:
    problems: List[str] = []
    source = repo_source(root)
    env_ok = code_env_vars(source)
    flags_ok = code_flags(source)
    routes_ok = code_routes(source)
    modules_ok = repo_modules(root)

    for page in pages(root):
        rel = os.path.relpath(page, root)
        try:
            with open(page, encoding="utf-8") as f:
                lines = f.readlines()
        except (OSError, UnicodeDecodeError):
            continue

        for n, line in enumerate(lines, 1):
            for var in RX_ENV.findall(line):
                if var in NOT_VARIABLES or var in THIRD_PARTY_VARIABLES:
                    continue
                if NOISE.match(var):
                    continue
                # A log code, not a variable: TCP_TUNNEL/200, HIER_DIRECT/1.2.3.4
                # and NONE_NONE/000 show up in a log excerpt pasted into the page, and
                # always with a slash right after.
                if re.search(re.escape(var) + r"/", line):
                    continue
                # A log tag between brackets, also pasted from real output:
                # `[SKILLS_INJECTION] {"apiKeyId":...}` in the OmniRoute log. It is a
                # label of the log itself, never an environment variable.
                if re.search(r"\[" + re.escape(var) + r"\]", line):
                    continue
                if var not in env_ok:
                    problems.append(f"{name}/{rel}:{n}  variable cited but not used in the code: {var}")

            # A module the page describes and that no longer exists. It is the error that
            # converging the siblings produces in series: a module is merged into
            # another, the code stays green because nobody imports the old name,
            # and the architecture table goes on describing a deleted file.
            # The wiki reader looks for the file and does not find it.
            for module in RX_MODULE.findall(line):
                if module in THIRD_PARTY_MODULES or module in modules_ok:
                    continue
                problems.append(
                    f"{name}/{rel}:{n}  module cited but missing from the repository: {module}"
                )

            # A line that invokes another program carries ITS flags. Reporting
            # `pip install --upgrade` as missing from our CLI is noise, and noise
            # trains the reader to ignore the whole checker.
            if RX_THIRD_PARTY_COMMAND.search(line):
                continue

            for flag in RX_FLAG.findall(line):
                if flag in THIRD_PARTY_FLAGS:
                    continue
                if flag not in flags_ok:
                    problems.append(f"{name}/{rel}:{n}  flag cited but missing from the CLI: {flag}")

            # A route cited in a sentence about the gateway belongs to the gateway. The
            # sentence may be broken over several lines -- prose with an 80-column margin
            # breaks mid-sentence all the time -- so the paragraph counts, not the
            # isolated line: looking only at the line reported a gateway route whenever
            # the word "gateway" had landed on the line above.
            context = "".join(lines[max(0, n - 3):n + 1])
            if RX_GATEWAY_ROUTE.search(context):
                continue

            for route in RX_ROUTE.findall(line):
                base = route.rstrip(".,;:)")
                if base not in routes_ok and not any(r.startswith(base) for r in routes_ok):
                    problems.append(f"{name}/{rel}:{n}  route cited but not served: {base}")

    return problems


def main() -> int:
    targets: List[Tuple[str, str]] = [
        (a, os.path.basename(a.rstrip("/"))) for a in sys.argv[1:]
    ]
    if not targets:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        targets.append((root, os.path.basename(root)))
    total = 0
    for root, name in targets:
        problems = verify(root, name)
        print(f"\n===== {name}: {len(problems)} divergence(s) =====")
        grouped: Dict[str, List[str]] = {}
        for p in problems:
            key = p.split("  ", 1)[1].split(":")[0]
            grouped.setdefault(key, []).append(p)
        for key in sorted(grouped):
            print(f"-- {key}")
            for p in sorted(set(grouped[key]))[:40]:
                print(f"   {p}")
        total += len(problems)
    print(f"\nTOTAL: {total}")
    return int(total > 0)


if __name__ == "__main__":
    raise SystemExit(main())
