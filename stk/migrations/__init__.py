"""Alembic integration: stk's lineage ships here, each app keeps its own.

Both lineages share one version table. stk's revisions carry the `stk` branch
label; an app's carry its package name and live in `<package>/migrations/`.
"""

from __future__ import annotations

import atexit
import importlib
import importlib.util
import os
import pkgutil
import shutil
import tempfile
import uuid
from contextlib import ExitStack, contextmanager
from pathlib import Path

from alembic.config import Config as AlembicConfig
from sqlalchemy.engine import make_url

import stk
from stk.extensions import Base

SCRIPT_DIR = Path(__file__).resolve().parent
CORE_VERSIONS = SCRIPT_DIR / "versions"
CORE_LABEL = "stk"

SYNC_DRIVER_MAP = {
    "postgresql+asyncpg": "postgresql+psycopg2",
    "sqlite+aiosqlite": "sqlite",
}

# Tables an extension owns (PostGIS keeps its reference systems here); no model
# describes them, so autogenerate and the drift check must not offer to drop them.
EXTENSION_TABLES = {"spatial_ref_sys"}


def import_model_modules() -> None:
    """Import every `stk.<feature>.models`; apps import theirs when built."""
    for module in pkgutil.iter_modules(stk.__path__, prefix="stk."):
        model_module = f"{module.name}.models"
        try:
            importlib.import_module(model_module)
        except ModuleNotFoundError as exc:
            if exc.name != model_module:
                raise


def get_target_metadata():
    """Return metadata after loading all model modules."""
    import_model_modules()
    return Base.metadata


def include_object(obj, name, type_, reflected, compare_to):
    return not (type_ == "table" and name in EXTENSION_TABLES)


def render_item(type_, obj, autogen_context):
    """Import the module of a type Alembic renders by its path (pgvector's, the app's).

    Alembic writes such a type as `pgvector.sqlalchemy.halfvec.HALFVEC(dim=3)` and
    imports only SQLAlchemy dialects, so the revision would not run.
    """
    if type_ == "type" and not type(obj).__module__.startswith("sqlalchemy."):
        autogen_context.imports.add(f"import {type(obj).__module__}")
    return False


def sync_url(database_url: str) -> str:
    """Convert an async driver URL to the sync driver Alembic uses."""
    url = make_url(database_url)
    drivername = SYNC_DRIVER_MAP.get(url.drivername)
    if drivername is not None:
        url = url.set(drivername=drivername)
    # str(URL) masks the password as *** on SQLAlchemy >= 2.0.50
    return url.render_as_string(hide_password=False)


def app_label(app) -> str:
    """The branch label of an app's lineage: its top-level package name."""
    return app.import_name.split(".")[0]


def app_versions(app) -> Path:
    """The app's migrations directory; `app` is the app or its import name."""
    if isinstance(app, str):
        return Path(importlib.util.find_spec(app).origin).parent / "migrations"
    return Path(app.root_path) / "migrations"


def build_alembic_config(app=None, url=None, *, quiet=False) -> AlembicConfig:
    """Build an Alembic config for stk's lineage plus the app's, if given.

    `app` is the app, or its import name (`"myapp"`) with an explicit `url`, so a
    test can migrate a throwaway database before it builds the app.
    """
    if isinstance(app, str) and url is None:
        raise ValueError("pass url when app is an import name")
    config = AlembicConfig()
    config.set_main_option("script_location", str(SCRIPT_DIR))
    config.set_main_option("path_separator", "os")
    locations = [CORE_VERSIONS] + ([app_versions(app)] if app is not None else [])
    config.set_main_option("version_locations", os.pathsep.join(map(str, locations)))
    if url is None:
        url = sync_url(app.config["SQLALCHEMY_DATABASE_URI"])
    # The ini parser behind main options treats % as interpolation.
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    config.attributes["quiet"] = quiet
    return config


def portable_tables() -> list:
    """Every model table except those marked `info={"postgis": True}`, for SQLite."""
    return [t for t in get_target_metadata().sorted_tables if not t.info.get("postgis")]


def _render(url, *, sync: bool) -> str:
    rendered = url.render_as_string(hide_password=False)
    return sync_url(rendered) if sync else rendered


@contextmanager
def throwaway_database_url(
    database_url: str, *, sync: bool = False, template: str | None = None
):
    """Yield the URL of an empty database of the same dialect, then drop it.

    Postgres apps need Postgres here: their models and migrations use types
    SQLite cannot render. Postgres needs a role with CREATEDB. `template`, the
    URL of another throwaway database, makes this one a copy of it.
    """
    from sqlalchemy import create_engine, text
    from sqlalchemy.exc import ProgrammingError
    from sqlalchemy.pool import NullPool

    url = make_url(database_url)
    if url.get_backend_name() != "postgresql":
        with tempfile.TemporaryDirectory(prefix="stk-db-") as temp_dir:
            path = f"{temp_dir}/throwaway.db"
            if template is not None:
                shutil.copyfile(make_url(template).database, path)
            yield _render(url.set(database=path), sync=sync)
        return

    name = f"stk_tmp_{uuid.uuid4().hex[:12]}"
    admin = create_engine(
        _render(url.set(database="postgres"), sync=True),
        isolation_level="AUTOCOMMIT",
        poolclass=NullPool,  # no idle admin connection while the database is in use
    )
    try:
        try:
            with admin.connect() as connection:
                copy = f' template "{make_url(template).database}"' if template else ""
                connection.execute(text(f'create database "{name}"{copy}'))
        except ProgrammingError as exc:
            if getattr(exc.orig, "pgcode", None) != "42501":  # insufficient_privilege
                raise
            raise RuntimeError(
                f"role {url.username!r} cannot create a throwaway database: run"
                f' `ALTER ROLE "{url.username}" CREATEDB` as a superuser, or use'
                " a role that has it"
            ) from exc
        try:
            yield _render(url.set(database=name), sync=sync)
        finally:
            with admin.connect() as connection:
                connection.execute(text(f'drop database "{name}" with (force)'))
    finally:
        admin.dispose()


@contextmanager
def migrated_database_url(app, database_url: str):
    """Yield a throwaway database with stk's and the app's migrations applied.

    `app` is the app, its import name, or None for stk's lineage alone.

    For tests: pass the app's own configured URL, so they run on the engine it
    runs on in production. The yielded URL keeps that URL's driver; SQLite is a
    file, so a server the test starts can share it.
    """
    with throwaway_database_url(
        database_url, template=_template(app, database_url)
    ) as url:
        yield url


_templates: dict[tuple, str] = {}


def _template(app, database_url: str) -> str:
    """A database migrated once per process and lineage heads, dropped at exit.

    Upgrading from scratch took 0.87 s on Postgres where copying a template took
    0.42 s; a suite that gives each test its own database pays it per test.
    """
    from alembic import command
    from alembic.script import ScriptDirectory

    config = build_alembic_config(app, sync_url(database_url), quiet=True)
    heads = frozenset(ScriptDirectory.from_config(config).get_heads())
    name = app if app is None or isinstance(app, str) else app.import_name
    key = (database_url, name, heads)
    if key not in _templates:
        stack = ExitStack()
        url = stack.enter_context(throwaway_database_url(database_url))
        atexit.register(stack.close)
        command.upgrade(build_alembic_config(app, sync_url(url), quiet=True), "heads")
        _templates[key] = url
    return _templates[key]
