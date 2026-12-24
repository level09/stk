---
title: "Build a JSON API app"
description: "Sign-in, owned rows, uploads, limits, public endpoints, settings, tests and the production command for an app with its own frontend"
---

For an app whose frontend talks JSON to stk: a mobile app, a single-page app, another service's UI. This page is enough to build one without reading stk's source. The example keeps bookings that belong to the user who made them.

## The extension

`uv run stk new booking` writes an admin-only module with a page. For a JSON API, write the package yourself. Three files, then list it in `myapp/app.py` with stk's JSON sign-in: `extensions = [stk.json_auth, booking]`, with `import stk.json_auth` and `from myapp import booking`.

```python
# myapp/booking/__init__.py
def init_app(app):
    from myapp.booking.views import bp

    app.register_blueprint(bp)
```

```python
# myapp/booking/models.py
from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String
from stk.extensions import Base


class Booking(Base):
    __tablename__ = "booking"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("user.id"), nullable=False, index=True)
    room = Column(String(100), nullable=False)
    created_at = Column(DateTime, default=datetime.now, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "room": self.room,
            "created_at": self.created_at.isoformat(),
        }
```

```python
# myapp/booking/views.py
import stk.extensions as ext
from quart import Blueprint, abort, g, request
from quart_security import current_user
from sqlalchemy import func, select
from stk.utils.ratelimit import consume_limit

from myapp.booking.models import Booking

bp = Blueprint("booking", __name__)


@bp.before_request
async def signed_in():
    if not current_user.is_authenticated:
        abort(401)


@bp.get("/api/bookings")
async def list_bookings():
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 25, type=int)
    mine = Booking.user_id == current_user.id
    total = await g.db_session.scalar(
        select(func.count()).select_from(Booking).where(mine)
    )
    rows = await g.db_session.scalars(
        select(Booking)
        .where(mine)
        .order_by(Booking.id)
        .offset((page - 1) * per_page)
        .limit(per_page)
    )
    return {"items": [row.to_dict() for row in rows], "total": total}


@bp.post("/api/bookings")
async def create_booking():
    if not await consume_limit(
        ext.async_session_factory, f"booking:{current_user.id}", limit=30, seconds=60
    ):
        abort(429, description="Too many bookings, try again in a minute")
    room = (await request.json).get("room")
    if not isinstance(room, str) or not 0 < len(room.strip()) <= 100:
        abort(400, description="room is required, at most 100 characters")
    booking = Booking(user_id=current_user.id, room=room.strip())
    g.db_session.add(booking)
    await g.db_session.commit()
    return booking.to_dict(), 201


@bp.delete("/api/bookings/<int:id>")
async def delete_booking(id):
    booking = await g.db_session.get(Booking, id)
    # Someone else's row answers like a missing one.
    if booking is None or booking.user_id != current_user.id:
        abort(404)
    await g.db_session.delete(booking)
    await g.db_session.commit()
    return "", 204
```

Then create its table: `uv run stk db revision -m "add booking"` and `uv run stk db upgrade`.

A route is public unless something checks the user, so put the check on the blueprint. `@auth_required("session")` works too. It answers 401, except that a browser opening the URL as a page, such as a download link, goes to `/login`.

## What stk already does

Leave these to stk. Do not replace or reorder its request hooks.

| | |
|---|---|
| Sign-in | `stk.json_auth` serves csrf, signup, login, second factor, logout and me under `/api/auth`: [JSON sign-in](/authentication#json-sign-in). Lockout and 2FA are included. For other paths or answers, see [below](#sign-in-with-your-own-routes). |
| CSRF | Every POST, PUT, PATCH and DELETE needs the session's token in `X-CSRFToken` or `X-CSRF-Token`, or gets a 400. `@csrf_exempt` is only for callers without a session, such as a signed webhook. |
| Bodies | Under `/api/`, a JSON body is an object, and `await request.json` answers 400 when there is none. Uploads and requests without a body pass. |
| Errors | `abort(code, description="...")` under `/api/` answers `{"message": "..."}`. 401 and 404 always say `Unauthorized` and `Not Found`; return `{"message": "..."}, 404` for your own text. An unhandled exception rolls back `g.db_session` and answers a 500 without details. |
| Paging | `page` and `per_page` under `/api/` are integers, `per_page` from 1 to 100, or a 400. |
| Signed out | stk's own `/api/` routes, and `@auth_required` under `/api/`, answer 401 to scripts and `fetch`. A browser opening the URL as a page goes to `/login` and comes back. |
| Host | With `STK_PUBLIC_URL` set, any other `Host` gets a 400, except on `/health`. |

`current_user` has `id`, `email`, `name`, `roles`, `is_authenticated` and `has_role("admin")`.

## Sign-in with your own routes

When a frontend already expects other paths or answers, write those routes on the functions `stk.json_auth` uses and leave that module out. Lockout, session rotation and the second factor still apply. The per-IP limits do not: they cover stk's own routes only, so the blueprint sets one.

```python
# myapp/account/views.py
import stk.extensions as ext
from quart import Blueprint, abort, current_app, request
from quart_security import (
    SignIn,
    csrf_token,
    current_user,
    register_account,
    sign_in,
    verify_second_factor,
)
from stk.utils.ratelimit import consume_limit

bp = Blueprint("account", __name__, url_prefix="/api/session")


@bp.before_request
async def limit_attempts():
    key = f"account:{request.remote_addr}"
    if request.method == "POST" and not await consume_limit(
        ext.async_session_factory, key, limit=30, seconds=60
    ):
        abort(429)


async def text(*names):
    body = await request.json
    values = [body.get(name) for name in names]
    if not all(isinstance(value, str) and 0 < len(value) <= 1024 for value in values):
        abort(400, description=f"Required: {', '.join(names)}")
    return values


def answer(result):
    if result is SignIn.SIGNED_IN:
        # Signing in replaced the session, and the CSRF token with it.
        return {"email": current_user.email, "csrf_token": csrf_token()}
    # SECOND_FACTOR, INVALID, LOCKED or EXPIRED: nobody is signed in yet.
    return {"status": result}, 401


@bp.get("/csrf")
async def csrf():
    return {"csrf_token": csrf_token()}


@bp.post("/open")
async def open_session():
    return answer(await sign_in(*await text("email", "password")))


@bp.post("/code")
async def code():
    return answer(await verify_second_factor(*await text("code")))


@bp.post("/close")
async def close():
    await current_app.extensions["security"].logout_user()
    return "", 204


@bp.post("/register")
async def register():
    if errors := await register_account(*await text("email", "password")):
        return {"message": errors[0]}, 400
    return {"message": "Sign in to continue"}, 202
```

`register_account` reports no error when the email is taken, so sign-up does not reveal who has an account. It answers 404 until `SECURITY_REGISTERABLE` is on.

## Limits

`await consume_limit(factory, key, limit, seconds)` counts one use of `key` and returns `False` once the fixed window is full, across all workers. It opens a second database connection, so call it before the handler's first query or after its commit ([why](/models)). For a caller without a session, use `request.remote_addr` in the key.

## Uploads

Read a multipart file with `(await request.files).get("file")`, a file object with `filename` and `read()`, or `None`. Set `request.max_content_length = 5 * 1024 * 1024` before that line to answer 413 to a larger body; Quart's own cap is `MAX_CONTENT_LENGTH`, 16 MiB. The browser chooses the file's name and type, so trust neither. For stored files with sniffed types, thumbnails and checked downloads, add [`stk.files`](/api#file-uploads) instead of writing your own.

## Public endpoints

Register public routes on a second blueprint without the check. When the URL itself is the secret, make it with `secrets.token_urlsafe(32)`, store only its SHA-256, and give an unknown, expired and revoked one the same 404. Jinja escapes what you pass to `render_template`; a public page that does not extend stk's layout needs no Vue.

stk's own pages (`/login`, `/dashboard/`, `/users`, `/tf-setup`) stay on beside your API. Users enroll in 2FA there and admins manage accounts there. `stk verify` checks that they exist and require sign-in, so an app that closes them fails it.

## Settings that surprise

Set these on `Config` in `myapp/settings.py`:

| Key | Default |
|---|---|
| `SECURITY_REGISTERABLE` | `False`. Turning it on needs `MAIL_SERVER` for confirmation links, or `SECURITY_CONFIRMABLE = False`. |
| `SECURITY_PASSWORD_LENGTH_MIN` | `15` |
| `SECURITY_PASSWORD_BREACH_CHECK` | `True`: a new password is checked against Have I Been Pwned, by hash prefix. |
| `SECURITY_LOGIN_MAX_ATTEMPTS`, `SECURITY_LOCKOUT_MINUTES` | `5` wrong passwords or codes lock the account for `15` minutes. |
| `STK_AUTH_ATTEMPT_LIMIT` | `10` sign-in or sign-up POSTs a minute per IP. Users behind one office address share it. |
| `PERMANENT_SESSION_LIFETIME`, `SECURITY_SESSION_MAX_AGE` | An hour idle, 8 hours in total. |

`.env` is read from the working directory or a parent when stk is imported. A variable that is already set wins over it, and a value written on `Config` wins over both. Where the environment provides every setting, set `PYTHON_DOTENV_DISABLED=1` and no `.env` is read, so there is no need to write settings into code to protect them from one. [Configuration](/configuration) lists every key.

## Tests

`stk.testing` has two helpers:

- `migrated_app(import_name, config, extensions=(), **settings)` is a context manager that yields the app on a throwaway migrated database. `settings` override config keys. The sign-in limits are off unless you pass `QUART_RATE_LIMITER_ENABLED=True`; your own `consume_limit` calls always count.
- `await signed_in_client(app, email)` returns a test client signed in as an existing, active user whose email ends in `@example.com`. It sends the CSRF token itself.

`app.test_client()` is a signed-out visitor.

```python
# tests/test_booking.py
import unittest

import stk.extensions as ext
from stk.testing import migrated_app, signed_in_client
from stk.user.models import User

from myapp.app import extensions
from myapp.settings import Config


class BookingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.app = self.enterContext(migrated_app("myapp.app", Config, extensions))

    async def test_a_booking_is_private(self):
        async with ext.async_session_factory() as db:
            for email in ("lee@example.com", "sam@example.com"):
                db.add(User(email=email, password="unused", active=True))
            await db.commit()
        lee = await signed_in_client(self.app, "lee@example.com")
        sam = await signed_in_client(self.app, "sam@example.com")

        created = await lee.post("/api/bookings", json={"room": "Attic"})
        self.assertEqual(created.status_code, 201)
        url = f"/api/bookings/{(await created.get_json())['id']}"

        self.assertEqual((await sam.delete(url)).status_code, 404)
        self.assertEqual(
            (await (await sam.get("/api/bookings")).get_json())["total"], 0
        )
        self.assertEqual((await lee.delete(url)).status_code, 204)

        visitor = self.app.test_client()
        self.assertEqual((await visitor.get("/api/bookings")).status_code, 401)
```

Run `uv run stk test`, then `uv run stk verify`.

## Production

In the process's environment, not in `.env`, set `PYTHON_DOTENV_DISABLED=1`, `STK_ENV=production`, `QUART_DEBUG=0`, `SESSION_COOKIE_SECURE=True`, `SECRET_KEY`, `SECURITY_PASSWORD_SALT` and `STK_PUBLIC_URL`, then:

```bash
uv run stk db upgrade
uv run uvicorn myapp.app:app --host 127.0.0.1 --port 5000 --proxy-headers --forwarded-allow-ips=127.0.0.1
```

`--forwarded-allow-ips` names your proxy only: the rate limits trust the client address it sends. `uv run stk doctor` with these settings reports anything unsafe. See [Deployment](/deployment).
