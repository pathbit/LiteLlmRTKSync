"""A paginação dos grids: dez por página, e o total continua sendo o total.

Um catálogo de gateway chega a centenas de modelos — 550 numa medição — e sem
paginar a tela rola por minutos. O que estes testes protegem não é o corte em
si, que é trivial, mas as três decisões em volta dele, cada uma com uma
alternativa óbvia e pior.
"""

import unittest

from litellm_rtksync import pagination


class PageSlicing(unittest.TestCase):
    def setUp(self):
        self.items = list(range(1, 556))  # 555 itens: 55 páginas cheias e 5 na última

    def test_first_page_holds_ten(self):
        chunk, state = pagination.slice_page(self.items, "models")
        self.assertEqual(len(chunk), 10)
        self.assertEqual(chunk[0], 1)
        self.assertEqual(state["page"], 1)

    def test_total_is_not_the_page_size(self):
        """O cabeçalho mostra quantos existem, não quantos couberam."""
        _, state = pagination.slice_page(self.items, "models")
        self.assertEqual(state["total"], 555)
        self.assertEqual(state["last"], 56)

    def test_each_grid_reads_its_own_parameter(self):
        """Avançar os modelos não pode mover a tabela de conexões."""
        query = {"page_models": ["3"]}
        models_chunk, _ = pagination.slice_page(self.items, "models", query)
        connections_chunk, connections_state = pagination.slice_page(self.items, "connections", query)
        self.assertEqual(models_chunk[0], 21)
        self.assertEqual(connections_chunk[0], 1, "o outro grid ficou onde estava")
        self.assertEqual(connections_state["page"], 1)

    def test_page_past_the_end_becomes_the_last(self):
        """Acontece sozinho quando o catálogo encolhe e o link antigo sobrevive."""
        chunk, state = pagination.slice_page(self.items, "models", {"page_models": ["999"]})
        self.assertEqual(state["page"], state["last"])
        self.assertTrue(chunk, "a última página não pode vir vazia")

    def test_garbage_in_query_does_not_break_the_page(self):
        for garbage in ("abc", "", "-3", "0", "1.5"):
            _, state = pagination.slice_page(self.items, "models", {"page_models": [garbage]})
            self.assertGreaterEqual(state["page"], 1)

    def test_empty_list_does_not_break(self):
        chunk, state = pagination.slice_page([], "models")
        self.assertEqual(chunk, [])
        self.assertEqual(state["total"], 0)
        self.assertEqual(state["last"], 1)

    def test_last_page_holds_the_rest(self):
        chunk, _ = pagination.slice_page(self.items, "models", {"page_models": ["56"]})
        self.assertEqual(len(chunk), 5)
        self.assertEqual(chunk[-1], 555)


class PaginationBar(unittest.TestCase):
    def translate_text(self, key, lang, **kwargs):
        return f"{key}:{kwargs}"

    def test_hidden_when_there_is_a_single_page(self):
        """Uma barra de paginação com uma página é ruído."""
        _, state = pagination.slice_page([1, 2, 3], "models")
        self.assertEqual(pagination.render_pagination(state, {}, self.translate_text, "pt"), "")

    def test_links_keep_the_other_parameters(self):
        """Sem isso, avançar os modelos zeraria a página das conexões."""
        query = {"page_connections": ["4"], "lang": ["pt"]}
        _, state = pagination.slice_page(list(range(50)), "models", query)
        html = pagination.render_pagination(state, query, self.translate_text, "pt")
        self.assertIn("page_connections=4", html)
        self.assertIn("lang=pt", html)

    def test_last_action_notice_is_not_repeated(self):
        """Ele é de uso único: repeti-lo faria a mensagem reaparecer sem fim."""
        query = {"notice": ["Ciclo executado"], "tone": ["success"]}
        _, state = pagination.slice_page(list(range(50)), "models", query)
        html = pagination.render_pagination(state, query, self.translate_text, "pt")
        self.assertNotIn("notice=", html)
        self.assertNotIn("tone=", html)

    def test_the_bar_does_not_list_every_page(self):
        """Com 56 páginas, listar todas daria uma barra maior que a tabela."""
        _, state = pagination.slice_page(list(range(555)), "models", {"page_models": ["28"]})
        html = pagination.render_pagination(state, {}, self.translate_text, "pt")
        self.assertLessEqual(html.count("page-item"), 12)
        self.assertIn("…", html, "a janela precisa indicar que há mais páginas")

    def test_links_are_real_links(self):
        """A página é montada no servidor e funciona com o script desligado."""
        _, state = pagination.slice_page(list(range(50)), "models")
        html = pagination.render_pagination(state, {}, self.translate_text, "pt")
        self.assertIn('<a class="page-link" href="?', html)
        self.assertNotIn("onclick", html)


if __name__ == "__main__":
    unittest.main()
