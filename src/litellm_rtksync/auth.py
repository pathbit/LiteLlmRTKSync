"""Dashboard authentication with a recovery credential (break-glass).

Validation rule, in this order:

1. If there are saved credentials (changed from the screen), they are the source
   of truth: username and password must match what is saved exactly.
2. If nothing has been saved yet, the factory credentials apply (default or from
   the environment) — this is the container's first-access state.
3. Regardless of what is saved, user `admin` with a password equal to the
   *recovery hash* always gets in. It is the emergency exit for whoever forgot
   the password, with no need to delete the container volume.
4. Any other combination is invalid.

The recovery hash comes from DASHBOARD_RECOVERY_HASH. When the variable is not
set, a random hash is generated on first boot and written to disk with
permission 0600. The value never goes to the log: the log only says where the
file is, and the file is where the operator goes to get it.

All comparisons use hmac.compare_digest so response time leaks no information.
"""

import hashlib
import hmac
import json
import os
import secrets
from typing import Optional, Tuple

RECOVERY_FILE_NAME = ".dashboard_recovery"
RECOVERY_USER = "admin"

# Dashboard password policy. Enforced whenever the password is set or changed
# from the screen; headless setups do not go through here because whoever
# operates DASHBOARD_PASSWORD already controls the secret from outside.
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 20
SPECIAL_CHARACTERS = "!@#$%^&*()-_=+[]{};:,.<>?/\\|`~\"'"


def validate_password_strength(password: str) -> list:
    """Returns the translation keys of the rules the password does not meet.

    An empty list means the password is accepted. Returning all failures at once
    avoids the back and forth of fixing one requirement per attempt.
    """
    problems = []
    pwd = password or ""
    if len(pwd) < MIN_PASSWORD_LENGTH:
        problems.append("password.too_short")
    elif len(pwd) > MAX_PASSWORD_LENGTH:
        problems.append("password.too_long")
    if not any(c.isupper() for c in pwd):
        problems.append("password.needs_upper")
    if not any(c.islower() for c in pwd):
        problems.append("password.needs_lower")
    if not any(c.isdigit() for c in pwd):
        problems.append("password.needs_digit")
    if not any(c in SPECIAL_CHARACTERS for c in pwd):
        problems.append("password.needs_special")
    return problems



def constant_time_equals(a: str, b: str) -> bool:
    """Compares two strings in constant time."""
    return hmac.compare_digest(str(a or "").encode("utf-8"), str(b or "").encode("utf-8"))


def derive_recovery_hash(secret: str) -> str:
    """Derives from a secret the recovery hash shown to the operator."""
    return hashlib.sha256(str(secret).encode("utf-8")).hexdigest()


# --- Password storage -------------------------------------------------------
#
# The dashboard password lives in the synchronizer's SQLite as a PBKDF2 hash,
# never in plain text. The format carries its own parameters, so raising the
# cost later does not invalidate what is already stored.
PBKDF2_ITERATIONS = 240_000
PBKDF2_PREFIX = "pbkdf2_sha256"


def hash_password(password: str, *, salt: Optional[bytes] = None,
                  iterations: int = PBKDF2_ITERATIONS) -> str:
    """Derives the storable hash of a password."""
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", (password or "").encode("utf-8"), salt, iterations)
    return f"{PBKDF2_PREFIX}${iterations}${salt.hex()}${digest.hex()}"


def password_matches(stored: str, candidate: str) -> bool:
    """Compares a password with the stored value.

    Also accepts the plain text inherited from the old .dashboard_auth.json, so an
    existing install can keep signing in until it changes the password.
    """
    if not stored:
        return False

    if not stored.startswith(PBKDF2_PREFIX + "$"):
        return constant_time_equals(stored, candidate)

    try:
        _, iterations, salt_hex, digest_hex = stored.split("$", 3)
        expected = hashlib.pbkdf2_hmac(
            "sha256", (candidate or "").encode("utf-8"), bytes.fromhex(salt_hex), int(iterations)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(expected.hex(), digest_hex)


def read_stored_credentials(auth_file: str) -> Optional[Tuple[str, str]]:
    """Reads the credentials written from the screen. Returns None if never changed."""
    if not auth_file or not os.path.exists(auth_file):
        return None
    try:
        with open(auth_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            # Syntactically valid file with the wrong shape -- "[]", a number, a
            # string. Without this guard the .get below raised AttributeError, which
            # bubbled up to the HTTP handler and locked out both the configured
            # credential and the recovery one.
            return None
        user = data.get("user")
        password = data.get("password")
        if user and password:
            return str(user), str(password)
    except (OSError, ValueError):
        # A missing, unreadable or broken-JSON file is the same as "no stored
        # credential": the caller falls back to the environment or to the
        # recovery credential.
        pass
    return None


# Credential keys in the dashboard preferences database.
AUTH_USER_KEY = "auth.user"
AUTH_PASSWORD_KEY = "auth.password_hash"


def read_db_credentials(prefs_path: str) -> Optional[Tuple[str, str]]:
    """Credentials stored in the dashboard SQLite, or None if never set."""
    from .prefs import get_preference

    user = get_preference(prefs_path, AUTH_USER_KEY)
    stored = get_preference(prefs_path, AUTH_PASSWORD_KEY)
    if user and stored:
        return user, stored
    return None


def write_db_credentials(prefs_path: str, user: str, password: str) -> bool:
    """Writes the username and the password hash to the dashboard SQLite."""
    from .prefs import set_preferences

    return set_preferences(prefs_path, {AUTH_USER_KEY: user, AUTH_PASSWORD_KEY: hash_password(password)})


def resolve_recovery_hash(recovery_file: str) -> str:
    """Gets the recovery hash: environment first, else the one generated/saved locally."""
    from_env = os.environ.get("DASHBOARD_RECOVERY_HASH", "").strip()
    if from_env:
        return from_env

    if recovery_file and os.path.exists(recovery_file):
        try:
            with open(recovery_file, "r", encoding="utf-8") as f:
                saved = f.read().strip()
            if saved:
                return saved
        except OSError:
            # Disk full, permission denied, file removed along the way: treated as
            # "there is no recovery credential", which is exactly the state in which
            # normal authentication decides on its own.
            pass

    return ""


def ensure_recovery_hash(recovery_file: str) -> Tuple[str, bool]:
    """Ensures a recovery hash exists. Returns (hash, was_just_generated)."""
    existing = resolve_recovery_hash(recovery_file)
    if existing:
        return existing, False

    generated = derive_recovery_hash(secrets.token_hex(32))
    if recovery_file:
        try:
            os.makedirs(os.path.dirname(recovery_file) or ".", exist_ok=True)
            # 0600: only the process owner reads the emergency secret.
            fd = os.open(recovery_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(generated)
        except OSError:
            # Without a writable disk the hash is ephemeral (valid for this run only),
            # but the service still starts.
            pass
    return generated, True


def is_recovery_credential(user: str, password: str, recovery_hash: str) -> bool:
    """The recovery credential: `admin` with the recovery hash as the password."""
    return bool(
        recovery_hash
        and password
        and constant_time_equals(user, RECOVERY_USER)
        and constant_time_equals(password, recovery_hash)
    )


def verify_credentials(
    user: str,
    password: str,
    *,
    stored: Optional[Tuple[str, str]],
    factory_user: str,
    factory_password: str,
    recovery_hash: str = "",
) -> bool:
    """Applies the validation rule described at the top of the module."""
    if not user or not password:
        return False

    # 3. Emergency exit: admin + recovery hash always gets in.
    if is_recovery_credential(user, password, recovery_hash):
        return True

    if stored is not None:
        # 1. The password has been changed: only the saved credentials count.
        # password_matches understands both the PBKDF2 hash stored in SQLite and
        # the plain text inherited from the old file.
        stored_user, stored_password = stored
        # Both halves are always computed. With a plain `and`, a wrong user skipped
        # the password derivation and the response came back dozens of times
        # faster: the timing told whether the username exists.
        user_ok = constant_time_equals(user, stored_user)
        password_ok = password_matches(stored_password, password)
        return user_ok and password_ok

    # 2. First access: the factory credentials apply.
    user_ok = constant_time_equals(user, factory_user)
    password_ok = constant_time_equals(password, factory_password)
    return user_ok and password_ok
