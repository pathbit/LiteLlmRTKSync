"""A assinatura da Pathbit aparece em TODA tela, e uma vez só.

O pedido foi "nos footers coloque algo assim em tudo". "Em tudo" é literal: o
rodapé existia apenas no painel, e a tela de LOGIN -- a única que alguém vê sem
estar autenticado, e portanto a mais pública das quatro -- não tinha nenhum.

Este teste renderiza as quatro telas e conta a assinatura em cada uma. Conta,
e não procura: quando o rodapé passou a vir de uma função, a versão escrita à
mão continuou no painel por um momento, e as duas apareceram juntas. "Existe"
não era suficiente; "existe uma vez" é.

O ano não é conferido contra um literal de propósito -- ele vem do relógio, e um
teste que fixasse 2026 quebraria sozinho em primeiro de janeiro, que é
exatamente o defeito que o `datetime.now().year` existe para evitar.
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
        """As telas do PRODUTO -- que não são todas as páginas servidas.

        `render_notice_page` fica de fora, e a razão é de segurança: ela é o
        corpo das respostas 401 e 429, servidas a quem ainda não se autenticou,
        e a assinatura traz "Pathbit" e o ano na mesma linha -- exatamente os
        dois pedaços da senha deste projeto. Existe um teste
        (`test_the_401_body_never_teaches_the_credentials`) que proíbe essas
        palavras ali, porque um dia houve naquele corpo um banner que ensinava a
        credencial. A saída certa não é afrouxar aquele teste: é não dar a ele
        nada para encontrar.
        """
        return {
            "entrada": lambda: self.render.render_landing_page("pt"),
            "login": lambda: self.render.render_login_page(lang="pt"),
            "painel": lambda: self.render.render_dashboard(lang="pt"),
        }

    def test_notice_page_has_no_signature(self):
        """O corpo do 401 e do 429 não pode carregar pista da credencial."""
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
        """O cabeçalho do render fixa "Bootstrap Icons, nunca emoji"."""
        html = self.html(self.screens()["login"])
        self.assertIn("bi-heart-fill", html, "o coração tem de ser Bootstrap Icon")
        for emoji in ("💜", "❤", "♥"):
            self.assertNotIn(
                emoji, html,
                f"emoji {emoji!r} no rodapé: o desenho muda conforme o sistema "
                f"de quem olha, e a regra do projeto é ícone de fonte",
            )

    def test_footer_sits_at_the_end_of_login_page(self):
        """O rodape fica no final da pagina (abaixo do cartao), nao ao lado.

        O body precisa ser d-flex flex-column min-vh-100 para que o flexbox
        organize os elementos verticalmente, e o card deve ficar dentro de um
        wrapper com flex-grow-1 empurrando o rodape para a base da tela.
        """
        html = self.html(self.screens()["login"])
        self.assertIn("d-flex flex-column min-vh-100 justify-content-between", html)
        self.assertIn("flex-grow-1", html)
        pos_card = html.find("<main")
        footer_position = html.find("<footer")
        self.assertGreater(footer_position, pos_card, "O rodapé deve ficar abaixo do cartão de login")

    def test_logout_message_shows_on_login(self):
        """Quando o usuario faz logout, o login deve exibir o banner informativo."""
        html = self.render.render_login_page(message="Sessão encerrada com sucesso.").decode("utf-8")
        self.assertIn("alert-info", html)
        self.assertIn("Sessão encerrada com sucesso.", html)


if __name__ == "__main__":
    unittest.main()
