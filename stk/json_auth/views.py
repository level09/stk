from quart import Blueprint, abort, current_app, request
from quart_security import (
    SignIn,
    csrf_token,
    current_user,
    register_account,
    sign_in,
    verify_second_factor,
)

bp = Blueprint("json_auth", __name__)

MESSAGES = {
    # One message for every failed sign-in, so it never says which case applied.
    SignIn.INVALID: "Invalid email or password",
    SignIn.LOCKED: "Too many wrong codes. Try again later",
    SignIn.EXPIRED: "Sign in with your password again",
}


async def fields(*names):
    body = await request.get_json(silent=True)
    if not isinstance(body, dict):
        abort(400, description="Expected a JSON object")
    for name in names:
        value = body.get(name)
        # The cap keeps a huge password from tying up the hasher.
        if not isinstance(value, str) or not 0 < len(value) <= 1024:
            abort(400, description=f"{name} is required, at most 1024 characters")
    return [body[name] for name in names]


def signed_in():
    # Signing in replaces the session, and the CSRF token with it.
    return {
        "status": SignIn.SIGNED_IN,
        "user": current_user.to_dict(),
        "csrf_token": csrf_token(),
    }


def refused(result, message=None):
    return {"status": result, "message": message or MESSAGES[result]}, 401


@bp.get("/csrf")
async def csrf():
    return {"csrf_token": csrf_token()}


@bp.post("/signup")
async def signup():
    email, password = await fields("email", "password")
    name = (await request.get_json(silent=True)).get("name") or ""
    if not isinstance(name, str) or len(name) > 255:
        abort(400, description="name is at most 255 characters")
    if errors := await register_account(email, password, name.strip()):
        return {"message": errors[0]}, 400
    # The same answer when the email already has an account.
    if current_app.config.get("SECURITY_CONFIRMABLE"):
        return {"message": "Check your email to confirm your account"}
    return {"message": "Registration successful. Sign in"}


@bp.post("/login")
async def login():
    result = await sign_in(*await fields("email", "password"))
    if result is SignIn.SIGNED_IN:
        return signed_in()
    if result is SignIn.SECOND_FACTOR:
        return {"status": result}
    return refused(result)


@bp.post("/second-factor")
async def second_factor():
    result = await verify_second_factor(*await fields("code"))
    if result is SignIn.SIGNED_IN:
        return signed_in()
    return refused(result, "Invalid code" if result is SignIn.INVALID else None)


@bp.post("/logout")
async def logout():
    await current_app.extensions["security"].logout_user()
    return {"message": "Signed out"}


@bp.get("/me")
async def me():
    if not current_user.is_authenticated:
        abort(401, description="Sign in required")
    return {"user": current_user.to_dict()}
