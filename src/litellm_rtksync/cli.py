"""Linha de comando deste sincronizador."""

import argparse
import signal
import sys
import time

from .config import Settings
from .gateway import COUNTERS, DETAIL_LIMIT, GatewayError, SyncEngine, log_msg
from .identity import GATEWAY_NAME, PRODUCT_NAME
from .gateway import SEVERITY_INCOHERENT, SEVERITY_UNCAPPED, evaluate
from .logs import setup_logging


def print_status(settings: Settings) -> int:
    """Print the status table and distinguish inconsistent limits from proxy errors."""
    engine = SyncEngine(settings)
    if not engine.client.health():
        # "Inacessível" só vale quando não houve resposta. Um gateway escrito só
        # em Rust devolve 501 em tudo, liveliness inclusive: ele responde, e a
        # leitura administrativa é quem diz o que de fato está errado.
        try:
            engine.client.list_keys()
        except GatewayError as error:
            if error.status is not None:
                print(f"[ERROR] {GATEWAY_NAME}: {error}", file=sys.stderr)
                return 2
        print(f"[ERROR] Proxy {GATEWAY_NAME} inacessível em {settings.litellm_url}", file=sys.stderr)
        return 2

    try:
        keys = engine.client.list_keys()
        teams = engine.client.list_teams()
        models = engine.client.list_models()
    except GatewayError as error:
        print(f"[ERROR] {GATEWAY_NAME}: {error}", file=sys.stderr)
        return 2

    width = 78
    print("\n" + "=" * width)
    print("[*] LITELLMRTKSYNC · ESTADO DO PROXY LITELLM")
    print(f"   Proxy: {settings.litellm_url}")
    print("=" * width)

    from .models import VirtualKeyRecord, summarize

    virtual_keys = [VirtualKeyRecord(k) for k in keys]
    # The findings below call teams by their alias: the table has to as well.
    team_names = {t.get("team_id"): t.get("team_alias") for t in teams if isinstance(t, dict)}
    digest = summarize(virtual_keys, settings.refresh_margin)
    print(f"\n[*] Chaves virtuais ({len(virtual_keys)}):")
    print(f"  {'APELIDO':<26} {'TIME':<18} {'ESTADO':<14} {'VALIDADE'}")
    print("  " + "-" * (width - 4))
    for key in virtual_keys:
        remaining = key.remaining_seconds
        if key.expiry_unreadable:
            expiry = "validade ilegível"
        elif remaining is None:
            expiry = "sem validade declarada"
        elif remaining <= 0:
            expiry = "vencida"
        else:
            expiry = f"{remaining // 3600}h {(remaining % 3600) // 60}min"
        team = team_names.get(key.team_id) or key.team_id or "-"
        print(f"  {key.alias[:25]:<26} {str(team)[:17]:<18} "
              f"{key.health_status(settings.refresh_margin):<14} {expiry}")

    print("\n[*] Resumo: " + ", ".join(f"{v} {k}" for k, v in digest.items() if v))
    print(f"[*] Times: {len(teams)}   Modelos cadastrados: {len(models)}")

    report = evaluate(keys, teams, settings.platform_caps())
    incoherences = report.by_severity(SEVERITY_INCOHERENT)
    uncapped = report.by_severity(SEVERITY_UNCAPPED)

    print(f"\n[*] Coerência dos limites ({report.keys_checked} chave(s) avaliada(s)):")
    if not incoherences and not uncapped:
        print("  Nenhuma incoerência: todo limite respeita o nível acima.")
    for finding in incoherences:
        print(f"  [INCOHERENT] {finding.message}")
    for finding in uncapped:
        print(f"  [UNCAPPED  ] {finding.message}")

    print("\n" + "=" * width + "\n")
    return 1 if incoherences else 0


def run_daemon(settings: Settings) -> None:
    engine = SyncEngine(settings)
    running = True

    def on_signal(marker, frame):
        nonlocal running
        print(f"\n[!] Sinal {marker} recebido. Encerrando o {PRODUCT_NAME}...", flush=True)
        running = False

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)

    print("=" * 70, flush=True)
    print("[*] LITELLMRTKSYNC · LITELLM VIRTUAL KEY & LIMIT SYNCHRONIZER", flush=True)
    print(f"   Proxy:     {settings.litellm_url}", flush=True)
    # Os dois intervalos aparecem porque quem conduz o ciclo muda: com o painel
    # de pé e CRON_ENABLED=1, a cadência real é a do agendador.
    print(f"   Intervalo: {settings.sync_interval}s · Cron: {settings.cron_interval}s "
          f"· Margem: {settings.refresh_margin}s", flush=True)
    print("=" * 70, flush=True)

    server = None
    scheduler = None
    # Com o painel de pé, o ciclo passa pela memória que a tela lê; sem ele, o
    # motor basta. A tela mostrando um resultado antigo enquanto o serviço
    # trabalha é indistinguível de um serviço parado.
    cycle = engine.sync_all
    if settings.enable_web:
        from .web import start_web

        server = start_web(settings, engine)
        scheduler = getattr(server, "cron_scheduler", None)
        cycle = getattr(server, "execute_cycle", None) or engine.sync_all

    try:
        while running:
            # Quando o agendador do painel está conduzindo os ciclos, este laço
            # só espera o sinal de parada: os dois rodando ao mesmo tempo fariam
            # duas inspeções independentes do mesmo proxy, cada uma no seu
            # relógio, dobrando a carga sem dobrar a informação.
            if scheduler is None or not scheduler.is_running:
                cycle()
            for _ in range(settings.sync_interval):
                if not running:
                    break
                time.sleep(1)
    finally:
        if scheduler is not None:
            scheduler.stop()
        if server is not None:
            server.shutdown()
            server.server_close()


def recovery_notice(file_path: str, value: str) -> str:
    """Modelo de log (um %s, o caminho) que diz onde ler a credencial de recuperação gerada.

    O arquivo é relido antes de a linha sair: quando a pasta não aceita escrita
    (volume de outro dono, montagem somente leitura) a credencial existe só
    neste processo, e mandar o operador dar ``cat`` num arquivo que nunca foi
    criado o manda atrás do que não existe.
    """
    try:
        with open(file_path, encoding="utf-8") as stored:
            saved = stored.read().strip() == value
    except OSError:
        saved = False
    if saved:
        return (
            "[AUTH] Credencial de recuperação gerada para o usuário 'admin'. Leia com: "
            "docker exec <container> cat %s  (ou fixe a sua com DASHBOARD_RECOVERY_HASH)"
        )
    return (
        "[AUTH] Credencial de recuperação gerada para o usuário 'admin', mas não foi possível "
        "gravá-la em %s (este processo não consegue escrever ali): ela vale só até este "
        "processo terminar e não pode ser lida. Aponte DATA_DIR para uma pasta em que este "
        "processo escreva, ou fixe a sua com DASHBOARD_RECOVERY_HASH"
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        prog=PRODUCT_NAME.lower(),
        description=(
            f"{PRODUCT_NAME} · inspeção de chaves virtuais, "
            f"credenciais e limites do {GATEWAY_NAME}"
        ),
    )
    parser.add_argument(
        "--url", help=f"Endereço do proxy {GATEWAY_NAME} (padrão: LITELLM_URL)"
    )
    parser.add_argument("--status", action="store_true", help="Imprime o estado e sai")
    parser.add_argument("--once", action="store_true", help="Executa um ciclo e sai")
    parser.add_argument("--daemon", action="store_true", help="Modo contínuo (padrão)")
    parser.add_argument("--interval", type=int, help="Intervalo entre ciclos, em segundos")
    parser.add_argument("--margin", type=int, help="Margem de aviso de vencimento, em segundos")
    parser.add_argument("--no-web", action="store_true", help="Desliga o painel embutido")
    parser.add_argument("--port", type=int, help="Porta do painel embutido")

    args = parser.parse_args()
    try:
        settings = Settings.from_env()
    except ValueError as error:
        # Valor de ambiente que não dá para usar: uma linha dizendo qual, em vez
        # de um traceback na partida.
        print(f"[ERROR] Configuração inválida: {error}", file=sys.stderr)
        sys.exit(2)

    # As opções são aplicadas ANTES de resolver estado persistente: com um
    # diretório de dados diferente, o log e a credencial de recuperação
    # precisam nascer no lugar certo desde o começo.
    if args.url:
        settings.litellm_url = args.url.rstrip("/")
    if args.interval is not None:
        if args.interval <= 0:
            # Zero ou negativo viraria um laço sem pausa sobre o proxy.
            parser.error(f"--interval {args.interval}: precisa ser maior que zero (segundos entre ciclos)")
        settings.sync_interval = args.interval
        # O agendador lê cron_interval, derivado do ambiente antes disto.
        settings.cron_interval = args.interval
    if args.margin:
        settings.refresh_margin = args.margin
    if args.no_web:
        settings.enable_web = False
    if args.port:
        settings.web_port = args.port

    if args.status:
        try:
            code = print_status(settings)
        except Exception as error:
            # Um traceback sai com 1, e 1 aqui quer dizer "há limite incoerente":
            # um payload malformado do proxy é erro operacional, saída 2.
            detail = " ".join(str(error).split())[:DETAIL_LIMIT]
            print(
                f"[ERROR] {GATEWAY_NAME}: erro inesperado ({type(error).__name__}): {detail}",
                file=sys.stderr,
            )
            code = 2
        sys.exit(code)

    logger = setup_logging(settings.get_log_dir())

    value, generated = settings.ensure_recovery_hash()
    if generated and value:
        # O valor NÃO vai para o log: é uma credencial funcional, e o stdout do
        # container é coletado e lido por muita gente. O log diz onde lê-lo.
        recovery_file = settings.get_recovery_file_path()
        logger.warning(recovery_notice(recovery_file, value), recovery_file)

    if args.once:
        result = SyncEngine(settings).sync_all()
        # A count the cycle could not make is "?", not 0.
        count = {name: "?" if name in result.get("unknown", ()) else result[name] for name in COUNTERS}
        log_msg(
            "INFO",
            f"Ciclo concluído: {count['keys']} chave(s), {count['models']} modelo(s), "
            f"{count['expiring']} vencendo, {count['limit_findings']} incoerência(s) de limite.",
        )
        # Zero só quando chaves, times e modelos foram lidos sem erro fatal; um
        # ciclo com qualquer leitura perdida, ou interrompido, sai com 1.
        sys.exit(0 if result.get("success") is True and not result.get("errors") else 1)

    run_daemon(settings)


if __name__ == "__main__":
    main()
