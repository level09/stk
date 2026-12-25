---
title: "Quick Start"
description: "Get up and running with stk"
sidebar:
  label: "Quick Start"
---

## Prerequisites

- Python 3.11+
- [uv](https://docs.astral.sh/uv/) (fast Python package manager)

Optional: Redis (session store) and PostgreSQL (SQLite works by default). Both drivers come with `uv sync --extra full`.

## Start an app

stk is a package; your app is a separate, thin package that composes it. `stk init` writes one, with a `.env` of fresh secrets:

```bash
uvx --from stkit stk init myapp
cd myapp
uv run stk db upgrade     # stk's migrations, then the app's
uv run stk install        # Create admin user
uv run stk run            # Start server (--port 5001 if macOS holds 5000)
```

Visit `http://localhost:5000` to see your application: sign-in, two-factor, passkeys, user and role admin, and a dashboard, before you write a line.

With `STK_ENV=development` (the generated `.env` sets it) an edited template shows on the next page load, and `stk run` restarts on Python changes. `--no-reload` turns the restart off.

stk is published on PyPI as `stkit`; you still `import stk` and run `stk`. The app depends on `stkit>=17,<18`. `stk init --source <path>` installs stk from a local checkout or wheel instead, for working on stk itself.

To drop the `uv run` prefix, activate the venv once per shell with `source .venv/bin/activate`, then run `stk run`, `stk shell`, `stk verify`. `uv run stk --help` lists every command, grouped by purpose. Every command finds the app from `[tool.stk] app` in the nearest `pyproject.toml` (override with `STK_APP=package.app:app`).

Anything unclear about the state of your app? One command answers it:

```bash
uv run stk doctor       # env file, app, secrets, database, migrations, admin, public url, assets, browser
```

`stk smoke` needs a browser for Playwright. If doctor flags it, run `uv run playwright install chromium`.

Try the [repair log walkthrough](/build-loop/#build-a-repair-log) to build a searchable page, send a private receipt and test both features. See [Architecture](/architecture) for how the app fits together.

## Match the docs to your app

Run `uv run stk --version` in your app directory. On any guide, open **Release versions** and choose the matching tag to read that page on GitHub. The website tracks the current source, so it can include changes since your release.

From stk 17.21, the installed package includes the guides. Read them offline from a synced app environment.

```bash
uv run stk docs
uv run stk docs authentication
```

## Docker Setup

`stk init` also writes the production stack, `Dockerfile` and `docker-compose.yml` with Redis, PostgreSQL, and Nginx:

```bash
docker compose up --build
```

The stack refuses to start until `.env` sets the database and Redis passwords, `STK_HOST`, `TLS_CERTIFICATE`, and `TLS_PRIVATE_KEY` (see the Docker block in the app's `.env-sample` and [Deployment](/deployment)).

## Environment Configuration

`stk init` copies `.env-sample` to `.env` and fills in `SECRET_KEY` and `SECURITY_PASSWORD_SALT`. Key variables:

```bash
SECRET_KEY=your_secret_key
SECURITY_PASSWORD_SALT=your_salt
QUART_DEBUG=1                    # 0 in production
STK_ENV=development              # defaults to production when unset
SECURITY_REGISTERABLE=False      # public password registration is off by default

# PostgreSQL (optional, SQLite at instance/stk.db by default)
# SQLALCHEMY_DATABASE_URI=postgresql+asyncpg://user:pass@localhost/dbname

# Redis session store (optional, needs: uv sync --extra full)
# REDIS_URL=redis://localhost:6379/1
```

### Secrets

Set a secret with a command instead of opening `.env`, so its value stays out of an agent's chat and your shell history:

```bash
uv run stk secret set STRIPE_KEY               # hidden prompt, in your own terminal
! pbpaste | uv run stk secret set STRIPE_KEY   # from the clipboard, inside Claude Code on macOS
uv run stk secret set TLS_KEY < key.pem        # a value of several lines
uv run stk secret list                         # names and their state, never a value
```

Restart the app to load a new value. Without a terminal or piped input, `set` prints the command to run, so an agent that needs a key can hand you that line. A variable already set in the process's environment wins over `.env`, and `set` warns when that happens.

`list` shows `missing` for an empty name, `sample value` for one still equal to `.env-sample`, and `commented out` for one that only appears there as a comment. An agent can run it to see what the app still needs.

This keeps secrets out of the chat. It does not keep them from an agent that can run commands as you: `.env` is a plain file it could read. Give development its own keys, never production ones.

Settings the app adds go on its own `Config`, a subclass of `stk.Config` in `myapp/settings.py`. See [Configuration](/configuration).

## Working on stk itself

Clone the repository and run `./setup.sh`: it installs the dev dependencies and writes a `.env`. Inside the repository, every command runs the bundled example app in `examples/minimal`, named by `[tool.stk]` in stk's own `pyproject.toml`.

## Next Steps

- [Build Loop](/build-loop): doctor, scaffold, watch, smoke
- [Shell](/shell): async REPL with your models loaded
- [Architecture](/architecture): the app package, extensions, and blueprints
- [Models and Migrations](/models): async SQLAlchemy and Alembic
- [Frontend](/frontend): Vue and Vuetify with no build step
- [Authentication](/authentication): user management and OAuth setup
- [Deployment](/deployment): production deployment
