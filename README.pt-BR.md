# LiteLlmRTKSync · LiteLLM Universal Token & Connection Synchronizer

[English](README.md) | Português (Brasil) | [Español](README.es.md)

[![CI](https://github.com/pathbit/LiteLlmRTKSync/actions/workflows/ci.yml/badge.svg)](https://github.com/pathbit/LiteLlmRTKSync/actions/workflows/ci.yml)
[![Release and Docker Package](https://github.com/pathbit/LiteLlmRTKSync/actions/workflows/release.yml/badge.svg)](https://github.com/pathbit/LiteLlmRTKSync/actions/workflows/release.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python Version](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Docker Package](https://img.shields.io/badge/docker-ghcr.io%2Fpathbit%2Flitellmrtksync-blue)](https://github.com/pathbit/LiteLlmRTKSync/pkgs/container/litellmrtksync)

O **LiteLlmRTKSync** verifica um proxy [LiteLLM](https://github.com/BerriAI/litellm) e relata chaves
virtuais perto de vencer, chaves de provedor que o provedor revogou e limites de taxa que se
contradizem. Ele é **somente leitura**: o LiteLLM guarda o estado em Postgres e não tem OAuth para
renovar, então mudar um limite, uma chave ou um modelo continua nas telas do próprio LiteLLM.

Projetos irmãos: [9RTKSync](https://github.com/pathbit/9RTKSync) para o 9Router e
[OmniRTKSync](https://github.com/pathbit/OmniRTKSync) para o OmniRoute.

## Recursos

- **Validade de chaves.** Chaves vencidas e chaves dentro de `REFRESH_MARGIN` aparecem separadas.
  Uma chave sem validade aparece como *não declarada*, não como ilimitada.
- **Credenciais de provedor.** O proxy é consultado se a chave de cada modelo ainda é aceita. Cada
  verificação é uma chamada real ao provedor; `CREDENTIAL_CHECK_ENABLED=0` a desliga.
- **Coerência de limites.** Em `tpm_limit`, `rpm_limit`, `max_parallel_requests` e `max_budget`:
  chave ≤ time ≤ plataforma. O LiteLLM aceita sem reclamar uma chave acima do limite do time
  ([BerriAI/litellm#40866](https://github.com/BerriAI/litellm/issues/40866)). Veja
  [Coerência dos limites](docs/wiki/Rate-Limit-Coherence-pt-BR.md).
- **Só a API administrativa.** Sem acesso ao banco e sem escrita.
- **Painel.** Renderizado no servidor, na porta `9090` do contêiner, publicado em
  `127.0.0.1:9093`.

## Início rápido

Você precisa do [Docker com Compose](https://docs.docker.com/compose/install/) e do [Git](https://git-scm.com/downloads).

```bash
git clone https://github.com/pathbit/LiteLlmRTKSync.git
cd LiteLlmRTKSync
cp .env.example .env    # preencha as variáveis abaixo
docker network create rtk-inference-net    # uma vez; pule se já existir
docker compose --env-file .env -f docker-compose.example.yml up -d
```

Obrigatórias no `.env`: `POSTGRES_PASSWORD`, `INITIAL_PASSWORD`, `JWT_SECRET`, `LITELLM_MASTER_KEY`,
`LITELLM_SALT_KEY`, `DASHBOARD_PASSWORD` e `LITELLM_UI_PASSWORD`.

Abra `http://127.0.0.1:9093`. `/healthz` responde 200 quando o proxy LiteLLM está pronto e acessível.

Quais implantações do LiteLLM e gateways em Rust funcionam: [Variantes de gateway](docs/wiki/Gateway-Variants-pt-BR.md).

## Como entrar

Usuário `admin` (ou `DASHBOARD_USER`), senha `DASHBOARD_PASSWORD` do `.env`. Não existe senha de
fábrica: com ela vazia, leia a credencial de recuperação e defina uma senha na tela
([Autenticação](docs/wiki/Authentication-pt-BR.md)):

```bash
docker exec litellmrtk-sync cat /app/data/.dashboard_recovery
```

## Imagens

```bash
docker pull ghcr.io/pathbit/litellmrtksync:1.2.2
docker pull ghcr.io/pathbit/litellmrtksync:latest
```

Uma tag numérica fixa uma versão; `:latest` acompanha a versão estável mais nova. A
[última release no GitHub](https://github.com/pathbit/LiteLlmRTKSync/releases/latest) lista a versão e o
digest. O [`docker-compose.example.yml`](docker-compose.example.yml) é a stack para copiar. Para
acrescentar o sincronizador a um gateway que você já roda, copie o serviço `litellmrtk-sync` dele: ele precisa de `LITELLM_URL` e `LITELLM_MASTER_KEY`.

## Documentação

Comece pela [página inicial da wiki](docs/wiki/Home-pt-BR.md): instalação, todas as variáveis de
ambiente, painel, login, logs e solução de problemas. Vindo da 1.1.0: baixe a imagem nova
(`pull`) antes do `up -d --remove-orphans` e leia
[Atualizando para a 1.2.0](docs/wiki/Docker-Deployment-pt-BR.md#atualizando-para-a-120).

## Desenvolvimento

Requer Python 3.10 ou posterior. O CI testa automaticamente as duas versões menores estáveis mais recentes do Python ainda com suporte.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
make test
```

Para rodar localmente, exporte `LITELLM_URL` e `LITELLM_MASTER_KEY` (a linha de comando não lê o `.env`; o Compose lê) e aponte `DATA_DIR` para uma pasta gravável. Depois:

```bash
litellmrtksync --status --url http://127.0.0.1:8083
DATA_DIR=./data litellmrtksync --once
DATA_DIR=./data litellmrtksync --daemon
```

O `--status` sai com `0` quando os limites são coerentes, `1` quando há um limite incoerente ou
zero e `2` em erro de operação ou de configuração.

O `docker-compose.test.yml` é uma stack viva (LiteLLM, Postgres e o sincronizador). Para conferir uma imagem construída: `pip install ".[test]"`, `docker build -t litellmrtksync:test .` e depois
`TEST_DOCKER_IMAGE=litellmrtksync:test python3 -m unittest tests/test_container.py`.

Ferramentas de agente: [recursos do AgentDevKit](.pbai4devs/README.md),
[seleção do projeto](.pbai4devs/project.json), [guia](docs/agent-tools.pt-BR.md).

## Como contribuir

- `main` é o único branch e é protegido: abra um pull request a partir de um fork e aguarde o CI.
- Os commits levam a identidade da pessoa que contribui. Agentes de código nunca assinam commits nem
  acrescentam atribuição de agente.
- Relate bugs e peça provedores nas [Issues do GitHub](https://github.com/pathbit/LiteLlmRTKSync/issues).
- Gateway original: [LiteLLM no GitHub](https://github.com/BerriAI/litellm).

## Licença

MIT. Veja [LICENSE](https://github.com/pathbit/LiteLlmRTKSync/blob/main/LICENSE).

Desenvolvido com ❤️ pela [Pathbit](https://www.pathbit.com.br/)
