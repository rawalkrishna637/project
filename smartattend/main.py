from datetime import date

from flask import Blueprint, redirect, render_template, url_for
from sqlalchemy import distinct, func

from .extensions import db
from .models import (
    AttendanceRecord,
    AttendanceSession,
    AuditLog,
    Classroom,
    FaceSample,
    Student,
    TeacherClass,
)
from .utils import get_current_user, login_required

bp = Blueprint("main", __name__)


@bp.get("/")
@login_required
def dashboard():
    user = get_current_user()
    today = date.today()

    if user.is_student:
        return redirect(url_for("attendance.my_attendance"))

    if user.is_admin:
        stats = {
            "active_students": Student.query.filter_by(active=True).count(),
            "enrolled_students": db.session.query(
                func.count(distinct(FaceSample.student_id))
            ).scalar()
            or 0,
            "sessions_today": AttendanceSession.query.filter_by(date=today).count(),
            "present_today": AttendanceRecord.query.join(AttendanceSession).filter(
                AttendanceSession.date == today,
                AttendanceRecord.status == "present",
            ).count(),
        }
        sessions = (
            AttendanceSession.query.filter_by(date=today)
            .order_by(AttendanceSession.start_time)
            .all()
        )
        recent_audit = (
            AuditLog.query.order_by(AuditLog.created_at.desc()).limit(6).all()
        )
        return render_template(
            "dashboard.html",
            stats=stats,
            sessions=sessions,
            recent_audit=recent_audit,
        )

    class_ids = [
        row.classroom_id
        for row in TeacherClass.query.filter_by(teacher_id=user.id).all()
    ]
    sessions = (
        AttendanceSession.query.filter(
            AttendanceSession.date == today,
            AttendanceSession.classroom_id.in_(class_ids or [-1]),
        )
        .order_by(AttendanceSession.start_time)
        .all()
    )
    classrooms = (
        Classroom.query.filter(Classroom.id.in_(class_ids or [-1]))
        .order_by(Classroom.name)
        .all()
    )
    return render_template(
        "dashboard.html", stats=None, sessions=sessions, classrooms=classrooms
    )
