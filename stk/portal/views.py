from datetime import datetime, timedelta

from quart import Blueprint, g, render_template
from quart_security import auth_required, current_user
from sqlalchemy import func, select

from stk.tasks.models import Job
from stk.user.models import Activity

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
    is_admin = current_user.has_role("admin")
    activity, _ = await Activity.recent(
        8, user_id=None if is_admin else current_user.id
    )
    return await render_template(
        "dashboard.html",
        attention=await _attention(is_admin),
        activity=activity,
        is_admin=is_admin,
    )


async def _attention(is_admin):
    """What this user should act on now, as rows of text and where to do it."""
    rows = []
    if is_admin:
        week_ago = datetime.now() - timedelta(days=7)
        failed = await g.db_session.scalar(
            select(func.count(Job.id)).where(
                Job.status == "failed", Job.updated_at >= week_ago
            )
        )
        if failed:
            rows.append(
                {
                    "title": f"{failed} {'job' if failed == 1 else 'jobs'} failed this week",
                    "text": "Open the list to read each error.",
                    "action": "View jobs",
                    "href": "/jobs",
                }
            )
    if not current_user.tf_primary_method and not current_user.webauthn:
        rows.append(
            {
                "title": "Your account is protected by a password only",
                "text": "Add an authenticator app or a passkey.",
                "action": "Set up",
                "href": "/tf-setup",
            }
        )
    elif current_user.tf_primary_method and not current_user.mf_recovery_codes:
        rows.append(
            {
                "title": "You have no recovery codes",
                "text": "Without them, losing your phone locks you out.",
                "action": "Create codes",
                "href": "/mf-recovery-codes",
            }
        )
    return rows
