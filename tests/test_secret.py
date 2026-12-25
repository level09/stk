"""`stk secret` writes .env intact and never prints a value."""

import contextlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from click.testing import CliRunner
from dotenv import dotenv_values

from stk.cli.main import main

VALUE = "sk_live_'q\"$HOME\\n#=\\"


class SecretTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.env = self.root / ".env"
        self.enterContext(contextlib.chdir(self.root))
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("STRIPE_KEY", None)
        # No [tool.stk] app: the commands must work when the app cannot load.
        (self.root / "pyproject.toml").write_text("")
        (self.root / ".env-sample").write_text(
            "STRIPE_KEY=\nOAUTH_SECRET=your_secret\nOTHER=\n# BOT_KEY=\n"
        )
        self.env.write_text("# keep me\nOAUTH_SECRET=your_secret\nOTHER=1")

    def run_secret(self, *args, **kwargs):
        return CliRunner().invoke(main, ["secret", *args], **kwargs)

    def test_set_keeps_the_value_and_the_rest_of_the_file(self):
        result = self.run_secret("set", "STRIPE_KEY", input=VALUE + "\n")

        self.assertEqual(result.exit_code, 0, result.output)
        self.assertNotIn("sk_live", result.output)
        self.assertEqual(dotenv_values(self.env)["STRIPE_KEY"], VALUE)
        self.assertTrue(
            self.env.read_text().startswith(
                "# keep me\nOAUTH_SECRET=your_secret\nOTHER=1\n"
            )
        )

    def test_set_replaces_a_value_and_keeps_line_breaks(self):
        self.run_secret("set", "OTHER", input="line one\nline two\n")

        self.assertEqual(dotenv_values(self.env)["OTHER"], "line one\nline two")
        self.assertEqual(self.env.read_text().count("OTHER="), 1)

    def test_set_writes_through_a_worktree_link(self):
        main_env = self.root / "main.env"
        self.env.rename(main_env)
        self.env.symlink_to(main_env)

        self.run_secret("set", "STRIPE_KEY", input="abc")

        self.assertTrue(self.env.is_symlink())
        self.assertEqual(dotenv_values(main_env)["STRIPE_KEY"], "abc")

    def test_set_without_input_hands_over_the_command(self):
        before = self.env.read_text()
        result = self.run_secret("set", "STRIPE_KEY", input="")

        self.assertEqual(result.exit_code, 1)
        self.assertIn("uv run stk secret set STRIPE_KEY", result.output)
        self.assertEqual(self.env.read_text(), before)

    def test_set_refuses_what_it_cannot_store_without_echoing_it(self):
        before = self.env.read_text()
        for name, value in (("STRIPE_KEY", "sk_${HOME}"), ("sk_live-1", "x")):
            result = self.run_secret("set", name, input=value)
            self.assertNotEqual(result.exit_code, 0)
            self.assertNotIn("sk_", result.output)
        self.assertEqual(self.env.read_text(), before)

    def test_set_warns_when_the_environment_wins(self):
        os.environ["STRIPE_KEY"] = "from-shell"
        result = self.run_secret("set", "STRIPE_KEY", input="abc")

        self.assertIn("already sets STRIPE_KEY", result.output)
        self.assertNotIn("from-shell", result.output)

    def test_list_shows_states_and_no_values(self):
        os.environ.pop("OTHER", None)
        os.environ.pop("OAUTH_SECRET", None)
        result = self.run_secret("list", "--json")

        self.assertEqual(
            json.loads(result.output),
            {
                "BOT_KEY": "commented out",
                "STRIPE_KEY": "missing",
                "OAUTH_SECRET": "sample value",
                "OTHER": "set",
            },
        )
        self.assertNotIn("your_secret", self.run_secret("list").output)


if __name__ == "__main__":
    unittest.main()
