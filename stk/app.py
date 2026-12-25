import asyncio
import functools
import hashlib
import importlib
import importlib.util
import inspect
import json
import os
from pathlib import Path

from jinja2 import ChoiceLoader, FileSystemLoader, PrefixLoader
from markupsafe import Markup
from quart import (
    Quart,
    g,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from quart import session as quart_session
from quart_security import Security, SQLAlchemyUserDatastore, csrf_token
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from werkzeug.exceptions import HTTPException, NotFound
from werkzeug.security import safe_join

import stk.extensions as ext
from stk.agent_login import agent_login_enabled, bp_agent_login
from stk.extensions import session
from stk.portal.views import portal
from stk.public.views import index as public_index
from stk.public.views import public
from stk.security import StkRequest
from stk.settings import Config
from stk.user.forms import ExtendedRegisterForm, OAuthAwareChangePasswordForm
from stk.user.models import Role, User, WebAuthn
from stk.user.views import bp_user
from stk.websocket import ws_bp

CORE_TEMPLATES = Path(__file__).parent / "templates"
CORE_STATIC = Path(__file__).parent / "static"


class Stk(Quart):
    """A Quart app with stk's core, then the app's extensions in list order.

    Each extension is a package exposing `init_app(app)`; its `models` module, if
    any, is imported first so migrations see its tables. Templates and static
    files resolve app first, then each extension's, then stk's. Core templates
    stay reachable as `stk/<name>`, so an override can extend the original.
    """

    request_class = StkRequest

    def __init__(self, import_name, *, config=Config, extensions=()):
        super().__init__(
            import_name, static_folder=str(CORE_STATIC), template_folder=None
        )
        self.config.from_object(config)
        required = ["SECRET_KEY", "SECURITY_PASSWORD_SALT"]
        # An app's own secrets: a feature that fails open without its key would
        # otherwise ship switched off.
        if self.config.get("STK_ENV") == "production":
            required += self.config.get("STK_REQUIRED_IN_PRODUCTION", ())
        for key in required:
            if not self.config.get(key):
                raise ValueError(f"{key} is required: uv run stk secret set {key}")
        if not self.config.get("SQLALCHEMY_DATABASE_URI"):
            os.makedirs(self.instance_path, exist_ok=True)
            database = Path(self.instance_path) / "stk.db"
            self.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite+aiosqlite:///{database}"
        # Quart, unlike Flask, never reloads templates in debug mode by itself,
        # so an edited template kept serving its first version in development.
        if self.config.get("TEMPLATES_AUTO_RELOAD") is None:
            self.config["TEMPLATES_AUTO_RELOAD"] = (
                self.config.get("STK_ENV") == "development"
            )

        roots = [Path(self.root_path), *(Path(m.__path__[0]) for m in extensions)]
        self.template_folders = [
            *(path for root in roots if (path := root / "templates").is_dir()),
            CORE_TEMPLATES,
        ]
        self.static_folders = [
            *(path for root in roots if (path := root / "static").is_dir()),
            CORE_STATIC,
        ]
        # Sidebar pages the app adds; the layout places them under Dashboard.
        self.navigation = []

        register_blueprints(self)
        register_extensions(self)
        register_errorhandlers(self)
        register_static_versioning(self)
        register_navigation(self)

        for module in extensions:
            if importlib.util.find_spec(f"{module.__name__}.models"):
                importlib.import_module(f"{module.__name__}.models")
            module.init_app(self)

        # An app's own "/" route wins; stk's landing page answers only without one.
        if not any(rule.rule == "/" for rule in self.url_map.iter_rules()):
            view = self.view_functions.get("public.index", public_index)
            self.add_url_rule("/", "public.index", view)

    @functools.cached_property
    def jinja_loader(self):
        return ChoiceLoader(
            [
                PrefixLoader({"stk": FileSystemLoader(CORE_TEMPLATES)}),
                *(FileSystemLoader(folder) for folder in self.template_folders),
            ]
        )

    def static_file(self, filename):
        """Return the first static file at `filename`, app first, or None."""
        for folder in self.static_folders:
            path = safe_join(str(folder), filename)
            if path is not None and os.path.isfile(path):
                return Path(path)
        return None

    async def send_static_file(self, filename):
        path = self.static_file(filename)
        if path is None:
            raise NotFound()
        return await send_from_directory(path.parent, path.name)


def register_extensions(app):
    ext.engine = create_async_engine(
        app.config["SQLALCHEMY_DATABASE_URI"],
        **app.config.get("SQLALCHEMY_ENGINE_OPTIONS", {}),
    )
    ext.async_session_factory = async_sessionmaker(ext.engine, expire_on_commit=False)

    user_datastore = SQLAlchemyUserDatastore(
        ext.async_session_factory, User, Role, webauthn_model=WebAuthn
    )

    async def _open_session():
        g.db_session = user_datastore.session
        # Loading the user began a transaction, which would keep a connection for
        # the whole request: a handler that then opens a second session (a rate
        # limit, a notification) deadlocks the pool under parallel load.
        await g.db_session.commit()

    async def _close_session(response):
        db_session = g.pop("db_session", None)
        if db_session is not None:
            await db_session.close()
        return response

    app.after_request(_close_session)
    app.after_websocket(_close_session)

    @app.while_serving
    async def _lifespan():
        yield
        # quart-session initializes backend connections in before_serving,
        # but doesn't close them on shutdown. Ensure we always release them
        # so Ctrl+C exits cleanly in dev.
        session_interface = getattr(app, "session_interface", None)
        backend = getattr(session_interface, "backend", None)
        if backend is not None:
            close_method = getattr(backend, "aclose", None) or getattr(
                backend, "close", None
            )
            if close_method is not None:
                try:
                    close_result = close_method()
                    if inspect.isawaitable(close_result):
                        await close_result
                except Exception:
                    app.logger.exception("Error while closing session backend")

            pool = getattr(backend, "connection_pool", None)
            disconnect = getattr(pool, "disconnect", None) if pool else None
            if disconnect is not None:
                try:
                    disconnect_result = disconnect()
                    if inspect.isawaitable(disconnect_result):
                        await disconnect_result
                except Exception:
                    app.logger.exception("Error while disconnecting session pool")

        try:
            await asyncio.wait_for(ext.engine.dispose(), timeout=5)
        except TimeoutError:
            app.logger.warning("Timed out while disposing SQLAlchemy engine")

    from stk.security import register_security_controls
    from stk.utils.email import send_email
    from stk.utils.ratelimit import register_rate_limits

    register_rate_limits(app)
    register_security_controls(app)

    config = app.config
    # Links in auth email come from the public URL, never the Host header.
    config.setdefault("SECURITY_PUBLIC_URL", config.get("STK_PUBLIC_URL"))
    config.setdefault("SECURITY_API_PREFIX", "/api/")
    if config.get("SECURITY_RECOVERABLE") is None:
        config["SECURITY_RECOVERABLE"] = bool(
            config.get("MAIL_SERVER") and config["SECURITY_PUBLIC_URL"]
        )
    if (
        config.get("SECURITY_REGISTERABLE")
        and config.get("SECURITY_CONFIRMABLE", True)
        and not config.get("MAIL_SERVER")
    ):
        raise RuntimeError(
            "SECURITY_REGISTERABLE needs MAIL_SERVER to send confirmation links;"
            " set it, or set SECURITY_CONFIRMABLE=false to allow unconfirmed sign-up"
        )

    Security(
        app,
        user_datastore,
        register_form=ExtendedRegisterForm,
        change_password_form=OAuthAwareChangePasswordForm,
        send_mail=send_email,
    )
    # The library resets its session before loading the user. Share that session
    # so signals and application routes participate in the same transaction.
    app.before_request(_open_session)
    app.before_websocket(_open_session)

    # Session initialization
    if app.config.get("SESSION_TYPE") == "redis":
        session.init_app(app)
    # For non-redis, fall back to Quart's built-in cookie sessions

    # CSRF token for POSTs outside quart-security templates (e.g. logout form).
    # Uses the library's own get-or-create so tokens stay in sync.
    app.jinja_env.globals["csrf_token"] = csrf_token

    return None


def register_blueprints(app):
    app.register_blueprint(bp_user)
    app.register_blueprint(public)
    app.register_blueprint(portal)
    app.register_blueprint(ws_bp)
    if agent_login_enabled(app):
        app.register_blueprint(bp_agent_login)
    return None


@functools.cache
def _static_digest(path, _mtime_ns):
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def register_static_versioning(app):
    """Version `url_for('static', ...)` by content so a deploy never serves stale JS.

    Unversioned files carry no cache lifetime, so browsers keep them heuristically
    and an old component can blank every page until a hard reload.
    """

    @app.url_defaults
    def _version_static(endpoint, values):
        if endpoint == "static" and "filename" in values:
            path = app.static_file(values["filename"])
            if path is None:
                raise FileNotFoundError(f"no static file {values['filename']}")
            values["v"] = _static_digest(path, path.stat().st_mtime_ns)

    def own_static(filename):
        """URL of a static file the app ships itself, or None for stk's or none."""
        path = app.static_file(filename)
        if path and not path.is_relative_to(Path(__file__).parent):
            return url_for("static", filename=filename)

    app.jinja_env.globals["own_static"] = own_static

    def own_brand():
        """Whether the app has a logo: its own templates/_brand.html."""
        brand = app.jinja_env.get_template("_brand.html").filename
        return not Path(brand).is_relative_to(Path(__file__).parent)

    app.jinja_env.globals["own_brand"] = own_brand

    def _digest_of(filename):
        path = app.static_file(filename)
        return path and _static_digest(path, path.stat().st_mtime_ns)

    @app.after_request
    async def _cache_static(response):
        if request.path.startswith(f"{app.static_url_path}/"):
            if quart_session.modified:
                # This response sets or clears a session cookie; a shared cache
                # must never replay it to someone else.
                policy = "private, no-store"
            elif (
                response.status_code == 200
                and request.endpoint == "static"
                and request.args.get("v") == _digest_of(request.view_args["filename"])
            ):
                # Only the version this instance would link to: during a rolling
                # deploy an old instance must not pin old bytes under a new URL.
                policy = "public, max-age=31536000, immutable"
            else:
                policy = "no-cache"
            response.headers["Cache-Control"] = policy
        return response

    cached = None

    def import_map():
        """Map each module's plain URL to its versioned one, so a module imported by
        another module (`import "./x.js"`) is fresh after a deploy too."""
        nonlocal cached
        if cached is not None:
            return cached
        names = sorted(
            {
                path.relative_to(folder).as_posix()
                for folder in app.static_folders
                for path in folder.rglob("*")
                if path.suffix in (".js", ".mjs")
            }
        )
        imports = {
            f"{app.static_url_path}/{name}": url_for("static", filename=name)
            for name in names
        }
        body = json.dumps({"imports": imports}).replace("</", "<\\/")
        html = Markup(f'<script type="importmap">{body}</script>')
        # Files change under a running server only where templates reload too.
        if not app.config["TEMPLATES_AUTO_RELOAD"]:
            cached = html
        return html

    app.jinja_env.globals["import_map"] = import_map


CORE_NAVIGATION_START = [
    {"title": "Dashboard", "icon": "ti ti-home", "to": "/dashboard"},
]
CORE_NAVIGATION_END = [
    {"heading": "Account"},
    {
        "title": "Security",
        "icon": "ti ti-shield-lock",
        "to": "/tf-setup",
        "match": ["/change", "/mf-recovery-codes", "/wan-register"],
    },
    {"title": "Agent tokens", "icon": "ti ti-robot", "to": "/tokens/"},
    {"heading": "Administration", "role": "admin"},
    {"title": "Users", "icon": "ti ti-users", "to": "/users", "role": "admin"},
    {"title": "Roles", "icon": "ti ti-shield", "to": "/roles", "role": "admin"},
    {
        "title": "Activity",
        "icon": "ti ti-history",
        "to": "/activities",
        "role": "admin",
    },
    {"title": "Jobs", "icon": "ti ti-list-check", "to": "/jobs", "role": "admin"},
]


def register_navigation(app):
    app.jinja_env.globals["stk_navigation"] = lambda: [
        *CORE_NAVIGATION_START,
        *app.navigation,
        *(
            entry
            for entry in CORE_NAVIGATION_END
            # Agent Tokens only for apps that opted in with `stk.mcp`.
            if entry.get("to") != "/tokens/" or "stk.mcp" in app.extensions
        ),
    ]
    # The app's entries alone, for a layout that draws its own sidebar.
    app.jinja_env.globals["app_navigation"] = lambda: app.navigation


def register_errorhandlers(app):
    import logging

    logger = logging.getLogger(__name__)

    def _is_api_request():
        return (
            request.path.startswith("/api/")
            or request.accept_mimetypes.best == "application/json"
        )

    @app.errorhandler(Exception)
    async def handle_exception(error):
        db_session = g.pop("db_session", None)
        if db_session is not None:
            try:
                # Detach loaded instances first so rollback doesn't expire them;
                # error templates still read current_user after the session closes.
                db_session.expunge_all()
                await db_session.rollback()
            except Exception:
                logger.warning(
                    "Failed to rollback session during error handling", exc_info=True
                )
            finally:
                await db_session.close()

        # Only HTTP errors carry a status; SQLAlchemy errors also have a .code ("e3q8").
        code = error.code if isinstance(error, HTTPException) else 500
        if code == 500:
            logger.exception("Unhandled exception")

        if _is_api_request():
            return {
                "message": "Internal server error"
                if code == 500
                else getattr(error, "description", "Request failed")
            }, code
        # Codes without a template of their own (400, 403, 405, ...) say what they are.
        return await render_template(
            [f"{code}.html", "error.html"],
            code=code,
            name=getattr(error, "name", ""),
            description=getattr(error, "description", ""),
        ), code

    async def render_error(error):
        error_code = getattr(error, "code", 500)
        if _is_api_request():
            return {
                "message": error.name if hasattr(error, "name") else "Error"
            }, error_code
        return await render_template([f"{error_code}.html", "500.html"]), error_code

    for errcode in [401, 404, 500]:
        app.errorhandler(errcode)(render_error)
    return None
