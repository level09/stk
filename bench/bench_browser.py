"""Hidden checks in a real browser: the app served the way `stk smoke` serves it.

A throwaway migrated database with an admin, `stk run` on a free port, and
Chromium pages signed in through agent login. Data goes in through the API the
ticket names, since the agent chose the tables. Copied into the app's tests/
after the agent finishes, never before.
"""

import subprocess
import sys
import unittest

from itsdangerous import URLSafeTimedSerializer
from playwright.sync_api import sync_playwright

from stk.agent_login import TOKEN_SALT
from stk.cli.smoke import (
    SMOKE_EMAIL,
    SMOKE_PASSWORD,
    _free_localhost_port,
    _run_smoke_setup,
    _smoke_env,
    _start_smoke_server,
    _stop_smoke_server,
    _wait_for_smoke_server,
)
from stk.migrations import throwaway_database_url

SECOND_ADMIN = "second-admin@example.com"


class BrowserCase(unittest.TestCase):
    def setUp(self):
        from shop.app import app

        self.app = app
        database = self.enterContext(
            throwaway_database_url(self.app.config["SQLALCHEMY_DATABASE_URI"])
        )
        env = _smoke_env(database)
        _run_smoke_setup(env, seed=None)
        for command in (
            ["create", "-e", SECOND_ADMIN, "-p", SMOKE_PASSWORD],
            ["add-role", "-e", SECOND_ADMIN, "-r", "admin"],
        ):
            subprocess.run(
                [sys.executable, "-m", "stk", *command],
                env=env,
                check=True,
                capture_output=True,
            )
        self.secret = env["SECRET_KEY"]
        self.base = f"http://127.0.0.1:{_free_localhost_port()}"
        server = _start_smoke_server(int(self.base.rsplit(":", 1)[1]), env)
        self.addCleanup(_stop_smoke_server, server)
        _wait_for_smoke_server(self.base, server)
        playwright = self.enterContext(sync_playwright())
        self.browser = playwright.chromium.launch()
        self.addCleanup(self.browser.close)
        self.errors = []

    def page(self, path="/dashboard/", email=SMOKE_EMAIL):
        """A new signed-in browser session (its own cookies) opened at `path`."""

        # The token stk's agent login reads, signed with the server's key.
        token = URLSafeTimedSerializer(self.secret).dumps(
            {"email": email, "next": path}, salt=TOKEN_SALT
        )
        page = self.browser.new_context().new_page()
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        page.goto(f"{self.base}/_test/login?token={token}")
        page.wait_for_load_state("networkidle")
        return page

    def api(self, page, method, path, item=None):
        csrf = page.locator('meta[name="csrf-token"]').get_attribute("content")
        response = page.request.fetch(
            self.base + path,
            method=method,
            headers={"X-CSRFToken": csrf},
            data={"item": item} if item is not None else None,
        )
        self.assertLess(response.status, 300, response.text())
        return response.json()

    def tearDown(self):
        self.assertEqual(self.errors, [], "uncaught errors in the page")
