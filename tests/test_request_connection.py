"""A signed-in request holds no pooled connection until its handler queries.

The pool has one connection, so a handler that opens a second session while the
request still holds one times out on the first request, with no load needed.
"""

import tempfile
import unittest

from quart import g
from quart_security import current_user
from sqlalchemy import select

import stk.extensions as ext
import stk.mcp
from stk.app import Stk
from stk.mcp.models import McpToken
from stk.notification import notify
from stk.settings import TestingConfig
from stk.tasks import JOBS, enqueue
from stk.testing import signed_in_client
from stk.user.models import Base, Role, User
from stk.utils.ratelimit import consume_limit


async def limit():
    return await consume_limit(ext.async_session_factory, "key", 100, 60)


class RequestConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)

        class Config(TestingConfig):
            SECRET_KEY = "test-secret"
            SECURITY_PASSWORD_SALT = "test-salt"
            STK_ENABLE_AGENT_LOGIN = True
            QUART_RATE_LIMITER_ENABLED = True
            SQLALCHEMY_DATABASE_URI = f"sqlite+aiosqlite:///{folder.name}/test.db"
            SQLALCHEMY_ENGINE_OPTIONS = {
                "pool_size": 1,
                "max_overflow": 0,
                "pool_timeout": 1,
            }

        self.app = Stk(__name__, config=Config, extensions=[stk.mcp])
        self.addAsyncCleanup(ext.engine.dispose)
        async with ext.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with ext.async_session_factory() as db:
            user = User(email="a@example.com", password="x", active=True)
            user.roles.append(Role(name="admin"))
            db.add(user)
            await db.flush()
            token, self.secret = McpToken.issue(user, "test", ["admin"])
            db.add(token)
            await db.commit()

    async def call(self, handler):
        self.app.add_url_rule("/probe", "probe", handler)
        client = await signed_in_client(self.app, "a@example.com")
        return await client.get("/probe")

    async def test_handler_may_rate_limit(self):
        async def handler():
            return {"allowed": await limit()}

        response = await self.call(handler)
        self.assertEqual(response.status_code, 200)

    async def test_handler_may_open_its_own_session(self):
        async def handler():
            async with ext.async_session_factory() as db:
                return {"id": await db.scalar(select(User.id))}

        response = await self.call(handler)
        self.assertEqual(response.status_code, 200)

    async def test_handler_may_notify_and_enqueue(self):
        async def probe_job(session):
            pass

        JOBS["probe_job"] = probe_job
        self.addCleanup(JOBS.pop, "probe_job")

        async def handler():
            await notify(current_user.id, "Hello")
            await enqueue("probe_job")
            return "ok"

        response = await self.call(handler)
        self.assertEqual(response.status_code, 200)

    async def test_commit_after_a_query_gives_the_connection_back(self):
        async def handler():
            await g.db_session.scalar(select(User.id))
            await g.db_session.commit()
            await limit()
            # The user and its roles were loaded before both commits.
            return {"admin": current_user.has_role("admin")}

        response = await self.call(handler)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(await response.get_json(), {"admin": True})

    async def test_stk_own_limited_endpoints(self):
        client = await signed_in_client(self.app, "a@example.com")
        # Signed in, so the page redirects; the limiter ran first either way.
        self.assertEqual((await client.get("/login")).status_code, 302)
        response = await self.app.test_client().post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            headers={"Authorization": f"Bearer {self.secret}"},
        )
        self.assertEqual(response.status_code, 200)


if __name__ == "__main__":
    unittest.main()
