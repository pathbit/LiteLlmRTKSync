"""Linha de comando deste sincronizador."""

import argparse
import signal
import sys
import time

from .config import Settings
from .gateway import COUNTERS, LIMITE_DO_DETALHE, GatewayError, SyncEngine, log_msg
from .identidade import NOME_DO_GATEWAY, NOME_DO_PRODUTO
from .gateway import SEVERIDADE_INCOERENTE, SEVERIDADE_SEM_TETO, avaliar
from .logs import setup_logging


def imprimir_status(settings: Settings) -> int:
    """Print the status table and distinguish inconsistent limits from proxy errors."""
    motor = SyncEngine(settings)
    if not motor.client.health():
        # "Inacessível" só vale quando não houve resposta. Um gateway escrito só
        # em Rust devolve 501 em tudo, liveliness inclusive: ele responde, e a
        # leitura administrativa é quem diz o que de fato está errado.
        try:
            motor.client.list_keys()
        except GatewayError as error:
            if error.status is not None:
                print(f"[ERRO] {NOME_DO_GATEWAY}: {error}", file=sys.stderr)
                return 2
        print(f"[ERRO] Proxy {NOME_DO_GATEWAY} inacessível em {settings.litellm_url}", file=sys.stderr)
        return 2

    try:
        chaves = motor.client.list_keys()
        times = motor.client.list_teams()
        modelos = motor.client.list_models()
    except GatewayError as error:
        print(f"[ERRO] {NOME_DO_GATEWAY}: {error}", file=sys.stderr)
        return 2

    largura = 78
    print("\n" + "=" * largura)
    print("[*] LITELLMRTKSYNC · ESTADO DO PROXY LITELLM")
    print(f"   Proxy: {settings.litellm_url}")
    print("=" * largura)

    from .models import VirtualKeyRecord, summarize

    virtuais = [VirtualKeyRecord(k) for k in chaves]
    # The findings below call teams by their alias: the table has to as well.
    team_names = {t.get("team_id"): t.get("team_alias") for t in times if isinstance(t, dict)}
    resumo = summarize(virtuais, settings.refresh_margin)
    print(f"\n[*] Chaves virtuais ({len(virtuais)}):")
    print(f"  {'APELIDO':<26} {'TIME':<18} {'ESTADO':<14} {'VALIDADE'}")
    print("  " + "-" * (largura - 4))
    for chave in virtuais:
        restante = chave.remaining_seconds
        if chave.expiry_unreadable:
            validade = "validade ilegível"
        elif restante is None:
            validade = "sem validade declarada"
        elif restante <= 0:
            validade = "vencida"
        else:
            validade = f"{restante // 3600}h {(restante % 3600) // 60}min"
        team = team_names.get(chave.team_id) or chave.team_id or "-"
        print(f"  {chave.alias[:25]:<26} {str(team)[:17]:<18} "
              f"{chave.health_status(settings.refresh_margin):<14} {validade}")

    print("\n[*] Resumo: " + ", ".join(f"{v} {k}" for k, v in resumo.items() if v))
    print(f"[*] Times: {len(times)}   Modelos cadastrados: {len(modelos)}")

    relatorio = avaliar(chaves, times, settings.platform_caps())
    incoerentes = relatorio.por_severidade(SEVERIDADE_INCOERENTE)
    sem_teto = relatorio.por_severidade(SEVERIDADE_SEM_TETO)

    print(f"\n[*] Coerência dos limites ({relatorio.chaves_avaliadas} chave(s) avaliada(s)):")
    if not incoerentes and not sem_teto:
        print("  Nenhuma incoerência: todo limite respeita o nível acima.")
    for achado in incoerentes:
        print(f"  [INCOERENTE] {achado.mensagem}")
    for achado in sem_teto:
        print(f"  [SEM TETO  ] {achado.mensagem}")

    print("\n" + "=" * largura + "\n")
    return 1 if incoerentes else 0


def rodar_daemon(settings: Settings) -> None:
    motor = SyncEngine(settings)
    rodando = True

    def ao_receber_sinal(sinal, quadro):
        nonlocal rodando
        print(f"\n[!] Sinal {sinal} recebido. Encerrando o {NOME_DO_PRODUTO}...", flush=True)
        rodando = False

    signal.signal(signal.SIGINT, ao_receber_sinal)
    signal.signal(signal.SIGTERM, ao_receber_sinal)

    print("=" * 70, flush=True)
    print("[*] LITELLMRTKSYNC · LITELLM VIRTUAL KEY & LIMIT SYNCHRONIZER", flush=True)
    print(f"   Proxy:     {settings.litellm_url}", flush=True)
    # Os dois intervalos aparecem porque quem conduz o ciclo muda: com o painel
    # de pé e CRON_ENABLED=1, a cadência real é a do agendador.
    print(f"   Intervalo: {settings.sync_interval}s · Cron: {settings.cron_interval}s "
          f"· Margem: {settings.refresh_margin}s", flush=True)
    print("=" * 70, flush=True)

    servidor = None
    agendador = None
    # Com o painel de pé, o ciclo passa pela memória que a tela lê; sem ele, o
    # motor basta. A tela mostrando um resultado antigo enquanto o serviço
    # trabalha é indistinguível de um serviço parado.
    ciclo = motor.sync_all
    if settings.enable_web:
        from .web import start_web

        servidor = start_web(settings, motor)
        agendador = getattr(servidor, "cron_scheduler", None)
        ciclo = getattr(servidor, "execute_cycle", None) or motor.sync_all

    try:
        while rodando:
            # Quando o agendador do painel está conduzindo os ciclos, este laço
            # só espera o sinal de parada: os dois rodando ao mesmo tempo fariam
            # duas inspeções independentes do mesmo proxy, cada uma no seu
            # relógio, dobrando a carga sem dobrar a informação.
            if agendador is None or not agendador.is_running:
                ciclo()
            for _ in range(settings.sync_interval):
                if not rodando:
                    break
                time.sleep(1)
    finally:
        if agendador is not None:
            agendador.stop()
        if servidor is not None:
            servidor.shutdown()
            servidor.server_close()


def aviso_de_recuperacao(arquivo: str, valor: str) -> str:
    """Modelo de log (um %s, o caminho) que diz onde ler a credencial de recuperação gerada.

    O arquivo é relido antes de a linha sair: quando a pasta não aceita escrita
    (volume de outro dono, montagem somente leitura) a credencial existe só
    neste processo, e mandar o operador dar ``cat`` num arquivo que nunca foi
    criado o manda atrás do que não existe.
    """
    try:
        with open(arquivo, encoding="utf-8") as gravado:
            salvo = gravado.read().strip() == valor
    except OSError:
        salvo = False
    if salvo:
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
        prog=NOME_DO_PRODUTO.lower(),
        description=(
            f"{NOME_DO_PRODUTO} · inspeção de chaves virtuais, "
            f"credenciais e limites do {NOME_DO_GATEWAY}"
        ),
    )
    parser.add_argument(
        "--url", help=f"Endereço do proxy {NOME_DO_GATEWAY} (padrão: LITELLM_URL)"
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
    except ValueError as erro:
        # Valor de ambiente que não dá para usar: uma linha dizendo qual, em vez
        # de um traceback na partida.
        print(f"[ERRO] Configuração inválida: {erro}", file=sys.stderr)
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
            codigo = imprimir_status(settings)
        except Exception as erro:
            # Um traceback sai com 1, e 1 aqui quer dizer "há limite incoerente":
            # um payload malformado do proxy é erro operacional, saída 2.
            detalhe = " ".join(str(erro).split())[:LIMITE_DO_DETALHE]
            print(
                f"[ERRO] {NOME_DO_GATEWAY}: erro inesperado ({type(erro).__name__}): {detalhe}",
                file=sys.stderr,
            )
            codigo = 2
        sys.exit(codigo)

    logger = setup_logging(settings.get_log_dir())

    valor, gerado = settings.ensure_recovery_hash()
    if gerado and valor:
        # O valor NÃO vai para o log: é uma credencial funcional, e o stdout do
        # container é coletado e lido por muita gente. O log diz onde lê-lo.
        arquivo_de_recuperacao = settings.get_recovery_file_path()
        logger.warning(aviso_de_recuperacao(arquivo_de_recuperacao, valor), arquivo_de_recuperacao)

    if args.once:
        resultado = SyncEngine(settings).sync_all()
        # A count the cycle could not make is "?", not 0.
        count = {name: "?" if name in resultado.get("unknown", ()) else resultado[name] for name in COUNTERS}
        log_msg(
            "INFO",
            f"Ciclo concluído: {count['keys']} chave(s), {count['models']} modelo(s), "
            f"{count['expiring']} vencendo, {count['limit_findings']} incoerência(s) de limite.",
        )
        # Zero só quando chaves, times e modelos foram lidos sem erro fatal; um
        # ciclo com qualquer leitura perdida, ou interrompido, sai com 1.
        sys.exit(0 if resultado.get("success") is True and not resultado.get("errors") else 1)

    rodar_daemon(settings)


if __name__ == "__main__":
    main()
