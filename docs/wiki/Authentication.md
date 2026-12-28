# Authentication

English | [Português (Brasil)](Authentication-pt-BR.md) | [Español](Authentication-es.md)

Browsers sign in at `/login` and get a session cookie valid for 8 hours, or until sign-out, which
ends it on the server; a client that does not ask for HTML (`curl`, monitoring) uses HTTP Basic
Auth with the same credentials. `/healthz`, `/robots.txt`, the sign-in page itself and the single
sign-on routes need neither. There is **no factory password**: a
static default shipped in an image is a public credential by definition, and the first person to
read the README knows it.

---

## Two modes, and which one you are in

### Environment mode — `DASHBOARD_PASSWORD` is set

The environment is the source of truth. The password is whatever the variable says, on every
start.

Changing it on screen is **refused**, with an explicit notice: *Credentials for this dashboard are
managed outside it. Change them where the service is configured, then restart it.* Accepting the
change would be worse than refusing it: the dashboard would appear to obey and then revert at the
next recreate, leaving the operator convinced of a password that does not work.

To change it: edit the environment and recreate the container.

```bash
docker compose -f docker-compose.example.yml up -d --force-recreate litellmrtk-sync
```

### Stored mode — `DASHBOARD_PASSWORD` is empty

The password lives in the dashboard's own storage, inside `DATA_DIR`, and the screen is where you
change it. This is the mode that lets each deployment have its own password without editing
infrastructure.

---

## First access: the recovery credential

On first boot in stored mode, nobody has set a password yet. The dashboard generates a **recovery
credential** and writes it to `.dashboard_recovery` inside the data directory, with mode `0600`.

The log records **the file, never the value**:

```
[AUTH] Recovery credential generated for user 'admin'. Read it with: docker exec <container> cat /app/data/.dashboard_recovery  (or set your own with DASHBOARD_RECOVERY_HASH)
```

That distinction is the whole point. Log lines get shipped to aggregators, pasted into tickets
and read by people who should not have the credential.

When the data directory cannot be written (a volume owned by another user, a read-only mount),
the same line says instead that the credential could not be saved in that file: it is then valid
only until the process ends and cannot be read. Point `DATA_DIR` at a folder the process can
write, or pin your own value with `DASHBOARD_RECOVERY_HASH`.

Read it, sign in as `admin` with it, and set your own password on the screen.

Changing the password asks for the current one. A session opened with the recovery credential asks
only for the new one: that is the way back after forgetting it.

```bash
docker exec litellmrtk-sync cat /app/data/.dashboard_recovery
```

### It keeps working after you set a password

The recovery credential is **break-glass**: it stays valid after a normal password is set. That
is deliberate — a break-glass credential that expires when you set a password is useless exactly
when you need it, which is when you have forgotten the password.

Keep the data directory as private as any other secret store. Anyone who can read that file can
enter the dashboard.

### Providing your own

`DASHBOARD_RECOVERY_HASH` sets the recovery credential yourself, so it never has to be
generated on the machine. The value is compared directly with what is typed at sign-in — it is
the credential, not a hash of one — so keep it secret. Useful when the data directory is shared
or rebuilt often. The example compose passes it from `.env`.

---

## Password policy

A new password must have **8 to 20 characters**, with an uppercase letter, a lowercase letter, a
digit and a special character. Any other is refused and the previous
password keeps working — the change simply does not happen, rather than leaving the dashboard in a
state nobody can enter.

Passwords are stored hashed (PBKDF2-SHA256), never in clear text.

---

## What is never exposed

- The **master key** of the proxy: it is read from the environment and used to call the admin
  API. It never appears in a page, a log line or a JSON response.
- **Virtual keys**: shown by alias when there is one, masked to the last six characters when
  there is not.
- The **dashboard password**: not in the `401` body, not in a banner, not in `--help`.

The `401` that scripts get carries the same security headers as every other response, and says
nothing about which credentials exist.

---

## Cross-origin requests

A `POST` arriving from another origin is refused, so a page on another site, or on another port of
the same host, cannot trigger an action on your dashboard with your session. A script that reuses the
session cookie of `/login` has to send `Origin`; with Basic Auth it needs nothing.
