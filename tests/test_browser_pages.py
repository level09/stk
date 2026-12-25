"""stk pages in a real browser: the login form, and links between mountPage pages, which
replace the page and keep the layout.

`window.kept` is set once per check: it survives a swap and not a full page load.
"""

import importlib
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path

import uvicorn
from quart_security import hash_password
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

import stk
from stk.settings import Config
from stk.testing import migrated_app
from stk.user.models import Activity, Role, User

PAGE = """{% extends "layout.html" %}
{% block title %}NAME{% endblock %}
{% block content %}<page-view></page-view>{% endblock %}
{% block js %}<script type="module">
import page from "/static/demo/page.js";
mountPage(page, {{ {"name": name} | tojson }});
</script>{% endblock %}"""

FILES = {
    "__init__.py": """
from quart import Blueprint, flash, redirect, render_template

bp = Blueprint("demo", __name__)
hits = []


@bp.get("/p/<name>")
async def page(name):
    hits.append(name)
    return await render_template("demo/page.html", name=name + " ${1+1} {{1+1}}")


@bp.get("/old")
async def old():
    return await render_template("demo/old.html")


@bp.get("/broken")
async def broken():
    return await render_template("demo/broken.html", name="broken")


@bp.get("/other-shell")
async def other_shell():
    return await render_template("demo/other.html", name="other")


@bp.get("/moved")
async def moved():
    return redirect("/p/moved")


@bp.get("/flash")
async def flash_page():
    await flash("Saved it")
    return ""


def init_app(app):
    app.register_blueprint(bp)
""",
    "templates/demo/page.html": PAGE.replace("NAME", "{{ name.split()[0] }}"),
    "templates/demo/other.html": PAGE.replace("NAME", "other").replace(
        "{% block content %}",
        "{% block css %}<style>p{}</style>{% endblock %}{% block content %}",
    ),
    "templates/demo/broken.html": PAGE.replace("page.js", "missing.js"),
    "templates/demo/old.html": """{% extends "layout.html" %}
{% block content %}<h1>Old page</h1>{% endblock %}""",
    "static/demo/page.js": """export default {
  props: ["name"],
  template: `<div><h1>{{ name }}</h1><button @click="n++">n{{ n }}</button>
    <a v-for="to in links" :key="to" :href="to">{{ to }}</a></div>`,
  data() {
    return {n: 0, links: ["/p/a", "/p/b", "/old", "/broken", "/other-shell", "/moved", "/gone", "/p/b#x"]};
  },
};""",
}


class ServedApp(unittest.TestCase):
    def setUp(self):
        try:
            from playwright.sync_api import sync_playwright

            playwright = self.enterContext(sync_playwright())
            browser = playwright.chromium.launch()
        except Exception as exc:  # no Playwright or no browser installed
            self.skipTest(f"chromium unavailable: {exc}")
        self.addCleanup(browser.close)
        folder = self.enterContext(tempfile.TemporaryDirectory())
        for name, body in FILES.items():
            path = Path(folder, "swapdemo", name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
        sys.path.insert(0, folder)
        self.addCleanup(sys.path.remove, folder)
        self.addCleanup(sys.modules.pop, "swapdemo", None)
        self.demo = importlib.import_module("swapdemo")
        app = self.app = self.enterContext(
            migrated_app("swapdemo", Config, [self.demo])
        )
        server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="error"))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(setattr, server, "should_exit", True)
        while not server.started:
            self.assertTrue(thread.is_alive(), "the server did not start")
            time.sleep(0.02)
        port = server.servers[0].sockets[0].getsockname()[1]
        self.page = browser.new_page(base_url=f"http://127.0.0.1:{port}")

    def create_admin(self, email, password):
        # Playwright's sync API keeps a loop running in this thread: use a sync engine.
        url = make_url(self.app.config["SQLALCHEMY_DATABASE_URI"])
        engine = create_engine(url.set(drivername=url.get_backend_name()))
        self.addCleanup(engine.dispose)
        with Session(engine) as session:
            session.add(
                User(
                    email=email,
                    password=hash_password(password, app=self.app),
                    active=True,
                    confirmed_at=datetime.now(),
                    roles=[Role(name="admin")],
                )
            )
            session.commit()

    def sign_in(self, email, password):
        self.page.goto("/login")
        self.page.get_by_label("Email").fill(email)
        self.page.get_by_label("Password").fill(password)
        self.page.keyboard.press("Enter")
        self.page.wait_for_url(lambda url: "/login" not in url, timeout=5000)


class LoginFormTest(ServedApp):
    def test_enter_submits_the_form(self):
        self.page.goto("/login")
        self.page.get_by_label("Email").fill("nobody@example.com")
        self.page.get_by_label("Password").fill("not-the-password")
        self.page.keyboard.press("Enter")
        self.page.get_by_text("Invalid email or password").wait_for(timeout=5000)


class CloakTest(ServedApp):
    def test_login_stays_hidden_until_vue_renders(self):
        text = self.page.get_by_text("Log in to your account")
        self.page.route("**/vue.min.js*", lambda route: route.abort())
        self.page.goto("/login")
        self.assertFalse(text.is_visible())
        self.page.unroute("**/vue.min.js*")
        self.page.goto("/login")
        text.wait_for(timeout=5000)

    def test_every_layout_and_app_root_is_cloaked(self):
        templates = Path(stk.__file__).parent / "templates"
        for name in ("layout.html", "auth_layout.html", "login-layout.html"):
            with self.subTest(name):
                self.assertIn("[v-cloak] {", (templates / name).read_text())
        for path in templates.rglob("*.html"):
            if 'id="app"' in (text := path.read_text()):
                with self.subTest(path.name):
                    self.assertIn("v-cloak>", text)


class AddUserTest(ServedApp):
    def test_an_added_user_can_sign_in(self):
        password = "a-long-enough-password"
        self.create_admin("admin@example.com", password)
        self.sign_in("admin@example.com", password)
        self.page.goto("/users/")
        self.page.get_by_role("button", name="Add user").click()
        dialog = self.page.get_by_role("dialog")
        dialog.get_by_label("Email").fill("new@example.com")
        dialog.get_by_label("Password").fill(password)
        dialog.get_by_role("button", name="Save").click()
        self.page.get_by_text("User successfully created!").wait_for(timeout=5000)
        self.page.context.clear_cookies()
        self.sign_in("new@example.com", password)


class TableTest(ServedApp):
    def test_users_sort_and_search(self):
        password = "correct-horse-battery-staple"
        self.create_admin("mia@example.com", password)
        url = make_url(self.app.config["SQLALCHEMY_DATABASE_URI"])
        engine = create_engine(url.set(drivername=url.get_backend_name()))
        self.addCleanup(engine.dispose)
        with Session(engine) as session:
            for email in ("zoe@example.com", "ada@example.com"):
                session.add(User(email=email, password="unused"))
            session.commit()
        self.sign_in("mia@example.com", password)
        self.page.goto("/users/")
        first = self.page.locator("tbody tr").first
        name = self.page.locator("th", has_text="Name")
        for email in ("ada@example.com", "zoe@example.com"):
            name.click()
            first.get_by_text(email).wait_for(timeout=5000)
        self.page.get_by_label("Search").first.fill("MIA")
        first.get_by_text("mia@example.com").wait_for(timeout=5000)
        self.assertEqual(self.page.locator("tbody tr").count(), 1)


class ActivityLogTest(ServedApp):
    def test_rows_say_what_changed(self):
        password = "a-long-enough-password"
        note = {
            "id": 1,
            "name": "Draft",
            "done": False,
            "updated_at": "2026-01-01T10:00:00",
        }
        rows = [
            {"old": note, "new": note | {"name": "<b>${1+1}</b>", "updated_at": "x"}},
            {"old_ip": None, "new_ip": "10.0.0.1"},
            note | {"roles": [{"id": 1, "name": "admin"}]},
            ["a", "b"],
            None,
        ]
        self.create_admin("admin@example.com", password)
        url = make_url(self.app.config["SQLALCHEMY_DATABASE_URI"])
        engine = create_engine(url.set(drivername=url.get_backend_name()))
        self.addCleanup(engine.dispose)
        with Session(engine) as session:
            user = session.query(User).one()
            for number, data in enumerate(rows):
                session.add(
                    Activity(user_id=user.id, action=f"Act {number}", data=data)
                )
            session.commit()
        self.sign_in("admin@example.com", password)
        self.page.goto("/activities/")

        def row(number):
            return self.page.get_by_role("listitem").filter(has_text=f"Act {number}")

        for number, text in enumerate(
            [
                "Name: Draft → <b>${1+1}</b>",
                "New ip: 10.0.0.1",
                "Draft",
                "a, b",
            ]
        ):
            row(number).get_by_text(text, exact=True).wait_for(timeout=5000)
        self.assertEqual(self.page.get_by_text("Updated at").count(), 0)
        # Search reads what the feed shows, not the names of stored fields.
        search = self.page.get_by_label("Search people, actions, items").first
        search.fill("updated_at")
        self.page.get_by_text("Nothing matches your search").wait_for(timeout=5000)
        search.fill("act 1")
        row(1).wait_for(timeout=5000)
        row(2).wait_for(state="detached", timeout=5000)

    def test_every_page_starts_at_the_same_place_on_one_scale(self):
        password = "correct-horse-battery-staple"
        self.create_admin("admin@example.com", password)
        self.sign_in("admin@example.com", password)
        paths = "/dashboard/ /users/ /roles/ /activities/ /jobs/ /tf-setup /change /wan-register /nope".split()
        titles, heights = set(), set()
        for path in paths:
            self.page.goto(path)
            self.page.locator("h1").wait_for(timeout=5000)
            box = self.page.locator("h1").bounding_box()
            titles.add((box["x"], box["y"], box["height"]))
            heights |= set(
                self.page.locator(".stk-page .v-btn:visible").evaluate_all(
                    """buttons => buttons.filter(b => !b.closest('.v-btn-toggle'))
                        .map(b => b.getBoundingClientRect().height)"""
                )
            )
        self.assertEqual(len(titles), 1, titles)
        self.assertEqual(heights, {32})


class PageSwapTest(ServedApp):
    def setUp(self):
        super().setUp()
        self.page.goto("/p/a")
        self.heading("a ${1+1} {{1+1}}")
        self.page.evaluate("window.kept = true")

    def heading(self, text):
        self.page.get_by_role("heading", name=text, exact=True).wait_for(timeout=5000)

    def follow(self, link):
        self.page.get_by_role("link", name=link, exact=True).click()

    def kept(self):
        return self.page.evaluate("window.kept === true")

    def test_a_page_swaps_and_back_returns(self):
        self.page.get_by_role("button", name="n0").click()
        self.follow("/p/b")
        self.heading("b ${1+1} {{1+1}}")
        self.assertTrue(self.kept())
        self.assertEqual(self.page.title(), "b")
        self.assertTrue(self.page.url.endswith("/p/b"))
        # A new page, not the last one with other props.
        self.page.get_by_role("button", name="n0").wait_for(timeout=5000)
        self.page.go_back()
        self.heading("a ${1+1} {{1+1}}")
        self.assertTrue(self.kept())
        self.assertEqual(self.page.title(), "a")

    def test_hover_fetches_once_for_the_click(self):
        self.page.get_by_role("link", name="/p/b", exact=True).hover()
        self.page.wait_for_timeout(300)
        self.assertEqual(self.demo.hits.count("b"), 1)
        self.follow("/p/b")
        self.heading("b ${1+1} {{1+1}}")
        self.assertEqual(self.demo.hits.count("b"), 1)

    def test_anything_else_is_a_full_load(self):
        for link, heading in {
            "/old": "Old page",
            "/other-shell": "other",
            "/moved": "moved ${1+1} {{1+1}}",
        }.items():
            with self.subTest(link):
                self.page.goto("/p/a")
                self.page.evaluate("window.kept = true")
                self.follow(link)
                self.heading(heading)
                self.assertFalse(self.kept())
        for link in ("/gone", "/broken"):
            with self.subTest(link):
                self.page.goto("/p/a")
                self.page.evaluate("window.kept = true")
                self.follow(link)
                self.page.wait_for_function("window.kept !== true", timeout=5000)
                self.assertTrue(self.page.url.endswith(link))

    def test_a_flash_message_waits_for_the_next_full_load(self):
        self.page.evaluate("fetch('/flash')")
        self.page.wait_for_timeout(200)
        self.follow("/p/b")
        self.heading("b ${1+1} {{1+1}}")
        self.assertTrue(self.kept())
        self.page.reload()
        self.page.get_by_text("Saved it").wait_for(timeout=5000)


if __name__ == "__main__":
    unittest.main()
