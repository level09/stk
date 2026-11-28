from quart import Blueprint, g, render_template
from quart_security import auth_required
from sqlalchemy import func, select

from stk.user.models import Activity, Role, User

portal = Blueprint("portal", __name__, static_folder="../static")


@portal.before_request
@auth_required("session")
async def before_request():
    pass


@portal.after_request
async def add_header(response):
    response.headers["Cache-Control"] = "private, no-store"
    return response


@portal.route("/dashboard/")
async def dashboard():
    stats = {
        "users": await g.db_session.scalar(select(func.count(User.id))),
        "roles": await g.db_session.scalar(select(func.count(Role.id))),
        "activities": await g.db_session.scalar(select(func.count(Activity.id))),
    }
    return await render_template("dashboard.html", stats=stats)
