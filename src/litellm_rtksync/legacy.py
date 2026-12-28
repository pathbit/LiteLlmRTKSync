"""Old public names, kept working for deployments that still use them.

The project's names are English now. What something outside the code may still
send or spell -- a bookmark, a script, a saved form post, the scheduler history
on disk -- is listed here next to its current name, and the rest of the package
only knows the current one.
"""

import logging
from typing import Dict, List
from urllib.parse import parse_qsl, urlencode

# Old request paths.
ROUTES = {
    "/credenciais-atualizadas": "/credentials-updated",
    "/sso/oidc/iniciar": "/sso/oidc/start",
    "/sso/saml/iniciar": "/sso/saml/start",
    "/acoes/atualizar": "/actions/refresh",
    "/acoes/cron": "/actions/cron",
    "/acoes/idioma": "/actions/language",
    "/acoes/testar-gateway": "/actions/test-gateway",
    "/acoes/credenciais": "/actions/credentials",
    "/acoes/sso": "/actions/sso",
}

# Old posted field names, per current path.
FIELDS = {
    "/login": {
        "usuario": "username",
        "senha": "password",
        "desafio": "challenge",
        "resposta": "answer",
    },
    "/actions/credentials": {"senha_atual": "current_password"},
    "/actions/sso": {
        "senha_atual": "current_password",
        "senha_local": "local_password",
        "senha": "password",
        "desligar": "disable",
    },
}

# Old query parameters of the paginated grids.
QUERY = {
    "pag_conexoes": "page_connections",
    "pag_chaves": "page_keys",
    "pag_modelos": "page_models",
    "pag_combos": "page_combos",
}

# Log tags of earlier versions, which the stored scheduler history still carries.
ERROR_TAGS = ("FALHA", "ERRO")
WARNING_TAGS = ("AVISO",)

# Releases up to 1.1.0 showed the dashboard in Portuguese until someone chose a
# language. An installation made by one of them keeps it.
PREVIOUS_DEFAULT_LANGUAGE = "pt"

# Login-failure lines as releases up to 1.1.0 wrote them, by their current text.
# Operators' tools (fail2ban and the like) may match them, so every failure is
# written in both forms.
LOGIN_FAILURE_LINES = {
    "[LOGIN] credential refused at the Basic door, from %s":
        "[LOGIN] credencial recusada na porta Basic, de %s",
    "[LOGIN] attempt cap reached at the Basic door, from %s":
        "[LOGIN] teto de tentativas atingido na porta Basic, de %s",
    "[LOGIN] challenge refused on the form, from %s":
        "[LOGIN] desafio recusado no formulário, de %s",
    "[LOGIN] credential refused on the form, from %s":
        "[LOGIN] credencial recusada no formulário, de %s",
    "[LOGIN] attempt cap reached, from %s":
        "[LOGIN] teto de tentativas atingido, de %s",
    "[LOGIN] wrong current password on password change, from %s":
        "[LOGIN] senha atual errada na troca de senha, de %s",
}


def log_login_failure(logger: logging.Logger, line: str, address: str) -> None:
    """Writes a login failure as it reads now and as earlier releases wrote it."""
    logger.warning(line, address)
    logger.warning(LOGIN_FAILURE_LINES[line], address)


def current_path(target: str) -> str:
    """The request target with old paths and old query names replaced.

    It runs before the route, session and origin checks, so an old path is
    gated exactly like the current one.
    """
    path, mark, query = target.partition("?")
    path = ROUTES.get(path, path)
    pairs = parse_qsl(query, keep_blank_values=True)
    names = {name for name, _ in pairs}
    if names & set(QUERY):
        # A current name wins over its old one.
        query = urlencode([
            (QUERY.get(name, name), value)
            for name, value in pairs
            if QUERY.get(name) not in names
        ])
    return path + mark + query


def current_fields(path: str, fields: Dict[str, List[str]]) -> Dict[str, List[str]]:
    """The posted form with old field names replaced; a current name wins."""
    current = dict(fields)
    for old, new in FIELDS.get(path, {}).items():
        if old in current:
            values = current.pop(old)
            current.setdefault(new, values)
    return current


def connection_result(ok: bool, message: str) -> Dict[str, object]:
    """The SSO connection test reply, with the message under both keys."""
    return {"ok": ok, "message": message, "mensagem": message}
