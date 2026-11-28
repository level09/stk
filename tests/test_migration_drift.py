"""`stk db check` must notice a model that no migration has caught up with."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

# stk's own lineage against stk's own models, on a throwaway SQLite database. A
# fresh interpreter: other tests load the example app, whose tables would join
# the metadata this process shares.
SCRIPT = """
import json, sys
from sqlalchemy import Column, Integer, String, Table
from stk.cli.database import build_migration_drift_report
from stk.extensions import Base
from stk.migrations import get_target_metadata

get_target_metadata()
if sys.argv[1] == "probe":
    Table(
        "drift_probe",
        Base.metadata,
        Column("id", Integer, primary_key=True),
        Column("name", String(50)),
    )
url = "sqlite+aiosqlite:///unused.db"
print(json.dumps(build_migration_drift_report(database_url=url)))
"""


def drift(mode):
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT, mode],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)


class MigrationDriftTest(unittest.TestCase):
    def test_reports_no_drift_for_current_models(self):
        self.assertEqual(drift("models"), [])

    def test_reports_a_model_without_a_migration(self):
        self.assertEqual(drift("probe"), ["add_table: drift_probe"])


# A test's database: migrated, same driver as the configured URL, dropped after.
# By import name alone, so a test can migrate before it builds its app. The
# second is a copy of the template the first migrated, and holds no rows the
# first wrote.
MIGRATED = """
import sys
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from stk.migrations import _templates, migrated_database_url, sync_url

def tables(url, write=False):
    engine = create_engine(sync_url(url))
    with engine.begin() as connection:
        if write:
            connection.execute(text("insert into role (name) values ('probe')"))
        rows = connection.execute(text("select count(*) from role")).scalar()
    names = inspect(engine).get_table_names()
    engine.dispose()
    return "note" in names, rows

with migrated_database_url("minimal", sys.argv[1]) as first:
    assert tables(first, write=True) == (True, 1)
with migrated_database_url("minimal", sys.argv[1]) as url:
    assert url != first and tables(url) == (True, 0), tables(url)
assert len(_templates) == 1
print(make_url(url).drivername, "minimal.app" in sys.modules)
"""


def migrated(database_url):
    example = Path(__file__).resolve().parent.parent / "examples" / "minimal"
    result = subprocess.run(
        [sys.executable, "-c", MIGRATED, database_url],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PYTHONPATH": str(example)},
    )
    return result.stdout.split()


class MigratedDatabaseTest(unittest.TestCase):
    def test_sqlite_app_gets_a_migrated_file(self):
        self.assertEqual(
            migrated("sqlite+aiosqlite:///unused.db"),
            ["sqlite+aiosqlite", "False"],
        )

    @unittest.skipUnless(
        os.environ.get("STK_TEST_DATABASE_URL"), "set STK_TEST_DATABASE_URL"
    )
    def test_postgres_app_gets_a_migrated_postgres_database(self):
        self.assertEqual(
            migrated(os.environ["STK_TEST_DATABASE_URL"]),
            ["postgresql+asyncpg", "False"],
        )


if __name__ == "__main__":
    unittest.main()
