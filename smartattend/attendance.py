import calendar as pycalendar
from datetime import date, datetime, time, timedelta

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
from sqlalchemy import and_, func, or_
from sqlalchemy.exc import IntegrityError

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
    TimetableSlot,
    User,
)
from .periods import BREAKS, PERIOD_ENDS, PERIODS
from .utils import get_current_user, roles_required, teacher_can_access_classroom

bp = Blueprint("attendance", __name__, url_prefix="/sessions")

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

SCAN_MESSAGES = {
    "no_face": "No face detected. Look straight at the camera and try again.",
    "multiple_faces": "Multiple faces detected. Only one student at the station.",
    "unrecognized": "New face detected. Select the student to register this face.",
    "ambiguous": "Match is ambiguous. Try again in better light or ask the teacher to verify.",
}


def _session_or_404(session_id):
    sess = db.session.get(AttendanceSession, session_id)
    if sess is None:
        abort(404)
    return sess


def _ensure_access(sess):
    if not teacher_can_access_classroom(get_current_user(), sess.classroom_id):
        abort(403)


def _student_payload(student):
    return {"id": student.id, "usn": student.usn, "name": student.name}


def _wants_json():
    return request.headers.get("X-Requested-With") == "fetch"


def _day_row(classroom, subject, start_time, sess, end_time=None, slot_id=None):
    total = Student.query.filter_by(
        classroom_id=classroom.id, active=True
    ).count()
    present = None
    absent = None
    if sess is not None:
        present = sum(1 for record in sess.records if record.status == "present")
        absent = total - present
    start_label = start_time.strftime("%H:%M")
    end_label = end_time.strftime("%H:%M") if end_time else PERIOD_ENDS.get(start_label)
    return {
        "kind": "slot" if slot_id else "session",
        "slot_id": slot_id,
        "time": start_label,
        "end": end_label,
        "classroom_id": classroom.id,
        "classroom": classroom.name,
        "subject_id": subject.id,
        "code": subject.code,
        "name": subject.name,
        "session_id": sess.id if sess else None,
        "status": sess.status if sess else "not_started",
        "total": total,
        "present": present,
        "absent": absent,
    }


CORRECTION_FIELDS = ("name", "usn", "username")


def _student_day_rows(student, day):
    """Per-class attendance for one student on one date."""
    sessions = (
        AttendanceSession.query.filter_by(
            classroom_id=student.classroom_id, date=day
        )
        .order_by(AttendanceSession.start_time)
        .all()
    )
    session_ids = [sess.id for sess in sessions]
    records = {}
    if session_ids:
        records = {
            record.session_id: record
            for record in AttendanceRecord.query.filter(
                AttendanceRecord.student_id == student.id,
                AttendanceRecord.session_id.in_(session_ids),
            ).all()
        }

    summary = {"present": 0, "absent": 0, "pending": 0, "scheduled": 0}
    held = set()
    rows = []
    for sess in sessions:
        record = records.get(sess.id)
        status = record.status if record else "pending"
        summary[status] += 1
        held.add((sess.subject_id, sess.start_time))
        start_label = sess.start_time.strftime("%H:%M")
        rows.append(
            {
                "kind": "session",
                "time": start_label,
                "end": PERIOD_ENDS.get(start_label, ""),
                "code": sess.subject.code,
                "name": sess.subject.name,
                "status": status,
                "source": record.source if record else None,
                "marked_at": record.marked_at.strftime("%H:%M:%S") if record else None,
            }
        )

    slots = (
        TimetableSlot.query.filter_by(
            classroom_id=student.classroom_id, date=day
        )
        .order_by(TimetableSlot.start_time)
        .all()
    )
    for slot in slots:
        if (slot.subject_id, slot.start_time) in held:
            continue
        summary["scheduled"] += 1
        rows.append(
            {
                "kind": "scheduled",
                "time": slot.start_time.strftime("%H:%M"),
                "end": slot.end_time.strftime("%H:%M"),
                "code": slot.subject.code,
                "name": slot.subject.name,
                "status": "scheduled",
                "source": None,
                "marked_at": None,
            }
        )

    rows.sort(key=lambda row: row["time"])
    return rows, summary


@bp.get("/mine/dashboard")
@roles_required("student")
def my_dashboard():
    """Clean overview for the signed-in student."""
    user = get_current_user()
    student = user.student
    today = date.today()
    if student is None:
        return render_template(
            "student_dashboard.html",
            student=None,
            today=today,
            totals={"present": 0, "absent": 0, "pending": 0},
            percent=0.0,
            subjects=[],
            today_rows=[],
            today_summary={},
            next_class=None,
            corrections=[],
            pending_corrections=0,
        )

    sessions = AttendanceSession.query.filter_by(
        classroom_id=student.classroom_id
    ).all()
    session_ids = [sess.id for sess in sessions]
    records = {}
    if session_ids:
        records = {
            record.session_id: record
            for record in AttendanceRecord.query.filter(
                AttendanceRecord.student_id == student.id,
                AttendanceRecord.session_id.in_(session_ids),
            ).all()
        }

    totals = {"present": 0, "absent": 0, "pending": 0}
    subjects = {}
    for sess in sessions:
        record = records.get(sess.id)
        status = record.status if record else "pending"
        totals[status] = totals.get(status, 0) + 1
        summary = subjects.setdefault(
            sess.subject_id,
            {"subject": sess.subject, "total": 0, "present": 0},
        )
        summary["total"] += 1
        if status == "present":
            summary["present"] += 1

    subject_rows = sorted(subjects.values(), key=lambda item: item["subject"].code)
    for summary in subject_rows:
        summary["percent"] = (
            round(100.0 * summary["present"] / summary["total"], 1)
            if summary["total"]
            else 0.0
        )

    held = totals["present"] + totals["absent"]
    percent = round(100.0 * totals["present"] / held, 1) if held else 0.0

    today_rows, today_summary = _student_day_rows(student, today)
    now = datetime.now().time()
    next_class = (
        TimetableSlot.query.filter(
            TimetableSlot.classroom_id == student.classroom_id,
            or_(
                TimetableSlot.date > today,
                and_(TimetableSlot.date == today, TimetableSlot.end_time >= now),
            ),
        )
        .order_by(TimetableSlot.date, TimetableSlot.start_time)
        .first()
    )

    corrections = (
        CorrectionRequest.query.filter_by(user_id=user.id)
        .order_by(CorrectionRequest.created_at.desc())
        .limit(6)
        .all()
    )
    pending_corrections = CorrectionRequest.query.filter_by(
        user_id=user.id, status="pending"
    ).count()

    return render_template(
        "student_dashboard.html",
        student=student,
        today=today,
        totals=totals,
        percent=percent,
        subjects=subject_rows,
        today_rows=today_rows,
        today_summary=today_summary,
        next_class=next_class,
        corrections=corrections,
        pending_corrections=pending_corrections,
    )


@bp.post("/mine/corrections")
@roles_required("student")
def my_correction_new():
    user = get_current_user()
    student = user.student
    if student is None:
        flash("Your login is not linked to a student record yet.", "error")
        return redirect(url_for("attendance.my_dashboard"))

    field = request.form.get("field", "").strip()
    value = request.form.get("requested_value", "").strip()
    reason = request.form.get("reason", "").strip()

    if field not in CORRECTION_FIELDS:
        flash("Choose name, USN or username to correct.", "error")
    elif not value:
        flash("Enter the corrected value.", "error")
    elif len(value) > 120:
        flash("Keep the corrected value under 120 characters.", "error")
    else:
        if field == "usn":
            value = value.upper()
        current = {
            "name": student.name,
            "usn": student.usn,
            "username": user.username,
        }[field]
        error = None
        if value == current:
            error = f"Your {field} is already set to that value."
        elif field == "usn" and Student.query.filter(
            func.lower(Student.usn) == value.lower(), Student.id != student.id
        ).first():
            error = f"USN {value} is already used by another student."
        elif field == "username" and User.query.filter(
            func.lower(User.username) == value.lower(), User.id != user.id
        ).first():
            error = f"Username {value} is already taken."
        elif CorrectionRequest.query.filter_by(
            user_id=user.id, field=field, status="pending"
        ).first():
            error = f"You already have a pending {field} correction request."

        if error:
            flash(error, "error")
        else:
            db.session.add(
                CorrectionRequest(
                    user_id=user.id,
                    field=field,
                    current_value=current,
                    requested_value=value,
                    reason=reason or None,
                )
            )
            db.session.commit()
            flash("Correction request sent for review.", "success")

    return redirect(url_for("attendance.my_dashboard") + "#profile")


@bp.get("/mine")
@roles_required("student")
def my_attendance():
    """Read-only attendance history for the signed-in student."""
    user = get_current_user()
    student = user.student
    if student is None:
        return render_template("my_attendance.html", student=None)

    sessions = (
        AttendanceSession.query.filter_by(classroom_id=student.classroom_id)
        .order_by(AttendanceSession.date.desc(), AttendanceSession.start_time.desc())
        .limit(200)
        .all()
    )
    session_ids = [sess.id for sess in sessions]
    records = {}
    if session_ids:
        records = {
            record.session_id: record
            for record in AttendanceRecord.query.filter(
                AttendanceRecord.student_id == student.id,
                AttendanceRecord.session_id.in_(session_ids),
            ).all()
        }

    rows = []
    subjects = {}
    for sess in sessions:
        record = records.get(sess.id)
        if record is not None:
            status = record.status
        else:
            status = "pending" if sess.is_open else "not marked"
        rows.append({"session": sess, "record": record, "status": status})

        summary = subjects.setdefault(
            sess.subject_id,
            {"subject": sess.subject, "total": 0, "present": 0},
        )
        summary["total"] += 1
        if record is not None and record.status == "present":
            summary["present"] += 1

    subject_rows = sorted(subjects.values(), key=lambda item: item["subject"].code)
    for summary in subject_rows:
        summary["percent"] = (
            round(100.0 * summary["present"] / summary["total"], 1)
            if summary["total"]
            else 0.0
        )

    present = sum(1 for row in rows if row["status"] == "present")
    return render_template(
        "my_attendance.html",
        student=student,
        rows=rows,
        subjects=subject_rows,
        total=len(rows),
        present=present,
        percent=round(100.0 * present / len(rows), 1) if rows else 0.0,
    )


@bp.post("/mine/bio")
@roles_required("student")
def my_bio():
    user = get_current_user()
    bio = request.form.get("bio", "").strip()
    if len(bio.split()) > 50:
        flash("Bio must be 50 words or fewer.", "error")
    else:
        user.bio = bio or None
        db.session.commit()
        flash("Bio updated.", "success")
    return redirect(url_for("attendance.my_attendance"))


@bp.get("/mine/calendar")
@roles_required("student")
def my_calendar():
    """Read-only month view of the signed-in student's own attendance."""
    user = get_current_user()
    student = user.student
    today = date.today()
    month_raw = request.args.get("month", "").strip()
    try:
        year, month = (int(part) for part in month_raw.split("-", 1))
        first = date(year, month, 1)
    except (AttributeError, TypeError, ValueError):
        first = today.replace(day=1)
    last = date(
        first.year, first.month, pycalendar.monthrange(first.year, first.month)[1]
    )

    weeks = []
    totals = {"present": 0, "absent": 0, "pending": 0, "sessions": 0}
    if student is not None:
        sessions = AttendanceSession.query.filter(
            AttendanceSession.classroom_id == student.classroom_id,
            AttendanceSession.date >= first,
            AttendanceSession.date <= last,
        ).all()
        session_ids = [sess.id for sess in sessions]
        records = {}
        if session_ids:
            records = {
                record.session_id: record
                for record in AttendanceRecord.query.filter(
                    AttendanceRecord.student_id == student.id,
                    AttendanceRecord.session_id.in_(session_ids),
                ).all()
            }

        by_day = {}
        for sess in sessions:
            entry = by_day.setdefault(
                sess.date, {"sessions": 0, "present": 0, "absent": 0, "pending": 0, "slots": 0}
            )
            entry["sessions"] += 1
            record = records.get(sess.id)
            if record is None:
                entry["pending"] += 1
            elif record.status == "present":
                entry["present"] += 1
            else:
                entry["absent"] += 1

        slot_days = {
            row[0]
            for row in db.session.query(TimetableSlot.date)
            .filter(
                TimetableSlot.classroom_id == student.classroom_id,
                TimetableSlot.date >= first,
                TimetableSlot.date <= last,
            )
            .distinct()
            .all()
        }
        for day in slot_days:
            entry = by_day.setdefault(
                day, {"sessions": 0, "present": 0, "absent": 0, "pending": 0, "slots": 0}
            )
            entry["slots"] += 1

        for entry in by_day.values():
            totals["present"] += entry["present"]
            totals["absent"] += entry["absent"]
            totals["pending"] += entry["pending"]
            totals["sessions"] += entry["sessions"]

        for week in pycalendar.Calendar(firstweekday=0).monthdatescalendar(
            first.year, first.month
        ):
            row = []
            for day in week:
                data = by_day.get(day)
                state = ""
                if data:
                    if data["sessions"]:
                        if data["present"] and not data["absent"] and not data["pending"]:
                            state = "present"
                        elif data["absent"] and not data["present"] and not data["pending"]:
                            state = "absent"
                        else:
                            state = "partial"
                    else:
                        state = "scheduled"
                row.append(
                    {
                        "date": day,
                        "data": data,
                        "state": state,
                        "in_month": day.month == first.month,
                    }
                )
            weeks.append(row)

    held = totals["present"] + totals["absent"]
    return render_template(
        "my_calendar.html",
        student=student,
        weeks=weeks,
        totals=totals,
        percent=round(100.0 * totals["present"] / held, 1) if held else 0.0,
        month_label=first.strftime("%B %Y"),
        prev_month=(first - timedelta(days=1)).strftime("%Y-%m"),
        next_month=(last + timedelta(days=1)).strftime("%Y-%m"),
        today=today,
    )


@bp.get("/mine/schedule")
@roles_required("student")
def my_schedule():
    """Upcoming timetable slots for the signed-in student's class."""
    user = get_current_user()
    student = user.student
    today = date.today()
    days = []
    if student is not None:
        now = datetime.now().time()
        slots = (
            TimetableSlot.query.filter(
                TimetableSlot.classroom_id == student.classroom_id,
                or_(
                    TimetableSlot.date > today,
                    and_(
                        TimetableSlot.date == today,
                        TimetableSlot.end_time >= now,
                    ),
                ),
            )
            .order_by(TimetableSlot.date, TimetableSlot.start_time)
            .limit(30)
            .all()
        )
        session_keys = {
            (sess.subject_id, sess.date, sess.start_time): sess.status
            for sess in AttendanceSession.query.filter(
                AttendanceSession.classroom_id == student.classroom_id,
                AttendanceSession.date >= today,
            ).all()
        }
        for slot in slots:
            if not days or days[-1]["date"] != slot.date:
                days.append(
                    {
                        "date": slot.date,
                        "label": slot.date.strftime("%a, %d %b %Y"),
                        "is_today": slot.date == today,
                        "rows": [],
                    }
                )
            days[-1]["rows"].append(
                {
                    "slot": slot,
                    "status": session_keys.get(
                        (slot.subject_id, slot.date, slot.start_time)
                    ),
                    "is_today": slot.date == today,
                }
            )
    return render_template(
        "my_schedule.html",
        student=student,
        days=days,
        today=today,
    )


@bp.get("/mine/day/<day_iso>")
@roles_required("student")
def my_day(day_iso):
    """One day of the signed-in student's classes and attendance."""
    try:
        day = date.fromisoformat(day_iso)
    except ValueError:
        return jsonify(ok=False, message="Invalid date."), 400

    user = get_current_user()
    student = user.student
    rows = []
    summary = {"present": 0, "absent": 0, "pending": 0, "scheduled": 0}
    if student is not None:
        rows, summary = _student_day_rows(student, day)

    return jsonify(
        ok=True,
        date=day.isoformat(),
        weekday=WEEKDAYS[day.weekday()],
        label=day.strftime("%a, %d %b %Y"),
        classes=rows,
        summary=summary,
    )


@bp.get("/upcoming")
@roles_required("admin", "teacher")
def upcoming():
    """Timetable slots grouped by day."""
    today = date.today()
    now = datetime.now().time()
    slots = (
        TimetableSlot.query.filter(
            or_(
                TimetableSlot.date > today,
                and_(TimetableSlot.date == today, TimetableSlot.end_time >= now),
            )
        )
        .order_by(
            TimetableSlot.date, TimetableSlot.start_time, TimetableSlot.classroom_id
        )
        .limit(60)
        .all()
    )
    session_status = {
        (sess.classroom_id, sess.subject_id, sess.date, sess.start_time): sess.status
        for sess in AttendanceSession.query.filter(
            AttendanceSession.date >= today
        ).all()
    }

    days = []
    for slot in slots:
        if not days or days[-1]["date"] != slot.date:
            days.append(
                {
                    "date": slot.date,
                    "label": slot.date.strftime("%a, %d %b %Y"),
                    "is_today": slot.date == today,
                    "rows": [],
                }
            )
        days[-1]["rows"].append(
            {
                "slot": slot,
                "status": session_status.get(
                    (slot.classroom_id, slot.subject_id, slot.date, slot.start_time)
                ),
            }
        )

    return render_template("upcoming.html", days=days, today=today)


@bp.get("")
@roles_required("admin", "teacher")
def sessions():
    user = get_current_user()
    query = AttendanceSession.query
    if not user.is_admin:
        class_ids = [a.classroom_id for a in user.assignments]
        query = query.filter(AttendanceSession.classroom_id.in_(class_ids or [-1]))
    status = request.args.get("status")
    if status in ("open", "closed"):
        query = query.filter_by(status=status)
    day = None
    day_raw = request.args.get("date", "").strip()
    if day_raw:
        try:
            day = date.fromisoformat(day_raw)
        except ValueError:
            day = None
        if day is not None:
            query = query.filter_by(date=day)
    sessions_list = (
        query.order_by(
            AttendanceSession.date.desc(), AttendanceSession.start_time.desc()
        )
        .limit(100)
        .all()
    )
    if user.is_admin:
        classrooms = Classroom.query.order_by(Classroom.name).all()
    else:
        class_ids = [a.classroom_id for a in user.assignments]
        classrooms = (
            Classroom.query.filter(Classroom.id.in_(class_ids or [-1]))
            .order_by(Classroom.name)
            .all()
        )
    subjects = Subject.query.order_by(Subject.code).all()

    tt_date = date.today()
    tt_raw = request.args.get("tt_date", "").strip()
    if tt_raw:
        try:
            tt_date = date.fromisoformat(tt_raw)
        except ValueError:
            tt_date = date.today()
    tt_class = None
    if classrooms:
        requested_class = request.args.get("tt_class", type=int)
        tt_class = next(
            (room for room in classrooms if room.id == requested_class),
            classrooms[0],
        )

    tt_rows = []
    if tt_class is not None:
        selected = {
            slot.start_time.strftime("%H:%M"): slot.subject_id
            for slot in TimetableSlot.query.filter_by(
                classroom_id=tt_class.id, date=tt_date
            ).all()
        }
        for index, period in enumerate(PERIODS, 1):
            tt_rows.append(
                {
                    "kind": "period",
                    "number": index,
                    "start": period["start"],
                    "end": period["end"],
                    "label": period["label"],
                    "subject_id": selected.get(period["start"]),
                }
            )
        for brk in BREAKS:
            tt_rows.append({"kind": "break", **brk})
        tt_rows.sort(key=lambda row: row["start"])

    return render_template(
        "sessions.html",
        sessions=sessions_list,
        status=status,
        day=day,
        classrooms=classrooms,
        subjects=subjects,
        tt_date=tt_date,
        tt_class=tt_class,
        tt_rows=tt_rows,
        periods=PERIODS,
        today=date.today().isoformat(),
    )


@bp.get("/calendar")
@roles_required("admin", "teacher")
def calendar_view():
    user = get_current_user()
    today = date.today()
    month_raw = request.args.get("month", "").strip()
    try:
        year, month = (int(part) for part in month_raw.split("-", 1))
        first = date(year, month, 1)
    except (AttributeError, TypeError, ValueError):
        first = today.replace(day=1)

    last = date(
        first.year,
        first.month,
        pycalendar.monthrange(first.year, first.month)[1],
    )
    query = AttendanceSession.query.filter(
        AttendanceSession.date >= first,
        AttendanceSession.date <= last,
    )
    if not user.is_admin:
        class_ids = [a.classroom_id for a in user.assignments]
        query = query.filter(AttendanceSession.classroom_id.in_(class_ids or [-1]))

    sessions = query.order_by(
        AttendanceSession.date, AttendanceSession.start_time
    ).all()

    by_day = {}
    for sess in sessions:
        entry = by_day.setdefault(
            sess.date, {"sessions": [], "present": 0, "records": 0, "slots": 0}
        )
        entry["sessions"].append(sess)
        entry["present"] += sum(
            1 for record in sess.records if record.status == "present"
        )
        entry["records"] += len(sess.records)

    slot_query = TimetableSlot.query.filter(
        TimetableSlot.date >= first,
        TimetableSlot.date <= last,
    )
    if not user.is_admin:
        slot_query = slot_query.filter(
            TimetableSlot.classroom_id.in_(class_ids or [-1])
        )
    for slot in slot_query.all():
        entry = by_day.setdefault(
            slot.date, {"sessions": [], "present": 0, "records": 0, "slots": 0}
        )
        entry["slots"] += 1

    weeks = []
    for week in pycalendar.Calendar(firstweekday=0).monthdatescalendar(
        first.year, first.month
    ):
        row = []
        for day in week:
            data = by_day.get(day)
            state = ""
            if data:
                if not data["sessions"]:
                    state = "scheduled"
                elif data["records"] == 0:
                    state = "partial"
                elif data["present"] == data["records"]:
                    state = "present"
                elif data["present"]:
                    state = "partial"
                else:
                    state = "absent"
            row.append(
                {
                    "date": day,
                    "data": data,
                    "state": state,
                    "in_month": day.month == first.month,
                }
            )
        weeks.append(row)

    return render_template(
        "calendar.html",
        weeks=weeks,
        month_label=first.strftime("%B %Y"),
        prev_month=(first - timedelta(days=1)).strftime("%Y-%m"),
        next_month=(last + timedelta(days=1)).strftime("%Y-%m"),
        today=today,
        classrooms=Classroom.query.order_by(Classroom.name).all(),
        subjects=Subject.query.order_by(Subject.code).all(),
        periods=PERIODS,
    )


@bp.get("/day/<day_iso>")
@roles_required("admin", "teacher")
def day_view(day_iso):
    """Timetable and attendance summary for one calendar date."""
    try:
        day = date.fromisoformat(day_iso)
    except ValueError:
        return jsonify(ok=False, message="Invalid date."), 400

    slots = (
        TimetableSlot.query.filter_by(date=day)
        .order_by(TimetableSlot.start_time, TimetableSlot.classroom_id)
        .all()
    )
    sessions = AttendanceSession.query.filter_by(date=day).all()
    by_key = {
        (sess.classroom_id, sess.subject_id, sess.start_time): sess
        for sess in sessions
    }

    rows = []
    used_session_ids = set()
    for slot in slots:
        sess = by_key.get((slot.classroom_id, slot.subject_id, slot.start_time))
        if sess is not None:
            used_session_ids.add(sess.id)
        rows.append(
            _day_row(
                slot.classroom,
                slot.subject,
                slot.start_time,
                sess,
                end_time=slot.end_time,
                slot_id=slot.id,
            )
        )
    for sess in sessions:
        if sess.id in used_session_ids:
            continue
        rows.append(_day_row(sess.classroom, sess.subject, sess.start_time, sess))

    covered = {slot.start_time.strftime("%H:%M") for slot in slots}
    covered.update(sess.start_time.strftime("%H:%M") for sess in sessions)
    for period in PERIODS:
        if period["start"] in covered:
            continue
        rows.append(
            {
                "kind": "free",
                "time": period["start"],
                "end": period["end"],
                "label": period["label"],
                "classroom": "",
            }
        )

    for brk in BREAKS:
        rows.append(
            {
                "kind": "break",
                "time": brk["start"],
                "end": brk["end"],
                "label": brk["label"],
                "classroom": "",
            }
        )

    rows.sort(key=lambda row: (row["time"], row.get("kind") == "break", row.get("classroom", "")))
    return jsonify(
        ok=True,
        date=day.isoformat(),
        weekday=WEEKDAYS[day.weekday()],
        label=day.strftime("%a, %d %b %Y"),
        slots=rows,
    )


@bp.post("/from-slot")
@roles_required("admin", "teacher")
def from_slot():
    """Create (or reuse) the session for a timetable slot and open its station."""
    payload = request.get_json(silent=True) or {}
    try:
        day = date.fromisoformat(payload.get("date", ""))
        classroom_id = int(payload.get("classroom_id"))
        subject_id = int(payload.get("subject_id"))
        start_time = time.fromisoformat(payload.get("time", ""))
    except (TypeError, ValueError):
        return jsonify(ok=False, message="Invalid timetable slot."), 400

    classroom = db.session.get(Classroom, classroom_id)
    subject = db.session.get(Subject, subject_id)
    if classroom is None or subject is None:
        return jsonify(ok=False, message="Class or subject not found."), 404

    sess = AttendanceSession.query.filter_by(
        classroom_id=classroom.id,
        subject_id=subject.id,
        date=day,
        start_time=start_time,
    ).first()
    existed = sess is not None
    if sess is None:
        sess = AttendanceSession(
            classroom_id=classroom.id,
            subject_id=subject.id,
            date=day,
            start_time=start_time,
            created_by_id=get_current_user().id,
        )
        db.session.add(sess)
        db.session.commit()

    return jsonify(
        ok=True,
        existed=existed,
        session_id=sess.id,
        redirect=url_for("attendance.station", session_id=sess.id),
    )


@bp.post("/timetable/add")
@roles_required("admin", "teacher")
def timetable_add():
    classroom_id = request.form.get("classroom_id", type=int)
    subject_id = request.form.get("subject_id", type=int)
    date_raw = request.form.get("date", "").strip()
    start_raw = request.form.get("start_time", "").strip()
    classroom = db.session.get(Classroom, classroom_id) if classroom_id else None
    subject = db.session.get(Subject, subject_id) if subject_id else None
    try:
        day = date.fromisoformat(date_raw)
    except ValueError:
        day = None
    start_time = None
    if start_raw in PERIOD_ENDS:
        start_time = time.fromisoformat(start_raw)

    message = None
    status = 200
    slot = None
    if classroom is None or subject is None or day is None or start_time is None:
        message = "Choose a date, class, subject and one of the fixed 50-minute periods."
        status = 400
    elif TimetableSlot.query.filter_by(
        classroom_id=classroom.id, date=day, start_time=start_time
    ).first():
        message = "That class already has a subject in this period on that date."
        status = 400
    else:
        slot = TimetableSlot(
            classroom_id=classroom.id,
            subject_id=subject.id,
            date=day,
            start_time=start_time,
            end_time=time.fromisoformat(PERIOD_ENDS[start_raw]),
        )
        db.session.add(slot)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            message = "That class already has a subject in this period on that date."
            status = 400
            slot = None
        else:
            message = (
                f"{subject.code} added to {classroom.name} on "
                f"{day.strftime('%d %b %Y')} at {start_raw}–{PERIOD_ENDS[start_raw]}."
            )

    if _wants_json():
        return (
            jsonify(
                ok=status == 200,
                message=message,
                slot_id=slot.id if slot else None,
            ),
            status,
        )
    flash(message, "success" if status == 200 else "error")
    return redirect(url_for("attendance.sessions") + "#timetable")


@bp.post("/timetable/save")
@roles_required("admin", "teacher")
def timetable_save():
    """Save the whole day's period stack for one class in a single submit."""
    date_raw = request.form.get("date", "").strip()
    classroom_id = request.form.get("classroom_id", type=int)
    classroom = db.session.get(Classroom, classroom_id) if classroom_id else None
    try:
        day = date.fromisoformat(date_raw)
    except ValueError:
        day = None

    if classroom is None or day is None:
        flash("Choose a valid date and class.", "error")
        return redirect(url_for("attendance.sessions") + "#timetable")

    errors = []
    for period in PERIODS:
        raw = request.form.get(f"subject_{period['start']}", "").strip()
        slot = TimetableSlot.query.filter_by(
            classroom_id=classroom.id,
            date=day,
            start_time=time.fromisoformat(period["start"]),
        ).first()
        if not raw:
            if slot is not None:
                db.session.delete(slot)
            continue
        try:
            subject_id = int(raw)
        except ValueError:
            subject_id = None
        subject = db.session.get(Subject, subject_id) if subject_id else None
        if subject is None:
            errors.append(f"{period['label']}: choose a valid subject.")
            continue
        if slot is None:
            slot = TimetableSlot(
                classroom_id=classroom.id,
                subject_id=subject.id,
                date=day,
                start_time=time.fromisoformat(period["start"]),
                end_time=time.fromisoformat(period["end"]),
            )
            db.session.add(slot)
        else:
            slot.subject_id = subject.id
            slot.end_time = time.fromisoformat(period["end"])

    if errors:
        db.session.rollback()
        for error in errors:
            flash(error, "error")
    else:
        db.session.commit()
        flash(
            f"Timetable saved for {classroom.name} on {day.strftime('%d %b %Y')}.",
            "success",
        )
    return redirect(
        url_for(
            "attendance.sessions",
            tt_date=day.isoformat(),
            tt_class=classroom.id,
        )
        + "#timetable"
    )


@bp.post("/timetable/<int:slot_id>/delete")
@roles_required("admin", "teacher")
def timetable_delete(slot_id):
    slot = db.session.get(TimetableSlot, slot_id) or abort(404)
    db.session.delete(slot)
    db.session.commit()
    if _wants_json():
        return jsonify(ok=True, message="Timetable slot removed.")
    flash("Timetable slot removed.", "success")
    return redirect(url_for("attendance.sessions") + "#timetable")


@bp.post("/quick-start")
@roles_required("admin", "teacher")
def quick_start():
    """Open (or create) today's open session for a subject and go straight to the camera."""
    user = get_current_user()
    classroom_id = request.form.get("classroom_id", type=int)
    subject_id = request.form.get("subject_id", type=int)
    subject = db.session.get(Subject, subject_id) if subject_id else None
    if subject is None or not teacher_can_access_classroom(user, classroom_id):
        flash("Choose one of your classes and a valid subject.", "error")
        return redirect(url_for("attendance.sessions"))

    today = date.today()
    existing = (
        AttendanceSession.query.filter_by(
            classroom_id=classroom_id,
            subject_id=subject_id,
            date=today,
            status="open",
        )
        .order_by(AttendanceSession.start_time)
        .first()
    )
    if existing:
        flash(f"Continuing the open {subject.code} session.", "info")
        return redirect(url_for("attendance.station", session_id=existing.id))

    start_time = datetime.now().replace(second=0, microsecond=0).time()
    for _ in range(60):
        clash = AttendanceSession.query.filter_by(
            classroom_id=classroom_id,
            subject_id=subject_id,
            date=today,
            start_time=start_time,
        ).first()
        if clash is None:
            break
        start_time = (
            datetime.combine(today, start_time) + timedelta(minutes=1)
        ).time()

    sess = AttendanceSession(
        classroom_id=classroom_id,
        subject_id=subject_id,
        date=today,
        start_time=start_time,
        created_by_id=user.id,
    )
    db.session.add(sess)
    db.session.commit()
    flash(f"Face attendance started for {subject.code} · {subject.name}.", "success")
    return redirect(url_for("attendance.station", session_id=sess.id))


@bp.route("/new", methods=["GET", "POST"])
@roles_required("admin", "teacher")
def session_new():
    user = get_current_user()
    if user.is_admin:
        classrooms = Classroom.query.order_by(Classroom.name).all()
    else:
        class_ids = [a.classroom_id for a in user.assignments]
        classrooms = (
            Classroom.query.filter(Classroom.id.in_(class_ids or [-1]))
            .order_by(Classroom.name)
            .all()
        )
    subjects = Subject.query.order_by(Subject.code).all()

    if request.method == "POST":
        classroom_id = request.form.get("classroom_id", type=int)
        subject_id = request.form.get("subject_id", type=int)
        date_raw = request.form.get("date", "")
        time_raw = request.form.get("start_time", "")

        errors = []
        if not teacher_can_access_classroom(user, classroom_id):
            errors.append("Select a class you are assigned to.")
        subject = db.session.get(Subject, subject_id) if subject_id else None
        if subject is None:
            errors.append("Select a valid subject.")
        try:
            session_date = date.fromisoformat(date_raw)
        except ValueError:
            session_date = None
            errors.append("Enter a valid date.")
        try:
            start_time = time.fromisoformat(time_raw)
        except ValueError:
            start_time = None
            errors.append("Enter a valid start time.")

        if not errors and AttendanceSession.query.filter_by(
            classroom_id=classroom_id,
            subject_id=subject_id,
            date=session_date,
            start_time=start_time,
        ).first():
            errors.append("A session with the same class, subject and time already exists.")

        if errors:
            for error in errors:
                flash(error, "error")
        else:
            sess = AttendanceSession(
                classroom_id=classroom_id,
                subject_id=subject_id,
                date=session_date,
                start_time=start_time,
                created_by_id=user.id,
            )
            db.session.add(sess)
            db.session.commit()
            flash("Attendance session created.", "success")
            return redirect(url_for("attendance.session_detail", session_id=sess.id))

    return render_template(
        "session_form.html",
        classrooms=classrooms,
        subjects=subjects,
        today=date.today().isoformat(),
    )


@bp.get("/<int:session_id>")
@roles_required("admin", "teacher")
def session_detail(session_id):
    sess = _session_or_404(session_id)
    _ensure_access(sess)
    students = (
        Student.query.filter_by(classroom_id=sess.classroom_id)
        .order_by(Student.usn)
        .all()
    )
    records = {record.student_id: record for record in sess.records}
    present = sum(1 for record in sess.records if record.status == "present")
    return render_template(
        "session_detail.html",
        sess=sess,
        students=students,
        records=records,
        present=present,
    )


@bp.get("/<int:session_id>/roster")
@roles_required("admin", "teacher")
def roster(session_id):
    """Read-only student list for the calendar popup."""
    sess = _session_or_404(session_id)
    _ensure_access(sess)
    students = (
        Student.query.filter_by(classroom_id=sess.classroom_id)
        .order_by(Student.usn)
        .all()
    )
    records = {record.student_id: record for record in sess.records}
    payload = []
    for student in students:
        record = records.get(student.id)
        payload.append(
            {
                "usn": student.usn,
                "name": student.name,
                "status": record.status if record else "pending",
                "source": record.source if record else None,
                "time": record.marked_at.strftime("%H:%M:%S") if record else None,
                "confidence": record.confidence if record else None,
            }
        )
    start_label = sess.start_time.strftime("%H:%M")
    end_label = PERIOD_ENDS.get(start_label)
    return jsonify(
        ok=True,
        session={
            "id": sess.id,
            "classroom": sess.classroom.name,
            "subject": f"{sess.subject.code} · {sess.subject.name}",
            "date": sess.date.strftime("%d %b %Y"),
            "time": f"{start_label}–{end_label}" if end_label else start_label,
            "status": sess.status,
            "detail_url": url_for("attendance.session_detail", session_id=sess.id),
        },
        students=payload,
    )


@bp.get("/<int:session_id>/station")
@roles_required("admin", "teacher")
def station(session_id):
    sess = _session_or_404(session_id)
    _ensure_access(sess)
    students = (
        Student.query.filter_by(classroom_id=sess.classroom_id, active=True)
        .order_by(Student.usn)
        .all()
    )
    unenrolled = [student for student in students if not student.enrolled]
    return render_template(
        "station.html",
        sess=sess,
        students=students,
        unenrolled=unenrolled,
        enrolled_count=len(students) - len(unenrolled),
    )


@bp.post("/<int:session_id>/scan")
@roles_required("admin", "teacher")
def scan(session_id):
    sess = _session_or_404(session_id)
    _ensure_access(sess)
    if not sess.is_open:
        return (
            jsonify(status="session_closed", message="This attendance session is closed."),
            409,
        )

    payload = request.get_json(silent=True) or {}
    image = payload.get("image")
    if not image:
        return jsonify(status="error", message="No image received."), 400

    result = current_app.extensions["recognizer"].match(image)

    if result.status != "ok":
        return jsonify(
            status=result.status,
            message=SCAN_MESSAGES.get(result.status, "Could not process the scan."),
            confidence=result.confidence,
            face_detected=result.status in ("unrecognized", "ambiguous"),
        )

    student = db.session.get(Student, result.student_id)
    if (
        student is None
        or not student.active
        or student.classroom_id != sess.classroom_id
    ):
        return jsonify(
            status="ineligible",
            message="Recognized student is not active in this class.",
            confidence=result.confidence,
        )

    existing = AttendanceRecord.query.filter_by(
        session_id=sess.id, student_id=student.id
    ).first()
    if existing:
        return jsonify(
            status="duplicate",
            message=f"{student.name} is already marked {existing.status} for this session.",
            student=_student_payload(student),
            time=existing.marked_at.strftime("%H:%M:%S"),
            confidence=result.confidence,
        )

    record = AttendanceRecord(
        session_id=sess.id,
        student_id=student.id,
        status="present",
        source="face",
        confidence=result.confidence,
    )
    db.session.add(record)
    db.session.flush()
    db.session.add(
        AuditLog(
            actor_id=get_current_user().id,
            action="attendance.face_mark",
            entity="attendance_record",
            entity_id=record.id,
            new_value="present",
            reason=f"Face match confidence {result.confidence}",
        )
    )
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify(
            status="duplicate",
            message=f"{student.name} is already marked for this session.",
            student=_student_payload(student),
            confidence=result.confidence,
        )

    return jsonify(
        status="present",
        message=f"Attendance recorded for {student.name}.",
        student=_student_payload(student),
        time=record.marked_at.strftime("%H:%M:%S"),
        confidence=result.confidence,
    )


@bp.post("/<int:session_id>/register-face")
@roles_required("admin", "teacher")
def register_face(session_id):
    """Register a newly detected face to a chosen student and mark them present."""
    sess = _session_or_404(session_id)
    _ensure_access(sess)
    user = get_current_user()
    if not sess.is_open:
        return (
            jsonify(ok=False, status="session_closed", message="This session is closed."),
            409,
        )

    payload = request.get_json(silent=True) or {}
    image = payload.get("image")
    try:
        student_id = int(payload.get("student_id"))
    except (TypeError, ValueError):
        student_id = None
    student = db.session.get(Student, student_id) if student_id else None
    if not image:
        return jsonify(ok=False, message="No captured image received."), 400
    if (
        student is None
        or not student.active
        or student.classroom_id != sess.classroom_id
    ):
        return jsonify(ok=False, message="Select an active student from this class."), 400
    if student.enrolled:
        return (
            jsonify(
                ok=False,
                message=f"{student.usn} already has a registered face. Scan again or mark attendance manually.",
            ),
            409,
        )

    engine = current_app.extensions["recognizer"]
    blob, error = engine.prepare_enrollment_image(image)
    if error:
        messages = {
            "no_face": "No clear face found. Face the camera and capture again.",
            "multiple_faces": "Multiple faces detected. Only one student in frame.",
            "bad_image": "The captured image could not be read.",
        }
        return jsonify(ok=False, message=messages.get(error, "Could not register this face.")), 400

    db.session.add(FaceSample(student_id=student.id, image=blob))
    existing = AttendanceRecord.query.filter_by(
        session_id=sess.id, student_id=student.id
    ).first()
    if existing:
        status = "duplicate"
        message = f"Face registered. {student.name} is already marked {existing.status}."
    else:
        record = AttendanceRecord(
            session_id=sess.id,
            student_id=student.id,
            status="present",
            source="face",
            marked_by_id=user.id,
        )
        db.session.add(record)
        db.session.flush()
        db.session.add(
            AuditLog(
                actor_id=user.id,
                action="attendance.face_mark",
                entity="attendance_record",
                entity_id=record.id,
                new_value="present",
                reason="Marked after station face registration",
            )
        )
        status = "present"
        message = f"Face registered. {student.name} marked present."

    db.session.add(
        AuditLog(
            actor_id=user.id,
            action="face.enroll",
            entity="student",
            entity_id=student.id,
            new_value="1 sample",
            reason="Registered from attendance station",
        )
    )
    db.session.commit()
    engine.invalidate()
    return jsonify(
        ok=True,
        status=status,
        face_detected=True,
        student=_student_payload(student),
        message=message,
    )


@bp.post("/<int:session_id>/finalize")
@roles_required("admin", "teacher")
def finalize(session_id):
    """Close the session and mark every unrecorded student absent."""
    sess = _session_or_404(session_id)
    _ensure_access(sess)
    user = get_current_user()
    if not sess.is_open:
        flash("This session is already closed.", "info")
        return redirect(url_for("attendance.session_detail", session_id=sess.id))

    students = Student.query.filter_by(
        classroom_id=sess.classroom_id, active=True
    ).all()
    recorded = {record.student_id for record in sess.records}
    present = sum(1 for record in sess.records if record.status == "present")
    added = 0
    for student in students:
        if student.id in recorded:
            continue
        db.session.add(
            AttendanceRecord(
                session_id=sess.id,
                student_id=student.id,
                status="absent",
                source="auto",
                marked_by_id=user.id,
            )
        )
        added += 1
    sess.status = "closed"
    db.session.add(
        AuditLog(
            actor_id=user.id,
            action="attendance.finalize",
            entity="attendance_session",
            entity_id=sess.id,
            new_value=f"{added} absent",
            reason="Session finalized; unmarked students marked absent",
        )
    )
    db.session.commit()
    flash(
        f"Session finalized. {present} present, {added} student(s) marked absent.",
        "success",
    )
    return redirect(url_for("attendance.session_detail", session_id=sess.id))


@bp.post("/<int:session_id>/mark")
@roles_required("admin", "teacher")
def mark(session_id):
    sess = _session_or_404(session_id)
    _ensure_access(sess)
    user = get_current_user()

    student = db.session.get(Student, request.form.get("student_id", type=int))
    status = request.form.get("status", "")
    reason = request.form.get("reason", "").strip()

    if (
        student is None
        or student.classroom_id != sess.classroom_id
        or status not in ("present", "absent")
    ):
        flash("Invalid student or attendance status.", "error")
        return redirect(url_for("attendance.session_detail", session_id=sess.id))
    if len(reason) < 3:
        flash("A reason (at least 3 characters) is required for manual changes.", "error")
        return redirect(url_for("attendance.session_detail", session_id=sess.id))

    existing = AttendanceRecord.query.filter_by(
        session_id=sess.id, student_id=student.id
    ).first()

    if existing is None:
        record = AttendanceRecord(
            session_id=sess.id,
            student_id=student.id,
            status=status,
            source="manual",
            marked_by_id=user.id,
        )
        db.session.add(record)
        db.session.flush()
        db.session.add(
            AuditLog(
                actor_id=user.id,
                action="attendance.manual_mark",
                entity="attendance_record",
                entity_id=record.id,
                old_value=None,
                new_value=status,
                reason=reason,
            )
        )
        db.session.commit()
        flash(f"{student.name} marked {status} manually.", "success")
    elif existing.status == status:
        flash(f"No change: {student.name} is already {status}.", "info")
    else:
        previous = existing.status
        existing.status = status
        existing.source = "manual"
        existing.marked_by_id = user.id
        existing.marked_at = datetime.now()
        db.session.add(
            AuditLog(
                actor_id=user.id,
                action="attendance.correct",
                entity="attendance_record",
                entity_id=existing.id,
                old_value=previous,
                new_value=status,
                reason=reason,
            )
        )
        db.session.commit()
        flash(f"{student.name} changed from {previous} to {status}.", "success")

    return redirect(url_for("attendance.session_detail", session_id=sess.id))


@bp.post("/<int:session_id>/status")
@roles_required("admin", "teacher")
def session_status(session_id):
    sess = _session_or_404(session_id)
    _ensure_access(sess)
    new_status = request.form.get("status")
    if new_status not in ("open", "closed"):
        flash("Invalid session status.", "error")
    else:
        sess.status = new_status
        db.session.commit()
        flash(f"Session {new_status}.", "success")
    return redirect(url_for("attendance.session_detail", session_id=sess.id))
