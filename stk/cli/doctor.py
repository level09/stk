"""`stk doctor`: the state of this checkout, and the next action for anything wrong.

Answers the questions you would otherwise discover one failed command at a time:
is the environment configured, is the database migrated, is there an admin, is a
worker running queued jobs, are the vendored assets present, is the test-only
login accidentally exposed.
"""

from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import func, select

import stk
import stk.extensions as ext
from stk.cli.base import app_spec, cli_app, project_root, run_async
from stk.migrations import build_alembic_config, sync_url

CORE_STATIC = Path(stk.__file__).parent / "static"
CORE_TEMPLATES = Path(stk.__file__).parent / "templates"

OK = "ok"
WARN = "warn"
FAIL = "fail"


def _finding(name, status, detail, remedy=None):
    return {"name": name, "status": status, "detail": detail, "remedy": remedy}


def _check_env_file(root):
    path = root / ".env"
    if not path.exists():
        return _finding(
            "env file",
            FAIL,
            ".env is missing",
            "copy .env-sample to .env, fill secrets",
        )
    return _finding("env file", OK, str(path.relative_to(root)))


def _check_secrets(config):
    weak = [
        name
        for name in ("SECRET_KEY", "SECURITY_PASSWORD_SALT")
        if len(str(config.get(name) or "")) < 32
    ]
    if weak:
        return _finding(
            "secrets",
            FAIL,
            f"weak or missing: {', '.join(weak)}",
            "set 32+ random characters in .env",
        )
    return _finding("secrets", OK, "SECRET_KEY and password salt look random")


def _check_database(config):
    url = config["SQLALCHEMY_DATABASE_URI"]
    if url.startswith("sqlite"):
        path = Path(url.split("///")[-1])
        if not path.exists():
            return _finding(
                "database", FAIL, f"{path} does not exist", "uv run stk create-db"
            )
        size = path.stat().st_size // 1024
        return _finding("database", OK, f"sqlite {path.name} ({size} KiB)")
    return _finding("database", OK, url.split("@")[-1])


def _as_tuple(value):
    return () if value is None else (value,) if isinstance(value, str) else value


def _applied(script, current):
    """Every revision the database already has: its heads and their ancestry.

    The version table holds only heads, and an app revision that depends on
    stk's head stands in for it.
    """
    applied, pending = set(), list(current)
    while pending:
        revision = script.get_revision(pending.pop())
        if revision.revision not in applied:
            applied.add(revision.revision)
            pending += [
                *_as_tuple(revision.down_revision),
                *_as_tuple(revision.dependencies),
            ]
    return applied


def _defined(script, revision):
    try:
        script.get_revision(revision)
    except Exception:  # alembic raises CommandError for a revision it cannot find
        return False
    return True


def _check_migrations(app):
    """Compare the database revisions against the migration heads on disk."""
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine

    script = ScriptDirectory.from_config(build_alembic_config(app))
    heads = set(script.get_heads())
    engine = create_engine(sync_url(app.config["SQLALCHEMY_DATABASE_URI"]))
    try:
        with engine.connect() as connection:
            current = set(MigrationContext.configure(connection).get_current_heads())
    except Exception as exc:  # unreachable database is its own diagnosis
        return _finding("migrations", FAIL, str(exc), "uv run stk db upgrade")
    finally:
        engine.dispose()

    if not current:
        return _finding(
            "migrations", FAIL, "database has no revision", "uv run stk db upgrade"
        )
    unknown = sorted(rev for rev in current if not _defined(script, rev))
    if unknown:
        return _finding(
            "migrations",
            FAIL,
            f"database is stamped at {', '.join(unknown)}, which no migration defines",
            "uv run stk db stamp heads (only if the schema matches; after deleting an"
            " applied revision file, restore it and downgrade past it first)",
        )
    if missing := sorted(heads - _applied(script, current)):
        return _finding(
            "migrations",
            WARN,
            f"database is behind: {', '.join(missing)} not applied",
            "uv run stk db upgrade",
        )
    return _finding("migrations", OK, f"at heads ({', '.join(sorted(heads))})")


def _check_admin(config):
    from stk.user.models import Role, User

    async def _count():
        async with ext.async_session_factory() as session:
            statement = (
                select(
                    func.count(),
                    func.count().filter(
                        User.active.is_(True), User.tf_primary_method.is_(None)
                    ),
                )
                .select_from(User)
                .where(User.roles.any(Role.name == "admin"))
            )
            return (await session.execute(statement)).one()

    try:
        admins, unenrolled = run_async(_count())
    except Exception as exc:
        return _finding("admin user", FAIL, str(exc), "uv run stk db upgrade")
    if unenrolled and config.get("STK_ENV") == "production":
        return _finding(
            "admin user",
            WARN,
            f"{unenrolled} active admin(s) without TOTP",
            "enroll each active admin in two-factor authentication",
        )
    if admins:
        return _finding("admin user", OK, f"{admins} admin(s)")
    return _finding("admin user", WARN, "no admin user", "uv run stk install")


# An idle worker polls every two seconds, so a due job this late is a backlog.
OVERDUE_JOB = timedelta(minutes=5)


async def overdue_jobs(session):
    """The count of queued jobs past due by OVERDUE_JOB, and the oldest due time."""
    from stk.tasks.models import Job

    statement = select(func.count(), func.min(Job.run_after)).where(
        Job.status == "queued", Job.run_after < datetime.now() - OVERDUE_JOB
    )
    return (await session.execute(statement)).one()


def _check_jobs():
    """Queued jobs past due: the worker is stopped or busy, and nothing errors."""

    async def _overdue():
        async with ext.async_session_factory() as session:
            return await overdue_jobs(session)

    try:
        count, oldest = run_async(_overdue())
    except Exception as exc:
        return _finding("jobs", FAIL, str(exc), "uv run stk db upgrade")
    if count:
        return _finding(
            "jobs",
            WARN,
            f"{count} queued job(s) overdue, oldest due {oldest:%Y-%m-%d %H:%M}: "
            "the worker is stopped or busy",
            "check that uv run stk worker is running (deploy.sh installs "
            "<domain>-worker.service) and whether a long job holds it",
        )
    return _finding("jobs", OK, "no overdue jobs")


def _check_assets():
    versions = CORE_STATIC / "VERSIONS.txt"
    if not versions.exists():
        return _finding("assets", WARN, "VERSIONS.txt missing", "./vendor.sh")
    expected = [
        CORE_STATIC / name
        for name in (
            "js/vue.min.js",
            "js/vuetify.min.js",
            "css/vuetify.min.css",
            "icons/tabler-icons.min.css",
            "icons/fonts/tabler-icons.core.woff2",
        )
    ]
    missing = [path.name for path in expected if not path.exists()]
    if missing:
        return _finding("assets", FAIL, f"missing: {', '.join(missing)}", "./vendor.sh")
    pinned = " ".join(versions.read_text().split("\n")[0:2]).strip()
    return _finding("assets", OK, pinned)


def _check_agent_login(config):
    enabled = config.get("STK_ENABLE_AGENT_LOGIN", False)
    env = config.get("STK_ENV", "production")
    if enabled and env != "development":
        return _finding(
            "agent login",
            FAIL,
            f"test-only login enabled with STK_ENV={env}",
            "unset STK_ENABLE_AGENT_LOGIN, or set STK_ENV=development",
        )
    return _finding(
        "agent login", OK, "enabled in development only" if enabled else "disabled"
    )


def _check_public_url(config):
    env = config.get("STK_ENV", "production")
    if env != "development" and not config.get("STK_PUBLIC_URL"):
        return _finding(
            "public url",
            WARN,
            f"STK_PUBLIC_URL unset with STK_ENV={env}: any Host header is accepted",
            "set STK_PUBLIC_URL to the origin users visit, e.g. https://app.example.com",
        )
    return _finding("public url", OK, config.get("STK_PUBLIC_URL") or "development")


def _check_production(config):
    if config.get("STK_ENV") != "production":
        return _finding("production", OK, "not in production mode")
    fixes = []
    if config["DEBUG"]:
        fixes.append("QUART_DEBUG=0")
    if not config["SESSION_COOKIE_SECURE"]:
        fixes.append("SESSION_COOKIE_SECURE=True")
    url = config.get("STK_PUBLIC_URL") or ""
    try:
        origin = urlsplit(url)
        valid = (
            origin.scheme == "https"
            and origin.hostname
            and origin.username is None
            and origin.port != 0
            and origin.path in ("", "/")
            and not origin.query
            and not origin.fragment
            and not any(c.isspace() for c in url)
        )
    except ValueError:
        valid = False
    if not valid:
        fixes.append("set STK_PUBLIC_URL to an HTTPS origin")
    elif config["SECURITY_WEBAUTHN"]:
        if config.get("SECURITY_WAN_RP_ID") != origin.hostname:
            fixes.append("match SECURITY_WAN_RP_ID to the public hostname")
        if config.get("SECURITY_WAN_EXPECTED_ORIGIN") != url.rstrip("/"):
            fixes.append("match SECURITY_WAN_EXPECTED_ORIGIN to the public origin")
    if fixes:
        return _finding(
            "production", FAIL, "unsafe production settings", ", ".join(fixes)
        )
    return _finding("production", OK, "debug off, secure cookies and HTTPS origin")


def _check_browser():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return _finding(
            "browser", WARN, "playwright not installed", "uv sync --extra dev"
        )
    try:
        with sync_playwright() as playwright:
            path = Path(playwright.chromium.executable_path)
    except Exception as exc:  # report the real error, not a guess at its cause
        return _finding("browser", WARN, str(exc), "uv run playwright install chromium")
    if not path.exists():
        return _finding(
            "browser",
            WARN,
            "chromium not installed",
            "uv run playwright install chromium",
        )
    return _finding("browser", OK, "chromium ready for stk smoke")


def _check_repl():
    try:
        import ptpython  # noqa: F401
    except ImportError:
        return _finding(
            "shell",
            WARN,
            "ptpython missing, stk shell falls back to the plain console",
            "uv sync --extra dev",
        )
    return _finding("shell", OK, "ptpython: highlighting and completion")


# Files stk ships for an app to replace; every other shadowed file is a copy.
OVERRIDE_SLOTS = (
    "_brand.html",
    "_head.html",
    "_auth_panel.html",
    "index.html",
    "dashboard.html",
    "css/app.css",  # stk's look, which a themed app replaces
    "img/",
)


def _shadowed(folders, core):
    for folder in folders:
        for path in sorted(folder.rglob("*")):
            name = path.relative_to(folder).as_posix()
            if (
                path.is_file()
                and (core / name).is_file()
                and not name.startswith(OVERRIDE_SLOTS)
            ):
                yield name, path


def _check_overrides(app):
    """A copied stk file stops receiving stk's fixes, and nothing else says so."""
    copies = (
        [
            f"templates/{name}"
            for name, path in _shadowed(app.template_folders[:-1], CORE_TEMPLATES)
            if f"stk/{name}" not in path.read_text()  # extends the original
        ]
        + [
            f"static/{name}"
            for name, _ in _shadowed(app.static_folders[:-1], CORE_STATIC)
        ]
    )
    if not copies:
        return _finding("overrides", OK, "no copies of stk files")
    return _finding(
        "overrides",
        WARN,
        f"copies of stk files miss its fixes: {', '.join(copies)}",
        'extend "stk/<name>" and override a block; app CSS, scripts and '
        "config and components go in _head.html: configureApp(config), registerAppComponents(app)",
    )


def _check_agent_files(app):
    """An upgraded app whose agents still read an older stk's rules and skills."""
    from stk.scaffold.agent_files import BEGIN, END, sync_agent_files

    package = app.import_name.split(".")[0]
    changed, unmarked = sync_agent_files(project_root(), package, write=False)
    if unmarked:
        template = Path(stk.__file__).parent / "scaffold/app/CLAUDE.md"
        return _finding(
            "agent files",
            WARN,
            "CLAUDE.md has no stk block, so stk upgrades never reach its rules",
            f"replace CLAUDE.md's copy of stk's sections with the {BEGIN} ... {END} "
            f"block from {template} (__App__ is the app's name), keep project "
            "rules after it, then run uv run stk run",
        )
    if changed:
        return _finding(
            "agent files",
            WARN,
            f"from an older stk: {', '.join(changed)}",
            "uv run stk run (in development it rewrites them; commit the diff)",
        )
    return _finding("agent files", OK, f"stk {stk.__version__} rules and skills")


def build_doctor_report():
    """Return every finding, plus the worst status seen."""
    findings = [_check_env_file(project_root())]
    try:
        app = cli_app()
    except Exception as exc:  # an app that cannot load is the diagnosis
        findings.append(_finding("app", FAIL, str(exc), "read the error, then rerun"))
    else:
        findings += [
            _finding("app", OK, app_spec()),
            _check_secrets(app.config),
            _check_database(app.config),
            _check_migrations(app),
            _check_admin(app.config),
            _check_jobs(),
            _check_agent_login(app.config),
            _check_public_url(app.config),
            _check_production(app.config),
            _check_overrides(app),
            _check_agent_files(app),
        ]
    findings += [_check_assets(), _check_browser(), _check_repl()]
    if any(item["status"] == FAIL for item in findings):
        status = FAIL
    elif any(item["status"] == WARN for item in findings):
        status = WARN
    else:
        status = OK
    return {"status": status, "findings": findings}
