from functools import wraps

from flask import abort, g, redirect, request, session, url_for

from .extensions import db
from .models import User


PORTAL_ROLES = ("admin", "teacher", "student")


def get_current_user():
    if "current_user" not in g:
        user_id = session.get("user_id")
        user = db.session.get(User, user_id) if user_id else None
        g.current_user = (
            user if user and user.active and user.role in PORTAL_ROLES else None
        )
    return g.current_user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if get_current_user() is None:
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)

    return wrapped


def roles_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = get_current_user()
            if user is None:
                return redirect(url_for("auth.login", next=request.path))
            if user.role not in roles:
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator


def can_manage_user(actor, target):
    """Admin manages everyone; teachers manage student logins; students manage nobody."""
    if actor is None or target is None:
        return False
    if actor.role == "admin":
        return True
    if actor.role == "teacher":
        return target.role == "student"
    return False


def teacher_can_access_classroom(user, classroom_id):
    if user is None:
        return False
    if user.is_admin:
        return True
    return any(a.classroom_id == classroom_id for a in user.assignments)
