# Single sign-on: OpenID Connect and SAML 2.0

English | [Português (Brasil)](Single-Sign-On-pt-BR.md) | [Español](Single-Sign-On-es.md)

**Private OIDC providers.** By default, the dashboard connects directly to public HTTPS addresses. For an internal provider, set `OIDC_PRIVATE_ORIGINS` in the service environment to its exact origins, separated by commas (for example, `https://idp.internal:8443`). Include the scheme and any explicit port. Omit the path. Restart the service before testing. HTTP is limited to explicitly listed loopback origins.

The dashboard has always had one door: a user, a password and a break-glass recovery credential.
Single sign-on adds a **second** door next to it. It replaces the first one only if you turn
**Local login** off: with it on, the local form stays on the screen and works when the identity
provider is unreachable.

Nothing here is on by default. With no configuration the login page is exactly the page it has
always been, and the `/sso/...` routes answer **404**, the same way any address that was never
served answers.

---

## Before you start: the public address has to stay still

Single sign-on registers a **return address** at the provider. If that address changes, every
sign-in breaks with an error message written by the provider, not by us.

That rules out a quick tunnel: it hands out a new hostname every time it starts (see
[Remote Access](Remote-Access.md)). Use a **named tunnel** or **Tailscale**, and write that fixed
origin into the dashboard — it is the first field of the settings screen.

---

## Turning it on

Sign in with the local password, open **Settings** in the header bar, and fill in the tab of the
provider you use. Saving asks for your **current dashboard password** again, on top of the session
you already have.

That extra ask is not ceremony. Whoever steals an eight-hour session could otherwise point the
dashboard at an identity provider they control, put their own address on the allowed list, and keep
permanent access. The password they do not have is what stops that.

Two rules the screen enforces and will not bend on:

- **One issuer per protocol.** OpenID Connect and SAML 2.0 can be on at the same time, each with
  its own provider. A response is only compared with the provider configured for its protocol.
- **The allowed list cannot be empty.** "Sign in with Google" with no filter means every Google
  account on the planet gets in. Give it at least one domain or one address, or the dashboard refuses
  to turn single sign-on on.

---

## OpenID Connect with Google Workspace, end to end

1. In the Google Cloud console, open **APIs and services → Credentials** and create an
   **OAuth client ID** of type *Web application*.
2. Under *Authorized redirect URIs*, paste the return address the dashboard shows you in the settings
   screen. It is your public origin followed by `/sso/oidc/callback`, and nothing else:

   ```
   https://panel.example.com/sso/oidc/callback
   ```

3. Google gives you a **Client ID** and a **client secret**. Copy both.
4. Back in the dashboard, on the OpenID Connect tab:

   | Field | Value |
   | --- | --- |
   | Public dashboard address | `https://panel.example.com` |
   | Issuer | `https://accounts.google.com` |
   | Client ID | the one Google gave you |
   | Client secret | the one Google gave you |
   | Scopes | `openid email profile` |
   | Allowed domains | `example.com` |

5. Type your dashboard password and save. Sign out, and the login page now carries a
   **Sign in with accounts.google.com** button next to the password form.

The same shape works for any provider that publishes a discovery document — Microsoft Entra ID,
Okta, Authentik, Keycloak. Only the issuer changes; Entra ID, for instance, uses
`https://login.microsoftonline.com/<your tenant>/v2.0`.

### The secret never comes back to the screen

The client secret is written to a file with mode `0600` inside `DATA_DIR`, next to the recovery
credential. It is never stored in the preferences database, never logged, never put in a page.

The settings screen shows `••••••••` and a field to replace it. **Saving with that field empty
keeps the secret you already have** — the field starts empty on every visit precisely because it
never shows the stored value, and clearing the secret for that reason would silently turn single
sign-on off.

You can also set it in the environment as `OIDC_CLIENT_SECRET`. The environment wins over the
file, and when it does the screen shows the field locked, the same way `DASHBOARD_PASSWORD`
already behaves.

---

## SAML 2.0

The dashboard uses the Python `saml` extra. Build the container with the extra from the repository root.

```bash
docker build --build-arg ENABLE_SAML=1 -t litellmrtksync:saml .
```

Set `image: litellmrtksync:saml` for the sync service in Compose. The standard image offers OIDC.

The [Docker Keycloak example](https://github.com/pathbit/9RTKSync/tree/main/examples/saml-keycloak) registers all three test dashboards. In that example, the realm descriptor is at `http://localhost:19557/realms/rtksync-lab/protocol/saml/descriptor`.

In Keycloak, create a SAML client with the dashboard entity ID at `/sso/saml/metadata` and the POST endpoint at `/sso/saml/acs`. Enable signatures for both the response and assertion, use an email-format NameID and leave the assertion unencrypted. Disable **Client signature required** for this client. The dashboard sends an HTTP-Redirect request. Copy the IdP entity ID, HTTP-Redirect SSO URL and signing certificate from the realm descriptor. Enter them in the dashboard along with its base URL and the email or domain allowlist. Authenticated operators can download the SP metadata.

---

## When the identity provider goes down

Four independent ways back in, in the order you should try them:

1. **The local form stays while Local login is on.** User and password work with the provider
   dead or alive.
2. **The recovery credential keeps working** after a password is set — see
   [Authentication](Authentication.md). On the form it also needs **Local login** on; over Basic
   Auth it always works.
3. **`SSO_DISABLED=1` in the environment** beats the database without touching it. Recreate the
   container with the variable and the login page goes back to the plain form.
4. **The non-HTML door stays open.** `curl`, cron and monitoring use Basic Auth and never pass
   through single sign-on at all. With **Local login** off it accepts only the recovery
   credential.

```bash
docker compose -f docker-compose.example.yml up -d --force-recreate litellmrtk-sync
```

---

## What is checked before a session is issued

In this order, stopping at the first failure, and always with the same generic message on screen —
telling apart "wrong state" from "address not on the list" tells an attacker how far they got:

1. a per-address rate limit of their own, the size of the login form's, answering **429** with `Retry-After`;
2. the signed cookie identifies a pending login. Its random identifier is single-use.
   The dashboard keeps the PKCE verifier, `state` and `nonce` in memory for up to ten minutes.
3. the dashboard compares the `state` in the query with the stored value in constant time.
4. the code is exchanged at the token endpoint with proof of key exchange, always S256;
5. the identity token says it came from the configured issuer, carries our audience, is inside its
   validity window, and repeats the one-time number we sent;
6. the user info endpoint confirms the same subject, and that the address was verified;
7. the address is on the allowed list.

Only then does the dashboard issue **the same signed cookie the password form issues** — no second
kind of session exists. The landing page is a plain page with a refresh to `/`; no parameter from
the provider ever becomes a destination. The allowed list is read again on every request: a person
removed from it, or single sign-on switched off, ends that person's open session at once. The
session is issued for `sso:<e-mail>`, and a local user name of that form is refused when the dashboard
credentials are saved.

| Route | Session | What it is for |
| --- | --- | --- |
| `/sso/oidc/start` | public | sends the browser to the provider |
| `/sso/oidc/callback` | public | the provider sends the browser back |
| `/sso/saml/start` | public | same, for SAML |
| `/sso/saml/acs` | public | where the provider posts the assertion |
| `/sso/saml/metadata` | required | service description, downloaded signed in |
| `/actions/sso` (POST) | required, plus the local password | saves the settings |

The four public routes are public because the round trip to the provider happens before there is a
session — creating one is what they are for. They still answer 404 while single sign-on is off,
and a page of another site that embeds one of them gets **403** with nothing counted.

---

## Out of scope, declared

- **Federated sign-out.** Signing out ends the dashboard session only. The session at the provider is
  still open, so the next click on the sign-in button comes straight back without asking. That is
  behaviour, not a defect.
- **Encrypted SAML assertions.** The dashboard holds no private key to decrypt them.
- **Signed authentication requests** to the provider: almost no provider requires them, and one
  would cost another private key to hold.
