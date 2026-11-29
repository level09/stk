"""`stk.testing` builds the app on a migrated database and signs a client in."""

import os
import subprocess
import sys
import unittest
from pathlib import Path

# A fresh interpreter: the example app's tables would join the metadata other
# tests in this process share.
SCRIPT = """
import asyncio, unittest
from datetime import datetime

import stk.extensions as ext
from minimal.app import extensions
from minimal.settings import Config
from stk.testing import migrated_app, signed_in_client
from stk.user.models import Role, User


class Case(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.app = self.enterContext(
            migrated_app("minimal.app", Config, extensions, APP_NAME="Probe")
        )

    async def test_signed_in_client_posts_with_csrf(self):
        self.assertEqual(self.app.config["APP_NAME"], "Probe")
        self.assertEqual(self.app.config["STK_ENV"], "testing")
        async with ext.async_session_factory() as session:
            role = Role(name="admin")
            session.add_all([
                User(email="a@example.com", password="x", active=True,
                     confirmed_at=datetime.now(), roles=[role]),
                User(email="nobody@example.com", password="x", active=True),
                User(email="off@example.com", password="x", active=False),
            ])
            await session.commit()

        client = await signed_in_client(self.app, "a@example.com")
        created = await client.post("/api/note/", json={"item": {"name": "x"}})
        self.assertEqual(created.status_code, 200, await created.get_data())

        bare = self.app.test_client()
        bare.cookie_jar = client.cookie_jar
        refused = await bare.post("/api/note/", json={"item": {"name": "y"}})
        self.assertIn(refused.status_code, (400, 403))

        nobody = await signed_in_client(self.app, "nobody@example.com")
        self.assertEqual((await nobody.get("/notes/")).status_code, 403)
        with self.assertRaises(AssertionError):
            await signed_in_client(self.app, "off@example.com")


class EngineOptions(unittest.TestCase):
    def test_kept_for_the_configured_database_dropped_for_the_fallback(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            own = type("Own", (Config,), {
                "SQLALCHEMY_DATABASE_URI": f"sqlite+aiosqlite:///{tmp}/own.db",
                "SQLALCHEMY_ENGINE_OPTIONS": {"pool_pre_ping": True},
            })
            with migrated_app("minimal.app", own, extensions) as app:
                options = app.config["SQLALCHEMY_ENGINE_OPTIONS"]
                self.assertEqual(options, {"pool_pre_ping": True})
        unset = type("Unset", (Config,), {
            "SQLALCHEMY_DATABASE_URI": None,
            "SQLALCHEMY_ENGINE_OPTIONS": {"connect_args": {"server_settings": {}}},
        })
        with migrated_app("minimal.app", unset, extensions) as app:
            self.assertEqual(app.config["SQLALCHEMY_ENGINE_OPTIONS"], {})


unittest.main(argv=["probe"])
"""


class TestingHelpersTest(unittest.TestCase):
    def test_migrated_app_and_signed_in_client(self):
        example = Path(__file__).resolve().parent.parent / "examples" / "minimal"
        result = subprocess.run(
            [sys.executable, "-c", SCRIPT],
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONPATH": str(example)},
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
