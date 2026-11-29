"""Shared by the hidden checks: the app on a fresh migrated database, and users.

Copied into the app's tests/ after the agent finishes, never before.
"""

import unittest
from datetime import datetime

from shop.app import extensions
from shop.settings import Config

import stk.extensions as ext
from stk.testing import migrated_app, signed_in_client
from stk.user.models import Role, User


class Case(unittest.IsolatedAsyncioTestCase):
    settings = {}

    def setUp(self):
        unset = type("Bench", (Config,), {"SQLALCHEMY_DATABASE_URI": None})
        self.app = self.enterContext(
            migrated_app("shop.app", unset, extensions, **self.settings)
        )

    async def asyncSetUp(self):
        async with ext.async_session_factory() as session:
            admin = Role(name="admin")
            session.add_all(
                [
                    User(
                        email=email,
                        password="x",
                        active=True,
                        confirmed_at=datetime.now(),
                        roles=roles,
                    )
                    for email, roles in (
                        ("admin@example.com", [admin]),
                        ("ann@example.com", []),
                        ("bob@example.com", []),
                    )
                ]
            )
            await session.commit()

    async def client(self, email="admin@example.com"):
        return await signed_in_client(self.app, email)

    async def items(self, client, query=""):
        response = await client.get(f"/api/notes{query}")
        self.assertEqual(response.status_code, 200, await response.get_data())
        return (await response.get_json())["items"]

    async def create(self, client, **item):
        response = await client.post("/api/note/", json={"item": item})
        self.assertEqual(response.status_code, 200, await response.get_data())
