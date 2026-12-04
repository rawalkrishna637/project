import base64
from datetime import datetime

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from sqlalchemy import func, or_

from .extensions import db
from .models import (
    AttendanceRecord,
    AttendanceSession,
    AuditLog,
    Classroom,
    CorrectionRequest,
    FaceSample,
    Student,
    Subject,
    TeacherClass,
    User,
)
from .utils import can_manage_user, get_current_user, roles_required

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.get("/students")
@roles_required("admin", "teacher")
def students():
    query = Student.query
    q = request.args.get("q", "").strip()
    classroom_id = request.args.get("class_id", type=int)
    if q:
        query = query.filter(
            or_(Student.usn.ilike(f"%{q}%"), Student.name.ilike(f"%{q}%"))
        )
    if classroom_id:
        query = query.filter_by(classroom_id=classroom_id)
    return render_template(
        "students.html",
        students=query.order_by(Student.usn).all(),
        classrooms=Classroom.query.order_by(Classroom.name).all(),
        q=q,
        class_id=classroom_id,
    )


@bp.route("/students/new", methods=["GET", "POST"])
@roles_required("admin", "teacher")
def student_new():
    classrooms = Classroom.query.order_by(Classroom.name).all()
    if request.method == "POST":
        usn = request.form.get("usn", "").strip().upper()
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        classroom_id = request.form.get("classroom_id", type=int)

        errors = []
        if not usn:
            errors.append("USN / student ID is required.")
        elif Student.query.filter_by(usn=usn).first():
            errors.append(f"A student with USN {usn} already exists.")
        if not name:
            errors.append("Name is required.")
        if not classroom_id or db.session.get(Classroom, classroom_id) is None:
            errors.append("Select a valid class/section.")

        if errors:
            for error in errors:
                flash(error, "error")
        else:
            db.session.add(
                Student(
                    usn=usn, name=name, email=email or None, classroom_id=classroom_id
                )
            )
            db.session.commit()
            flash(f"Student {usn} created.", "success")
            return redirect(url_for("admin.students"))

    return render_template(
        "student_form.html", student=None, classrooms=classrooms
    )


@bp.route("/students/<int:student_id>/edit", methods=["GET", "POST"])
@roles_required("admin", "teacher")
def student_edit(student_id):
    student = db.session.get(Student, student_id) or abort(404)
    classrooms = Classroom.query.order_by(Classroom.name).all()
    if request.method == "POST":
        usn = request.form.get("usn", "").strip().upper()
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        classroom_id = request.form.get("classroom_id", type=int)

        errors = []
        if not usn:
            errors.append("USN / student ID is required.")
        else:
            clash = Student.query.filter(
                Student.usn == usn, Student.id != student.id
            ).first()
            if clash:
                errors.append(f"USN {usn} is already used by another student.")
        if not name:
            errors.append("Name is required.")
        if not classroom_id or db.session.get(Classroom, classroom_id) is None:
            errors.append("Select a valid class/section.")

        if errors:
            for error in errors:
                flash(error, "error")
        else:
            student.usn = usn
            student.name = name
            student.email = email or None
            student.classroom_id = classroom_id
            db.session.commit()
            flash("Student profile updated.", "success")
            return redirect(url_for("admin.students"))

    return render_template(
        "student_form.html", student=student, classrooms=classrooms
    )


@bp.post("/students/<int:student_id>/toggle")
@roles_required("admin", "teacher")
def student_toggle(student_id):
    student = db.session.get(Student, student_id) or abort(404)
    student.active = not student.active
    db.session.commit()
    current_app.extensions["recognizer"].invalidate()
    flash(
        f"{student.usn} is now {'active' if student.active else 'inactive'}.",
        "success",
    )
    return redirect(url_for("admin.students"))


@bp.get("/students/<int:student_id>/enroll")
@roles_required("admin", "teacher")
def enroll(student_id):
    student = db.session.get(Student, student_id) or abort(404)
    return render_template(
        "enroll.html",
        student=student,
        sample_limit=current_app.config["FACE_SAMPLES_PER_STUDENT"],
    )


@bp.post("/students/<int:student_id>/enroll")
@roles_required("admin", "teacher")
def enroll_submit(student_id):
    student = db.session.get(Student, student_id) or abort(404)
    engine = current_app.extensions["recognizer"]
    limit = current_app.config["FACE_SAMPLES_PER_STUDENT"]
    remaining = limit - len(student.samples)
    if remaining <= 0:
        return (
            jsonify(
                ok=False,
                message=f"Enrollment already has {limit} samples. Clear it to re-enroll.",
            ),
            400,
        )

    images = []
    if request.is_json:
        payload = request.get_json(silent=True) or {}
        images = payload.get("images") or []
    else:
        for upload in request.files.getlist("images"):
            raw = upload.read()
            if raw:
                images.append(base64.b64encode(raw).decode())

    if not isinstance(images, list) or not images:
        return jsonify(ok=False, message="No images received."), 400
    images = images[:remaining]

    prepared, rejected = [], []
    for image in images:
        blob, error = engine.prepare_enrollment_image(image)
        if error:
            rejected.append(error)
        else:
            prepared.append(blob)

    if not prepared:
        return (
            jsonify(
                ok=False,
                message="No usable face found. Face the camera with one clear, well-lit face per capture.",
                errors=rejected,
            ),
            400,
        )

    for blob in prepared:
        db.session.add(FaceSample(student_id=student.id, image=blob))
    db.session.commit()
    engine.invalidate()

    return jsonify(
        ok=True,
        added=len(prepared),
        rejected=len(rejected),
        errors=rejected,
        message=f"Stored {len(prepared)} face sample(s) for {student.usn}.",
    )


@bp.post("/students/<int:student_id>/enroll/clear")
@roles_required("admin", "teacher")
def enroll_clear(student_id):
    student = db.session.get(Student, student_id) or abort(404)
    FaceSample.query.filter_by(student_id=student.id).delete()
    db.session.commit()
    current_app.extensions["recognizer"].invalidate()
    flash(f"Face enrollment cleared for {student.usn}.", "success")
    return redirect(url_for("admin.enroll", student_id=student.id))


@bp.route("/classes", methods=["GET"])
@roles_required("admin", "teacher")
def classes():
    return render_template(
        "classes.html",
        classrooms=Classroom.query.order_by(Classroom.name).all(),
        subjects=Subject.query.order_by(Subject.code).all(),
        teachers=User.query.filter_by(role="teacher", active=True)
        .order_by(User.name)
        .all(),
    )


@bp.post("/classes/new")
@roles_required("admin", "teacher")
def class_new():
    name = request.form.get("name", "").strip()
    if not name:
        flash("Class name is required.", "error")
    elif Classroom.query.filter_by(name=name).first():
        flash(f"Class {name} already exists.", "error")
    else:
        db.session.add(Classroom(name=name))
        db.session.commit()
        flash(f"Class {name} created.", "success")
    return redirect(url_for("admin.classes"))


@bp.post("/subjects/new")
@roles_required("admin", "teacher")
def subject_new():
    code = request.form.get("code", "").strip().upper()
    name = request.form.get("name", "").strip()
    if not code or not name:
        flash("Subject code and name are required.", "error")
    elif Subject.query.filter_by(code=code).first():
        flash(f"Subject {code} already exists.", "error")
    else:
        db.session.add(Subject(code=code, name=name))
        db.session.commit()
        flash(f"Subject {code} created.", "success")
    return redirect(url_for("admin.classes"))


@bp.route("/subjects/<int:subject_id>/edit", methods=["GET", "POST"])
@roles_required("admin", "teacher")
def subject_edit(subject_id):
    subject = db.session.get(Subject, subject_id) or abort(404)
    code_value = subject.code
    name_value = subject.name
    if request.method == "POST":
        code_value = request.form.get("code", "").strip().upper()
        name_value = request.form.get("name", "").strip()
        errors = []
        if not code_value or not name_value:
            errors.append("Subject code and name are required.")
        elif Subject.query.filter(
            Subject.code == code_value, Subject.id != subject.id
        ).first():
            errors.append(f"Subject code {code_value} is already used.")
        if errors:
            for error in errors:
                flash(error, "error")
        else:
            subject.code = code_value
            subject.name = name_value
            db.session.commit()
            flash(f"Subject {subject.code} updated.", "success")
            return redirect(url_for("admin.classes"))

    return render_template(
        "subject_form.html",
        subject=subject,
        code_value=code_value,
        name_value=name_value,
    )


@bp.post("/classes/<int:classroom_id>/assign")
@roles_required("admin", "teacher")
def assign_teacher(classroom_id):
    teacher_id = request.form.get("teacher_id", type=int)
    teacher = db.session.get(User, teacher_id)
    classroom = db.session.get(Classroom, classroom_id)
    if not teacher or teacher.role != "teacher" or not classroom:
        flash("Select a valid teacher and class.", "error")
    elif TeacherClass.query.filter_by(
        teacher_id=teacher.id, classroom_id=classroom.id
    ).first():
        flash("That teacher is already assigned to this class.", "info")
    else:
        db.session.add(
            TeacherClass(teacher_id=teacher.id, classroom_id=classroom.id)
        )
        db.session.commit()
        flash(f"{teacher.name} assigned to {classroom.name}.", "success")
    return redirect(url_for("admin.classes"))


@bp.post("/assignments/<int:assignment_id>/remove")
@roles_required("admin", "teacher")
def unassign_teacher(assignment_id):
    assignment = db.session.get(TeacherClass, assignment_id) or abort(404)
    db.session.delete(assignment)
    db.session.commit()
    flash("Teacher assignment removed.", "success")
    return redirect(url_for("admin.classes"))


@bp.get("/users")
@roles_required("admin", "teacher")
def users():
    unlinked_students = (
        Student.query.outerjoin(User, User.student_id == Student.id)
        .filter(User.id.is_(None))
        .order_by(Student.usn)
        .all()
    )
    actor = get_current_user()
    query = User.query
    if actor.role != "admin":
        # Teachers may see other teachers and students, never administrators.
        query = query.filter(User.role != "admin")
    all_users = query.order_by(User.role, User.name).all()
    return render_template(
        "users.html",
        users=all_users,
        manageable={u.id: can_manage_user(actor, u) for u in all_users},
        unlinked_students=unlinked_students,
    )


@bp.post("/users/new")
@roles_required("admin", "teacher")
def user_new():
    role = request.form.get("role", "teacher")
    password = request.form.get("password", "")
    student = None
    errors = []

    if get_current_user().role != "admin" and role != "student":
        errors.append("Teachers can only create student logins.")

    if role == "student":
        student_id = request.form.get("student_id", type=int)
        student = db.session.get(Student, student_id) if student_id else None
        if student is None:
            errors.append("Select the student this login belongs to.")
        elif User.query.filter_by(student_id=student.id).first():
            errors.append(f"{student.usn} already has a login account.")
        name = student.name if student else ""
        username = student.usn if student else ""
        if username and User.query.filter(
            func.lower(User.username) == username.lower()
        ).first():
            errors.append(f"Username {username} is already taken.")
    else:
        name = request.form.get("name", "").strip()
        username = request.form.get("username", "").strip()
        if not name:
            errors.append("Name is required.")
        if not username:
            errors.append("Username is required.")
        elif User.query.filter(
            func.lower(User.username) == username.lower()
        ).first():
            errors.append(f"Username {username} is already taken.")
        if role not in ("admin", "teacher"):
            errors.append("Invalid role.")

    if len(password) < 6:
        errors.append("Password must be at least 6 characters.")

    if errors:
        for error in errors:
            flash(error, "error")
    else:
        user = User(
            name=name,
            username=username,
            role=role,
            student_id=student.id if student else None,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        flash(f"Account {username} created.", "success")
    return redirect(url_for("admin.users"))


@bp.post("/users/<int:user_id>/toggle")
@roles_required("admin", "teacher")
def user_toggle(user_id):
    user = db.session.get(User, user_id) or abort(404)
    if not can_manage_user(get_current_user(), user):
        flash("Teachers can only deactivate student accounts.", "error")
        return redirect(url_for("admin.users"))
    if user.id == get_current_user().id:
        flash("You cannot deactivate your own account.", "error")
    else:
        user.active = not user.active
        db.session.commit()
        flash(f"{user.username} is now {'active' if user.active else 'inactive'}.", "success")
    return redirect(url_for("admin.users"))


@bp.route("/users/<int:user_id>/edit", methods=["GET", "POST"])
@roles_required("admin", "teacher")
def user_edit(user_id):
    user = db.session.get(User, user_id) or abort(404)
    if not can_manage_user(get_current_user(), user):
        flash("Teachers can only edit student accounts.", "error")
        return redirect(url_for("admin.users"))
    username_value = user.username
    if request.method == "POST":
        username_value = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        errors = []
        if not username_value:
            errors.append("Username is required.")
        elif User.query.filter(
            func.lower(User.username) == username_value.lower(),
            User.id != user.id,
        ).first():
            errors.append(f"Username {username_value} is already taken.")
        if password and len(password) < 6:
            errors.append("New password must be at least 6 characters.")

        if errors:
            for error in errors:
                flash(error, "error")
        else:
            old_username = user.username
            user.username = username_value
            if password:
                user.set_password(password)
            db.session.add(
                AuditLog(
                    actor_id=get_current_user().id,
                    action="user.update",
                    entity="user",
                    entity_id=user.id,
                    old_value=old_username,
                    new_value=user.username,
                )
            )
            db.session.commit()
            flash(f"Account {user.username} updated.", "success")
            return redirect(url_for("admin.users"))

    return render_template(
        "user_form.html", user=user, username_value=username_value
    )


@bp.post("/users/<int:user_id>/delete")
@roles_required("admin", "teacher")
def user_delete(user_id):
    user = db.session.get(User, user_id) or abort(404)
    if not can_manage_user(get_current_user(), user):
        flash("Teachers can only delete student accounts.", "error")
        return redirect(url_for("admin.users"))
    if user.id == get_current_user().id:
        flash("You cannot delete your own account.", "error")
        return redirect(url_for("admin.users"))
    if request.form.get("confirm", "").strip() != "remove":
        flash("Deletion cancelled: type 'remove' to confirm.", "error")
        return redirect(url_for("admin.users"))

    username = user.username
    CorrectionRequest.query.filter_by(user_id=user.id).delete()
    CorrectionRequest.query.filter_by(reviewed_by_id=user.id).update(
        {"reviewed_by_id": None}
    )
    AuditLog.query.filter_by(actor_id=user.id).update({"actor_id": None})
    AttendanceRecord.query.filter_by(marked_by_id=user.id).update(
        {"marked_by_id": None}
    )
    AttendanceSession.query.filter_by(created_by_id=user.id).update(
        {"created_by_id": None}
    )
    db.session.add(
        AuditLog(
            actor_id=get_current_user().id,
            action="user.delete",
            entity="user",
            entity_id=user.id,
            old_value=username,
        )
    )
    db.session.delete(user)
    db.session.commit()
    flash(f"User {username} removed.", "success")
    return redirect(url_for("admin.users"))


def _review_note():
    return request.form.get("note", "").strip()[:300] or None


@bp.get("/corrections")
@roles_required("admin", "teacher")
def corrections():
    pending = (
        CorrectionRequest.query.filter_by(status="pending")
        .order_by(CorrectionRequest.created_at)
        .all()
    )
    reviewed = (
        CorrectionRequest.query.filter(CorrectionRequest.status != "pending")
        .order_by(CorrectionRequest.reviewed_at.desc())
        .limit(30)
        .all()
    )
    return render_template("corrections.html", pending=pending, reviewed=reviewed)


@bp.post("/corrections/<int:request_id>/approve")
@roles_required("admin", "teacher")
def correction_approve(request_id):
    req = db.session.get(CorrectionRequest, request_id) or abort(404)
    actor = get_current_user()
    target = db.session.get(User, req.user_id)
    if target is None or not can_manage_user(actor, target):
        flash("You cannot review this request.", "error")
        return redirect(url_for("admin.corrections"))
    if req.status != "pending":
        flash("This request has already been reviewed.", "info")
        return redirect(url_for("admin.corrections"))

    student = target.student
    normalized = req.requested_value.strip()
    old_value = None
    error = None

    if req.field == "name":
        if not normalized:
            error = "The requested name is empty."
        else:
            old_value = student.name if student else target.name
            target.name = normalized
            if student is not None:
                student.name = normalized
    elif req.field == "usn":
        normalized = normalized.upper()
        if student is None:
            error = "This login is not linked to a student record."
        elif Student.query.filter(
            func.lower(Student.usn) == normalized.lower(), Student.id != student.id
        ).first():
            error = f"USN {normalized} is already used by another student."
        else:
            old_value = student.usn
            student.usn = normalized
    elif req.field == "username":
        if User.query.filter(
            func.lower(User.username) == normalized.lower(), User.id != target.id
        ).first():
            error = f"Username {normalized} is already taken."
        else:
            old_value = target.username
            target.username = normalized
    else:
        error = "Unknown correction field."

    if error:
        db.session.rollback()
        flash(f"Cannot approve request: {error}", "error")
        return redirect(url_for("admin.corrections"))

    req.status = "approved"
    req.reviewed_by_id = actor.id
    req.reviewed_at = datetime.now()
    req.review_note = _review_note()
    db.session.add(
        AuditLog(
            actor_id=actor.id,
            action="correction.approve",
            entity="user",
            entity_id=target.id,
            old_value=str(old_value)[:60],
            new_value=normalized[:60],
            reason=f"{req.field}: {req.reason or 'approved by staff'}",
        )
    )
    CorrectionRequest.query.filter(
        CorrectionRequest.user_id == target.id,
        CorrectionRequest.field == req.field,
        CorrectionRequest.status == "pending",
        CorrectionRequest.id != req.id,
    ).update(
        {
            "status": "rejected",
            "reviewed_by_id": actor.id,
            "reviewed_at": datetime.now(),
            "review_note": "Superseded by an approved request.",
        },
        synchronize_session=False,
    )
    db.session.commit()
    flash(f"{target.name} · {req.field} updated to {normalized}.", "success")
    return redirect(url_for("admin.corrections"))


@bp.post("/corrections/<int:request_id>/reject")
@roles_required("admin", "teacher")
def correction_reject(request_id):
    req = db.session.get(CorrectionRequest, request_id) or abort(404)
    actor = get_current_user()
    target = db.session.get(User, req.user_id)
    if target is None or not can_manage_user(actor, target):
        flash("You cannot review this request.", "error")
        return redirect(url_for("admin.corrections"))
    if req.status != "pending":
        flash("This request has already been reviewed.", "info")
        return redirect(url_for("admin.corrections"))

    req.status = "rejected"
    req.reviewed_by_id = actor.id
    req.reviewed_at = datetime.now()
    req.review_note = _review_note()
    db.session.add(
        AuditLog(
            actor_id=actor.id,
            action="correction.reject",
            entity="user",
            entity_id=target.id,
            old_value=req.current_value[:60],
            new_value=req.requested_value[:60],
            reason=f"{req.field}: {req.reason or 'rejected by staff'}",
        )
    )
    db.session.commit()
    flash(f"Request from {target.name} rejected.", "info")
    return redirect(url_for("admin.corrections"))


@bp.get("/audit")
@roles_required("admin", "teacher")
def audit():
    return render_template(
        "audit.html",
        logs=AuditLog.query.order_by(AuditLog.created_at.desc()).limit(300).all(),
    )
