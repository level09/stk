---
name: stk-deploy
description: Deploy an stk app to production on a fresh VPS with HTTPS, systemd, and a hardened OS. Use when taking an stk app live, deploying to a server, or setting up production hosting for a domain.
argument-hint: "[domain]"
---

# Deploy stk App to Production

One-shot production install via `deploy.sh` (framework root). Installs Caddy
(auto-TLS, security headers, static caching), systemd services for the web
server and the durable-job worker, a non-root app
user, generated secrets, and hardens the box (SSH key-only, fail2ban, ufw).
SQLite by default, PostgreSQL+Redis optional.

## Prerequisites

1. Fresh Ubuntu/Debian VPS with root SSH access.
2. DNS A record for the domain pointing at the server (Caddy needs it for TLS).
3. App repo pushed to GitHub **and public**, or see the private-repo note below.

## Install (non-interactive)

Run from your machine against the server, or on the server as root:

```bash
wget -qO /tmp/deploy.sh https://raw.githubusercontent.com/level09/stkit/master/deploy.sh
sudo DOMAIN=example.com REPO=<github-user>/<repo> bash /tmp/deploy.sh
```

Every variable and what the script installs: https://docs.stkit.dev/deployment/.

Ends at a live `https://<domain>` with an admin login. Credentials are saved
on the server at `/home/<app-user>/.credentials`.

## Hard warnings

- **deploy.sh is install-only.** It refuses to run once the app's service
  has started, since an install re-clones the app and with SQLite the database is
  `instance/stk.db` inside it. Use the update flow below.
- **Public repos only**: the script clones over plain HTTPS. Deploy a private
  repo with the manual setup in the deployment docs.
- **App secrets**: an app that lists `STK_REQUIRED_IN_PRODUCTION` passes them
  in `ENV_FILE=/path/to/file`, written into the generated `.env`.

## Update flow (every deploy after the first)

Read the VPS update commands from `uv run stk docs deployment` in the app's
local checkout, at the commit being deployed: the server's installed docs are
the old version's until the update syncs. Run them as the app user in
`~/<domain>`. A PostgreSQL install syncs with `--extra full`, without which uv
removes the database driver.

## Verify

- `curl -I https://<domain>` returns 200/302 with the security headers.
- Log in as admin, create a throwaway record, restart the service, confirm it
  survives (proves the DB path).
- `systemctl is-active` is `active` for `<domain>.service` and for
  `<domain>-worker.service`, checked one at a time, and
  `uv run --no-sync stk doctor` shows no overdue jobs.
