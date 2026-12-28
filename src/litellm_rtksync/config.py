"""Configuration of this synchronizer, all of it through environment variables."""

import os
from dataclasses import dataclass
from typing import Optional, Tuple

from .identity import CONTAINER_PREFIX
from .auth import (
    ensure_recovery_hash,
    is_recovery_credential,
    read_db_credentials,
    resolve_recovery_hash,
    validate_password_strength,
    verify_credentials,
    write_db_credentials,
)
from .boundary import parse_allowed_hosts, parse_trusted_proxies

RECOVERY_FILE_NAME = ".dashboard_recovery"


def _flag(name: str, default: str = "1") -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


# Default gateway address: the compose service name of THIS repository. The
# prefix comes from the identity so the three do not collide on the same network.
DEFAULT_GATEWAY_URL = f"http://{CONTAINER_PREFIX}router:4000"


@dataclass
class Settings:
    """Everything the synchronizer needs to know, and nothing it has to guess."""

    # -- proxy --------------------------------------------------------------
    # The default is the compose service name of this repository, not a short
    # generic name: with no LITELLM_URL set this value reaches the screen, on the
    # liveness card, and an address that resolves on no network misleads anyone who
    # only looked at the dashboard.
    litellm_url: str = DEFAULT_GATEWAY_URL
    master_key: str = ""

    # -- cycle --------------------------------------------------------------
    sync_interval: int = 300
    refresh_margin: int = 900
    cron_enabled: bool = True
    cron_interval: int = 300

    # -- platform cap -------------------------------------------------------
    # No team and no key may declare a limit above these. Empty means "no cap
    # declared", and the dashboard reports that as a choice, not as an error.
    platform_rpm_limit: Optional[int] = None
    platform_tpm_limit: Optional[int] = None
    platform_max_budget: Optional[float] = None

    # -- dashboard ----------------------------------------------------------
    enable_web: bool = True
    web_host: str = "0.0.0.0"
    web_port: int = 9090
    dashboard_user: str = "admin"
    # No factory password: a static value is, by definition, a public credential.
    # The first access uses the recovery credential, generated on first boot and
    # written with mode 0600.
    dashboard_password: str = ""
    dashboard_auth_from_env: bool = False
    recovery_hash: str = ""

    # Reverse proxies whose `X-Forwarded-For` is honored (TRUSTED_PROXIES).
    trusted_proxies: tuple = ()
    # Names, besides the obvious ones, the dashboard answers to (ALLOWED_HOSTS).
    allowed_hosts: tuple = ()

    # -- credential validation ---------------------------------------------
    validate_credentials: bool = True
    validation_timeout: float = 8.0

    # -- storage ------------------------------------------------------------
    data_dir: str = "/app/data"

    @classmethod
    def from_env(cls) -> "Settings":
        # What decides the "credential managed by the environment" mode is the PASSWORD,
        # never the username: a name alone is not a credential. The example compose file
        # sets DASHBOARD_USER and leaves DASHBOARD_PASSWORD empty, and treating that as
        # authoritative would block setting a password on the screen forever.
        env_user = os.environ.get("DASHBOARD_USER")
        env_pass = os.environ.get("DASHBOARD_PASSWORD")
        password = env_pass or ""

        return cls(
            litellm_url=os.environ.get("LITELLM_URL", DEFAULT_GATEWAY_URL).rstrip("/"),
            master_key=_without_line_breaks("LITELLM_MASTER_KEY", os.environ.get("LITELLM_MASTER_KEY", "")),
            sync_interval=_cycle_interval("SYNC_INTERVAL", "300"),
            refresh_margin=int(os.environ.get("REFRESH_MARGIN", "900")),
            cron_enabled=_flag("CRON_ENABLED"),
            cron_interval=int(os.environ.get("CRON_INTERVAL", os.environ.get("SYNC_INTERVAL", "300"))),
            platform_rpm_limit=_optional_int("PLATFORM_RPM_LIMIT"),
            platform_tpm_limit=_optional_int("PLATFORM_TPM_LIMIT"),
            platform_max_budget=_optional_float("PLATFORM_MAX_BUDGET"),
            enable_web=_flag("ENABLE_WEB_DASHBOARD"),
            web_host=os.environ.get("WEB_HOST", "0.0.0.0"),
            web_port=int(os.environ.get("WEB_PORT", "9090")),
            dashboard_user=env_user or "admin",
            dashboard_password=password,
            dashboard_auth_from_env=bool(password),
            recovery_hash=os.environ.get("DASHBOARD_RECOVERY_HASH", ""),
            trusted_proxies=parse_trusted_proxies(os.environ.get("TRUSTED_PROXIES", "")),
            allowed_hosts=parse_allowed_hosts(os.environ.get("ALLOWED_HOSTS", "")),
            validate_credentials=_flag("CREDENTIAL_CHECK_ENABLED"),
            validation_timeout=float(os.environ.get("CREDENTIAL_CHECK_TIMEOUT", "8")),
            data_dir=os.environ.get("DATA_DIR", "/app/data"),
        )

    # -- paths --------------------------------------------------------------

    def get_data_dir(self) -> str:
        """Directory for everything this process writes, CREATED if missing.

        Falling back to $HOME when the directory does not exist would write the
        preferences database -- with the dashboard password in it -- outside the data
        volume, and the password would be lost when the container is recreated.
        """
        base = self.data_dir
        if base:
            try:
                os.makedirs(base, exist_ok=True)
            except OSError:
                base = ""
        if not base or not os.path.isdir(base):
            base = os.path.expanduser("~")
        return base

    def get_prefs_path(self) -> str:
        from .prefs import resolve_prefs_path

        return resolve_prefs_path(self.get_data_dir())

    def get_recovery_file_path(self) -> str:
        return os.path.join(self.get_data_dir(), RECOVERY_FILE_NAME)

    def get_sso_secret_path(self) -> str:
        """OIDC client secret, in the SAME directory as the recovery credential and
        with the same 0600 permission.

        This project has no gateway SQLite -- the siblings derive the directory from
        their database. Here the only source is DATA_DIR, the volume where everything
        this process writes already lives.
        """
        from .sso import SECRET_FILE

        return os.path.join(self.get_data_dir(), SECRET_FILE)

    def get_log_dir(self) -> str:
        return os.environ.get("LOG_DIR") or os.path.join(self.get_data_dir(), "logs")

    # -- credentials --------------------------------------------------------

    def ensure_recovery_hash(self) -> Tuple[str, bool]:
        if self.recovery_hash:
            return self.recovery_hash, False
        value, generated = ensure_recovery_hash(self.get_recovery_file_path())
        self.recovery_hash = value
        return value, generated

    def has_stored_password(self) -> bool:
        if self.dashboard_auth_from_env:
            return True
        return read_db_credentials(self.get_prefs_path()) is not None

    def is_default_password(self) -> bool:
        """The security warning shows for as long as no password has been saved."""
        return not self.has_stored_password()

    def check_password_strength(self, password: str):
        return validate_password_strength(password)

    def update_auth_credentials(self, user: str, password: str) -> bool:
        if self.dashboard_auth_from_env:
            return False
        if self.check_password_strength(password):
            return False
        effective_user = (user or self.dashboard_user or "admin").strip() or "admin"
        if not write_db_credentials(self.get_prefs_path(), effective_user, password):
            return False
        self.dashboard_user = effective_user
        self.dashboard_password = password
        return True

    def verify_credentials(self, user: str, password: str) -> bool:
        # The credential stored in the preferences database wins; the environment only
        # comes in when it is the one in charge; and the recovery one always works,
        # which is the point of it existing.
        stored_hash = None if self.dashboard_auth_from_env else read_db_credentials(self.get_prefs_path())
        return verify_credentials(
            user,
            password,
            stored=stored_hash,
            factory_user=self.dashboard_user if self.dashboard_auth_from_env else "",
            factory_password=self.dashboard_password if self.dashboard_auth_from_env else "",
            recovery_hash=self.recovery_hash or resolve_recovery_hash(self.get_recovery_file_path()),
        )

    def is_recovery_credential(self, user: str, password: str) -> bool:
        """The recovery credential: `admin` with the value in force."""
        in_force = self.recovery_hash or resolve_recovery_hash(self.get_recovery_file_path())
        return is_recovery_credential(user, password, in_force)

    def get_local_user(self) -> str:
        """The local dashboard account name: saved from the screen, else from the environment."""
        stored_hash = None if self.dashboard_auth_from_env else read_db_credentials(self.get_prefs_path())
        return stored_hash[0] if stored_hash else (self.dashboard_user or "admin")

    def platform_caps(self) -> dict:
        """Platform cap in the format the limit evaluator consumes."""
        return {
            "rpm_limit": self.platform_rpm_limit,
            "tpm_limit": self.platform_tpm_limit,
            "max_budget": self.platform_max_budget,
        }


def _without_line_breaks(name: str, value: str) -> str:
    """Secret that travels in an HTTP header: with a line break, the service does not start.

    A secret mounted from a file often brings a "\\n" at the end. The header does
    not accept it, every read would fail, and the `http.client` error message
    carries the whole value. The error names the variable and NEVER the value.
    """
    if "\n" in value or "\r" in value:
        raise ValueError(
            f"{name} contains a line break (common in a secret mounted from a file); "
            "remove it from the value"
        )
    return value


def _cycle_interval(name: str, default: str) -> int:
    """Seconds between cycles: an integer greater than zero, or the service does not start.

    Zero or negative made the daemon loop spin with no pause over the proxy, and a
    string crashed startup with a traceback that did not say which variable to fix.
    The error names the variable and the value; the command line prints it.
    """
    raw = os.environ.get(name, default)
    try:
        value = int(raw.strip())
    except ValueError:
        raise ValueError(f"{name}={raw!r} is not a whole number of seconds") from None
    if value <= 0:
        raise ValueError(f"{name}={raw!r} must be greater than zero (seconds between cycles)")
    return value


def _optional_int(name: str) -> Optional[int]:
    value = os.environ.get(name, "").strip()
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _optional_float(name: str) -> Optional[float]:
    value = os.environ.get(name, "").strip()
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None
