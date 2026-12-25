import pathlib
import tempfile
import unittest

import jinja2

from stk.app import Stk
from stk.identity import mark
from stk.settings import TestingConfig


class AcmeConfig(TestingConfig):
    APP_NAME = "Acme"
    APP_DESCRIPTION = "Invoices that send themselves."


class BrandingTests(unittest.IsolatedAsyncioTestCase):
    async def test_login_uses_app_name(self):
        app = Stk(__name__, config=AcmeConfig)
        response = await app.test_client().get("/login")
        html = await response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Acme", html)
        self.assertNotIn("Project stk", html)
        self.assertNotIn("New to stk", html)
        self.assertIn(
            '<meta name="description" content="Invoices that send themselves.">', html
        )
        self.assertNotIn("framework for the next decade", html)
        self.assertIn('rel="icon"', html)  # from stk's _head.html

    async def page(self, path, folder=None, **settings):
        config = type("C", (TestingConfig,), {"APP_NAME": "Acme", **settings})
        app = Stk(__name__, config=config)
        if folder:
            app.static_folders.insert(0, folder)
        response = await app.test_client().get(path)
        self.assertEqual(response.status_code, 200)
        return await response.get_data(as_text=True)

    async def test_a_new_app_shows_nothing_of_stk(self):
        for path in ("/", "/login"):
            html = await self.page(path)
            with self.subTest(path):
                self.assertIn(">Acme</span>", html)
                self.assertIn(mark("Acme"), html)
                self.assertIn("data:image/svg+xml,%3Csvg", html)
                for trace in ("stk.svg", "auth-bg", "Swift.", "googleapis", "stkit"):
                    self.assertNotIn(trace, html)

    async def test_a_logo_of_its_own_ends_the_drawn_mark(self):
        with tempfile.TemporaryDirectory() as folder:
            pathlib.Path(folder, "_brand.html").write_text("<b>logo</b>")
            app = Stk(__name__, config=AcmeConfig)
            app.jinja_env.loader = jinja2.ChoiceLoader(
                [jinja2.FileSystemLoader(folder), app.jinja_env.loader]
            )
            for path in ("/", "/login"):
                response = await app.test_client().get(path)
                html = await response.get_data(as_text=True)
                with self.subTest(path):
                    self.assertIn("<b>logo</b>", html)
                    self.assertIn("%3EA%3C/text", html)  # the letter icon
                    for trace in ("#58e08a", 'class="stk-ink"', 'class="auth-panel'):
                        self.assertNotIn(trace, html)

    def test_a_mark_depends_on_the_name_only(self):
        self.assertEqual(mark("Acme"), mark(" acme "))
        self.assertEqual(len({mark(f"App {n}") for n in range(20)}), 20)

    async def test_the_tagline_fills_the_panel(self):
        html = await self.page("/login", APP_TAGLINE="Paid on time.")
        self.assertIn('class="auth-panel', html)
        self.assertIn("Paid on time.", html)

    async def test_an_apps_own_icon_and_photo_still_show(self):
        with tempfile.TemporaryDirectory() as folder:
            image = pathlib.Path(folder, "img")
            image.mkdir()
            (image / "favicon.ico").write_bytes(b"x")
            (image / "auth-bg.webp").write_bytes(b"x")
            html = await self.page("/login", folder)
        self.assertIn("/static/img/favicon.ico?v=", html)
        self.assertIn("/static/img/auth-bg.webp?v=", html)

    async def test_a_name_with_markup_is_escaped(self):
        html = await self.page("/login", APP_NAME="<b>Acme")
        self.assertNotIn("<b>Acme", html)
