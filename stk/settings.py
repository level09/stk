import importlib.util
import os
from datetime import timedelta

from dotenv import find_dotenv, load_dotenv

# Detect optional dependencies (installed via --extra full)
REDIS_AVAILABLE = importlib.util.find_spec("redis") is not None

# The app's .env, found from the working directory: stk itself may live in site-packages.
load_dotenv(find_dotenv(usecwd=True))

# Session configuration - computed at module level
_redis_url = os.environ.get("REDIS_URL") or os.environ.get("REDIS_SESSION")
if REDIS_AVAILABLE and _redis_url:
    _SESSION_TYPE = "redis"
else:
    # No server-side sessions — Quart's built-in cookie sessions will be used
    _SESSION_TYPE = None


class Config:
    # Checked when the app is built, so importing stk needs no environment.
    SECRET_KEY = os.environ.get("SECRET_KEY")
    # Product name and sign-in copy; apps set these instead of editing templates
    APP_NAME = os.environ.get("APP_NAME", "stk")
    APP_TAGLINE = os.environ.get("APP_TAGLINE", "Secure. Scalable. Swift.")
    APP_DESCRIPTION = os.environ.get("APP_DESCRIPTION", "")

    # Unset means SQLite at instance/stk.db, next to the app's package.
    SQLALCHEMY_DATABASE_URI = os.environ.get("SQLALCHEMY_DATABASE_URI")
    # Keyword arguments for the app's engine (create_async_engine).
    SQLALCHEMY_ENGINE_OPTIONS = {}

    STK_PUBLIC_URL = os.environ.get("STK_PUBLIC_URL")

    # security
    SECURITY_REGISTERABLE = (
        os.environ.get("SECURITY_REGISTERABLE", "False").lower() == "true"
    )
    # Self-registered accounts sign in only after confirming their email.
    SECURITY_CONFIRMABLE = (
        os.environ.get("SECURITY_CONFIRMABLE", "True").lower() == "true"
    )
    SECURITY_CHANGEABLE = True
    SECURITY_TRACKABLE = True
    SECURITY_PASSWORD_HASH = "argon2"
    SECURITY_PASSWORD_SALT = os.environ.get("SECURITY_PASSWORD_SALT")
    # quart-security handles email normalization internally

    # Sign-in goes home; "/" decides where a signed-in user belongs.
    SECURITY_POST_LOGIN_VIEW = "/"
    SECURITY_POST_CONFIRM_VIEW = "/"
    SECURITY_POST_REGISTER_VIEW = "/login"

    SECURITY_MULTI_FACTOR_RECOVERY_CODES = True
    SECURITY_MULTI_FACTOR_RECOVERY_CODES_N = 3

    SECURITY_TWO_FACTOR_ENABLED_METHODS = ["authenticator"]
    SECURITY_TWO_FACTOR = True
    _totp_keys = os.environ.get("SECURITY_TOTP_ENCRYPTION_KEYS")
    SECURITY_TOTP_ENCRYPTION_KEYS = _totp_keys.split(",") if _totp_keys else None
    SECURITY_API_ENABLED_METHODS = ["session"]

    SECURITY_FRESHNESS = timedelta(minutes=60)
    SECURITY_PASSWORD_LENGTH_MIN = 15

    SECURITY_TOTP_ISSUER = "stk"

    SECURITY_WAN_RP_ID = os.environ.get("SECURITY_WAN_RP_ID")
    SECURITY_WAN_EXPECTED_ORIGIN = os.environ.get("SECURITY_WAN_EXPECTED_ORIGIN")
    SECURITY_WEBAUTHN = True
    SECURITY_WAN_ALLOW_AS_FIRST_FACTOR = True
    SECURITY_WAN_ALLOW_AS_MULTI_FACTOR = True
    SECURITY_WAN_PREFER_ML_DSA = (
        os.environ.get("SECURITY_WAN_PREFER_ML_DSA", "False").lower() == "true"
    )

    # Session configuration (quart-session for Redis, Quart cookie sessions otherwise)
    SESSION_TYPE = _SESSION_TYPE
    SESSION_URI = _redis_url  # quart-session auto-creates async redis from URI
    SESSION_KEY_PREFIX = "session:"
    # quart-session's signer emits a bytes cookie value that modern werkzeug
    # rejects (500 on login); random session ids don't need signing
    SESSION_USE_SIGNER = False
    PERMANENT_SESSION_LIFETIME = 3600
    SESSION_COOKIE_SECURE = (
        os.environ.get("SESSION_COOKIE_SECURE", "True").lower() == "true"
    )
    SECURITY_COOKIE_SECURE = SESSION_COOKIE_SECURE
    SESSION_COOKIE_HTTPONLY = (
        os.environ.get("SESSION_COOKIE_HTTPONLY", "True").lower() == "true"
    )
    SESSION_COOKIE_SAMESITE = os.environ.get("SESSION_COOKIE_SAMESITE", "Lax")

    # Session management
    DISABLE_MULTIPLE_SESSIONS = (
        os.environ.get("DISABLE_MULTIPLE_SESSIONS", "False").lower() == "true"
    )
    # Test-only browser session handoff for agent-driven development.
    STK_ENV = os.environ.get("STK_ENV", "production")
    # App config keys that must be set when STK_ENV is production, checked at startup.
    STK_REQUIRED_IN_PRODUCTION = ()
    STK_ENABLE_AGENT_LOGIN = (
        os.environ.get("STK_ENABLE_AGENT_LOGIN", "False").lower() == "true"
        or os.environ.get("STK_ENABLE_AGENT_LOGIN") == "1"
    )
    STK_AGENT_LOGIN_MAX_TTL_SECONDS = int(
        os.environ.get("STK_AGENT_LOGIN_MAX_TTL_SECONDS", "60")
    )

    # Email settings (used by aiosmtplib via AsyncMailUtil)
    # Empty means unset, so a blank MAIL_SERVER= in .env leaves mail off.
    MAIL_SERVER = os.environ.get("MAIL_SERVER") or None
    # Implicit TLS on 465 by default; 587 relays use MAIL_USE_SSL=False, MAIL_USE_TLS=True.
    MAIL_PORT = int(os.environ.get("MAIL_PORT", "465"))
    MAIL_USE_SSL = os.environ.get("MAIL_USE_SSL", "True").lower() == "true"
    MAIL_USE_TLS = os.environ.get("MAIL_USE_TLS", "False").lower() == "true"
    MAIL_USERNAME = os.environ.get("MAIL_USERNAME")
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD")
    SECURITY_EMAIL_SENDER = os.environ.get("SECURITY_EMAIL_SENDER", "info@domain.com")
    # Password reset by email. Unset: on once MAIL_SERVER and STK_PUBLIC_URL are.
    SECURITY_RECOVERABLE = (
        os.environ["SECURITY_RECOVERABLE"].lower() == "true"
        if "SECURITY_RECOVERABLE" in os.environ
        else None
    )
    SECURITY_SEND_PASSWORD_CHANGE_EMAIL = False

    # Google OAuth Settings
    GOOGLE_AUTH_ENABLED = (
        os.environ.get("GOOGLE_AUTH_ENABLED", "False").lower() == "true"
    )
    GOOGLE_OAUTH_CLIENT_ID = os.environ.get("GOOGLE_OAUTH_CLIENT_ID")
    GOOGLE_OAUTH_CLIENT_SECRET = os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET")
    GOOGLE_OAUTH_REDIRECT_URI = os.environ.get(
        "GOOGLE_OAUTH_REDIRECT_URI"
    )  # Let the OAuth handler construct it dynamically
    OAUTHLIB_INSECURE_TRANSPORT = os.environ.get("OAUTHLIB_INSECURE_TRANSPORT", "0")

    # GitHub OAuth Settings
    GITHUB_AUTH_ENABLED = (
        os.environ.get("GITHUB_AUTH_ENABLED", "False").lower() == "true"
    )
    GITHUB_OAUTH_CLIENT_ID = os.environ.get("GITHUB_OAUTH_CLIENT_ID")
    GITHUB_OAUTH_CLIENT_SECRET = os.environ.get("GITHUB_OAUTH_CLIENT_SECRET")


class TestingConfig(Config):
    """Base for test configs. `.env` loads at import, so without these pins a
    developer's Redis, mail, OAuth, passkey, or agent login settings reach every
    test."""

    TESTING = True
    STK_ENV = "testing"
    SQLALCHEMY_DATABASE_URI = "sqlite+aiosqlite:///:memory:"
    # The app's options are for its own driver: asyncpg's server_settings would
    # reach aiosqlite here and fail. A test that needs some passes them itself.
    SQLALCHEMY_ENGINE_OPTIONS = {}
    SESSION_TYPE = None
    SESSION_URI = None
    SECURITY_COOKIE_SECURE = False
    SECURITY_PASSWORD_BREACH_CHECK = False
    SECURITY_REGISTERABLE = False
    QUART_RATE_LIMITER_ENABLED = False
    DISABLE_MULTIPLE_SESSIONS = False
    STK_ENABLE_AGENT_LOGIN = False
    STK_AGENT_LOGIN_MAX_TTL_SECONDS = 60
    SECURITY_WAN_RP_ID = None
    SECURITY_WAN_EXPECTED_ORIGIN = None
    MAIL_SERVER = None
    SECURITY_RECOVERABLE = False
    GOOGLE_AUTH_ENABLED = False
    GITHUB_AUTH_ENABLED = False
