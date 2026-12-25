import datetime
import json
import logging
from uuid import uuid4

from quart import Blueprint, Response, current_app, g, render_template, request, session
from quart_security import (
    auth_required,
    current_user,
    password_changed,
    roles_required,
    tf_profile_changed,
    user_authenticated,
    user_logged_out,
)
from quart_security.password import hash_password_async
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError

from stk.security import check_password_policy
from stk.tasks.models import Job
from stk.user.models import Activity, Base, OAuth, Role, Session, User
from stk.utils.listing import sort_by

log = logging.getLogger(__name__)

bp_user = Blueprint("users", __name__, static_folder="../static")

PER_PAGE = 25


@bp_user.before_request
@auth_required("session")
@roles_required("admin")
async def before_request():
    pass


@bp_user.route("/users/")
async def users():
    result = await g.db_session.execute(select(Role))
    roles = [r.to_dict() for r in result.scalars().all()]
    return await render_template("cms/users.html", roles=roles)


@bp_user.route("/api/users")
async def api_user():
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", PER_PAGE, type=int)

    search = request.args.get("search", "").strip()

    query = select(User)
    if search:
        query = query.where(
            or_(
                User.name.icontains(search, autoescape=True),
                User.email.icontains(search, autoescape=True),
            )
        )
    total = await g.db_session.scalar(
        select(func.count()).select_from(query.subquery())
    )

    # The list shows the email of a user without a name.
    shown_name = func.coalesce(func.nullif(User.name, ""), User.email)
    query = sort_by(query, {"name": shown_name, "active": User.active}, User.id)
    result = await g.db_session.execute(
        query.offset((page - 1) * per_page).limit(per_page)
    )
    items = [user.to_dict() for user in result.scalars().all()]

    response_data = {"items": items, "total": total, "perPage": per_page}
    return Response(json.dumps(response_data), content_type="application/json")


@bp_user.post("/api/user/")
async def api_user_create():
    json_data = await request.json
    user_data = json_data.get("item", {})
    if "password" in user_data:
        await check_password_policy(user_data["password"])
    user = User()
    await user.from_dict(user_data)
    user.confirmed_at = datetime.datetime.now()
    g.db_session.add(user)
    try:
        await g.db_session.flush()
        await g.db_session.refresh(user, ["roles"])
        await Activity.register(current_user.id, "User Create", user.to_dict())
        await g.db_session.commit()
        return {"message": "User successfully created!"}
    except Exception:
        await g.db_session.rollback()
        log.exception("Error creating user")
        return {"message": "Error creating user"}, 412


@bp_user.post("/api/user/<int:id>")
async def api_user_update(id):
    user = await g.db_session.get(User, id)
    if user is None:
        return {"message": "User not found"}, 404
    json_data = await request.json
    user_data = json_data.get("item", {})
    if "password" in user_data:
        await check_password_policy(user_data["password"])
    old_user_data = user.to_dict()
    try:
        await user.from_dict(user_data)
        await g.db_session.flush()
        await g.db_session.refresh(user, ["roles"])
        await Activity.register(
            current_user.id,
            "User Update",
            {"old": old_user_data, "new": user.to_dict()},
        )
        await g.db_session.commit()
        return {"message": "User successfully updated!"}
    except Exception:
        await g.db_session.rollback()
        log.exception("Error updating user")
        return {"message": "Error updating user"}, 412


@bp_user.post("/api/user/<int:id>/reset-password")
async def api_user_reset_password(id):
    user = await g.db_session.get(User, id)
    if user is None:
        return {"message": "User not found"}, 404
    json_data = await request.json
    password = json_data.get("password", "")
    await check_password_policy(password)
    try:
        user.password = await hash_password_async(password)
        user.password_set = True
        user.fs_uniquifier = uuid4().hex
        await Activity.register(
            current_user.id,
            "Admin Password Reset",
            {"target_user": user.email},
        )
        await g.db_session.commit()
        return {"message": "Password reset successfully"}
    except Exception:
        await g.db_session.rollback()
        log.exception("Error resetting password")
        return {"message": "Error resetting password"}, 412


async def _clear_references(user):
    """Delete the rows that go with an account, or return False, deleting nothing,
    when a row that must outlive it (history, a file, an app's record) names it.

    SQLite does not enforce foreign keys here, so this cannot wait for its error.
    """
    owned = []
    for table in Base.metadata.sorted_tables:
        for key in table.foreign_keys:
            if key.column is not User.__table__.c.id:
                continue
            rows = key.parent == user.id
            if (
                table in (Session.__table__, OAuth.__table__)
                or key.ondelete == "CASCADE"
            ):
                owned.append(delete(table).where(rows))
            # The ORM clears role links itself, and a nullable reference can go.
            elif table is not User.roles.property.secondary and not key.parent.nullable:
                if await g.db_session.scalar(select(key.parent).where(rows).limit(1)):
                    return False
    for statement in reversed(owned):
        await g.db_session.execute(statement)
    return True


@bp_user.route("/api/user/<int:id>", methods=["DELETE"])
async def api_user_delete(id):
    user = await g.db_session.get(User, id)
    if user is None:
        return {"message": "User not found"}, 404
    user_data = user.to_dict()
    in_use = (
        {
            "message": "This user has history or records that must stay."
            " Edit the user and switch off Active instead."
        },
        409,
    )
    try:
        if not await _clear_references(user):
            return in_use
        await g.db_session.delete(user)
        await Activity.register(current_user.id, "User Delete", user_data)
        await g.db_session.commit()
        return {"message": "User successfully deleted!"}
    except IntegrityError:
        await g.db_session.rollback()
        return in_use
    except Exception:
        await g.db_session.rollback()
        log.exception("Error deleting user")
        return {"message": "Error deleting user"}, 412


@bp_user.route("/roles/")
async def roles():
    return await render_template("cms/roles.html")


@bp_user.route("/api/roles", methods=["GET"])
async def api_roles():
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", PER_PAGE, type=int)

    count_result = await g.db_session.execute(select(func.count()).select_from(Role))
    total = count_result.scalar()

    result = await g.db_session.execute(
        sort_by(
            select(Role),
            {"name": Role.name, "description": Role.description},
            Role.id,
        )
        .offset((page - 1) * per_page)
        .limit(per_page)
    )
    items = [role.to_dict() for role in result.scalars().all()]

    response_data = {"items": items, "total": total, "perPage": per_page}
    return Response(json.dumps(response_data), content_type="application/json")


@bp_user.route("/api/role/", methods=["POST"])
async def api_role_create():
    json_data = await request.json
    role_data = json_data.get("item", {})
    role = Role()
    role.from_dict(role_data)
    g.db_session.add(role)
    try:
        await g.db_session.flush()
        await Activity.register(current_user.id, "Role Create", role.to_dict())
        await g.db_session.commit()
        return {"message": "Role successfully created!"}
    except Exception:
        await g.db_session.rollback()
        log.exception("Error creating role")
        return {"message": "Error creating role"}, 412


@bp_user.post("/api/role/<int:id>")
async def api_role_update(id):
    role = await g.db_session.get(Role, id)
    if role is None:
        return {"message": "Role not found"}, 404
    old_role_data = role.to_dict()
    json_data = await request.json
    role_data = json_data.get("item", {})
    try:
        role.from_dict(role_data)
        await Activity.register(
            current_user.id,
            "Role Update",
            {"old": old_role_data, "new": role.to_dict()},
        )
        await g.db_session.commit()
        return {"message": "Role successfully updated!"}
    except Exception:
        await g.db_session.rollback()
        log.exception("Error updating role")
        return {"message": "Error updating role"}, 412


@bp_user.route("/api/role/<int:id>", methods=["DELETE"])
async def api_role_delete(id):
    role = await g.db_session.get(Role, id)
    if role is None:
        return {"message": "Role not found"}, 404
    role_data = role.to_dict()
    try:
        await g.db_session.delete(role)
        await Activity.register(current_user.id, "Role Delete", role_data)
        await g.db_session.commit()
        return {"message": "Role successfully deleted!"}
    except Exception:
        await g.db_session.rollback()
        log.exception("Error deleting role")
        return {"message": "Error deleting role"}, 412


@bp_user.route("/activities/")
async def activities():
    return await render_template("cms/activities.html")


@bp_user.route("/api/activities")
async def api_activities():
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", PER_PAGE, type=int)
    search = request.args.get("search", "").strip()
    items, total = await Activity.recent(per_page, (page - 1) * per_page, search=search)
    response_data = {"items": items, "total": total, "perPage": per_page}
    return Response(json.dumps(response_data), content_type="application/json")


@bp_user.route("/jobs/")
async def jobs():
    return await render_template("cms/jobs.html")


@bp_user.route("/api/jobs")
async def api_jobs():
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", PER_PAGE, type=int)
    status = request.args.get("status")

    query = select(Job)
    if status:
        query = query.where(Job.status == status)
    total = (
        await g.db_session.execute(select(func.count()).select_from(query.subquery()))
    ).scalar()

    columns = ("name", "status", "attempts", "run_after", "updated_at")
    query = sort_by(
        query, {name: getattr(Job, name) for name in columns}, Job.id.desc()
    )
    result = await g.db_session.execute(
        query.offset((page - 1) * per_page).limit(per_page)
    )
    items = [job.to_dict() for job in result.scalars().all()]

    response_data = {"items": items, "total": total, "perPage": per_page}
    return Response(json.dumps(response_data), content_type="application/json")


# --- Signal Handlers ---


@user_authenticated.connect
async def user_authenticated_handler(app, user, authn_via, **extra_args):
    """Handle user authentication - create session record and check for new IP."""
    session_data = {
        "user_id": user.id,
        "session_token": session["_id"],
        "ip_address": request.remote_addr,
        "meta": {
            "browser": request.user_agent.browser,
            "browser_version": request.user_agent.version,
            "os": request.user_agent.platform,
            "device": request.user_agent.string,
        },
    }

    await Session.create_session(**session_data)
    await g.db_session.commit()

    if user.last_login_ip and user.current_login_ip != user.last_login_ip:
        await Activity.register(
            user.id,
            "Login from new IP",
            {"old_ip": user.last_login_ip, "new_ip": user.current_login_ip},
        )
        await g.db_session.commit()

    if current_app.config.get("DISABLE_MULTIPLE_SESSIONS", False):
        await user.logout_other_sessions(session_data["session_token"])
        await g.db_session.commit()


@password_changed.connect
async def after_password_change(sender, user, **extra_args):
    """Log password change and mark password as user-set."""
    user.password_set = True
    g.db_session.add(user)
    await Activity.register(user.id, "Password Changed", {"email": user.email})
    await g.db_session.commit()


@tf_profile_changed.connect
async def after_tf_profile_change(sender, user, **extra_args):
    """Log 2FA profile changes."""
    await Activity.register(
        user.id,
        "Two-Factor Profile Changed",
        {"email": user.email, "method": user.tf_primary_method},
    )
    await g.db_session.commit()


@user_logged_out.connect
async def user_logged_out_handler(app, user, **extra_args):
    """Clear session on logout."""
    token = session.get("_id")
    if token:
        stmt = (
            Session.__table__.update()
            .where(Session.session_token == token)
            .where(Session.is_active == True)  # noqa: E712
            .values(is_active=False)
        )
        await g.db_session.execute(stmt)
        await g.db_session.commit()
    session.clear()
