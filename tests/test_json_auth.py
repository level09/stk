"""JSON sign-in keeps the lockout, second factor, limits and session rotation."""

import asyncio
import tempfile
import unittest
from datetime import datetime

import pyotp
from quart_security import hash_password
from sqlalchemy import select

import stk.extensions as ext
import stk.json_auth
from stk.app import Stk
from stk.settings import TestingConfig
from stk.user.models import Base, Session, User

SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
PASSWORD = "correct horse battery"


class JsonAuthTests(unittest.IsolatedAsyncioTestCase):
    async def build(self, **settings):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config = type(
            "Config",
            (TestingConfig,),
            {
                "SECRET_KEY": "test-secret",
                "SECURITY_PASSWORD_SALT": "test-salt",
                "SQLALCHEMY_DATABASE_URI": f"sqlite+aiosqlite:///{folder.name}/t.db",
                **settings,
            },
        )
        self.app = Stk(__name__, config=config, extensions=[stk.json_auth])
        self.addAsyncCleanup(ext.engine.dispose)
        async with ext.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with ext.async_session_factory() as db:
            for name in ("plain", "guarded"):
                user = User(email=f"{name}@example.com", active=True)
                user.password = hash_password(PASSWORD, app=self.app)
                user.confirmed_at = datetime.now()
                if name == "guarded":
                    user.tf_primary_method = "authenticator"
                    user.tf_totp_secret = SECRET
                db.add(user)
            await db.commit()

    async def visitor(self):
        client = self.app.test_client()
        body = await (await client.get("/api/auth/csrf")).get_json()
        client.token = body["csrf_token"]
        return client

    async def post(self, client, path, **body):
        response = await client.post(
            f"/api/auth/{path}", json=body, headers={"X-CSRF-Token": client.token}
        )
        return response.status_code, await response.get_json()

    async def login(self, client, email="plain@example.com", password=PASSWORD):
        return await self.post(client, "login", email=email, password=password)

    async def me(self, client):
        return (await client.get("/api/auth/me")).status_code

    async def test_login_me_logout(self):
        await self.build()
        client = await self.visitor()
        self.assertEqual(await self.me(client), 401)
        old = client.token
        status, body = await self.login(client)
        self.assertEqual((status, body["status"]), (200, "signed_in"))
        self.assertEqual(body["user"]["email"], "plain@example.com")
        self.assertNotIn("password", body["user"])
        self.assertEqual(await self.me(client), 200)

        # The session was replaced: only the token the login returned works.
        self.assertNotEqual(body["csrf_token"], old)
        self.assertEqual((await self.post(client, "logout"))[0], 400)
        client.token = body["csrf_token"]
        response = await client.post(
            "/api/auth/logout", headers={"X-CSRF-Token": client.token}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(await self.me(client), 401)
        async with ext.async_session_factory() as db:
            rows = (await db.scalars(select(Session))).all()
        self.assertEqual([row.is_active for row in rows], [False])

    async def test_csrf_is_required(self):
        await self.build()
        client = await self.visitor()
        client.token = "wrong"
        self.assertEqual((await self.login(client))[0], 400)

    async def test_bad_input_is_400(self):
        await self.build()
        client = await self.visitor()
        for body in ({}, {"email": 1, "password": "x"}, {"email": "a"}):
            with self.subTest(body):
                self.assertEqual((await self.post(client, "login", **body))[0], 400)
        self.assertEqual((await self.login(client, password="x" * 1025))[0], 400)

    async def test_lockout_answers_like_a_wrong_password(self):
        await self.build()
        client = await self.visitor()
        wrong = await self.login(client, password="wrong")
        self.assertEqual(wrong[0], 401)
        self.assertEqual(await self.login(client, "nobody@example.com"), wrong)
        for _ in range(4):
            await self.login(client, password="wrong")
        # Failures are counted after the response, so timing tells nothing.
        while self.app.background_tasks:
            await asyncio.gather(*list(self.app.background_tasks))
        self.assertEqual(await self.login(client), wrong)

    async def test_password_alone_does_not_pass_the_second_factor(self):
        await self.build()
        client = await self.visitor()
        code = pyotp.TOTP(SECRET).now()
        status, body = await self.post(client, "second-factor", code=code)
        self.assertEqual((status, body["status"]), (401, "expired"))

        status, body = await self.login(client, "guarded@example.com")
        self.assertEqual((status, body), (200, {"status": "second_factor"}))
        self.assertEqual(await self.me(client), 401)
        status, body = await self.post(client, "second-factor", code="000000")
        self.assertEqual((status, body["status"]), (401, "invalid"))
        self.assertEqual(await self.me(client), 401)

        status, body = await self.post(client, "second-factor", code=code)
        self.assertEqual((status, body["status"]), (200, "signed_in"))
        self.assertEqual(await self.me(client), 200)

    async def test_signup(self):
        await self.build(SECURITY_REGISTERABLE=True, SECURITY_CONFIRMABLE=False)
        client = await self.visitor()
        new = {"email": "new@example.com", "password": PASSWORD}
        weak = await self.post(client, "signup", **{**new, "password": "short"})
        self.assertEqual(weak[0], 400)
        first = await self.post(client, "signup", **new, name="New")
        self.assertEqual(first[0], 200)
        again = await self.post(
            client, "signup", **{**new, "password": "another long password"}
        )
        self.assertEqual(again, first)
        self.assertEqual((await self.login(client, new["email"]))[0], 200)

    async def test_signup_is_off_by_default(self):
        await self.build()
        client = await self.visitor()
        body = {"email": "new@example.com", "password": PASSWORD}
        self.assertEqual((await self.post(client, "signup", **body))[0], 404)

    async def test_attempts_share_the_sign_in_limit(self):
        await self.build(QUART_RATE_LIMITER_ENABLED=True, STK_AUTH_ATTEMPT_LIMIT=2)
        client = await self.visitor()
        statuses = [
            (await self.login(client, "nobody@example.com"))[0] for _ in range(3)
        ]
        self.assertEqual(statuses, [401, 401, 429])
        # Reading the session is not an attempt.
        self.assertEqual(await self.me(client), 401)

    async def test_prefix(self):
        await self.build(STK_JSON_AUTH_PREFIX="/api")
        client = self.app.test_client()
        self.assertEqual((await client.get("/api/csrf")).status_code, 200)


if __name__ == "__main__":
    unittest.main()
