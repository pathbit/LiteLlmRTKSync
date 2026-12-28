"""Configuração deste sincronizador, toda por variável de ambiente."""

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


# Endereço padrão do gateway: o nome de serviço do compose DESTE repositório.
# O prefixo vem da identidade para que os três não colidam na mesma rede.
DEFAULT_GATEWAY_URL = f"http://{CONTAINER_PREFIX}router:4000"


@dataclass
class Settings:
    """Tudo que o sincronizador precisa saber, e nada que ele deva adivinhar."""

    # -- proxy --------------------------------------------------------------
    # O default é o nome de serviço do compose deste repositório, e não um nome
    # curto genérico: sem LITELLM_URL definida este valor chega à tela, no cartão
    # de liveness, e um endereço que não resolve em rede nenhuma ensina errado
    # quem só olhou o painel.
    litellm_url: str = DEFAULT_GATEWAY_URL
    master_key: str = ""

    # -- ciclo --------------------------------------------------------------
    sync_interval: int = 300
    refresh_margin: int = 900
    cron_enabled: bool = True
    cron_interval: int = 300

    # -- teto da plataforma -------------------------------------------------
    # Nenhum time e nenhuma chave pode declarar limite acima destes. Vazio
    # significa "sem teto declarado", e o painel relata isso como escolha, nao
    # como erro.
    platform_rpm_limit: Optional[int] = None
    platform_tpm_limit: Optional[int] = None
    platform_max_budget: Optional[float] = None

    # -- painel -------------------------------------------------------------
    enable_web: bool = True
    web_host: str = "0.0.0.0"
    web_port: int = 9090
    dashboard_user: str = "admin"
    # Sem senha de fabrica: um valor estatico e, por definicao, uma credencial
    # publica. O primeiro acesso usa a credencial de recuperacao, gerada no
    # primeiro boot e gravada com modo 0600.
    dashboard_password: str = ""
    dashboard_auth_from_env: bool = False
    recovery_hash: str = ""

    # Proxies reversos cujo `X-Forwarded-For` vale (TRUSTED_PROXIES).
    trusted_proxies: tuple = ()
    # Nomes, além dos óbvios, a que o painel atende (ALLOWED_HOSTS).
    allowed_hosts: tuple = ()

    # -- validacao de credencial -------------------------------------------
    validate_credentials: bool = True
    validation_timeout: float = 8.0

    # -- armazenamento ------------------------------------------------------
    data_dir: str = "/app/data"

    @classmethod
    def from_env(cls) -> "Settings":
        # Quem manda no modo "credencial gerida pelo ambiente" e a SENHA, nunca
        # o nome de usuario: nome sozinho nao e credencial. O compose de exemplo
        # define DASHBOARD_USER e deixa DASHBOARD_PASSWORD vazia, e tratar isso
        # como autoritativo travaria a definicao de senha pela tela para sempre.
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

    # -- caminhos -----------------------------------------------------------

    def get_data_dir(self) -> str:
        """Diretorio de tudo que este processo escreve, CRIADO se faltar.

        Cair para $HOME quando o diretorio nao existe gravaria o banco de
        preferencias -- com a senha do painel dentro -- fora do volume de dados,
        e a senha sumiria ao recriar o container.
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
        """Segredo do cliente OIDC, no MESMO diretorio da credencial de
        recuperacao e com a mesma permissao 0600.

        Este projeto nao tem SQLite de gateway -- os irmaos derivam o diretorio
        do banco deles. Aqui a unica fonte e DATA_DIR, que e o volume onde tudo
        que este processo escreve ja mora.
        """
        from .sso import SECRET_FILE

        return os.path.join(self.get_data_dir(), SECRET_FILE)

    def get_log_dir(self) -> str:
        return os.environ.get("LOG_DIR") or os.path.join(self.get_data_dir(), "logs")

    # -- credenciais --------------------------------------------------------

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
        """O aviso de seguranca aparece enquanto nao houver senha gravada."""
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
        # A credencial gravada no banco de preferências vence; o ambiente só
        # entra quando é ele quem manda; e a de recuperação vale sempre, que é
        # o ponto de ela existir.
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
        """A credencial de recuperação: `admin` com o valor em vigor."""
        in_force = self.recovery_hash or resolve_recovery_hash(self.get_recovery_file_path())
        return is_recovery_credential(user, password, in_force)

    def get_local_user(self) -> str:
        """O nome da conta local do painel: o gravado pela tela, senão o do ambiente."""
        stored_hash = None if self.dashboard_auth_from_env else read_db_credentials(self.get_prefs_path())
        return stored_hash[0] if stored_hash else (self.dashboard_user or "admin")

    def platform_caps(self) -> dict:
        """Teto da plataforma no formato que o avaliador de limites consome."""
        return {
            "rpm_limit": self.platform_rpm_limit,
            "tpm_limit": self.platform_tpm_limit,
            "max_budget": self.platform_max_budget,
        }


def _without_line_breaks(name: str, value: str) -> str:
    """Segredo que viaja num cabeçalho HTTP: com quebra de linha, o serviço não começa.

    Segredo montado de arquivo costuma trazer um "\\n" no fim. O cabeçalho não o
    aceita, toda leitura falharia, e a mensagem de erro do `http.client` traz o
    valor inteiro. O erro nomeia a variável e NUNCA o valor.
    """
    if "\n" in value or "\r" in value:
        raise ValueError(
            f"{name} contém quebra de linha (comum em segredo montado de arquivo); "
            "remova-a do valor"
        )
    return value


def _cycle_interval(name: str, default: str) -> int:
    """Segundos entre ciclos: inteiro maior que zero, ou o serviço não começa.

    Zero ou negativo fazia o laço do daemon girar sem pausa sobre o proxy, e um
    texto derrubava a partida com um traceback que não dizia qual variável
    corrigir. O erro nomeia a variável e o valor; a linha de comando o imprime.
    """
    raw = os.environ.get(name, default)
    try:
        value = int(raw.strip())
    except ValueError:
        raise ValueError(f"{name}={raw!r} não é um número inteiro de segundos") from None
    if value <= 0:
        raise ValueError(f"{name}={raw!r} precisa ser maior que zero (segundos entre ciclos)")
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
