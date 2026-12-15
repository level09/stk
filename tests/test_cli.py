"""The `stk` command must expose the whole framework without QUART_APP set."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from click.testing import CliRunner

from stk.cli.main import SECTIONS, main


class StkCommandTest(unittest.TestCase):
    def setUp(self):
        self.runner = CliRunner()

    def test_help_lists_every_command_in_a_section(self):
        result = self.runner.invoke(main, ["--help"])

        self.assertEqual(result.exit_code, 0)
        for title, names in SECTIONS:
            self.assertIn(f"{title}:", result.output)
            for name in names:
                self.assertIn(name, result.output)

    def test_help_has_no_unsectioned_commands(self):
        """Every command belongs to a section, so 'Other' should stay empty."""
        result = self.runner.invoke(main, ["--help"])

        self.assertNotIn("Other:", result.output)

    def test_commands_survive_importing_their_backing_modules(self):
        """A submodule named like its command rebinds the package attribute."""
        from stk.cli.doctor import build_doctor_report  # noqa: F401
        from stk.cli.smoke import build_smoke_report  # noqa: F401

        result = self.runner.invoke(main, ["--help"])

        self.assertIn("doctor", result.output)
        self.assertIn("smoke", result.output)

    def test_version_reports_stk_not_quart(self):
        result = self.runner.invoke(main, ["--version"])

        self.assertEqual(result.exit_code, 0)
        self.assertTrue(result.output.startswith("stk "), result.output)

    def test_app_commands_resolve_without_quart_app_env(self):
        """The app comes from [tool.stk], so subcommands need no --app or QUART_APP."""
        result = self.runner.invoke(main, ["shell", "--help"])

        self.assertEqual(result.exit_code, 0)
        self.assertIn("--command", result.output)


if __name__ == "__main__":
    unittest.main()


class PublicUrlDoctorTest(unittest.TestCase):
    def test_warns_only_outside_development_without_a_public_url(self):
        from stk.cli.doctor import _check_public_url

        self.assertEqual(_check_public_url({})["status"], "warn")
        self.assertEqual(_check_public_url({"STK_ENV": "development"})["status"], "ok")
        set_url = {"STK_PUBLIC_URL": "https://app.example.com"}
        self.assertEqual(_check_public_url(set_url)["status"], "ok")

    def test_production_settings(self):
        from stk.cli.doctor import _check_production

        config = {
            "STK_ENV": "production",
            "DEBUG": False,
            "SESSION_COOKIE_SECURE": True,
            "STK_PUBLIC_URL": "https://app.example.com/",
            "SECURITY_WEBAUTHN": True,
            "SECURITY_WAN_RP_ID": "app.example.com",
            "SECURITY_WAN_EXPECTED_ORIGIN": "https://app.example.com",
        }
        self.assertEqual(_check_production(config)["status"], "ok")
        for override in [
            {"DEBUG": True},
            {"SESSION_COOKIE_SECURE": False},
            {"SECURITY_WAN_RP_ID": None},
            {"SECURITY_WAN_EXPECTED_ORIGIN": "https://other.example.com"},
            *[
                {"STK_PUBLIC_URL": url, "SECURITY_WEBAUTHN": False}
                for url in [
                    None,
                    "http://app.example.com",
                    "https://app.example.com/path",
                    "https://user@app.example.com",
                    "https://app.example.com:bad",
                    "https://[",
                ]
            ],
        ]:
            with self.subTest(override=override):
                self.assertEqual(_check_production(config | override)["status"], "fail")


class PasswordPolicyTest(unittest.TestCase):
    def test_cli_uses_configured_minimum(self):
        from types import SimpleNamespace

        import click

        from stk.cli.users import _hash_password
        from stk.settings import Config

        self.assertEqual(Config.SECURITY_PASSWORD_LENGTH_MIN, 15)
        app = SimpleNamespace(config={"SECURITY_PASSWORD_LENGTH_MIN": 18})
        with patch("stk.cli.users.hash_password") as hash_password:
            with self.assertRaises(click.BadParameter):
                _hash_password(app, "x" * 17)
            hash_password.assert_not_called()
            _hash_password(app, "x" * 18)
            hash_password.assert_called_once_with("x" * 18, app=app)


class DowngradeArgumentTest(unittest.TestCase):
    def test_relative_revision_is_accepted(self):
        with patch("stk.cli.database.run_alembic") as run:
            result = CliRunner().invoke(main, ["db", "downgrade", "-1"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(run.call_args.args[-1], "-1")


class DatabaseCommandTest(unittest.TestCase):
    def test_run_async_builds_the_app_before_touching_the_database(self):
        """`add-role` and `cleanup-sessions` crashed: nothing had built the engine."""
        with (
            patch("stk.cli.base.cli_app") as load,
            patch("stk.tasks.cleanup_expired_sessions") as cleanup,
        ):
            cleanup.side_effect = lambda *_: _done()
            result = CliRunner().invoke(main, ["cleanup-sessions"])
        self.assertEqual(result.exit_code, 0, result.output)
        load.assert_called()


class RunCommandTest(unittest.TestCase):
    def test_run_on_a_taken_port_names_the_holder(self):
        import os
        import socket

        with socket.socket() as held:
            held.bind(("127.0.0.1", 0))
            held.listen()
            port = held.getsockname()[1]
            result = CliRunner().invoke(main, ["run", "--port", str(port)])

        self.assertNotEqual(result.exit_code, 0)
        self.assertIn(f"port {port} is in use", result.output)
        self.assertIn(f"pid {os.getpid()}", result.output)

    def run_reload(self, env, *args):
        app = type(
            "App",
            (),
            {"config": {"STK_ENV": env}, "root_path": ".", "import_name": "app"},
        )()
        with (
            patch("stk.cli.develop._require_free_port"),
            patch("stk.cli.develop.cli_app", return_value=app),
            patch("stk.cli.develop.app_spec", return_value="app:app"),
            patch("stk.cli.develop.app_root", return_value="."),
            patch("quart.helpers.get_debug_flag", return_value=False),
            patch("uvicorn.run") as run,
        ):
            result = CliRunner().invoke(main, ["run", *args])
        self.assertEqual(result.exit_code, 0, result.output)
        return run.call_args.kwargs["reload"]

    def test_run_reloads_by_default_only_in_development(self):
        self.assertTrue(self.run_reload("development"))
        self.assertFalse(self.run_reload("production"))
        self.assertFalse(self.run_reload("development", "--no-reload"))


class TemplateReloadTest(unittest.TestCase):
    """Quart never reloads templates on its own, so stk turns it on in development."""

    def app(self, env, **extra):
        from stk import Stk

        config = type(
            "Config",
            (),
            {
                "SECRET_KEY": "test-secret",
                "SECURITY_PASSWORD_SALT": "test-salt",
                "SQLALCHEMY_DATABASE_URI": "sqlite+aiosqlite:///:memory:",
                "SESSION_TYPE": None,
                "STK_ENV": env,
                **extra,
            },
        )
        return Stk(__name__, config=config)

    def test_templates_reload_in_development_only(self):
        self.assertTrue(self.app("development").jinja_env.auto_reload)
        self.assertFalse(self.app("production").jinja_env.auto_reload)
        explicit = self.app("development", TEMPLATES_AUTO_RELOAD=False)
        self.assertFalse(explicit.jinja_env.auto_reload)


async def _done():
    return None


class SeedModuleTest(unittest.TestCase):
    def test_only_a_seed_file_counts_as_the_seed(self):
        from types import SimpleNamespace

        from stk.cli.database import seed_module

        with tempfile.TemporaryDirectory() as root:
            for package, path in (
                ("seedfile_app", "seed.py"),
                ("seedpkg_app", "seed/__init__.py"),
            ):
                (Path(root) / package / path).parent.mkdir(parents=True)
                (Path(root) / package / "__init__.py").touch()
                (Path(root) / package / path).touch()
            sys.path.insert(0, root)
            try:
                app = SimpleNamespace(import_name="seedfile_app.app")
                self.assertEqual(seed_module(app), "seedfile_app.seed")
                self.assertIsNone(
                    seed_module(SimpleNamespace(import_name="seedpkg_app.app"))
                )
            finally:
                sys.path.remove(root)


class TestCommandTest(unittest.TestCase):
    def test_runs_each_module_in_its_own_process_and_fails_on_any_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text('[tool.stk]\napp = "x.app:app"\n')
            (root / "tests").mkdir()
            (root / "tests" / "test_pass.py").write_text(
                "import unittest\n\nclass T(unittest.TestCase):\n"
                "    def test_a(self): pass\n    def test_b(self): pass\n"
            )
            (root / "tests" / "api").mkdir()
            (root / "tests" / "api" / "test_deep.py").write_text(
                "import unittest\n\nclass T(unittest.TestCase):\n"
                "    def test_d(self): pass\n"
            )
            (root / "tests" / "test_fail.py").write_text(
                "import unittest\n\nclass T(unittest.TestCase):\n"
                "    def test_c(self): self.assertEqual(1, 2)\n"
            )

            def stk_test(*args):
                return subprocess.run(
                    [sys.executable, "-m", "stk", "test", "-j", "2", *args],
                    cwd=root,
                    capture_output=True,
                    text=True,
                    env={k: v for k, v in os.environ.items() if k != "STK_APP"},
                )

            both = stk_test()
            self.assertEqual(both.returncode, 1, both.stdout + both.stderr)
            self.assertIn("1 != 2", both.stdout)
            self.assertIn("4 tests in 3 modules", both.stdout)
            one = stk_test("tests.test_pass")
            self.assertEqual(one.returncode, 0, one.stdout + one.stderr)


class ChangedSourceTest(unittest.TestCase):
    def test_reports_a_loaded_module_edited_after_start(self):
        from stk.cli import base

        with tempfile.TemporaryDirectory() as tmp:
            module = Path(tmp) / "stk_changed_probe.py"
            module.write_text("")
            sys.path.insert(0, tmp)
            try:
                __import__("stk_changed_probe")
                with patch.object(base, "STARTED", module.stat().st_mtime):
                    self.assertIsNone(base.changed_source(tmp))
                    os.utime(module, (module.stat().st_mtime + 5,) * 2)
                    self.assertEqual(base.changed_source(tmp), str(module))
                    self.assertIsNone(base.changed_source(tmp + "-other"))
            finally:
                sys.path.remove(tmp)
                sys.modules.pop("stk_changed_probe")
