"""Deployments that only know the old names keep working.

Every request here -- path, form field, query parameter -- is spelled the way
earlier versions spelled it, against a real server; the current spelling only
appears in what is expected back.
"""

import json
import os
import pathlib
import re
from unittest import TestCase, main, mock
from urllib.parse import urlencode

# Discovery can load this file either inside the tests package or on its own.
if __package__:
    from .test_dashboard_security import NEW_PASSWORD, PASSWORD, _Dashboard, basic, module, web
else:
    from test_dashboard_security import NEW_PASSWORD, PASSWORD, _Dashboard, basic, module, web

ROOT = pathlib.Path(__file__).resolve().parent.parent

# old path -> current path, written out here so that a typo in legacy.py shows.
ACTIONS = {
    "/acoes/atualizar": "/actions/refresh",
    "/acoes/cron": "/actions/cron",
    "/acoes/idioma": "/actions/language",
    "/acoes/testar-gateway": "/actions/test-gateway",
    "/acoes/credenciais": "/actions/credentials",
    "/acoes/sso": "/actions/sso",
}

# current login-failure line -> the line releases up to 1.1.0 wrote, written out for the same reason.
LOGIN_LINES = {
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


def reached(name):
    """Stands in for a handler and says that the request got to it."""
    def answer(handler, *args, **kwargs):
        handler.respond_json(json.dumps({"reached": name}).encode("utf-8"))
    return answer


class TestOldPaths(_Dashboard):
    def test_the_page_after_a_password_change_is_public_as_before(self):
        status, _, page = self.request_page("GET", "/credenciais-atualizadas")
        current_status, _, current_page = self.request_page("GET", "/credentials-updated")
        self.assertEqual((status, len(page)), (200, len(current_page)))
        self.assertEqual(current_status, 200)

    def test_the_sso_start_paths_do_not_exist_while_sso_is_off(self):
        for path in ("/sso/oidc/iniciar", "/sso/saml/iniciar"):
            with self.subTest(path=path):
                self.assertEqual(self.request_page("GET", path)[0], 404)

    def test_the_sso_start_paths_reach_their_handlers(self):
        self.enable_sso()
        with mock.patch.object(web.DashboardHandler, "start_oidc", reached("oidc")), \
                mock.patch.object(web.DashboardHandler, "start_saml", reached("saml")):
            for path, name in (("/sso/oidc/iniciar", "oidc"), ("/sso/saml/iniciar", "saml")):
                with self.subTest(path=path):
                    status, _, body = self.request_page("GET", path)
                    self.assertEqual((status, json.loads(body)), (200, {"reached": name}))

    def test_an_old_action_asks_for_the_same_session(self):
        for old, new in ACTIONS.items():
            with self.subTest(path=old):
                status, headers, _ = self.request_page("POST", old, "", self.browser())
                current_status, current_headers, _ = self.request_page("POST", new, "", self.browser())
                self.assertEqual(
                    (status, headers.get("Location")), (current_status, current_headers.get("Location")))
                self.assertNotEqual(status, 404)

    def test_an_old_action_is_refused_from_another_site(self):
        headers = dict(self.browser(self.session()), Origin="http://atacante.exemplo")
        for old in ACTIONS:
            with self.subTest(path=old):
                status, response, _ = self.request_page("POST", old, "", headers)
                self.assertEqual(status, 303)
                self.assertIn("tone=danger", response.get("Location", ""))

    def test_an_old_action_runs_the_current_one(self):
        headers = self.browser(self.session())
        with mock.patch.object(web.DashboardHandler, "handle_cron_action", reached("cron")), \
                mock.patch.object(web.DashboardHandler, "handle_language", reached("language")), \
                mock.patch.object(web.DashboardHandler, "handle_gateway_test", reached("gateway")):
            for path, name in (("/acoes/cron", "cron"), ("/acoes/idioma", "language"),
                               ("/acoes/testar-gateway", "gateway")):
                with self.subTest(path=path):
                    status, _, body = self.request_page("POST", path, "", headers)
                    self.assertEqual((status, json.loads(body)), (200, {"reached": name}))
        status, response, _ = self.request_page("POST", "/acoes/atualizar", "", headers)
        self.assertEqual(status, 303)
        self.assertIn("tone=info", response.get("Location", ""))


class TestOldFormFields(_Dashboard):
    def old_login(self, password, **extra):
        fields = dict({"usuario": "operator", "senha": password}, **extra)
        status, headers, page = self.request_page("POST", "/login", urlencode(fields), self.browser())
        return status, (headers.get("Set-Cookie") or "").split(";")[0], page

    def test_the_login_form_of_an_earlier_version_signs_in(self):
        status, cookie, _ = self.old_login(PASSWORD)
        self.assertEqual(status, 302)
        self.assertEqual(self.request_page("GET", "/api/status", headers={"Cookie": cookie})[0], 200)

    def test_the_old_challenge_fields_are_accepted(self):
        protection = module("protection")
        for _ in range(protection.FAILURES_BEFORE_CHALLENGE):
            self.old_login("wrong")
        page = self.request_page("GET", "/login")[2]
        challenge = re.search(r'name="challenge" value="([^"]+)"', page).group(1)
        target = protection.challenge_details(challenge)["target"]
        status, cookie, _ = self.old_login(PASSWORD, desafio=challenge, resposta=target)
        self.assertEqual(status, 302)
        self.assertTrue(cookie)

    def test_the_old_current_password_field_changes_the_password(self):
        fields = {"user": "operator", "password": NEW_PASSWORD, "senha_atual": PASSWORD}
        status, response, _ = self.request_page(
            "POST", "/acoes/credenciais", urlencode(fields), self.browser(self.session()))
        self.assertEqual((status, response.get("Location")), (303, "/credentials-updated"))
        self.assertEqual(self.password_in_force(), NEW_PASSWORD)

    def test_the_old_sso_form_turns_sso_off(self):
        cookie = self.session()
        for field in ("senha_atual", "senha_local", "senha"):
            with self.subTest(field=field):
                self.forget_attempts()
                self.enable_sso()
                fields = {field: PASSWORD, "desligar": "1"}
                status, response, _ = self.request_page(
                    "POST", "/acoes/sso", urlencode(fields), self.browser(cookie))
                self.assertEqual(status, 303)
                self.assertIn("tone=success", response.get("Location", ""))
                self.assertEqual(self.request_page("GET", "/sso/oidc/start")[0], 404)


class TestOldQueryAndReplies(_Dashboard):
    def test_old_page_parameters_select_the_same_page(self):
        seen = []

        def capture(handler, query):
            seen.append(query)
            handler.respond_json(b"{}")

        with mock.patch.object(web.DashboardHandler, "serve_dashboard", capture):
            self.request_page(
                "GET", "/?pag_modelos=2&pag_chaves=3&pag_conexoes=4&pag_combos=5&lang=pt",
                headers={"Cookie": self.session()})
        self.assertEqual(seen, [{
            "page_models": ["2"], "page_keys": ["3"], "page_connections": ["4"],
            "page_combos": ["5"], "lang": ["pt"],
        }])

    def test_a_current_name_wins_over_the_old_one(self):
        legacy = module("legacy")
        self.assertEqual(legacy.current_path("/?pag_modelos=2&page_models=7"), "/?page_models=7")
        self.assertEqual(
            legacy.current_fields("/login", {"usuario": ["a"], "username": ["b"]}), {"username": ["b"]})

    def test_the_connection_test_still_sends_the_old_key(self):
        headers = dict(self.browser(self.session()), **{"Content-Type": "application/json"})
        for path in ("/api/sso/test-oidc", "/api/sso/test-saml"):
            with self.subTest(path=path):
                status, _, body = self.request_page("POST", path, "{}", headers)
                reply = json.loads(body)
                self.assertEqual(status, 200)
                self.assertTrue(reply["message"])
                self.assertEqual(reply["mensagem"], reply["message"])


class TestOldLoginFailureLines(_Dashboard):
    def test_a_refused_password_is_also_logged_in_the_old_words(self):
        with self.assertLogs(module("logs").get_logger(), level="WARNING") as captured:
            self.request_page("POST", "/login", urlencode({"username": "operator", "password": "wrong"}),
                              self.browser())
            self.request_page("GET", "/api/status", headers=basic("operator", "wrong"))
        written = "\n".join(captured.output)
        for line in ("[LOGIN] credential refused on the form, from %s",
                     "[LOGIN] credential refused at the Basic door, from %s"):
            self.assertIn(line % "127.0.0.1", written)
            self.assertIn(LOGIN_LINES[line] % "127.0.0.1", written)

    def test_every_login_line_of_the_dashboard_has_its_old_form(self):
        source = (ROOT / "src" / web.__package__ / "web.py").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r'"(\[LOGIN\][^"]*)"', source)), set(LOGIN_LINES))
        self.assertEqual(module("legacy").LOGIN_FAILURE_LINES, LOGIN_LINES)


class TestOldSpellingsOutsideThePages(TestCase):
    def test_old_log_tags_still_classify(self):
        owners = [module(name) for name in ("daemon", "cli", "gateway")
                  if (ROOT / "src" / web.__package__ / f"{name}.py").is_file()]
        owner = next(m for m in owners if hasattr(m, "ERROR_PREFIXES"))
        self.assertLessEqual({"FALHA", "ERRO"}, owner.ERROR_PREFIXES)
        self.assertIn("AVISO", owner.WARNING_PREFIXES)

    def test_the_old_value_of_sso_disabled_is_accepted(self):
        with mock.patch.dict(os.environ, {"SSO_DISABLED": "sim"}):
            self.assertTrue(module("sso").disabled_by_environment())

    def test_the_old_make_target_and_compose_profile_still_work(self):
        makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
        self.assertRegex(makefile, r"(?m)^rede-de-inferencia: inference-network$")
        compose = (ROOT / "docker-compose.example.yml").read_text(encoding="utf-8")
        self.assertIn('profiles: ["tunnel", "tunel"]', compose)


if __name__ == "__main__":
    main()
