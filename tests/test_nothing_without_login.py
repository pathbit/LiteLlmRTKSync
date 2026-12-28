"""Nothing on the dashboard answers without login, except what has to be public.

The dashboard reads the gateway database and shows the health of the
credentials. A route that escapes the session requirement hands that to whoever
arrives — and the way a route escapes is not someone deciding to open it, it is
someone adding a new route and forgetting to protect it. That is why this guard
enumerates the server dispatch and demands the reverse: every route is closed,
except the four that have a declared reason.

The four public ones, and why:

- `/healthz`     the Docker healthcheck runs without any credential;
- `/login`       requiring a session to display the form that creates the session
                 is a closed circle;
- `/robots.txt`  a crawler has no way to authenticate, and the rule is only of
                 use if it can read it;
- `/credentials-updated`  is served the instant after a password change, while
                 the browser still holds the previous one; requiring the new one
                 there would give a raw 401 right after the change had worked.

And the four of federated access, added with the reason declared:

- `/sso/oidc/start` and `/sso/oidc/callback`, `/sso/saml/start` and
  `/sso/saml/acs`: the trip to the identity provider and the way back happen
  without a session — the session is what they exist to create. Who calls
  `/callback` and `/acs` is the provider, which has no cookie of ours to present.

  That does not leave them open: the four go through the SAME per-address cap as
  the login form (`protection.register_attempt`, 429 with `Retry-After`), and
  none of them answers anything while there is no provider configured AND
  switched on — without configuration, `route_exists` treats them as nonexistent
  and the server returns 404 by the same path as any route that never existed.

  `/sso/saml/metadata` is NOT here on purpose: it is served after
  `require_auth()`. The operator downloads the service description already
  authenticated, and there is no hurry at all to publish it — each extra public
  route is extra surface.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SERVER_SOURCE = ROOT / "src" / "litellm_rtksync" / "web.py"

PUBLIC_ROUTES = {
    "/healthz", "/login", "/robots.txt", "/credentials-updated",
    # Federated access: the trip to the provider and the way back. See the reason in
    # full at the top of the file.
    "/sso/oidc/start", "/sso/oidc/callback", "/sso/saml/start",
}

# Routes named in the dispatch: `route == "/x"`, `path == "/x"`, startswith("/x")
ROUTE = re.compile(r'(?:route|path|request_path)\s*==\s*"(/[a-z0-9/_-]*)"')
ROUTE_PREFIX = re.compile(r'startswith\(\s*"(/[a-z0-9/_-]+)"')


class NothingAnswersWithoutLogin(unittest.TestCase):
    def setUp(self):
        self.source = SERVER_SOURCE.read_text(encoding="utf-8")

    def test_every_public_route_is_declared_here(self):
        """A new route served before require_auth has to come through here."""
        # The stretch between the start of do_GET and the first session requirement: it
        # is exactly what the server hands out without looking at a credential.
        start = self.source.find("def do_GET")
        end = self.source.find("require_auth()", start)
        self.assertGreater(end, start, "the session requirement was not found in do_GET")
        before_login = self.source[start:end]

        served = set(ROUTE.findall(before_login))
        unlisted = served - PUBLIC_ROUTES
        self.assertEqual(
            unlisted,
            set(),
            "these routes are served BEFORE requiring a session and are not on the list "
            f"of public ones: {sorted(unlisted)} -- if the route really has to be "
            "public, add it to the list WITH the reason; if not, move it "
            "after require_auth",
        )

    def test_post_also_requires_a_session(self):
        """POST changes state: escaping the session there is worse than on GET."""
        start = self.source.find("def do_POST")
        end = self.source.find("require_auth()", start)
        self.assertGreater(end, start, "do_POST needs to require a session")
        before_check = self.source[start:end]
        served = set(ROUTE.findall(before_check))
        # /login and /logout are the only POSTs without a session: one creates it, the
        # other destroys it, and requiring a session to sign out is holding on to whoever
        # wants to leave.
        #
        # `/sso/saml/acs` sits next to them because what fires it is the identity
        # PROVIDER, from another origin and still without a session — this is the POST
        # that creates the session. It does not go through the same-origin guard either,
        # and does not need to: authenticity comes from the XML signature and from the
        # `InResponseTo` checked against the server's pending set, not from the `Origin`
        # header. The body is still read INSIDE the handler, never in the dispatch —
        # that is what the next test demands.
        outside = served - {"/login", "/logout", "/sso/saml/acs"}
        self.assertEqual(
            outside,
            set(),
            f"POST without requiring a session: {sorted(outside)}",
        )

    def test_session_is_required_before_the_body_is_read(self):
        """Reading the body before authenticating accepts a payload from someone who has not signed in."""
        start = self.source.find("def do_POST")
        snippet = self.source[start : start + 2000]
        pos_auth = snippet.find("require_auth()")
        body_position = snippet.find("Content-Length")
        if body_position >= 0:
            self.assertLess(
                pos_auth,
                body_position,
                "the POST body is read before the session is required",
            )


if __name__ == "__main__":
    unittest.main()
