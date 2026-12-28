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
    raise AssertionError("this repository has no src/<package>/identity.py")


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
            "landing": lambda: self.render.render_landing_page("pt"),
            "login": lambda: self.render.render_login_page(lang="pt"),
            "dashboard": lambda: self.render.render_dashboard(lang="pt"),
        }

    def test_notice_page_has_no_signature(self):
        """The body of the 401 and the 429 cannot carry a hint of the credential."""
        html = self.html(lambda: self.render.render_notice_page("title", "body"))
        self.assertNotIn(
            "Pathbit", html,
            "the signature got into the 401/429 body: it brings the name and the year, "
            "which are the two pieces of the project password",
        )

    def test_notice_page_declares_the_language_of_its_text(self):
        """A screen reader picks the voice from `<html lang>`."""
        for lang in ("en", "pt", "es"):
            with self.subTest(lang=lang):
                html = self.html(lambda: self.render.render_notice_page("title", "body", lang=lang))
                self.assertIn(f'<html lang="{lang}"', html)

    def html(self, draw):
        output = draw()
        return output.decode("utf-8") if isinstance(output, bytes) else output

    def test_each_screen_shows_the_signature_once(self):
        for name, draw in self.screens().items():
            with self.subTest(screen=name):
                times = self.html(draw).count("by Pathbit")
                self.assertEqual(
                    times, 1,
                    f"the '{name}' screen carries the signature {times} time(s). Zero "
                    f"means 'everywhere' did not hold for it; more than one "
                    f"means the hand-written version survived next to "
                    f"the function.",
                )

    def test_the_year_comes_from_the_clock(self):
        html = self.html(self.screens()["login"])
        found = re.search(r"reserved \(c\) (\d{4})", html)
        self.assertIsNotNone(found, "the year was not found in the footer")
        self.assertEqual(
            found.group(1), str(datetime.datetime.now().year),
            "the footer year is not the current year -- if it is written by "
            "hand, it goes wrong on January first and nobody reviews a footer",
        )

    def test_the_heart_is_an_icon_never_an_emoji(self):
        """The header of render states "Bootstrap Icons, never emoji"."""
        html = self.html(self.screens()["login"])
        self.assertIn("bi-heart-fill", html, "the heart has to be a Bootstrap Icon")
        for emoji in ("💜", "❤", "♥"):
            self.assertNotIn(
                emoji, html,
                f"emoji {emoji!r} in the footer: the drawing changes with the system of "
                f"whoever is looking, and the project rule is a font icon",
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
        self.assertGreater(footer_position, pos_card, "The footer has to sit below the login card")

    def test_logout_message_shows_on_login(self):
        """When the user signs out, the login page has to show the information banner."""
        html = self.render.render_login_page(message="You have signed out successfully.").decode("utf-8")
        self.assertIn("alert-info", html)
        self.assertIn("You have signed out successfully.", html)


if __name__ == "__main__":
    unittest.main()
