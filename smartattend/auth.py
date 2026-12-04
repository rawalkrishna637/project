from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from sqlalchemy import func

from .extensions import db
from .models import User
from .utils import get_current_user

bp = Blueprint("auth", __name__)

@bp.route("/login", methods=["GET", "POST"])
def login():
    if get_current_user() is not None:
        return redirect(url_for("main.dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = User.query.filter(
            func.lower(User.username) == username.lower()
        ).first()
        if user is None or not user.active or not user.check_password(password):
            flash("Invalid username or password.", "error")
        else:
            session.clear()
            session["user_id"] = user.id
            next_url = request.args.get("next") or request.form.get("next")
            if next_url and next_url.startswith("/") and not next_url.startswith("//"):
                return redirect(next_url)
            return redirect(url_for("main.dashboard"))

    return render_template("login.html")


@bp.route("/register", methods=["GET", "POST"])
def register():
    if get_current_user() is not None:
        return redirect(url_for("main.dashboard"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        username = request.form.get("username", "").strip()
        security_code = request.form.get("security_code", "").strip()
        requested_role = request.form.get("role")
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")

        errors = []
        if requested_role and requested_role != "teacher":
            errors.append("Only teacher accounts can self-register.")
        if not name:
            errors.append("Full name is required.")
        if not username:
            errors.append("Username is required.")
        elif User.query.filter(
            func.lower(User.username) == username.lower()
        ).first():
            errors.append(f"Username {username} is already taken.")
        if security_code.lower() not in {
            code.lower() for code in current_app.config["TEACHER_REGISTRATION_CODES"]
        }:
            errors.append("The teacher registration code is incorrect.")
        if len(password) < 6:
            errors.append("Password must be at least 6 characters.")
        if password != confirm:
            errors.append("Passwords do not match.")

        if errors:
            for error in errors:
                flash(error, "error")
        else:
            user = User(name=name, username=username, role="teacher")
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            flash("Teacher account created. Sign in with your new credentials.", "success")
            return redirect(url_for("auth.login"))

    return render_template("register.html")


@bp.post("/logout")
def logout():
    session.clear()
    flash("Signed out.", "info")
    return redirect(url_for("auth.login"))
