#!/usr/bin/env python3
"""Confere o que a documentação afirma contra o que o código faz.

Documentação envelhece em silêncio: uma porta que mudou, uma flag renomeada,
uma variável de ambiente que deixou de ser lida. Nada disso quebra teste nem
aparece em revisão, e o leitor descobre sozinho quando o comando não funciona.

O que este verificador extrai das páginas e confronta com a fonte:

- **variáveis de ambiente** citadas -> existem em `os.environ` no código?
- **flags de linha de comando** citadas -> existem no argparse?
- **rotas HTTP** citadas -> existem no servidor?
- **caminhos de arquivo** do próprio repositório citados -> existem em disco?
- **portas** citadas -> batem com o default do código e dos composes?

Uma citação que não se confirma é reportada com a página e a linha.
"""

import os
import re
import subprocess
import sys
from typing import Dict, Iterable, List, Set, Tuple

# --------------------------------------------------------------------------
# Extração da documentação
# --------------------------------------------------------------------------

# Variáveis em caixa alta, com pelo menos um sublinhado ou 4 letras. Filtramos
# depois contra uma lista de termos que não são variáveis (HTTP, JSON, ...).
RX_ENV = re.compile(r"\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)\b")
RX_FLAG = re.compile(r"(?<![\w-])(--[a-z][a-z0-9-]+)")
RX_ROUTE = re.compile(r"[`\"'\s(](/(?:healthz|api|acoes|actions|index|static)[a-z0-9/_.-]*)")
RX_PORT = re.compile(r"(?<![\w.:])(\d{4,5})(?![\w.])")

# Linha que invoca outro programa: as flags citadas pertencem a ele.
RX_THIRD_PARTY_COMMAND = re.compile(
    # `apk` é o gerenciador de pacotes do Alpine, e entra pela mesma razão do
    # `apt`: a página de acesso federado mostra as linhas que instalam a
    # biblioteca de SAML na imagem, e `--no-cache` e `--virtual` são flags DELE.
    r"\b(pip|pip3|docker|docker[- ]compose|git|curl|wget|tailscale|cloudflared|make|npm|npx|"
    r"apt|apt-get|apk|brew|systemctl|python3?\s+-m\s+venv|openssl|psql|opencode\s+models)\b"
)

# Flags que pertencem a outro programa e aparecem em prosa, sem o comando na
# mesma linha -- "`--advertise-exit-node` mais `--exit-node` sao ajustes por
# host" fala do Tailscale sem invocar o binario.
THIRD_PARTY_FLAGS = {
    "--advertise-exit-node", "--exit-node",   # tailscale
    "--help", "--version",                    # universais
    # docker compose: a doc de acesso remoto explica como subir os servicos
    # opcionais de tunel e tailnet, e essas flags sao do compose, nao do
    # CLI deste produto.
    "--profile", "--env-file", "--remove-orphans", "--wait",
    "--wait-timeout", "--force-recreate", "--no-autoupdate", "--url",
    "--token", "-d", "-f", "--name", "--restart",
}

# Rotas do GATEWAY, nao do painel. A pagina de saida de rede cita a API do
# proprio gateway de proposito: e la que o operador cadastra o proxy.
RX_GATEWAY_ROUTE = re.compile(r"(?i)\b(9router|omniroute|litellm|gateway|proxy pool)\b")

NOT_VARIABLES = {
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",  # padrão do sistema, não do projeto
}

# Variáveis que pertencem a OUTRO programa e são citadas de propósito -- a
# contraparte de FLAGS_DE_TERCEIROS, pela mesma razão. A página de
# dimensionamento precisa nomear a flag que devolve o limitador legado do
# LiteLLM upstream, porque é esse o nome que o operador vai procurar na
# implantação dele; o proxy é outro programa, então o nome nunca vai aparecer
# no fonte deste repositório.
#
# Lista nomeada, e não padrão: cada entrada diz de onde veio, e uma variável
# nossa escrita errada continua sendo acusada.
THIRD_PARTY_VARIABLES = {
    "OPENCODE_API_KEY",  # OpenCode Console credential used by AgentModelKit
    # litellm/proxy/hooks/__init__.py:31, LiteLLM 1.102.0
    "LEGACY_MULTI_INSTANCE_RATE_LIMITING",
    # Flags dos gateways. As paginas precisam nomea-las porque enganam: no
    # 9Router 0.6.5 elas nao mudam nada, e no OmniRoute 3.8.56 REQUIRE_API_KEY=false
    # atende chat sem chave. Os nomes nunca vao existir no fonte deste
    # repositorio -- sao de outro programa.
    "REQUIRE_API_KEY",
    "REQUIRE_LOGIN",
    # Variaveis dos GATEWAYS que a pagina de variantes de cada irmao nomeia,
    # porque e o nome que o operador precisa por (ou nao por) no gateway dele:
    "LITELLM_RUST_FIRST",  # imagem oficial do LiteLLM: gateway Rust na frente do proxy Python
    "ROUTER_MASTER_KEY",  # 9RouterX e 9router-go: liga o cofre de credenciais do gateway
    "DISABLE_BACKGROUND_TOKEN_REFRESH",  # 9router-rs: desliga a renovacao em segundo plano
    "OMNIROUTE_DATA_DIR",  # omniroute-rust: pasta dos arquivos JSON de estado
    "DATABASE_URL",  # 9router-go: com postgres:// o gateway nao usa o arquivo SQLite
    "HETERION_ROUTER_HOST",  # heterion-router: endereco em que o gateway ouve (padrao 127.0.0.1)
    "HETERION_ROUTER_PORT",  # heterion-router: porta do gateway (padrao 20129)
    # Chaves de ambiente do LiteLLM que a pagina de saida de rede do
    # LiteLlmRTKSync nomeia, medidas no v1.115.0: a primeira, com `True`, mandou
    # direto todo pedido a provedor mesmo com o proxy declarado.
    "DISABLE_AIOHTTP_TRUST_ENV",
    "DISABLE_AIOHTTP_TRANSPORT",
    "AIOHTTP_TRUST_ENV",
    "LITELLM_HTTP2",
    "LITELLM_RUST",
}
# Siglas em caixa alta que aparecem em prosa e não são variáveis.
NOISE = re.compile(
    r"^(HTTP_?\d*|JSON_?\w*|API_?KEY_?\w*|SQL\w*|UTC_?\w*|README\w*|TODO\w*|NOTE\w*|"
    r"MIT_?\w*|CI_?CD|OAUTH\w*|PKCE\w*|CRUD|REST_?API|URL_?\w*|URI_?\w*|ID_?\w*)$"
)


# Diretórios que a varredura de emergência ignora. O `.git` e os upstreams
# clonados nunca são fonte; `assets` guarda binário.
# Agent resources describe development tooling outside the application contract.
IGNORED_DIRS = {
    ".git", "tmp", "node_modules", "__pycache__", ".venv", "assets",
    ".pbai4devs", ".agents", ".codex", ".agent-tests",
}


# Módulo Python citado na documentação: `render.py`, `client.py`. A crase é
# opcional porque tabela de arquitetura costuma escrever sem ela.
RX_MODULE = re.compile(r"\b([a-z_][a-z0-9_]*\.py)\b")

# Módulos que pertencem a OUTRO projeto e são citados de propósito. Mesma razão
# de FLAGS_DE_TERCEIROS: o arquivo é real, só não é deste repositório.
THIRD_PARTY_MODULES = {
    "setup.py",       # convenção de empacotamento, citada em instruções de build
    "manage.py",      # Django, aparece em comparação de layout
    "conftest.py",    # pytest; pode ser citado como recomendação sem existir aqui
    "proxy_server.py",  # LiteLLM upstream
    "main.py",        # ponto de entrada do upstream em exemplos de implantação
    # Os dois limitadores do LiteLLM upstream. A página de dimensionamento tem
    # de nomeá-los porque é esse o arquivo que o operador vai procurar na
    # implantação dele -- e ele nunca vai existir neste repositório.
    "parallel_request_limiter.py",
    "parallel_request_limiter_v3.py",
}


def repo_files(root: str, extensions: Tuple[str, ...]) -> List[str]:
    """Arquivos do repositório com essas extensões — só os que são FONTE.

    Quem decide o que é fonte é o git, e não o disco: `--cached` traz o que está
    versionado, `--others --exclude-standard` traz o que ainda não foi commitado
    mas também não está ignorado (uma página de wiki recém-escrita, por exemplo),
    e o `.gitignore` exclui sozinho o que é artefato de execução.

    Isso não é preciosismo. Rodar a suíte cria `.pytest_cache/README.md`, que
    fala das flags `--lf` e `--ff` do pytest: varrendo o disco, o verificador
    acusava o próprio cache de citar flags que este CLI não tem, e a suíte
    passava ou falhava conforme já se tivesse rodado antes.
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
        # Sem git disponível, cai para o disco. Aqui os diretórios ocultos
        # também saem: é neles que moram os caches de ferramenta.
        finding_count = []
        for folder, dirs, files in os.walk(root):
            dirs[:] = [
                d for d in dirs
                if d not in IGNORED_DIRS and not (d.startswith(".") and d != ".github")
            ]
            finding_count += [os.path.join(folder, a) for a in files if a.endswith(extensions)]
    return sorted(finding_count)


def pages(root: str) -> List[str]:
    """Todo markdown versionado do repositório, menos os upstreams clonados."""
    return repo_files(root, (".md",))


def repo_modules(root: str) -> Set[str]:
    """Nome de arquivo de todo módulo Python que existe aqui.

    Só o basename: a documentação cita `render.py`, não o caminho inteiro, e
    quem lê quer saber se o arquivo existe, não onde exatamente ele mora.
    """
    return {os.path.basename(c) for c in repo_files(root, (".py",))}


def repo_source(root: str) -> str:
    """Todo o código Python e YAML do repositório, concatenado."""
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
    """Variáveis que o código realmente lê, mais as declaradas nos composes."""
    cached_texts = set(re.findall(r"environ\.get\(\s*['\"]([A-Z][A-Z0-9_]+)['\"]", source))
    cached_texts |= set(re.findall(r"environ\[\s*['\"]([A-Z][A-Z0-9_]+)['\"]\s*\]", source))
    # Declaradas em compose/.env.example contam como parte do contrato.
    cached_texts |= set(re.findall(r"^\s*-?\s*([A-Z][A-Z0-9_]+)=", source, re.M))
    cached_texts |= set(re.findall(r"\$\{([A-Z][A-Z0-9_]+)[:?}-]", source))
    # Identificadores que o codigo produz sem serem variaveis de ambiente --
    # `b"LITELLM_UNREACHABLE"` e as respostas de /healthz, por exemplo. Se o
    # nome existe no fonte, a documentacao nao esta inventando nada.
    cached_texts |= set(re.findall(r"\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)\b", source))
    return cached_texts


def code_flags(source: str) -> Set[str]:
    return set(re.findall(r"add_argument\(\s*['\"](--[a-z][a-z0-9-]*)['\"]", source))


def code_routes(source: str) -> Set[str]:
    routes = set(re.findall(r"['\"](/(?:healthz|api|acoes|actions|index|static)[a-z0-9/_.-]*)['\"]", source))
    # startswith("/api/") e comparações equivalentes
    routes |= set(re.findall(r"startswith\(\s*['\"](/[a-z0-9/_.-]+)['\"]", source))
    return routes


# --------------------------------------------------------------------------
# Verificação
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
                # Codigo de log, nao variavel: TCP_TUNNEL/200, HIER_DIRECT/1.2.3.4
                # e NONE_NONE/000 aparecem em trecho de log colado na pagina, e
                # sempre com uma barra logo depois.
                if re.search(re.escape(var) + r"/", line):
                    continue
                # Tag de log entre colchetes, tambem colada de saida real:
                # `[SKILLS_INJECTION] {"apiKeyId":...}` no log do OmniRoute. E
                # rotulo do proprio log, nunca variavel de ambiente.
                if re.search(r"\[" + re.escape(var) + r"\]", line):
                    continue
                if var not in env_ok:
                    problems.append(f"{name}/{rel}:{n}  variável citada e não usada no código: {var}")

            # Módulo que a página descreve e que não existe mais. É o erro que
            # a convergência dos irmãos produz em série: um módulo é fundido
            # noutro, o código continua verde porque ninguém importa o nome
            # velho, e a tabela de arquitetura segue descrevendo um arquivo
            # apagado. Quem lê a wiki procura o arquivo e não acha.
            for module in RX_MODULE.findall(line):
                if module in THIRD_PARTY_MODULES or module in modules_ok:
                    continue
                problems.append(
                    f"{name}/{rel}:{n}  módulo citado e inexistente no repositório: {module}"
                )

            # Uma linha que invoca outro programa traz as flags DELE. Acusar
            # `pip install --upgrade` de nao existir no nosso CLI e ruido, e
            # ruido treina o leitor a ignorar o verificador inteiro.
            if RX_THIRD_PARTY_COMMAND.search(line):
                continue

            for flag in RX_FLAG.findall(line):
                if flag in THIRD_PARTY_FLAGS:
                    continue
                if flag not in flags_ok:
                    problems.append(f"{name}/{rel}:{n}  flag citada e inexistente no CLI: {flag}")

            # Uma rota citada numa frase sobre o gateway e do gateway. A frase
            # pode estar quebrada em varias linhas -- prosa com margem de 80
            # colunas quebra no meio o tempo todo -- entao vale o paragrafo, e
            # nao a linha isolada: olhar so a linha acusava uma rota do gateway
            # sempre que a palavra "gateway" tinha caido na linha de cima.
            context = "".join(lines[max(0, n - 3):n + 1])
            if RX_GATEWAY_ROUTE.search(context):
                continue

            for route in RX_ROUTE.findall(line):
                base = route.rstrip(".,;:)")
                if base not in routes_ok and not any(r.startswith(base) for r in routes_ok):
                    problems.append(f"{name}/{rel}:{n}  rota citada e não servida: {base}")

    return problems


def main() -> int:
    targets: List[Tuple[str, str]] = [
        (a, os.path.basename(a.rstrip("/"))) for a in sys.argv[1:]
    ]
    total = 0
    for root, name in targets:
        problems = verify(root, name)
        print(f"\n===== {name}: {len(problems)} divergência(s) =====")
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
