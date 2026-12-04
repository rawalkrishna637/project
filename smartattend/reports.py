import csv
import io
from datetime import date

from flask import Blueprint, Response, render_template, request
from sqlalchemy import func

from .extensions import db
from .models import (
    AttendanceRecord,
    AttendanceSession,
    Classroom,
    Student,
    Subject,
    TimetableSlot,
)
from .utils import get_current_user, roles_required, teacher_can_access_classroom

bp = Blueprint("reports", __name__, url_prefix="/reports")


def _date_range():
    today = date.today()
    start_raw = request.args.get("date_from") or today.replace(day=1).isoformat()
    end_raw = request.args.get("date_to") or today.isoformat()
    try:
        start = date.fromisoformat(start_raw)
        end = date.fromisoformat(end_raw)
    except ValueError:
        start, end = today.replace(day=1), today
    if end < start:
        start, end = end, start
    return start, end


def _allowed_classrooms(user):
    query = Classroom.query
    if not user.is_admin:
        class_ids = [a.classroom_id for a in user.assignments]
        query = query.filter(Classroom.id.in_(class_ids or [-1]))
    return query.order_by(Classroom.name).all()


def _build_report(classroom_id, start, end):
    classroom = db.session.get(Classroom, classroom_id)
    if classroom is None:
        return None

    sessions = AttendanceSession.query.filter(
        AttendanceSession.classroom_id == classroom.id,
        AttendanceSession.date >= start,
        AttendanceSession.date <= end,
    ).all()
    session_ids = [s.id for s in sessions]

    counts = {}
    if session_ids:
        counts = dict(
            db.session.query(
                AttendanceRecord.student_id,
                func.count(AttendanceRecord.id),
            )
            .filter(
                AttendanceRecord.session_id.in_(session_ids),
                AttendanceRecord.status == "present",
            )
            .group_by(AttendanceRecord.student_id)
            .all()
        )

    rows = []
    for student in (
        Student.query.filter_by(classroom_id=classroom.id)
        .order_by(Student.usn)
        .all()
    ):
        present = counts.get(student.id, 0)
        total = len(sessions)
        percent = round(100.0 * present / total, 1) if total else 0.0
        rows.append(
            {
                "student": student,
                "present": present,
                "total": total,
                "percent": percent,
            }
        )

    return {
        "classroom": classroom,
        "sessions": len(sessions),
        "rows": rows,
        "start": start,
        "end": end,
    }


def _overview(classrooms, start, end):
    class_ids = [room.id for room in classrooms]
    sessions = (
        AttendanceSession.query.filter(
            AttendanceSession.date >= start,
            AttendanceSession.date <= end,
            AttendanceSession.classroom_id.in_(class_ids or [-1]),
        ).all()
    )
    sessions_by_class = {}
    for sess in sessions:
        sessions_by_class[sess.classroom_id] = (
            sessions_by_class.get(sess.classroom_id, 0) + 1
        )

    session_ids = [sess.id for sess in sessions]
    present_counts = {}
    if session_ids:
        present_counts = dict(
            db.session.query(
                AttendanceRecord.student_id,
                func.count(AttendanceRecord.id),
            )
            .filter(
                AttendanceRecord.session_id.in_(session_ids),
                AttendanceRecord.status == "present",
            )
            .group_by(AttendanceRecord.student_id)
            .all()
        )

    student_rows = []
    for student in (
        Student.query.filter(Student.classroom_id.in_(class_ids or [-1]))
        .order_by(Student.usn)
        .all()
    ):
        total = sessions_by_class.get(student.classroom_id, 0)
        present = present_counts.get(student.id, 0)
        student_rows.append(
            {
                "student": student,
                "total": total,
                "present": present,
                "percent": round(100.0 * present / total, 1) if total else 0.0,
            }
        )
    student_rows.sort(key=lambda row: (row["percent"], row["student"].usn))

    subject_rows = []
    for subject in Subject.query.order_by(Subject.code).all():
        subject_sessions = [sess for sess in sessions if sess.subject_id == subject.id]
        subject_ids = [sess.id for sess in subject_sessions]
        present = marked = 0
        if subject_ids:
            present = AttendanceRecord.query.filter(
                AttendanceRecord.session_id.in_(subject_ids),
                AttendanceRecord.status == "present",
            ).count()
            marked = AttendanceRecord.query.filter(
                AttendanceRecord.session_id.in_(subject_ids)
            ).count()

        subject_class_ids = {sess.classroom_id for sess in subject_sessions}
        if not subject_class_ids:
            subject_class_ids = {
                slot.classroom_id
                for slot in TimetableSlot.query.filter(
                    TimetableSlot.subject_id == subject.id,
                    TimetableSlot.date >= start,
                    TimetableSlot.date <= end,
                ).all()
            }
        strength = 0
        if subject_class_ids:
            strength = Student.query.filter(
                Student.active.is_(True),
                Student.classroom_id.in_(subject_class_ids),
            ).count()

        subject_rows.append(
            {
                "subject": subject,
                "classes": len(subject_class_ids),
                "strength": strength,
                "sessions": len(subject_sessions),
                "present": present,
                "percent": round(100.0 * present / marked, 1) if marked else 0.0,
            }
        )

    return {"students": student_rows, "subjects": subject_rows}


@bp.get("")
@roles_required("admin", "teacher")
def index():
    user = get_current_user()
    classrooms = _allowed_classrooms(user)
    classroom_id = request.args.get("class_id", type=int)
    start, end = _date_range()

    if classroom_id and not teacher_can_access_classroom(user, classroom_id):
        classroom_id = None

    report = _build_report(classroom_id, start, end) if classroom_id else None
    overview = None
    if report is None and classrooms:
        overview = _overview(classrooms, start, end)

    return render_template(
        "reports.html",
        classrooms=classrooms,
        class_id=classroom_id,
        report=report,
        overview=overview,
        start=start,
        end=end,
    )


@bp.get("/export.csv")
@roles_required("admin", "teacher")
def export():
    user = get_current_user()
    classroom_id = request.args.get("class_id", type=int)
    start, end = _date_range()

    if not classroom_id or not teacher_can_access_classroom(user, classroom_id):
        return Response("Forbidden", status=403, mimetype="text/plain")

    report = _build_report(classroom_id, start, end)
    if report is None:
        return Response("Class not found", status=404, mimetype="text/plain")

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["USN", "Name", "Class", "Sessions Held", "Present", "Percentage"])
    for row in report["rows"]:
        writer.writerow(
            [
                row["student"].usn,
                row["student"].name,
                report["classroom"].name,
                row["total"],
                row["present"],
                f"{row['percent']}%",
            ]
        )

    filename = (
        f"smartattend_{report['classroom'].name.replace(' ', '_')}"
        f"_{start.isoformat()}_{end.isoformat()}.csv"
    )
    return Response(
        "\ufeff" + buffer.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
