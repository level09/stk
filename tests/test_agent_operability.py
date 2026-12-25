import importlib
import json
import os
import unittest
from datetime import datetime
from unittest.mock import patch

from quart import Blueprint
from quart_security import hash_password

import stk.extensions as ext
import stk.settings
from stk.agent_login import create_agent_login_token, read_agent_login_token
from stk.app import Stk
from stk.cli.reports import (
    _command_runner,
    _guards,
    build_context_report,
    build_project_report_html,
    build_routes_report,
    build_verify_report,
)
from stk.cli.smoke import build_smoke_report, smoke_exit_code
from stk.settings import TestingConfig
from stk.user.models import Role, User


class AgentOperabilityTests(unittest.TestCase):
    def test_routes_report_exposes_registered_routes(self):
        app = Stk(__name__, config=TestingConfig)

        routes = build_routes_report(app)
        by_rule = {route["rule"]: route for route in routes}

        self.assertEqual(by_rule["/"]["blueprint"], "public")
        self.assertIn("GET", by_rule["/"]["methods"])
        self.assertEqual(by_rule["/dashboard/"]["blueprint"], "portal")
        self.assertIn("auth", by_rule["/dashboard/"])
        self.assertIn("source", by_rule["/dashboard/"])
        self.assertTrue(by_rule["/users/"]["auth"]["required"])
        self.assertEqual(by_rule["/users/"]["auth"]["source"], "blueprint")
        # Decorated directly by quart-security, not by any stk blueprint.
        self.assertTrue(by_rule["/change"]["auth"]["required"])
        self.assertEqual(by_rule["/change"]["auth"]["source"], "route")
        self.assertFalse(by_rule["/login"]["auth"]["required"])

    def test_a_hand_written_hook_is_reported_as_unknown_not_public(self):
        app = Stk(__name__, config=TestingConfig)
        bp = Blueprint("hooked", __name__)

        @bp.before_request
        async def signed_in():
            return "", 401

        @bp.get("/api/hooked")
        async def hooked():
            return ""

        app.register_blueprint(bp)
        [route] = [r for r in build_routes_report(app) if r["rule"] == "/api/hooked"]
        self.assertEqual(
            route["auth"],
            {"required": None, "source": "hook signed_in", "scheme": "unknown"},
        )

    def test_guard_detection_survives_quart_security(self):
        """If upstream renames its decorator internals, fail here, not silently."""
        from quart_security import auth_required, roles_required

        @auth_required("session")
        @roles_required("admin")
        async def guarded():
            return "ok"

        async def open_view():
            return "ok"

        self.assertEqual(_guards(guarded), ["auth_required", "roles_required"])
        self.assertEqual(_guards(open_view), [])

    def test_context_report_exposes_routes_and_models(self):
        report = build_context_report(Stk(__name__, config=TestingConfig))

        self.assertEqual(set(report), {"routes", "models"})
        self.assertIn("user", report["models"])
        user_columns = {c["name"]: c for c in report["models"]["user"]["columns"]}
        self.assertTrue(user_columns["id"]["primary_key"])
        self.assertIn("email", user_columns)

    def test_verify_report_records_command_results(self):
        calls = []

        def runner(command):
            calls.append(command)
            return 0, "ok", ""

        report = build_verify_report([("sample", ["sample", "check"])], runner=runner)

        self.assertEqual(calls, [["sample", "check"]])
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["checks"][0]["name"], "sample")
        self.assertEqual(report["checks"][0]["returncode"], 0)

    def test_verify_report_carries_each_check_result(self):
        results = [
            {"name": "App boots", "status": "passed", "detail": None},
            {"name": "Templates exist", "status": "failed", "detail": "missing x"},
        ]
        report = build_verify_report(
            [("checks", ["checks"])],
            runner=lambda command: (1, json.dumps(results), ""),
        )

        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["checks"][0]["results"], results)

    def test_a_skipped_check_leaves_verify_incomplete_not_passed(self):
        report = build_verify_report(
            [("ruff", ["ruff", "check", "."])],
            runner=lambda command: (None, "", "ruff not installed"),
        )

        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(report["checks"][0]["status"], "skipped")
        self.assertIn("uv sync --group dev", report["checks"][0]["remedy"])

    def test_command_runner_reports_missing_ruff_as_skipped(self):
        with patch("stk.cli.reports.subprocess.run") as run:
            run.side_effect = FileNotFoundError

            returncode, stdout, stderr = _command_runner(["ruff", "check", "."])

        self.assertIsNone(returncode)
        self.assertEqual(stdout, "")
        self.assertEqual(stderr, "ruff not installed")

    def test_project_report_html_includes_routes_and_verification_status(self):
        app = Stk(__name__, config=TestingConfig)
        routes = build_routes_report(app)
        verify_report = {"status": "passed", "checks": []}

        html = build_project_report_html(routes, verify_report)

        self.assertIn("STK Project Report", html)
        self.assertIn("/login", html)
        self.assertIn("/dashboard/", html)
        self.assertIn("passed", html)

    def test_agent_operability_commands_are_registered(self):
        from stk.cli.main import main

        self.assertIn("inspect", main.commands)
        self.assertIn("verify", main.commands)
        self.assertIn("smoke", main.commands)
        self.assertIn("report", main.commands)
        self.assertNotIn("explain", main.commands)

    def test_smoke_report_marks_only_behavioral_failures_as_failed(self):
        report = build_smoke_report(
            [
                {
                    "name": "login",
                    "path": "/login",
                    "status": 200,
                    "render": {"cloaked": 0, "chars": 120},
                    "console": [{"type": "warning", "text": "slow asset"}],
                    "failed_requests": [],
                },
                {
                    "name": "dashboard",
                    "path": "/dashboard/",
                    "status": 500,
                    "console": [{"type": "error", "text": "ReferenceError"}],
                    "failed_requests": [
                        {"url": "http://127.0.0.1/static/missing.js", "failure": "404"}
                    ],
                },
            ],
            dashboard_screenshot=".stk/smoke/dashboard.png",
        )

        self.assertEqual(report["status"], "failed")
        self.assertEqual(smoke_exit_code(report), 1)
        self.assertEqual(report["pages"][0]["status"], "passed")
        self.assertEqual(report["pages"][1]["status"], "failed")
        self.assertIn("HTTP 500", report["pages"][1]["problems"])
        self.assertIn("console error: ReferenceError", report["pages"][1]["problems"])
        self.assertIn(
            "request failed: http://127.0.0.1/static/missing.js 404",
            report["pages"][1]["problems"],
        )

    def test_smoke_report_fails_a_200_that_never_rendered(self):
        """A clean 200 proves nothing about what the page shows."""

        def problems(render):
            page = {"name": "p", "path": "/p", "status": 200, "render": render}
            report = build_smoke_report([page], ".stk/smoke/dashboard.png")
            self.assertEqual(report["status"], "failed")
            return report["pages"][0]["problems"]

        self.assertIn(
            "page never rendered: Vue did not mount, v-cloak still hides it",
            problems({"cloaked": 1, "chars": 0}),
        )
        self.assertIn(
            "page is blank: no visible text", problems({"cloaked": 0, "chars": 0})
        )
        self.assertIn("smoke could not tell whether the page rendered", problems(None))

    def test_smoke_report_fails_on_invisible_text(self):
        """Text the same colour as its background raises no console error."""
        report = build_smoke_report(
            [
                {
                    "name": "home",
                    "path": "/",
                    "status": 200,
                    "render": {"cloaked": 0, "chars": 120},
                    "console": [],
                    "failed_requests": [],
                    "low_contrast": [
                        {"label": "GO TO DASHBOARD", "ratio": 1.0},
                        {"label": "ADD", "ratio": 1.0, "unpainted": True},
                    ],
                }
            ],
            dashboard_screenshot=".stk/smoke/dashboard.png",
        )

        self.assertEqual(report["status"], "failed")
        self.assertIn(
            'invisible text: "GO TO DASHBOARD" contrast 1.0:1',
            report["pages"][0]["problems"],
        )
        # Nothing painted behind it: name the cause, not a ratio against white.
        self.assertIn("sits on no page background", report["pages"][0]["problems"][1])


class AgentLoginConfigTests(unittest.TestCase):
    def test_agent_login_is_disabled_by_default(self):
        # Check the shipped defaults, not whatever a developer's .env sets.
        with (
            patch.dict(os.environ),
            patch("dotenv.load_dotenv"),
        ):
            os.environ.pop("STK_ENV", None)
            os.environ.pop("STK_ENABLE_AGENT_LOGIN", None)
            defaults = importlib.reload(stk.settings).Config
        importlib.reload(stk.settings)
        app = Stk(__name__, config=defaults)

        self.assertFalse(app.config["STK_ENABLE_AGENT_LOGIN"])
        self.assertEqual(app.config["STK_ENV"], "production")
        self.assertNotIn("agent_login.agent_login", app.view_functions)


class AgentLoginEnabledConfig:
    SECRET_KEY = "test-secret"
    SECURITY_PASSWORD_SALT = "test-salt"
    SQLALCHEMY_DATABASE_URI = "sqlite+aiosqlite:///:memory:"
    SESSION_TYPE = None
    STK_ENV = "development"
    STK_ENABLE_AGENT_LOGIN = True
    STK_AGENT_LOGIN_MAX_TTL_SECONDS = 60


class AgentLoginUnsafeConfig(AgentLoginEnabledConfig):
    STK_ENV = "production"
    TESTING = False


class AgentLoginTestingConfig(AgentLoginEnabledConfig):
    TESTING = True
    STK_ENV = "production"


class AgentLoginBlueprintTests(unittest.TestCase):
    def test_agent_login_registers_in_development_only_when_enabled(self):
        app = Stk(__name__, config=AgentLoginEnabledConfig)

        self.assertIn("agent_login.agent_login", app.view_functions)

    def test_agent_login_registers_when_testing_even_if_env_is_production(self):
        app = Stk(__name__, config=AgentLoginTestingConfig)

        self.assertIn("agent_login.agent_login", app.view_functions)

    def test_agent_login_crashes_when_enabled_in_production(self):
        with self.assertRaisesRegex(RuntimeError, "agent login cannot be enabled"):
            Stk(__name__, config=AgentLoginUnsafeConfig)


class AgentLoginTokenTests(unittest.IsolatedAsyncioTestCase):
    async def test_agent_login_token_round_trips_user_and_next_path(self):
        app = Stk(__name__, config=AgentLoginTestingConfig)

        async with app.app_context():
            token = create_agent_login_token("admin@example.com", "/dashboard/")
            payload = read_agent_login_token(token, max_age=60)

        self.assertEqual(payload["email"], "admin@example.com")
        self.assertEqual(payload["next"], "/dashboard/")

    async def test_agent_login_token_rejects_external_redirect(self):
        app = Stk(__name__, config=AgentLoginTestingConfig)

        async with app.app_context():
            with self.assertRaisesRegex(ValueError, "next path must be local"):
                create_agent_login_token("admin@example.com", "https://evil.test")


class AgentLoginRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_agent_login_rejects_missing_token(self):
        app = Stk(__name__, config=AgentLoginTestingConfig)

        async with app.test_client() as client:
            response = await client.get("/_test/login")

        self.assertEqual(response.status_code, 400)

    async def test_agent_login_rejects_non_example_user(self):
        app = Stk(__name__, config=AgentLoginTestingConfig)

        async with app.app_context():
            token = create_agent_login_token("real@company.com", "/dashboard/")

        async with app.test_client() as client:
            response = await client.get(f"/_test/login?token={token}")

        self.assertEqual(response.status_code, 403)


class AgentLoginSessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.app = Stk(__name__, config=AgentLoginTestingConfig)
        async with ext.engine.begin() as conn:
            await conn.run_sync(Role.metadata.create_all)

    async def asyncTearDown(self):
        await ext.engine.dispose()

    async def test_agent_login_creates_authenticated_session(self):
        async with ext.async_session_factory() as session:
            role = Role(name="admin")
            user = User(
                email="admin@example.com",
                name="Admin",
                password=hash_password("TestPassword123!", app=self.app),
                active=True,
                confirmed_at=datetime.now(),
            )
            user.roles.append(role)
            session.add(user)
            await session.commit()

        async with self.app.app_context():
            token = create_agent_login_token("admin@example.com", "/dashboard/")

        async with self.app.test_client() as client:
            response = await client.get(f"/_test/login?token={token}")
            self.assertEqual(response.status_code, 302)

            dashboard = await client.get("/dashboard/")

        self.assertNotEqual(dashboard.status_code, 401)


class AgentLoginVerificationTests(unittest.TestCase):
    def test_verify_report_marks_agent_login_disabled_as_safe(self):
        app = Stk(__name__, config=TestingConfig)
        routes = build_routes_report(app)

        self.assertNotIn("/_test/login", {route["rule"] for route in routes})


if __name__ == "__main__":
    unittest.main()
