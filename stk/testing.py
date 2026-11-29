"""Test helpers: an app on its own migrated database, and a signed-in client."""

from __future__ import annotations

import secrets
from contextlib import contextmanager

from quart.testing import QuartClient

from stk.agent_login import create_agent_login_token
from stk.migrations import migrated_database_url
from stk.settings import TestingConfig


@contextmanager
def migrated_app(import_name, config, extensions=(), **settings):
    """Yield the app built over a throwaway database with its migrations applied.

    `config` is the app's own config class, so the database is its configured
    engine, with its engine options; `TestingConfig` pins go over the rest,
    agent login is on for `signed_in_client`, and `settings` go over those. Use
    it in `setUp` with `self.enterContext(...)`.
    """
    from stk.app import Stk

    # Unset means the app's instance SQLite file, so a throwaway SQLite one,
    # where the app's engine options (asyncpg arguments) do not apply.
    configured = config.SQLALCHEMY_DATABASE_URI
    options = getattr(config, "SQLALCHEMY_ENGINE_OPTIONS", {}) if configured else {}
    with migrated_database_url(
        import_name.split(".")[0], configured or "sqlite+aiosqlite://"
    ) as url:
        test_config = type(
            "TestConfig",
            (TestingConfig, config),
            {
                "SQLALCHEMY_DATABASE_URI": url,
                "SQLALCHEMY_ENGINE_OPTIONS": options,
                "STK_ENABLE_AGENT_LOGIN": True,
                **settings,
            },
        )
        yield Stk(import_name, config=test_config, extensions=extensions)


class SignedInClient(QuartClient):
    """A test client that sends its session's CSRF token on every request."""

    csrf_token = None

    async def open(self, path, *, headers=None, **kwargs):
        if self.csrf_token is not None:
            headers = {"X-CSRFToken": self.csrf_token, **dict(headers or {})}
        return await super().open(path, headers=headers, **kwargs)


async def signed_in_client(app, email):
    """A client signed in as `email` through agent login, CSRF header set.

    The user must exist, be active, and have an `@example.com` email. No page is
    loaded, so a user without any role signs in too.
    """
    async with app.app_context():
        token = create_agent_login_token(email, "/")
    client = SignedInClient(app)
    response = await client.get("/_test/login", query_string={"token": token})
    if response.status_code != 302:
        raise AssertionError(
            f"agent login as {email} returned {response.status_code}: is the user"
            " active, and is STK_ENABLE_AGENT_LOGIN on?"
        )
    # The token a page's csrf-token meta would carry (quart-security's key).
    async with client.session_transaction() as session:
        client.csrf_token = session.setdefault("_csrf_token", secrets.token_urlsafe(32))
    return client
