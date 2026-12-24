"""What the request guard lets through under /api/, once CSRF has passed."""

import contextlib
import io
import tempfile
import unittest

from quart import Blueprint, request
from quart.datastructures import FileStorage

import stk.extensions as ext
from stk import checks
from stk.app import Stk
from stk.security import csrf_exempt
from stk.settings import TestingConfig
from stk.testing import signed_in_client
from stk.user.models import Base, Role, User


class ApiGuardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)

        class Config(TestingConfig):
            SECRET_KEY = "test-secret"
            SECURITY_PASSWORD_SALT = "test-salt"
            STK_ENABLE_AGENT_LOGIN = True
            SQLALCHEMY_DATABASE_URI = f"sqlite+aiosqlite:///{folder.name}/test.db"

        self.app = Stk(__name__, config=Config)
        self.addAsyncCleanup(ext.engine.dispose)
        bp = Blueprint("probe", __name__)
        self.ran = []

        @bp.post("/api/action")
        async def action():
            self.ran.append("action")
            return "ok"

        @bp.post("/api/upload")
        async def upload():
            return (await request.files)["file"].read()

        @bp.post("/api/json")
        async def reads_json():
            item = (await request.json).get("item", {})
            self.ran.append("json")
            return item

        @bp.post("/api/hook")
        @csrf_exempt
        async def hook():
            return "ok"

        self.app.register_blueprint(bp)
        async with ext.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with ext.async_session_factory() as db:
            user = User(email="a@example.com", password="x", active=True)
            user.roles.append(Role(name="admin"))
            db.add(user)
            await db.commit()
        self.client = await signed_in_client(self.app, "a@example.com")
        # The same session, sending only the headers a test gives it.
        self.bare = self.app.test_client()
        self.bare.cookie_jar = self.client.cookie_jar

    def file(self):
        return {"file": FileStorage(io.BytesIO(b"bytes"), filename="a.bin")}

    async def status(self, client, path, **kwargs):
        return (await client.post(path, **kwargs)).status_code

    async def test_both_csrf_header_spellings(self):
        token = self.client.csrf_token
        for name in ("X-CSRFToken", "X-CSRF-Token"):
            with self.subTest(name):
                good, bad = {name: token}, {name: "wrong"}
                self.assertEqual(
                    await self.status(self.bare, "/api/json", json={}, headers=good),
                    200,
                )
                self.assertEqual(
                    await self.status(self.bare, "/api/json", json={}, headers=bad),
                    400,
                )

    async def test_bodiless_and_multipart_pass_with_a_token(self):
        self.assertEqual(await self.status(self.client, "/api/action"), 200)
        response = await self.client.post("/api/upload", files=self.file())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(await response.get_data(), b"bytes")
        self.assertEqual(await self.status(self.bare, "/api/hook"), 200)

    async def test_bodiless_and_multipart_still_need_a_token(self):
        self.assertEqual(await self.status(self.bare, "/api/action"), 400)
        self.assertEqual(
            await self.status(self.bare, "/api/upload", files=self.file()), 400
        )
        self.assertEqual(self.ran, [])

    async def test_other_bodies_are_still_refused(self):
        csrf = {"csrf_token": self.client.csrf_token}
        for kwargs in (
            {"json": [1]},
            {"data": "null", "headers": {"Content-Type": "text/plain"}},
            {"json": {"item": 1}},
            {"form": {"a": "b"}},
            {"form": csrf},
            {"data": "{", "headers": {"Content-Type": "application/json"}},
        ):
            with self.subTest(kwargs):
                self.assertEqual(
                    await self.status(self.client, "/api/action", **kwargs), 400
                )
        # The token in the form, so the guard has already consumed the body.
        self.assertEqual(await self.status(self.bare, "/api/action", form=csrf), 400)
        self.assertEqual(self.ran, [])

    async def test_a_handler_reading_json_answers_400_without_it(self):
        for kwargs in (
            {},
            {"files": self.file()},
            {"headers": {"Content-Type": "application/json"}},
        ):
            with self.subTest(kwargs):
                response = await self.client.post("/api/json", **kwargs)
                self.assertEqual(response.status_code, 400)
        self.assertEqual(self.ran, [])

    async def test_signed_out_is_401_under_api_and_a_redirect_for_pages(self):
        visitor = self.app.test_client()
        for accept in ({}, {"Accept": "*/*"}, {"Accept": "application/json"}):
            response = await visitor.get("/api/users", headers=accept)
            self.assertEqual(response.status_code, 401)
            self.assertIn("message", await response.get_json())
        page = await visitor.get("/dashboard/")
        self.assertEqual(page.status_code, 302)
        # A download link opened after the session expired.
        link = await visitor.get("/api/users", headers={"Accept": "text/html,*/*"})
        self.assertEqual(link.headers["Location"], "/login?next=/api/users")

    async def test_verify_checks_pass_with_a_public_host(self):
        self.app.config["STK_PUBLIC_URL"] = "https://app.example.com"
        for check in (
            checks.check_http_index,
            checks.check_auth_redirect,
            checks.check_api_requires_auth,
            checks.check_route_auth_is_honest,
        ):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                passed = await check(self.app)
            self.assertTrue(passed, output.getvalue())


if __name__ == "__main__":
    unittest.main()
