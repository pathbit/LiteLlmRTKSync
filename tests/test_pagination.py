"""Grid pagination: ten per page, and the total is still the total.

A gateway catalog reaches hundreds of models — 550 in one measurement — and
without pagination the screen scrolls for minutes. What these tests protect is
not the cut itself, which is trivial, but the three decisions around it, each one
with an obvious and worse alternative.
"""

import unittest

from litellm_rtksync import pagination


class PageSlicing(unittest.TestCase):
    def setUp(self):
        self.items = list(range(1, 556))  # 555 items: 55 full pages and 5 on the last one

    def test_first_page_holds_ten(self):
        chunk, state = pagination.slice_page(self.items, "models")
        self.assertEqual(len(chunk), 10)
        self.assertEqual(chunk[0], 1)
        self.assertEqual(state["page"], 1)

    def test_total_is_not_the_page_size(self):
        """The header shows how many exist, not how many fit."""
        _, state = pagination.slice_page(self.items, "models")
        self.assertEqual(state["total"], 555)
        self.assertEqual(state["last"], 56)

    def test_each_grid_reads_its_own_parameter(self):
        """Paging through the models cannot move the connections table."""
        query = {"page_models": ["3"]}
        models_chunk, _ = pagination.slice_page(self.items, "models", query)
        connections_chunk, connections_state = pagination.slice_page(self.items, "connections", query)
        self.assertEqual(models_chunk[0], 21)
        self.assertEqual(connections_chunk[0], 1, "the other grid stayed where it was")
        self.assertEqual(connections_state["page"], 1)

    def test_page_past_the_end_becomes_the_last(self):
        """It happens on its own when the catalog shrinks and the old link survives."""
        chunk, state = pagination.slice_page(self.items, "models", {"page_models": ["999"]})
        self.assertEqual(state["page"], state["last"])
        self.assertTrue(chunk, "the last page cannot come out empty")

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
        """A pagination bar with one page is noise."""
        _, state = pagination.slice_page([1, 2, 3], "models")
        self.assertEqual(pagination.render_pagination(state, {}, self.translate_text, "pt"), "")

    def test_links_keep_the_other_parameters(self):
        """Without this, paging through the models would reset the connections page."""
        query = {"page_connections": ["4"], "lang": ["pt"]}
        _, state = pagination.slice_page(list(range(50)), "models", query)
        html = pagination.render_pagination(state, query, self.translate_text, "pt")
        self.assertIn("page_connections=4", html)
        self.assertIn("lang=pt", html)

    def test_last_action_notice_is_not_repeated(self):
        """It is single-use: repeating it would make the message reappear endlessly."""
        query = {"notice": ["Cycle ran"], "tone": ["success"]}
        _, state = pagination.slice_page(list(range(50)), "models", query)
        html = pagination.render_pagination(state, query, self.translate_text, "pt")
        self.assertNotIn("notice=", html)
        self.assertNotIn("tone=", html)

    def test_the_bar_does_not_list_every_page(self):
        """With 56 pages, listing them all would give a bar larger than the table."""
        _, state = pagination.slice_page(list(range(555)), "models", {"page_models": ["28"]})
        html = pagination.render_pagination(state, {}, self.translate_text, "pt")
        self.assertLessEqual(html.count("page-item"), 12)
        self.assertIn("…", html, "the window has to indicate that there are more pages")

    def test_links_are_real_links(self):
        """The page is built on the server and works with scripting turned off."""
        _, state = pagination.slice_page(list(range(50)), "models")
        html = pagination.render_pagination(state, {}, self.translate_text, "pt")
        self.assertIn('<a class="page-link" href="?', html)
        self.assertNotIn("onclick", html)


if __name__ == "__main__":
    unittest.main()
