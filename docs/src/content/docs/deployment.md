---
title: "Deployment"
description: "Deploy your stk application to production"
sidebar:
  label: "Deployment"
---

## Overview

There are three ways to deploy: the one-command VPS script, Docker Compose, or a manual setup. All of them must meet the production requirements below. The full contract lives in [SECURITY.md](https://github.com/level09/stkit/blob/master/SECURITY.md).

## Production requirements

Set these in `.env` before the app serves real traffic. `stk init` writes development values (`QUART_DEBUG=1`, `STK_ENV=development`, `SESSION_COOKIE_SECURE=False`), so change them.

```bash
STK_ENV=production
QUART_DEBUG=0
SESSION_COOKIE_SECURE=True
SECRET_KEY=...                  # unique, generated
SECURITY_PASSWORD_SALT=...      # unique, generated
STK_PUBLIC_URL=https://app.example.com
SECURITY_WAN_RP_ID=app.example.com
SECURITY_WAN_EXPECTED_ORIGIN=https://app.example.com
```

`STK_PUBLIC_URL` restricts accepted request hosts and fixes OAuth callback URLs. The WebAuthn values must match the public host and origin or passkeys fail. Keep `SECURITY_REGISTERABLE=False` unless the app needs public sign-up.

An app's own secrets, such as an API key a feature quietly skips without, go in `STK_REQUIRED_IN_PRODUCTION` on its `Config`, as `("BOT_CHECK_SECRET",)`. With `STK_ENV=production` the app refuses to start while one is unset, and `stk verify` fails until `.env-sample` lists each.

`SECRET_KEY` also derives the default key for encrypted TOTP seeds, so keep it stable, or move to `SECURITY_TOTP_ENCRYPTION_KEYS` as described in [Authentication](/authentication). Back up the MFA keys separately from the database.

Run `uv run stk doctor` with the production settings before deployment. It fails on debug mode, insecure session cookies, an invalid or missing HTTPS origin, or mismatched passkey settings when WebAuthn is enabled. It warns about active admins without TOTP. These checks do not block app startup.

The framework and newly generated app workflows run weekly on Mondays, including a locked dependency audit. Commit the app's `uv.lock`. Existing apps need to update their own workflows.

Trust proxy headers only from your own proxy. Rate limits key on the client IP, so a misconfigured proxy either collapses all users onto one IP or lets clients spoof theirs.

## Upgrading an existing deployment

Take a protected backup, then before starting the new version:

```bash
uv sync --frozen --extra full    # drop --extra full if you do not use PostgreSQL or Redis
uv run stk db upgrade
uv run stk protect-mfa
```

`protect-mfa` encrypts legacy TOTP seeds and rotates existing ones to the current key in one transaction. stk 17 starts a new migration history (one `stk_0001` revision), so it does not upgrade a database created by an earlier version.

## Upgrading stk in an app

An app depends on stk like any package, so an upgrade touches no app file except the version and stk's agent files. Read the release note first: its "Breaking" and "Upgrade considerations" sections list anything a version bump cannot do, such as a server config change. Then, on a branch:

```bash
# for a new major version, first raise the stkit range in pyproject.toml dependencies
uv lock --no-cache --upgrade-package stkit --upgrade-package quart-security
uv sync
uv run stk db upgrade     # stk's new migrations, then the app's, in one command
uv run stk doctor         # flags stk's rules and skills from the old version
uv run stk verify
uv run stk smoke
```

Upgrade quart-security in the same step: stk releases often require a newer one. `--no-cache` matters right after a release, when uv's cached copy of the package index can lag PyPI by several minutes and report that the new version does not exist.

stk's migrations and the app's are separate lineages in one version table, so a release that adds core migrations needs no merge revision. Templates the app overrides keep winning; templates it does not override pick up the release's changes. The next `uv run stk run` in development rewrites stk's block in `CLAUDE.md` and the `stk-*` skills to the new version; commit that diff with the upgrade.

## VPS deploy script

On a fresh Ubuntu 22.04 or 24.04 server:

```bash
wget -qO /tmp/deploy.sh https://raw.githubusercontent.com/level09/stkit/master/deploy.sh && sudo DOMAIN=example.com REPO=you/yourapp bash /tmp/deploy.sh
```

`deploy.sh` deploys an app made with `stk init` from its GitHub repository. It installs Caddy with automatic TLS, uv-managed Python 3.13, a dedicated app user, UFW, fail2ban, and key-only SSH. It generates a production `.env` with fresh secrets and the public URL and WebAuthn values, applies migrations, creates an admin user, and runs the app named by `[tool.stk] app` under uvicorn, as a systemd service named after the domain. A second service, `<domain>-worker.service`, runs `stk worker` so durable jobs run. SQLite is the default; `DB=postgres` adds PostgreSQL, Redis, and the `full` extra. Admin credentials are saved to `/home/<user>/.credentials`.

| Variable | Default | Description |
|----------|---------|-------------|
| `DOMAIN` | (required) | Domain name, or server IP with `SKIP_SSL=true` |
| `REPO` | (required) | Your app's GitHub repository, `owner/name` |
| `BRANCH` | `master` | Branch to deploy |
| `DB` | `sqlite` | `sqlite` or `postgres` |
| `ADMIN_EMAIL` | `admin@$DOMAIN` | Admin login email |
| `ADMIN_PASSWORD` | (generated) | Admin password |
| `SKIP_SSL` | `false` | `true` serves plain HTTP, for IP-only testing |
| `PYTHON_PORT` | `5000` | Internal uvicorn port |
| `ENV_FILE` | (none) | A file of the app's own settings, such as its `STK_REQUIRED_IN_PRODUCTION` secrets, written into the generated `.env`; the generated values win |

`deploy.sh` installs one app on a fresh server, and refuses to run where it already installed another: a second app would replace the first's Caddy site, port, and possibly its app user and database. It is install-only, and refuses to run once the app's service has been started: an install clones the app fresh, and with SQLite the database lives inside the checkout at `instance/stk.db`. An install that fails before starting it can be run again; after that, fix `.env` and restart the service. It clones over plain HTTPS, so it deploys public repositories; deploy a private one with the manual setup below. It ends by checking that the app answers `/health` and that neither service has restarted, and prints the service log when one has.

Commit the app's `uv.lock`: the install syncs from it. Update a deployed app as the app user, in the app directory:

```bash
git pull &&
  uv sync --frozen --no-dev &&
  uv run --no-sync stk db upgrade &&
  sudo systemctl restart <domain>.service &&
  sudo systemctl restart <domain>-worker.service
```

On a PostgreSQL install, sync with `uv sync --frozen --no-dev --extra full`: without the extra, uv removes the database driver. Run `protect-mfa` as above. The app user's sudoers entry allows managing only its own two services, one per command.

Check a deploy with `curl -sI https://<domain>/` (expect 200 or a redirect to login), and `systemctl is-active <domain>.service` and `systemctl is-active <domain>-worker.service` one at a time: given both, it succeeds when either is active. Then sign in with the saved credentials, create a record, restart the service, and confirm the record is still there.

## Docker Compose

In the app directory, using the `Dockerfile` and `docker-compose.yml` that `stk init` wrote:

```bash
docker compose up --build
```

The stack runs Redis, PostgreSQL 15 with JIT off, the app, a worker for durable jobs, and Nginx. The app container runs `stk db upgrade` before starting uvicorn, the worker starts once the app is healthy, and Compose sets `STK_ENV=production`, `QUART_DEBUG=0`, `SESSION_COOKIE_SECURE=True`, the database and Redis URLs, and the public URL and WebAuthn values from `STK_HOST`. Compose refuses to start until `.env` provides:

```bash
DB_ADMIN_PASSWORD=...     # PostgreSQL superuser
DB_PASSWORD=...           # app database role
REDIS_PASSWORD=...
STK_HOST=app.example.com
TLS_CERTIFICATE=/absolute/path/fullchain.pem
TLS_PRIVATE_KEY=/absolute/path/key.pem
```

Postgres JIT compiles every query the planner costs above `jit_above_cost`, and a listing with correlated subqueries can spend seconds compiling a query that runs in 60 ms. It is on by default in most Postgres builds and absent from some local ones, so tests never show it. Compose starts Postgres with `jit=off`. On a database you do not start yourself, turn it off for the app's connections. `server_settings` is asyncpg's argument and SQLite rejects it, so set it only when the configured URL is Postgres; a command run with a SQLite URL (a test that starts `stk` in a subprocess) then gets none:

```python
class Config(stk.Config):
    if (stk.Config.SQLALCHEMY_DATABASE_URI or "").startswith("postgresql+asyncpg"):
        SQLALCHEMY_ENGINE_OPTIONS = {
            "connect_args": {"server_settings": {"jit": "off"}}
        }
```

Passwords must be unique and URL-safe because they are embedded in connection URLs. `STK_HOST` is the bare DNS name; Compose derives `https://` URLs from it. The certificate paths must be absolute, valid for that host, and readable by the Nginx container user (`DOCKER_UID`, default 1000). Renew certificates and reload Nginx before they expire.

Only Nginx is published: port 80 redirects to HTTPS on 443. A new PostgreSQL volume gets a separate non-superuser `stk` role for the app, created by the app's `postgres/init-db.sh`. That role cannot create extensions, so add any your migrations need (PostGIS, pgvector) to that script, which runs as the superuser. Initialization scripts do not run on an existing volume, so review that role's privileges yourself.

## Manual setup

You need Python 3.11+, uv, and a TLS-terminating reverse proxy. PostgreSQL and Redis are optional.

```bash
git clone https://github.com/you/yourapp.git
cd yourapp
uv sync --frozen --no-dev     # add --extra full for PostgreSQL or Redis
# write .env from .env-sample, with the production requirements above
uv run stk db upgrade
uv run stk install
```

SQLite works with no configuration and lives in `instance/stk.db` beside the app package. For PostgreSQL, set `SQLALCHEMY_DATABASE_URI=postgresql+asyncpg://user:password@localhost/dbname`; the `postgresql://` scheme will not work. Check on the database you deploy: an app's CI with no `SQLALCHEMY_DATABASE_URI` runs every check and smoke on SQLite, so a Postgres-only query passes CI and fails in production. The generated `.github/workflows/checks.yml` carries a commented Postgres service to turn on. For Redis sessions, set `REDIS_URL`.

Run uvicorn under systemd, bound to localhost and trusting forwarded headers only from the local proxy. Its target is the `[tool.stk] app` value from the app's `pyproject.toml`:

```ini
[Unit]
Description=stk
After=network.target

[Service]
User=your_user
WorkingDirectory=/path/to/yourapp
EnvironmentFile=/path/to/yourapp/.env
ExecStart=/path/to/yourapp/.venv/bin/uvicorn yourapp.app:app --host 127.0.0.1 --port 5000 --ws-max-size 65536 --ws-max-queue 16 --proxy-headers --forwarded-allow-ips=127.0.0.1
Restart=always

[Install]
WantedBy=multi-user.target
```

Durable jobs need `stk worker` running beside it, as a second unit with the same `User`, `WorkingDirectory` and `EnvironmentFile`:

```ini
[Unit]
Description=stk worker
After=network.target

[Service]
User=your_user
WorkingDirectory=/path/to/yourapp
EnvironmentFile=/path/to/yourapp/.env
ExecStart=/path/to/yourapp/.venv/bin/stk worker
Restart=always

[Install]
WantedBy=multi-user.target
```

Restart both after each deploy. `stk doctor` warns when queued jobs are more than five minutes past due: the worker is stopped, or busy with a long job.

The proxy must pass `Host` and `X-Forwarded-Proto` and upgrade WebSocket connections. Let it pass `/static/` to the app too: the app serves the app's files before stk's and sets their cache headers by version, which a proxy reading one folder from disk cannot. With Nginx:

```nginx
location / {
    proxy_pass http://127.0.0.1:5000;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection $connection_upgrade;
}
```

`$connection_upgrade` needs the `map` block from the app's `nginx/stk.conf`. Use Certbot or your own certificates for TLS.

### Behind a CDN

With a CDN such as Cloudflare in front of the proxy, every request reaches the proxy from a CDN address. Unless the proxy takes the client IP from the CDN's header, the app sees a handful of CDN IPs, and the auth rate limiter throttles all users behind each one together. Trust only the CDN's published ranges (Cloudflare lists them at https://www.cloudflare.com/ips/), so a client connecting directly cannot set its own IP.

With Nginx, the real IP module replaces `$remote_addr`, so the `X-Forwarded-For $remote_addr` line above passes the client's address on. `nginx -V` must list `--with-http_realip_module`:

```nginx
set_real_ip_from 173.245.48.0/20;   # one line per CDN range
real_ip_header CF-Connecting-IP;
```

With Caddy, trust the ranges globally and send the parsed client IP upstream. Caddy otherwise appends the CDN's address to `X-Forwarded-For`, and uvicorn takes the rightmost address it does not trust:

```caddy
{
	servers {
		trusted_proxies static 173.245.48.0/20   # every CDN range
		client_ip_headers CF-Connecting-IP
	}
}

app.example.com {
	reverse_proxy 127.0.0.1:5000 {
		header_up X-Forwarded-For {client_ip}
	}
}
```

## Troubleshooting

Requests rejected or OAuth redirecting to the wrong host: `STK_PUBLIC_URL` must match the URL users visit.

Database connection errors: check credentials in `.env` and that the URI uses `postgresql+asyncpg://`.

App not starting: `sudo journalctl -u <service>`. Missing `SECRET_KEY`, `SECURITY_PASSWORD_SALT`, or in production a key in `STK_REQUIRED_IN_PRODUCTION` stops startup.

WebSockets not connecting: the proxy needs HTTP/1.1 with the `Upgrade` and `Connection` headers, and the browser origin must match the app's.
