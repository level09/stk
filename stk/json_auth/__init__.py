"""Sign-in as JSON: opt in with `extensions=[stk.json_auth, ...]`.

The routes in `stk.json_auth.views` call the same quart-security functions as the
HTML pages. See docs/src/content/docs/authentication.md#json-sign-in.
"""


def init_app(app):
    from stk.json_auth.views import bp

    prefix = app.config.setdefault("STK_JSON_AUTH_PREFIX", "/api/auth")
    app.register_blueprint(bp, url_prefix=prefix)
