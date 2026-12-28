"""Preferências da interface persistidas em SQLite.

Usa um banco próprio do sincronizador, nunca o SQLite do gateway: escrever
tabelas nossas no banco do gateway criaria acoplamento de schema e risco de
conflito com as migrações dele.

O caminho segue o mesmo diretório das demais credenciais locais do painel, então
a preferência sobrevive a troca de navegador, aba anônima e limpeza de cache —
ao contrário do localStorage.
"""

import os
import sqlite3
import stat
import threading
from typing import Dict, Optional

PREFS_FILE_NAME = "ui_prefs.sqlite"
_lock = threading.Lock()


def resolve_prefs_path(base_dir: str) -> str:
    """Caminho do banco de preferências dentro do diretório informado."""
    return os.path.join(base_dir or ".", PREFS_FILE_NAME)


def _restrict_to_owner(path: str) -> None:
    """O banco guarda o hash da senha do painel: nasce, e fica, legível só pelo dono.

    Sem isto o arquivo nascia com o modo que o processo tivesse (0644 no
    container), ao lado da credencial de recuperação, que já é 0600.
    """
    if not path or path == ":memory:" or path.startswith("file:"):
        return
    try:
        os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
        # `lstat`: através de um link simbólico o `chmod` mudaria o arquivo para
        # onde ele aponta, que não é nosso.
        mode = os.lstat(path).st_mode
        if stat.S_ISREG(mode) and mode & 0o077:
            os.chmod(path, 0o600)
    except OSError:
        # Sem permissão para criar ou ajustar, quem responde é o connect logo
        # abaixo, com o erro que quem chama já sabe tratar.
        pass


def _connect(path: str) -> sqlite3.Connection:
    _restrict_to_owner(path)
    conn = sqlite3.connect(path, timeout=10.0)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS ui_preferences ("
        "  key TEXT PRIMARY KEY,"
        "  value TEXT NOT NULL,"
        "  updated_at TEXT NOT NULL DEFAULT (datetime('now'))"
        ")"
    )
    return conn


def get_preference(path: str, key: str, default: Optional[str] = None) -> Optional[str]:
    """Lê uma preferência. Devolve o padrão quando o banco não existe ou falha."""
    if not path:
        return default
    try:
        with _lock:
            conn = _connect(path)
            try:
                row = conn.execute(
                    "SELECT value FROM ui_preferences WHERE key = ?", (key,)
                ).fetchone()
            finally:
                conn.close()
        return row[0] if row else default
    except sqlite3.Error:
        return default


def set_preference(path: str, key: str, value: str) -> bool:
    """Grava uma preferência. Devolve False quando o disco não permite escrita."""
    return set_preferences(path, {key: value})


def set_preferences(path: str, values: Dict[str, str]) -> bool:
    """Writes preferences that belong together in one transaction: all of them or none."""
    if not path:
        return False
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with _lock:
            conn = _connect(path)
            try:
                with conn:
                    conn.executemany(
                        "INSERT INTO ui_preferences (key, value, updated_at) "
                        "VALUES (?, ?, datetime('now')) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                        "updated_at = excluded.updated_at",
                        [(key, str(value)) for key, value in values.items()],
                    )
            finally:
                conn.close()
        return True
    except (sqlite3.Error, OSError):
        return False
