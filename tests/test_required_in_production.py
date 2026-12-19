"""An app's own production secrets stop startup when unset, and verify checks
that .env-sample lists them."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from stk import checks
from stk.app import Stk
from stk.checks import check_required_keys_in_env_sample
from stk.settings import TestingConfig


class BotCheck(TestingConfig):
    STK_REQUIRED_IN_PRODUCTION = ("BOT_CHECK_SECRET",)
    BOT_CHECK_SECRET = None


class Production(BotCheck):
    STK_ENV = "production"


class RequiredInProductionTests(unittest.IsolatedAsyncioTestCase):
    def test_production_refuses_to_start_without_the_key(self):
        with self.assertRaisesRegex(ValueError, "BOT_CHECK_SECRET is required"):
            Stk(__name__, config=Production)

    def test_production_starts_with_the_key(self):
        config = type("Set", (Production,), {"BOT_CHECK_SECRET": "x"})
        Stk(__name__, config=config)

    def test_other_environments_start_without_it(self):
        Stk(__name__, config=BotCheck)

    async def test_verify_fails_when_env_sample_omits_a_key(self):
        app = Stk(__name__, config=BotCheck)
        root = Path(tempfile.mkdtemp())
        app.root_path = str(root / "myapp")
        sample = root / ".env-sample"
        sample.write_text("SECRET_KEY=\n")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(await check_required_keys_in_env_sample(app))
        self.assertIn("BOT_CHECK_SECRET", checks.RESULTS[-1]["detail"])

        sample.write_text("SECRET_KEY=\n#BOT_CHECK_SECRET=\n")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(await check_required_keys_in_env_sample(app))


if __name__ == "__main__":
    unittest.main()
