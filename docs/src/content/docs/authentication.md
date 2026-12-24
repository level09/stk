---
title: "Authentication"
description: "User authentication and security features in stk"
sidebar:
  label: "Authentication"
---

## Overview

stk builds authentication on quart-security: session auth, roles, TOTP two-factor, WebAuthn passkeys, recovery codes, and opt-in Google and GitHub OAuth. Production requirements are in [SECURITY.md](https://github.com/level09/stkit/blob/master/SECURITY.md); the [deployment guide](/deployment) covers the settings you must set.

## Accounts and passwords

Public password registration is disabled by default. Set `SECURITY_REGISTERABLE=true` only if your app needs it; it then needs `MAIL_SERVER` and `STK_PUBLIC_URL`, because each new account signs in only after its owner confirms through the emailed link (24 hours, single use). The link opens a page with a confirm button, so a mail scanner opening it confirms nothing. Until then a login fails with the same message as a wrong password, and registering an email that already has an account looks exactly like a new sign-up, so neither form reveals which emails have accounts. The existing owner gets an email saying someone tried. `SECURITY_CONFIRMABLE=false` allows sign-up without confirmation, which gives up that protection. Create users from the CLI instead:

```bash
uv run stk install                          # admin user with the admin role
uv run stk create -e user@example.com       # prompts for a password
uv run stk add-role -e user@example.com -r editor
uv run stk reset -e user@example.com        # prompts for a new password
```

Emails are stored trimmed, lowercased and Unicode-normalized (`quart_security.normalize_email`), and login, the CLI and OAuth match them the same way, so `Ada@Example.com` and `ada@example.com` are one account, as are `bob@münchen.de` and `bob@xn--mnchen-3ya.de`. Passwords are normalized too, so one typed in decomposed Unicode matches the same password set in composed form. Rows stored with capitals before 17.2.1 still sign in; if two of them differ only by case, login fails until you merge or rename one.

New passwords are hashed with Argon2id and default to a minimum of 15 characters, including passwords set by the CLI. Set `SECURITY_PASSWORD_LENGTH_MIN` in the app config to change this. Existing passwords continue to work. Legacy hashes still verify and are upgraded on login. Until a legacy hash is upgraded, a failed login for that account takes a different time than one for an unknown email, so if you import hashes from another system, make those users reset their passwords. Web password creation and reset also check the password against the Have I Been Pwned breach service; if that service is unreachable the password is accepted, so monitor for those failures.

A page that requires login sends the visitor to `/login?next=<page>`, and they land back on that page after signing in, including through 2FA and passkeys. Only same-site paths are followed, and only a GET records its page: a form posted after the session expired goes to plain `/login`. A signed-in user who opens `/login` is sent straight on. A signed-out request that is not a page visit (an EventSource, or a fetch whose `Sec-Fetch-Mode` is not `navigate` or whose `Accept` lacks HTML) gets 401 instead, so a background call never decides where the next sign-in lands.

With `MAIL_SERVER` and `STK_PUBLIC_URL` set, users can reset a forgotten password at `/reset`. The form answers the same whether or not the email has an account, and the link goes to the address stored on the account. It works once, for one hour, and stops working if the password changes in the meantime; opening it does not use it up, so mail scanners cannot spend it. A reset signs out every session, revokes MCP tokens, unlocks the account, confirms its email and sends a notice. An admin changing a user's email also signs out every session and revokes MCP tokens, so reset and confirmation links sent to the old address stop working. Links in these emails come from `STK_PUBLIC_URL`, never the request's Host header. Accounts made by the CLI, the admin pages, OAuth or code count as confirmed, and upgrading to 17.3 marks every existing account confirmed (`stk_0007`).

After 5 failed logins an account is locked for 15 minutes (quart-security's `SECURITY_LOGIN_MAX_ATTEMPTS` and `SECURITY_LOCKOUT_MINUTES` defaults). A locked account gets the same login error as a wrong password, so the lock does not reveal that the account exists; a password reset clears it.

## Two-factor and passkeys

TOTP authenticator apps are the enabled second factor. Three single-use recovery codes are generated per user, hashed at rest, and shown only once. WebAuthn passkeys work as a first factor or as a second factor. Changing the password, managing 2FA, recovery codes or passkeys, and creating an MCP token require a fresh session: a sign-in within the last 60 minutes. An older session opening one of those pages goes to `/verify?next=<page>`, enters its password or uses a passkey, and lands back on the page. Wrong passwords there count toward the login lockout. A user with neither (OAuth only) is offered a sign-out to sign in again. An API call to a fresh-only endpoint gets 401; the token page answers it by sending the user to `/verify`.

TOTP seeds are encrypted at rest. By default the key is derived from `SECRET_KEY`, so changing `SECRET_KEY` breaks existing 2FA unless you keep the old key. For independent rotation, set `SECURITY_TOTP_ENCRYPTION_KEYS` to a comma-separated list of Fernet keys, newest first:

```bash
uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

The first key encrypts new data and every listed key can decrypt. After upgrading or rotating keys, run `uv run stk protect-mfa` to encrypt legacy seeds and re-encrypt existing ones with the current key. Store the keys separately from database backups. A wrong key fails closed.

Passkeys need `SECURITY_WAN_RP_ID` set to your DNS name and `SECURITY_WAN_EXPECTED_ORIGIN` set to your HTTPS origin.

Set `SECURITY_WAN_PREFER_ML_DSA=True` to offer post-quantum passkeys. Enrollment then asks for ML-DSA-44, ML-DSA-65 or ML-DSA-87 first and keeps the classical algorithms after them, so an authenticator without ML-DSA enrolls as before. Passkeys enrolled earlier keep working, and the setting changes only new enrollments.

## OAuth

Google and GitHub login are off until enabled:

```bash
GOOGLE_AUTH_ENABLED=true
GOOGLE_OAUTH_CLIENT_ID=your_client_id
GOOGLE_OAUTH_CLIENT_SECRET=your_client_secret

GITHUB_AUTH_ENABLED=true
GITHUB_OAUTH_CLIENT_ID=your_client_id
GITHUB_OAUTH_CLIENT_SECRET=your_client_secret
```

Callbacks are `/login/google/callback` and `/login/github/callback`, built from `STK_PUBLIC_URL` when it is set. Requested scopes are `openid profile email` for Google and `read:user user:email` for GitHub. Each login uses single-use state and PKCE. Only verified provider emails are accepted, a matching local email is never linked automatically, and a user with local 2FA must still complete it. Locked accounts cannot sign in through OAuth either.

## Protecting routes

```python
from quart_security import auth_required, roles_required


@app.route("/admin")
@auth_required("session")
@roles_required("admin")
async def admin_dashboard():
    return "Admin only content"
```

To protect a whole blueprint, apply the decorator to its `before_request` hook, as `stk/portal/views.py` does:

```python
@portal.before_request
@auth_required("session")
async def before_request():
    pass
```

## CSRF and logout

Every POST, PUT, PATCH, and DELETE request needs the session CSRF token, in a form field or the `X-CSRFToken` header (`X-CSRF-Token` works too). The shared layout configures Axios for you. Third-party webhooks that have no session can opt out per view with `csrf_exempt` from `stk.security`, placed under the route decorator; such a view must authenticate the caller itself, for example with an HMAC signature.

A browser form sent with a missing or stale token, typically from a page left open while the session changed, is not answered with an error page. stk flashes "That page had expired. Nothing was sent; please try again." and redirects (303) to the page the form was on, which carries a fresh token. The target is the path of a same-host `Referer`, otherwise the form's own path, never another site. Requests under `/api/`, requests that prefer JSON, and JSON bodies still get 400 `Invalid CSRF token`.

Logout is POST-only. Use `layoutMixin.logout()`; a plain link to `/logout` returns 405.

## JSON sign-in

For an app whose frontend signs in over JSON, add `stk.json_auth` to the extensions: `Stk(__name__, config=Config, extensions=[stk.json_auth, ...])` with `import stk.json_auth`. Its routes run the same code as the HTML pages, so lockout, the second factor, session rotation, sign-in records, and the per-IP limits all apply. It adds no table.

| Route | Body | Answer |
|---|---|---|
| `GET /api/auth/csrf` | | `{csrf_token}` |
| `POST /api/auth/signup` | `{email, password, name?}` | `{message}` |
| `POST /api/auth/login` | `{email, password}` | `{status: "signed_in", user, csrf_token}` or `{status: "second_factor"}` |
| `POST /api/auth/second-factor` | `{code}`, from the authenticator app or a recovery code | `{status: "signed_in", user, csrf_token}` |
| `POST /api/auth/logout` | | `{message}` |
| `GET /api/auth/me` | | `{user}`, or 401 when signed out |

Every POST needs the CSRF token, in the `X-CSRFToken` or `X-CSRF-Token` header. Signing in replaces the session, so use the `csrf_token` from that answer afterwards; after a logout, fetch a new one.

A refused sign-in is a 401 with `status` and `message`. `invalid` is a wrong email, password, or code; a locked account answers a password the same way, so it does not reveal which emails exist. `locked` means too many wrong codes, and `expired` means the password step must be repeated. Bad input is a 400, and too many attempts a 429.

Sign-up is 404 until `SECURITY_REGISTERABLE` is on, which needs `MAIL_SERVER` unless `SECURITY_CONFIRMABLE` is off. It creates the account without signing in, and gives the same answer when the email already has one. Users still enroll in 2FA and passkeys, change their password, and reset it on stk's pages. `STK_JSON_AUTH_PREFIX` moves the routes from `/api/auth`; keep it under `/api/` so errors are JSON.

For routes of a different shape, call the functions these use, from `quart_security`: `sign_in`, `verify_second_factor`, `register_account`, and `csrf_token`. [Sign-in with your own routes](/json-api#sign-in-with-your-own-routes) has a full example, including the per-IP limit such routes need. Calling `login_user` yourself skips the second factor and the lockout.

## Deleting users

Deleting a user on the Users page also removes the account's own rows: sign-in records, linked OAuth accounts, passkeys, and anything whose foreign key to `user.id` has `ondelete="CASCADE"`. Audit history, uploaded files, and an app's rows that require a user block it with a 409 and nothing is removed. Switch off **Active** for that user instead, which ends their access and keeps the history. A password change is audit history, so an account that has changed its password can only be deactivated.

## Sessions and rate limits

`PERMANENT_SESSION_LIFETIME` (3600 seconds) is an idle timeout: a session ends an hour after its last request, and requests extend the sign-in record in the database, and the Redis TTL or cookie with it, at most every five minutes. `SECURITY_SESSION_MAX_AGE` (8 hours) ends a session that long after sign-in or the last password re-entry, however active; set it to a `timedelta`, or `None` for no limit. `stk cleanup-sessions` marks `Session` rows created longer ago than that inactive, even when a password re-entry has kept that session signed in. Cookies default to `Secure`, `HttpOnly`, and `SameSite=Lax`, controlled by `SESSION_COOKIE_SECURE`, `SESSION_COOKIE_HTTPONLY`, and `SESSION_COOKIE_SAMESITE`. Sessions are stored in Redis when `REDIS_URL` is set and the `full` extra is installed, otherwise in the cookie. Each login is recorded with IP and device in the `Session` table. `DISABLE_MULTIPLE_SESSIONS=true` logs out other sessions on every login.

Auth endpoints are rate limited per IP with fixed one-minute windows stored in the database, so limits hold across workers. The defaults are 10 authentication attempts and 120 authentication requests per minute, set by the `STK_AUTH_ATTEMPT_LIMIT` and `STK_AUTH_REQUEST_LIMIT` app config values. Limits depend on a trustworthy client IP, so behind a proxy trust forwarded headers only from that proxy.

## Troubleshooting

OAuth failing: check that the callback URL registered with the provider matches `STK_PUBLIC_URL` plus the callback path, and that the provider account has a verified email.

TOTP codes rejected: check the server clock, and that `SECRET_KEY` or `SECURITY_TOTP_ENCRYPTION_KEYS` still holds the key the seeds were encrypted with.

Passkeys failing: `SECURITY_WAN_RP_ID` and `SECURITY_WAN_EXPECTED_ORIGIN` must match the host in the browser.

Logged out too soon: an idle session ends after `PERMANENT_SESSION_LIFETIME` and any session after `SECURITY_SESSION_MAX_AGE`; for Redis sessions, check `REDIS_URL`. Before stk 17.20.0 (quart-security 2.5.0), sessions ended an hour after sign-in however active.
