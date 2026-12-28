"""The Pathbit signature appears on EVERY screen, and only once.

The request was "put something like this in the footers, everywhere".
"Everywhere" is literal: the footer existed only on the dashboard, and the LOGIN
screen -- the only one anyone sees without being authenticated, and therefore the
most public of the four -- had none.

This test renders the four screens and counts the signature on each one. It
counts instead of searching: when the footer started coming from a function, the
hand-written version stayed on the dashboard for a moment, and the two showed up
together. "It exists" was not enough; "it exists once" is.

The year is deliberately not checked against a literal -- it comes from the
clock, and a test that pinned 2026 would break on its own on January first, which
is exactly the defect that `datetime.now().year` exists to avoid.
"""

import datetime
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))


def package_name():
    origin = os.path.join(ROOT, "src")
    for name in sorted(os.listdir(origin)):
        if os.path.isfile(os.path.join(origin, name, "identity.py")):
            return name
    raise AssertionError("este repositório não tem src/<pacote>/identity.py")


PACKAGE_DIR = package_name()


class FooterOnEveryScreen(unittest.TestCase):
    def setUp(self):
        from importlib import import_module
        self.render = import_module(f"{PACKAGE_DIR}.render")

    def screens(self):
        """The PRODUCT screens -- which are not all the pages served.

        `render_notice_page` is left out, and the reason is security: it is the body of
        the 401 and 429 responses, served to someone who has not authenticated yet, and
        the signature brings "Pathbit" and the year on the same line -- exactly the two
        pieces of this project's password. There is a test
        (`test_the_401_body_never_teaches_the_credentials`) that forbids those words
        there, because one day that body carried a banner that taught the credential.
        The right way out is not to loosen that test: it is to give it nothing to
        find.
        """
        return {
            "entrada": lambda: self.render.render_landing_page("pt"),
            "login": lambda: self.render.render_login_page(lang="pt"),
            "painel": lambda: self.render.render_dashboard(lang="pt"),
        }

    def test_notice_page_has_no_signature(self):
        """The body of the 401 and the 429 cannot carry a hint of the credential."""
        html = self.html(lambda: self.render.render_notice_page("título", "corpo"))
        self.assertNotIn(
            "Pathbit", html,
            "a assinatura entrou no corpo do 401/429: ela traz o nome e o ano, "
            "que são os dois pedaços da senha do projeto",
        )

    def html(self, draw):
        output = draw()
        return output.decode("utf-8") if isinstance(output, bytes) else output

    def test_each_screen_shows_the_signature_once(self):
        for name, draw in self.screens().items():
            with self.subTest(screen=name):
                times = self.html(draw).count("by Pathbit")
                self.assertEqual(
                    times, 1,
                    f"a tela '{name}' traz a assinatura {times} vez(es). Zero "
                    f"significa que 'em tudo' não valeu para ela; mais de uma "
                    f"significa que a versão escrita à mão sobreviveu ao lado "
                    f"da função.",
                )

    def test_the_year_comes_from_the_clock(self):
        html = self.html(self.screens()["login"])
        found = re.search(r"reserved \(c\) (\d{4})", html)
        self.assertIsNotNone(found, "não achei o ano no rodapé")
        self.assertEqual(
            found.group(1), str(datetime.datetime.now().year),
            "o ano do rodapé não é o ano corrente -- se ele estiver escrito à "
            "mão, fica errado em primeiro de janeiro e ninguém revisa rodapé",
        )

    def test_the_heart_is_an_icon_never_an_emoji(self):
        """The header of render states "Bootstrap Icons, never emoji"."""
        html = self.html(self.screens()["login"])
        self.assertIn("bi-heart-fill", html, "o coração tem de ser Bootstrap Icon")
        for emoji in ("💜", "❤", "♥"):
            self.assertNotIn(
                emoji, html,
                f"emoji {emoji!r} no rodapé: o desenho muda conforme o sistema "
                f"de quem olha, e a regra do projeto é ícone de fonte",
            )

    def test_footer_sits_at_the_end_of_login_page(self):
        """The footer sits at the end of the page (below the card), not beside it.

        The body needs to be d-flex flex-column min-vh-100 so that flexbox lays the
        elements out vertically, and the card has to be inside a wrapper with
        flex-grow-1 pushing the footer to the bottom of the screen.
        """
        html = self.html(self.screens()["login"])
        self.assertIn("d-flex flex-column min-vh-100 justify-content-between", html)
        self.assertIn("flex-grow-1", html)
        pos_card = html.find("<main")
        footer_position = html.find("<footer")
        self.assertGreater(footer_position, pos_card, "O rodapé deve ficar abaixo do cartão de login")

    def test_logout_message_shows_on_login(self):
        """When the user signs out, the login page has to show the information banner."""
        html = self.render.render_login_page(message="Sessão encerrada com sucesso.").decode("utf-8")
        self.assertIn("alert-info", html)
        self.assertIn("Sessão encerrada com sucesso.", html)


if __name__ == "__main__":
    unittest.main()
