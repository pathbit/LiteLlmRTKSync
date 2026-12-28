"""A bancada de teste e o veredito que vem do próprio gateway.

Dois assuntos, um arquivo, porque são as duas metades do mesmo problema: o
painel mostrava "Expiry unknown", "None declared" e "Not checked" porque o outro
lado não tinha dado — e, no caso do último, porque dado nenhum resolveria.

  * `tools/seed_test_bench.py` cria o dado que faltava, e precisa ser idempotente
    e cirúrgico: rodar duas vezes não pode duplicar, e `--limpar` não pode tocar
    no que outra pessoa criou;
  * `engine._verificar_modelos` deixou de responder "não verificada" para todo
    modelo. O `/model/info` do LiteLLM **remove** `api_key` da resposta, então a
    validação local nunca tinha o que validar; agora o veredito vem do `/health`
    do próprio proxy, que é quem tem o segredo.

Sem container e sem rede: a API é mockada por um `opener` injetado, o mesmo
padrão de `test_client.py`.
"""

import contextlib
import io
import json
import os
import re
import sys
import unittest
from datetime import datetime, timedelta, timezone
import urllib.error

from litellm_rtksync.gateway import GatewayClient
from litellm_rtksync.gateway import SyncEngine, _classify_gateway_error
from litellm_rtksync.config import Settings
from litellm_rtksync.models import RegisteredModelRecord

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from seed_test_bench import (  # noqa: E402
    BENCH_PREFIX,
    LEGACY_DEMO_NAMES,
    KEYS,
    PROVIDERS,
    TEAMS,
    AdminAPI,
    ephemeral_duration,
    ensure_keys,
    ensure_credentials_and_models,
    ensure_teams,
    cleanup,
    needs_rearm,
    refresh_margin,
    credential_value,
)


class FakeResponse(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
        return False


def expires_of(duration):
    """Traduz a `duration` do LiteLLM ("14m", "720h", "1s") em instante ISO.

    Sem `duration` o proxy real grava `expires = null`; o fake copia isso, que é
    o caso que faz o painel dizer "validade não declarada".
    """
    if not duration:
        return None
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    factor = units.get(str(duration)[-1])
    if factor is None:
        return None
    seconds = int(str(duration)[:-1]) * factor
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


class FakeProxyClient:
    """Um LiteLLM de mentira com o mínimo de memória para provar idempotência.

    Guarda o que foi criado e devolve nas listagens seguintes — sem isso, o
    teste de "rodar duas vezes não duplica" não teria como falhar.
    """

    def __init__(self):
        self.teams = []
        self.keys = []
        self.models = []
        self.credentials = []
        self.writes = []

    def opener(self, request, timeout=None):
        path = "/" + request.full_url.split("://", 1)[1].split("/", 1)[1]
        body = json.loads(request.data.decode()) if request.data else None
        method = request.get_method()
        if method != "GET":
            self.writes.append((method, path.split("?")[0], body))
        return FakeResponse(json.dumps(self._reply(method, path, body)).encode())

    def _reply(self, method, path, body):
        if path.startswith("/team/list"):
            return {"teams": self.teams}
        if path.startswith("/key/list"):
            return {"keys": self.keys, "total_pages": 1}
        if path.startswith("/model/info"):
            return {"data": self.models}
        if path.startswith("/credentials") and method == "GET":
            return {"credentials": self.credentials}

        if path == "/team/new":
            ident = f"id-{body['team_alias']}"
            self.teams.append({**body, "team_id": ident})
            return {"team_id": ident}
        if path == "/key/generate":
            # `expires` calculado a partir de `duration`, como o proxy real faz.
            # Devolver validade fixa aqui esconderia justamente o que a bancada
            # precisa provar: que a chave efêmera nasce dentro da margem.
            self.keys.append({**body, "expires": expires_of(body.get("duration"))})
            return {"key": "sk-nao-usado"}
        if path == "/credentials":
            self.credentials.append(body)
            return {}
        if path == "/model/new":
            self.models.append({
                "model_name": body["model_name"],
                "litellm_params": body["litellm_params"],
                "model_info": body.get("model_info") or {},
            })
            return {}
        if path == "/model/delete":
            self.models = [m for m in self.models
                           if (m.get("model_info") or {}).get("id") != body["id"]]
            return {}
        if path == "/key/delete":
            self.keys = [k for k in self.keys if k["key_alias"] not in body["key_aliases"]]
            return {}
        if path == "/team/delete":
            self.teams = [t for t in self.teams if t["team_id"] not in body["team_ids"]]
            return {}
        if path.startswith("/credentials/"):
            name = path.rsplit("/", 1)[1]
            self.credentials = [c for c in self.credentials if c["credential_name"] != name]
            return {}
        raise urllib.error.HTTPError(path, 404, "nao encontrado", {}, None)


def popular(proxy, api):
    """Roda a bancada inteira contra o proxy falso.

    A saída do script é engolida de propósito: ela é feita para o operador, e
    despejá-la no meio da suíte esconde o resultado dos testes.
    """
    with contextlib.redirect_stdout(io.StringIO()):
        teams = ensure_teams(api)
        ensure_keys(api, teams)
        ensure_credentials_and_models(api, env_reference=False)


class TestIdempotentBench(unittest.TestCase):
    def setUp(self):
        self.proxy = FakeProxyClient()
        self.api = AdminAPI("http://proxy:4000", "mk", opener=self.proxy.opener)
        # A bancada só cria modelo para o provedor cuja chave está no ambiente.
        self._env_original = {p["env_var"]: os.environ.get(p["env_var"]) for p in PROVIDERS}
        for p in PROVIDERS:
            os.environ[p["env_var"]] = "chave-de-teste"

    def tearDown(self):
        for name, value in self._env_original.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def test_running_twice_creates_nothing_the_second_time(self):
        popular(self.proxy, self.api)
        first_page = len(self.proxy.writes)
        self.assertGreater(first_page, 0, "a primeira execução precisa criar alguma coisa")

        popular(self.proxy, self.api)
        self.assertEqual(
            len(self.proxy.writes), first_page,
            "a segunda execução escreveu de novo: a bancada não é idempotente",
        )
        self.assertEqual(len(self.proxy.teams), len(TEAMS))
        self.assertEqual(len(self.proxy.keys), len(KEYS))
        self.assertEqual(len(self.proxy.models), len(PROVIDERS))

    def test_the_ephemeral_key_is_rearmed_once_it_leaves_the_margin(self):
        """A única célula da bancada que decai sozinha precisa se recuperar.

        `bancada-chave-renovando` dura 14 min contra uma margem de 15: passado
        esse tempo ela vira "Expired" e a tela perde o estado intermediário.
        Idempotência por alias sozinha pularia a chave para sempre, e a bancada
        ficaria muda exatamente onde deveria falar.
        """
        popular(self.proxy, self.api)
        ephemeral = [d["key_alias"] for d in KEYS if d.get("ephemeral")]
        self.assertTrue(ephemeral, "a bancada precisa de ao menos uma chave efêmera")

        # Envelhece a chave efêmera no proxy de mentira, como o relógio faria.
        expired_row = datetime.now(timezone.utc) - timedelta(minutes=1)
        for k in self.proxy.keys:
            if k.get("key_alias") in ephemeral:
                k["expires"] = expired_row.isoformat()

        before_check = len(self.proxy.writes)
        popular(self.proxy, self.api)
        fresh = self.proxy.writes[before_check:]

        self.assertIn(("POST", "/key/delete", {"key_aliases": ephemeral[:1]}), fresh,
                      "a chave vencida não foi removida para rearmar")
        regenerated = [c["key_alias"] for m, cam, c in fresh if cam == "/key/generate"]
        self.assertEqual(regenerated, ephemeral, "a chave efêmera não foi recriada")
        self.assertEqual(len(self.proxy.keys), len(KEYS), "rearmar duplicou a chave")
        # E a chave nova nasce de novo dentro da janela.
        alive = next(k for k in self.proxy.keys if k["key_alias"] in ephemeral)
        self.assertFalse(needs_rearm(alive), "a chave rearmada já nasceu fora da margem")

    def test_a_healthy_ephemeral_key_is_left_alone(self):
        """Rearmar é para chave decaída; mexer numa chave boa é escrita à toa.

        Roda em várias margens de propósito: com a duração escrita à mão a
        bancada deixava de ser idempotente para qualquer `REFRESH_MARGIN` menor
        que ela — a chave nascia fora da janela e era recriada toda execução.
        """
        for margin in (None, "600", "120", "3600"):
            with self.subTest(REFRESH_MARGIN=margin):
                previous = os.environ.get("REFRESH_MARGIN")
                if margin is None:
                    os.environ.pop("REFRESH_MARGIN", None)
                else:
                    os.environ["REFRESH_MARGIN"] = margin
                try:
                    self.proxy = FakeProxyClient()
                    self.api = AdminAPI("http://proxy:4000", "mk", opener=self.proxy.opener)
                    popular(self.proxy, self.api)
                    before_check = len(self.proxy.writes)
                    popular(self.proxy, self.api)
                    self.assertEqual(
                        len(self.proxy.writes), before_check,
                        "rearmou uma chave que ainda estava dentro da margem",
                    )
                finally:
                    if previous is None:
                        os.environ.pop("REFRESH_MARGIN", None)
                    else:
                        os.environ["REFRESH_MARGIN"] = previous

    def test_the_ephemeral_key_is_born_inside_the_current_margin(self):
        # A duração sai da margem vigente; fixá-la em "14m" mentiria sobre a
        # janela assim que alguém baixasse REFRESH_MARGIN.
        for margin, expected_value in ((900, "840s"), (600, "540s"), (120, "60s"), (30, "60s")):
            with self.subTest(margin=margin):
                self.assertEqual(ephemeral_duration(margin), expected_value)
                seconds = int(ephemeral_duration(margin)[:-1])
                self.assertLessEqual(seconds, max(margin, 60))

    def test_the_margin_is_read_at_call_time_not_at_import(self):
        # O .env do repositório só entra no ambiente depois do import; uma
        # constante de módulo faria o script e o container discordarem calados.
        previous = os.environ.get("REFRESH_MARGIN")
        os.environ["REFRESH_MARGIN"] = "1800"
        try:
            self.assertEqual(refresh_margin(), 1800)
        finally:
            if previous is None:
                os.environ.pop("REFRESH_MARGIN", None)
            else:
                os.environ["REFRESH_MARGIN"] = previous

    def test_a_broken_margin_falls_back_instead_of_crashing(self):
        previous = os.environ.get("REFRESH_MARGIN")
        try:
            for garbage in ("", "abc", "0", "-5"):
                with self.subTest(value=garbage):
                    os.environ["REFRESH_MARGIN"] = garbage
                    self.assertEqual(refresh_margin(), 900)
        finally:
            if previous is None:
                os.environ.pop("REFRESH_MARGIN", None)
            else:
                os.environ["REFRESH_MARGIN"] = previous

    def test_a_key_with_no_expiry_at_all_counts_as_stale(self):
        # `expires = null` é validade não declarada — é o estado que a bancada
        # existe para tirar da tela, nunca um estado aceitável para ela mesma.
        self.assertTrue(needs_rearm({"expires": None}))
        self.assertTrue(needs_rearm({}))

    def test_an_expiry_written_as_a_numeric_epoch_is_still_understood(self):
        # A classe de bug que originou estes projetos: epoch gravado como texto.
        future = datetime.now(timezone.utc) + timedelta(minutes=10)
        epoch = int(future.timestamp())
        self.assertFalse(needs_rearm({"expires": epoch}))
        self.assertFalse(needs_rearm({"expires": str(epoch)}))
        self.assertFalse(needs_rearm({"expires": epoch * 1000}))

    def test_every_key_is_created_with_an_expiry(self):
        # É a razão de existir da bancada: sem `duration`, o LiteLLM grava
        # `expires = null` e a tela não tem validade nenhuma para mostrar.
        popular(self.proxy, self.api)
        created_keys = [c for m, cam, c in self.proxy.writes if cam == "/key/generate"]
        self.assertEqual(len(created_keys), len(KEYS))
        for key in created_keys:
            self.assertTrue(key.get("duration"),
                            f"chave '{key.get('key_alias')}' criada sem duration")

    def test_every_model_is_bound_to_a_named_credential(self):
        # Chave declarada direto no modelo é removida da resposta do
        # `/model/info`; só a credencial nomeada sobrevive e dá procedência.
        popular(self.proxy, self.api)
        for model in self.proxy.models:
            self.assertTrue(
                model["litellm_params"].get("litellm_credential_name"),
                f"modelo '{model['model_name']}' sem credencial nomeada",
            )

    def test_no_secret_is_written_in_the_script_file(self):
        # O valor da credencial vem do ambiente; nenhuma chave literal pode
        # estar no arquivo, que é versionado. Por forma, não por lista: uma
        # lista de segredos conhecidos só pega o segredo que alguém já vazou.
        path = os.path.join(ROOT, "tools", "seed_test_bench.py")
        with open(path, encoding="utf-8") as f:
            source = f.read()
        key_shapes = re.compile(
            r"\b(sk-[A-Za-z0-9_\-]{12,}"       # OpenAI, LiteLLM virtual key
            r"|gsk_[A-Za-z0-9_\-]{20,}"        # Groq
            r"|AIza[A-Za-z0-9_\-]{30,}"        # Google
            r"|xai-[A-Za-z0-9_\-]{20,}"        # xAI
            r"|[0-9a-f]{48,})\b"               # hex longo: salt, token, hash
        )
        found = key_shapes.search(source)
        self.assertIsNone(
            found,
            f"o script da bancada tem algo com forma de segredo: {found.group()[:12] if found else ''}…",
        )
        # E a leitura tem de ser do ambiente, nomeando a variável — nunca um
        # valor embutido.
        for provider in PROVIDERS:
            self.assertIn(provider["env_var"], source)

    def test_the_credential_value_comes_from_the_environment(self):
        os.environ["GROQ_API_KEY"] = "valor-vindo-do-ambiente"
        self.assertEqual(credential_value("GROQ_API_KEY", False), "valor-vindo-do-ambiente")
        self.assertEqual(credential_value("GROQ_API_KEY", True), "os.environ/GROQ_API_KEY")

    def test_cleanup_only_touches_the_bench_prefix(self):
        popular(self.proxy, self.api)
        # Um objeto de outra pessoa, sem o prefixo, no meio do caminho.
        self.proxy.keys.append({"key_alias": "chave-do-operador", "expires": None})
        self.proxy.teams.append({"team_alias": "time-do-operador", "team_id": "id-alheio"})
        self.proxy.models.append({"model_name": "modelo-do-operador",
                                  "litellm_params": {}, "model_info": {"id": "id-alheio"}})

        with contextlib.redirect_stdout(io.StringIO()):
            cleanup(self.api)

        self.assertEqual([k["key_alias"] for k in self.proxy.keys], ["chave-do-operador"])
        self.assertEqual([t["team_alias"] for t in self.proxy.teams], ["time-do-operador"])
        self.assertEqual([m["model_name"] for m in self.proxy.models], ["modelo-do-operador"])

    def test_the_legacy_demo_is_named_not_guessed(self):
        # A aposentadoria do demo feito à mão apaga objetos que este script não
        # criou; por isso ela é por nome, nunca por regra ou prefixo.
        for name in LEGACY_DEMO_NAMES["key_aliases"] + LEGACY_DEMO_NAMES["model_names"]:
            self.assertFalse(name.startswith(BENCH_PREFIX))


class TestGatewayVerdict(unittest.TestCase):
    """O `/health` do proxy no lugar de uma sonda que nunca teve o que sondar."""

    def _engine(self, health, models):
        def opener(request, timeout=None):
            path = "/" + request.full_url.split("://", 1)[1].split("/", 1)[1]
            if path.startswith("/health"):
                return FakeResponse(json.dumps(health).encode())
            raise urllib.error.HTTPError(path, 404, "nao encontrado", {}, None)

        settings = Settings(litellm_url="http://proxy:4000", master_key="mk",
                            validate_credentials=True, validation_timeout=2.0)
        engine = SyncEngine(settings)
        engine.client = GatewayClient("http://proxy:4000", "mk", opener=opener)
        digest = {"details": [], "invalid_credentials": 0}
        engine._check_models([RegisteredModelRecord(m) for m in models], digest)
        return digest

    @staticmethod
    def _model_record(name, ident):
        # Exatamente como o LiteLLM responde: sem `api_key`, porque ele faz
        # `pop("api_key", None)` antes de devolver o cadastro.
        return {"model_name": name, "model_info": {"id": ident},
                "litellm_params": {"model": "groq/openai/gpt-oss-120b"}}

    def test_a_healthy_endpoint_becomes_an_accepted_credential(self):
        digest = self._engine(
            {"healthy_endpoints": [{"model_id": "m1"}], "unhealthy_endpoints": []},
            [self._model_record("groq-oss", "m1")],
        )
        self.assertEqual(digest["details"][0]["status"], "valid")
        self.assertEqual(digest["invalid_credentials"], 0)

    def test_an_authentication_error_becomes_a_rejected_credential(self):
        digest = self._engine(
            {"healthy_endpoints": [],
             "unhealthy_endpoints": [{"model_id": "m1",
                                      "error": 'GroqException - {"code":"invalid_api_key"}'}]},
            [self._model_record("groq-oss", "m1")],
        )
        self.assertEqual(digest["details"][0]["status"], "invalid")
        self.assertEqual(digest["invalid_credentials"], 1)

    def test_a_model_the_gateway_did_not_judge_stays_not_checked(self):
        # Sem veredito de ninguém, inventar um seria pior que admitir a lacuna.
        digest = self._engine(
            {"healthy_endpoints": [{"model_id": "outro"}], "unhealthy_endpoints": []},
            [self._model_record("groq-oss", "m1")],
        )
        self.assertEqual(digest["details"][0]["status"], "not_checked")

    def test_the_verdict_is_matched_by_model_id_not_by_name(self):
        # Dois deployments podem ter o mesmo `model_name`; o `/health` só
        # identifica por `model_id`, e casar por nome trocaria os vereditos.
        digest = self._engine(
            {"healthy_endpoints": [{"model_id": "m1"}],
             "unhealthy_endpoints": [{"model_id": "m2", "error": "AuthenticationError"}]},
            [self._model_record("mesmo-nome", "m1"), self._model_record("mesmo-nome", "m2")],
        )
        statuses = [d["status"] for d in digest["details"]]
        self.assertEqual(statuses, ["valid", "invalid"])

    def test_an_unrelated_failure_is_not_called_an_invalid_credential(self):
        # Marcar de inválida uma chave boa manda o operador trocar a credencial
        # errada; na dúvida, o estado é desconhecido.
        digest = self._engine(
            {"healthy_endpoints": [],
             "unhealthy_endpoints": [{"model_id": "m1", "error": "ModelNotFoundError"}]},
            [self._model_record("groq-oss", "m1")],
        )
        self.assertEqual(digest["details"][0]["status"], "unknown")
        self.assertEqual(digest["invalid_credentials"], 0)


class TestGatewayErrorClassification(unittest.TestCase):
    """O `/health` devolve o traceback do proxy junto; a tela recebe uma linha."""

    def test_the_error_states_are_read_conservatively(self):
        cases = [
            ("litellm.AuthenticationError: MistralException", "invalid"),
            ('GroqException - {"code":"invalid_api_key"}', "invalid"),
            ("GeminiException - API key not valid.", "invalid"),
            ("litellm.RateLimitError: 429 too many requests", "rate_limited"),
            ("litellm.APIConnectionError: connection refused", "unreachable"),
            ("litellm.Timeout: request timed out", "unreachable"),
            ("algo completamente diferente", "unknown"),
            (None, "unknown"),
        ]
        for error, expected_value in cases:
            with self.subTest(error=error):
                self.assertEqual(_classify_gateway_error(error)["state"], expected_value)

    def test_a_line_number_in_the_traceback_is_not_read_as_an_http_status(self):
        # O `/health` cola o traceback do proxy depois da mensagem. Um rastro
        # que passe por `line 401` ou `line 429` não pode virar "chave
        # recusada" nem "rate limit" — seria mandar trocar credencial boa.
        error = (
            "litellm.NotFoundError: ModelNotFoundError\n\n"
            'stack trace: Traceback (most recent call last):\n'
            '  File "/app/.venv/lib/python3.13/site-packages/litellm/main.py", line 401, in completion\n'
            '  File "/app/.venv/lib/python3.13/site-packages/litellm/router.py", line 429, in acompletion\n'
        )
        self.assertEqual(_classify_gateway_error(error)["state"], "unknown")

    def test_only_the_first_line_of_the_stack_trace_reaches_the_screen(self):
        error = "litellm.AuthenticationError: chave recusada\n\nstack trace:\n  File ...\n  File ..."
        detail = _classify_gateway_error(error)["detail"]
        self.assertNotIn("\n", detail)
        self.assertIn("chave recusada", detail)


if __name__ == "__main__":
    unittest.main()
