from datetime import date, time, timedelta

from smartattend.extensions import db
from smartattend.models import (
    AttendanceRecord,
    AttendanceSession,
    AuditLog,
    Classroom,
    CorrectionRequest,
    Student,
    Subject,
    TimetableSlot,
    User,
)
from smartattend.recognition import MatchResult

from .conftest import login


class StubRecognizer:
    def __init__(self, result):
        self.result = result
        self.calls = 0

    def match(self, _image):
        self.calls += 1
        return self.result

    def invalidate(self):
        pass


def create_session(app, start_hour=9):
    with app.app_context():
        sess = AttendanceSession(
            classroom_id=app.config["TEST_IDS"]["classroom"],
            subject_id=app.config["TEST_IDS"]["subject"],
            date=date.today(),
            start_time=time(start_hour, 0),
        )
        db.session.add(sess)
        db.session.commit()
        return sess.id


def test_login_required(client):
    response = client.get("/")
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_login_success_and_dashboard(admin_client):
    response = admin_client.get("/")
    assert response.status_code == 200
    assert b"Dashboard" in response.data
    assert b"Face-enrolled" in response.data


def test_login_failure(client):
    response = login(client, password="wrong-password")
    assert b"Invalid username or password" in response.data


def test_teacher_can_access_staff_pages(client):
    login(client, "teacher1", "teacher123")
    assert client.get("/admin/students").status_code == 200
    assert client.get("/admin/users").status_code == 200
    assert client.get("/reports").status_code == 200


def test_student_create_and_duplicate_usn(admin_client, app):
    admin_client.post(
        "/admin/students/new",
        data={
            "usn": "1hk24cs010",
            "name": "New Student",
            "classroom_id": app.config["TEST_IDS"]["classroom"],
        },
    )
    with app.app_context():
        assert Student.query.filter_by(usn="1HK24CS010").one()

    response = admin_client.post(
        "/admin/students/new",
        data={
            "usn": "1HK24CS010",
            "name": "Duplicate",
            "classroom_id": app.config["TEST_IDS"]["classroom"],
        },
        follow_redirects=True,
    )
    assert b"already exists" in response.data


def test_scan_marks_present_and_prevents_duplicate(admin_client, app):
    session_id = create_session(app)
    app.extensions["recognizer"] = StubRecognizer(
        MatchResult("ok", app.config["TEST_IDS"]["students"][0], 0.93)
    )

    response = admin_client.post(
        f"/sessions/{session_id}/scan",
        json={"image": "data:image/jpeg;base64,AAAA"},
    )
    assert response.status_code == 200
    assert response.get_json()["status"] == "present"

    response = admin_client.post(
        f"/sessions/{session_id}/scan",
        json={"image": "data:image/jpeg;base64,AAAA"},
    )
    assert response.get_json()["status"] == "duplicate"

    with app.app_context():
        records = AttendanceRecord.query.filter_by(session_id=session_id).all()
        assert len(records) == 1
        assert records[0].status == "present"
        assert records[0].source == "face"


def test_unrecognized_scan_creates_nothing(admin_client, app):
    session_id = create_session(app)
    app.extensions["recognizer"] = StubRecognizer(
        MatchResult("unrecognized", confidence=0.31)
    )

    response = admin_client.post(
        f"/sessions/{session_id}/scan", json={"image": "data:image/jpeg;base64,AAAA"}
    )
    body = response.get_json()
    assert body["status"] == "unrecognized"

    with app.app_context():
        assert AttendanceRecord.query.count() == 0


def test_manual_mark_requires_reason_and_writes_audit(admin_client, app):
    session_id = create_session(app)
    student_id = app.config["TEST_IDS"]["students"][0]

    response = admin_client.post(
        f"/sessions/{session_id}/mark",
        data={"student_id": student_id, "status": "present", "reason": ""},
        follow_redirects=True,
    )
    assert b"reason" in response.data.lower()

    admin_client.post(
        f"/sessions/{session_id}/mark",
        data={"student_id": student_id, "status": "present", "reason": "Camera offline"},
    )
    admin_client.post(
        f"/sessions/{session_id}/mark",
        data={"student_id": student_id, "status": "absent", "reason": "Marked in error"},
    )

    with app.app_context():
        record = AttendanceRecord.query.filter_by(
            session_id=session_id, student_id=student_id
        ).one()
        assert record.status == "absent"
        logs = AuditLog.query.order_by(AuditLog.id).all()
        assert len(logs) == 2
        assert logs[0].action == "attendance.manual_mark"
        assert logs[1].action == "attendance.correct"


def test_teacher_can_scan_any_class(client, app):
    session_id = create_session(app)
    login(client, "teacher2", "teacher123")
    app.extensions["recognizer"] = StubRecognizer(
        MatchResult("ok", app.config["TEST_IDS"]["students"][0], 0.9)
    )
    response = client.post(
        f"/sessions/{session_id}/scan", json={"image": "data:image/jpeg;base64,AAAA"}
    )
    assert response.status_code == 200
    assert response.get_json()["status"] == "present"


def test_report_and_csv_export(admin_client, app):
    session_id = create_session(app)
    student_id = app.config["TEST_IDS"]["students"][0]
    admin_client.post(
        f"/sessions/{session_id}/mark",
        data={"student_id": student_id, "status": "present", "reason": "Demo"},
    )

    today = date.today().isoformat()
    response = admin_client.get(
        f"/reports?class_id={app.config['TEST_IDS']['classroom']}"
        f"&date_from={today}&date_to={today}"
    )
    assert response.status_code == 200
    assert b"Asha Rao" in response.data

    csv_response = admin_client.get(
        f"/reports/export.csv?class_id={app.config['TEST_IDS']['classroom']}"
        f"&date_from={today}&date_to={today}"
    )
    assert csv_response.status_code == 200
    assert "text/csv" in csv_response.headers["Content-Type"]
    body = csv_response.data.decode("utf-8")
    assert "1HK24CS001" in body
    assert "100.0%" in body


def test_duplicate_session_rejected(admin_client, app):
    today = date.today().isoformat()
    payload = {
        "classroom_id": app.config["TEST_IDS"]["classroom"],
        "subject_id": app.config["TEST_IDS"]["subject"],
        "date": today,
        "start_time": "11:00",
    }
    admin_client.post("/sessions/new", data=payload)
    response = admin_client.post("/sessions/new", data=payload, follow_redirects=True)
    assert b"already exists" in response.data


def test_login_page_has_staff_and_student_sign_in(client):
    response = client.get("/login")
    assert response.status_code == 200
    assert b"Staff and student sign in" in response.data
    assert b"/register" in response.data


def test_staff_registration_creates_login(client, app):
    response = client.post(
        "/register",
        data={
            "name": "New Teacher",
            "username": "teacher9",
            "role": "teacher",
            "security_code": app.config["TEACHER_REGISTRATION_CODE"],
            "password": "secret9",
            "confirm": "secret9",
        },
        follow_redirects=True,
    )
    assert b"Teacher account created" in response.data

    with app.app_context():
        user = User.query.filter_by(username="teacher9").one()
        assert user.role == "teacher"
        assert user.check_password("secret9")

    response = login(client, "teacher9", "secret9")
    assert response.status_code == 200
    assert b"Dashboard" in response.data


def test_registration_rejects_duplicate_username_and_student_role(client, app):
    code = app.config["TEACHER_REGISTRATION_CODE"]
    response = client.post(
        "/register",
        data={
            "name": "Copy",
            "username": "admin",
            "role": "teacher",
            "security_code": code,
            "password": "secret9",
            "confirm": "secret9",
        },
    )
    assert b"already taken" in response.data

    response = client.post(
        "/register",
        data={
            "name": "Rogue",
            "username": "rogue",
            "role": "student",
            "security_code": code,
            "password": "secret9",
            "confirm": "secret9",
        },
    )
    assert response.status_code in (200, 302)

    with app.app_context():
        assert User.query.filter_by(username="rogue").first() is None


def test_face_login_and_portal_removed(client, admin_client):
    assert client.post("/login/face/scan", json={}).status_code == 404
    assert client.post("/login/face/register", json={}).status_code == 404
    assert admin_client.get("/me/face").status_code == 404
    assert admin_client.get("/me/attendance").status_code == 404


def test_teacher_creates_student_login(teacher_client, app):
    student_id = app.config["TEST_IDS"]["students"][1]
    teacher_client.post(
        "/admin/users/new",
        data={"role": "student", "student_id": student_id, "password": "secret1"},
        follow_redirects=True,
    )
    with app.app_context():
        user = User.query.filter_by(student_id=student_id).one()
        assert user.role == "student"
        assert user.username == "1HK24CS002"

    student_client = app.test_client()
    response = login(student_client, "1hk24cs002", "secret1")
    assert b"My attendance" in response.data
    assert b"Rahul Sharma" in response.data


def test_student_signs_in_and_sees_only_own_attendance(client):
    response = login(client, "1hk24cs001", "student123")
    assert response.status_code == 200
    assert b"My attendance" in response.data
    assert b"Asha Rao" in response.data

    assert client.get("/sessions").status_code == 403
    assert client.get("/reports").status_code == 403
    assert client.get("/admin/users").status_code == 403
    assert client.get("/classroom").status_code == 403
    assert client.get("/").status_code == 302


def test_teacher_login_opens_dashboard(teacher_client):
    response = teacher_client.get("/")
    assert response.status_code == 200
    assert b"Dashboard" in response.data


def test_timetable_add_duplicate_and_delete(admin_client, app):
    day = date.today()
    payload = {
        "classroom_id": app.config["TEST_IDS"]["classroom"],
        "subject_id": app.config["TEST_IDS"]["subject"],
        "date": day.isoformat(),
        "start_time": "08:00",
    }
    admin_client.post("/sessions/timetable/add", data=payload)
    with app.app_context():
        slot = TimetableSlot.query.one()
        slot_id = slot.id
        assert slot.date == day
        assert slot.end_time.strftime("%H:%M") == "08:50"

    response = admin_client.post(
        "/sessions/timetable/add", data=payload, follow_redirects=True
    )
    assert b"already has a subject" in response.data

    invalid = admin_client.post(
        "/sessions/timetable/add",
        data={**payload, "start_time": "09:00"},
        follow_redirects=True,
    )
    assert b"fixed 50-minute periods" in invalid.data

    admin_client.post(f"/sessions/timetable/{slot_id}/delete")
    with app.app_context():
        assert TimetableSlot.query.count() == 0


def test_admin_edits_username_and_password(admin_client, app):
    teacher_id = app.config["TEST_IDS"]["teacher"]
    response = admin_client.post(
        f"/admin/users/{teacher_id}/edit",
        data={"username": "TeacherOne", "password": "newpass1"},
        follow_redirects=True,
    )
    assert b"Account TeacherOne updated" in response.data

    with app.app_context():
        user = db.session.get(User, teacher_id)
        assert user.username == "TeacherOne"
        assert user.check_password("newpass1")

    fresh = app.test_client()
    assert b"Dashboard" in login(fresh, "TeacherOne", "newpass1").data

    clash = admin_client.post(
        f"/admin/users/{teacher_id}/edit",
        data={"username": "admin", "password": ""},
        follow_redirects=True,
    )
    assert b"already taken" in clash.data


def test_user_delete_requires_captcha(admin_client, app):
    outsider_id = app.config["TEST_IDS"]["outsider"]

    response = admin_client.post(
        f"/admin/users/{outsider_id}/delete",
        data={"confirm": "nope"},
        follow_redirects=True,
    )
    assert b"Deletion cancelled" in response.data
    with app.app_context():
        assert db.session.get(User, outsider_id) is not None

    response = admin_client.post(
        f"/admin/users/{outsider_id}/delete",
        data={"confirm": "remove"},
        follow_redirects=True,
    )
    assert b"User teacher2 removed" in response.data
    with app.app_context():
        assert db.session.get(User, outsider_id) is None


def test_admin_cannot_delete_self(admin_client, app):
    admin_id = app.config["TEST_IDS"]["admin"]
    response = admin_client.post(
        f"/admin/users/{admin_id}/delete",
        data={"confirm": "remove"},
        follow_redirects=True,
    )
    assert b"cannot delete your own account" in response.data
    with app.app_context():
        assert db.session.get(User, admin_id) is not None


def test_reports_overview_students_and_subjects(admin_client, app):
    session_id = create_session(app)
    student_id = app.config["TEST_IDS"]["students"][0]
    admin_client.post(
        f"/sessions/{session_id}/mark",
        data={"student_id": student_id, "status": "present", "reason": "Demo"},
    )

    response = admin_client.get("/reports")
    assert response.status_code == 200
    assert b"Student attendance" in response.data
    assert b"Asha Rao" in response.data
    assert b"Subject strength" in response.data
    assert b"CS601" in response.data
    assert b"100.0%" in response.data


def test_teacher_cannot_manage_staff_accounts(teacher_client, app):
    ids = app.config["TEST_IDS"]
    page = teacher_client.get("/admin/users")
    assert b"Only an administrator can create teacher or administrator accounts" in page.data

    response = teacher_client.post(
        f"/admin/users/{ids['teacher']}/edit",
        data={"username": "hijack", "password": "secret9"},
        follow_redirects=True,
    )
    assert b"Teachers can only edit student accounts" in response.data

    response = teacher_client.post(
        f"/admin/users/{ids['outsider']}/delete",
        data={"confirm": "remove"},
        follow_redirects=True,
    )
    assert b"Teachers can only delete student accounts" in response.data

    response = teacher_client.post(
        f"/admin/users/{ids['admin']}/toggle",
        follow_redirects=True,
    )
    assert b"Teachers can only deactivate student accounts" in response.data

    response = teacher_client.post(
        "/admin/users/new",
        data={
            "name": "Rogue Teacher",
            "username": "rogue1",
            "role": "teacher",
            "password": "secret9",
        },
        follow_redirects=True,
    )
    assert b"Teachers can only create student logins" in response.data

    with app.app_context():
        assert db.session.get(User, ids["outsider"]) is not None
        assert db.session.get(User, ids["admin"]).active is True
        assert User.query.filter_by(username="rogue1").first() is None


def test_teacher_can_manage_student_login(teacher_client, app):
    student_user_id = app.config["TEST_IDS"]["student_user"]

    teacher_client.post(
        f"/admin/users/{student_user_id}/edit",
        data={"username": "asha.rao", "password": "secret7"},
        follow_redirects=True,
    )
    with app.app_context():
        user = db.session.get(User, student_user_id)
        assert user.username == "asha.rao"
        assert user.check_password("secret7")

    response = teacher_client.post(
        f"/admin/users/{student_user_id}/delete",
        data={"confirm": "remove"},
        follow_redirects=True,
    )
    assert b"User asha.rao removed" in response.data
    with app.app_context():
        assert db.session.get(User, student_user_id) is None


def test_admin_can_manage_other_admin(admin_client, app):
    with app.app_context():
        second = User(name="Second Admin", username="admin2", role="admin")
        second.set_password("admin456")
        db.session.add(second)
        db.session.commit()
        second_id = second.id

    response = admin_client.post(
        f"/admin/users/{second_id}/edit",
        data={"username": "admin-two", "password": ""},
        follow_redirects=True,
    )
    assert b"Account admin-two updated" in response.data

    response = admin_client.post(
        f"/admin/users/{second_id}/delete",
        data={"confirm": "remove"},
        follow_redirects=True,
    )
    assert b"User admin-two removed" in response.data
    with app.app_context():
        assert db.session.get(User, second_id) is None


def test_timetable_save_stack(admin_client, app):
    day = date.today()
    classroom_id = app.config["TEST_IDS"]["classroom"]
    subject_id = app.config["TEST_IDS"]["subject"]
    response = admin_client.post(
        "/sessions/timetable/save",
        data={
            "date": day.isoformat(),
            "classroom_id": classroom_id,
            f"subject_08:00": subject_id,
            f"subject_10:00": subject_id,
            f"subject_13:50": subject_id,
        },
        follow_redirects=True,
    )
    assert b"Timetable saved" in response.data
    assert b"Period 6" in response.data

    with app.app_context():
        slots = TimetableSlot.query.order_by(TimetableSlot.start_time).all()
        assert [slot.start_time.strftime("%H:%M") for slot in slots] == [
            "08:00",
            "10:00",
            "13:50",
        ]
        assert slots[-1].end_time.strftime("%H:%M") == "14:40"

    admin_client.post(
        "/sessions/timetable/save",
        data={
            "date": day.isoformat(),
            "classroom_id": classroom_id,
            f"subject_08:00": "",
            f"subject_10:00": "",
            f"subject_13:50": subject_id,
        },
    )
    with app.app_context():
        slots = TimetableSlot.query.all()
        assert len(slots) == 1
        assert slots[0].start_time.strftime("%H:%M") == "13:50"


def test_subject_edit_and_classroom_schedule(admin_client, app):
    day = date.today()
    classroom_id = app.config["TEST_IDS"]["classroom"]
    subject_id = app.config["TEST_IDS"]["subject"]
    admin_client.post(
        "/sessions/timetable/add",
        data={
            "classroom_id": classroom_id,
            "subject_id": subject_id,
            "date": day.isoformat(),
            "start_time": "10:50",
        },
    )

    listing = admin_client.get("/classroom")
    assert listing.status_code == 200
    assert b"CS601" in listing.data
    assert b"Period 4" in listing.data

    detail = admin_client.get(f"/classroom/{subject_id}")
    assert detail.status_code == 200
    assert day.strftime("%A").encode() in detail.data
    assert b"10:50" in detail.data
    assert b"Period 4" in detail.data

    updated = admin_client.post(
        f"/admin/subjects/{subject_id}/edit",
        data={"code": "CS699", "name": "Advanced DBMS"},
        follow_redirects=True,
    )
    assert b"Subject CS699 updated" in updated.data
    with app.app_context():
        subject = db.session.get(Subject, subject_id)
        assert subject.code == "CS699"
        assert subject.name == "Advanced DBMS"

    with app.app_context():
        db.session.add(Subject(code="CS602", name="Operating Systems"))
        db.session.commit()
    clash = admin_client.post(
        f"/admin/subjects/{subject_id}/edit",
        data={"code": "CS602", "name": "Advanced DBMS"},
        follow_redirects=True,
    )
    assert b"already used" in clash.data


def test_calendar_day_roster_and_start_from_slot(admin_client, app):
    day = date.today()
    student_id = app.config["TEST_IDS"]["students"][0]
    admin_client.post(
        "/sessions/timetable/add",
        data={
            "classroom_id": app.config["TEST_IDS"]["classroom"],
            "subject_id": app.config["TEST_IDS"]["subject"],
            "date": day.isoformat(),
            "start_time": "08:00",
        },
    )

    body = admin_client.get(f"/sessions/day/{day.isoformat()}").get_json()
    assert body["ok"] is True
    slot = body["slots"][0]
    assert slot["code"] == "CS601"
    assert slot["session_id"] is None
    assert slot["total"] == 3
    assert slot["end"] == "08:50"
    break_rows = [
        (row["label"], row["time"], row["end"])
        for row in body["slots"]
        if row["kind"] == "break"
    ]
    assert len(break_rows) == 3
    assert ("Lunch", "13:00", "13:50") in break_rows
    free_rows = [
        (row["label"], row["time"], row["end"])
        for row in body["slots"]
        if row["kind"] == "free"
    ]
    assert len(free_rows) == 7
    assert ("Period 2", "08:50", "09:40") in free_rows
    assert ("Period 8", "15:30", "16:20") in free_rows

    started = admin_client.post(
        "/sessions/from-slot",
        json={
            "date": day.isoformat(),
            "classroom_id": app.config["TEST_IDS"]["classroom"],
            "subject_id": app.config["TEST_IDS"]["subject"],
            "time": "08:00",
        },
    ).get_json()
    assert started["ok"] is True
    session_id = started["session_id"]

    app.extensions["recognizer"] = StubRecognizer(
        MatchResult("ok", student_id, 0.95)
    )
    admin_client.post(
        f"/sessions/{session_id}/scan", json={"image": "data:image/jpeg;base64,AAAA"}
    )

    roster = admin_client.get(f"/sessions/{session_id}/roster").get_json()
    statuses = {row["usn"]: row["status"] for row in roster["students"]}
    assert statuses["1HK24CS001"] == "present"
    assert statuses["1HK24CS002"] == "pending"

    body = admin_client.get(f"/sessions/day/{day.isoformat()}").get_json()
    slot = body["slots"][0]
    assert slot["session_id"] == session_id
    assert slot["present"] == 1
    assert slot["absent"] == 2

    again = admin_client.post(
        "/sessions/from-slot",
        json={
            "date": day.isoformat(),
            "classroom_id": app.config["TEST_IDS"]["classroom"],
            "subject_id": app.config["TEST_IDS"]["subject"],
            "time": "08:00",
        },
    ).get_json()
    assert again["existed"] is True
    assert again["session_id"] == session_id


def test_teacher_user_listing_hides_admins(teacher_client):
    page = teacher_client.get("/admin/users")
    assert page.status_code == 200
    assert b"<td>admin</td>" not in page.data
    assert b"teacher2" in page.data
    assert b"1hk24cs001" in page.data


def test_admin_user_listing_shows_admins(admin_client):
    page = admin_client.get("/admin/users")
    assert page.status_code == 200
    assert b"<td>admin</td>" in page.data


def test_teacher_registration_accepts_all_codes(client, app):
    for index, code in enumerate(("9763422296", "7795872955"), start=1):
        response = client.post(
            "/register",
            data={
                "name": f"New Teacher {index}",
                "username": f"newteacher{index}",
                "role": "teacher",
                "security_code": code,
                "password": "secret9",
                "confirm": "secret9",
            },
            follow_redirects=True,
        )
        assert b"Teacher account created" in response.data

    response = client.post(
        "/register",
        data={
            "name": "Bad Code",
            "username": "badcode",
            "role": "teacher",
            "security_code": "0000000000",
            "password": "secret9",
            "confirm": "secret9",
        },
        follow_redirects=True,
    )
    assert b"teacher registration code is incorrect" in response.data

    with app.app_context():
        assert User.query.filter_by(username="newteacher1").one()
        assert User.query.filter_by(username="newteacher2").one()
        assert User.query.filter_by(username="badcode").first() is None


def test_student_portal_calendar_schedule_and_bio(client, app):
    login(client, "1hk24cs001", "student123")
    tomorrow = date.today() + timedelta(days=1)
    with app.app_context():
        db.session.add(
            TimetableSlot(
                classroom_id=app.config["TEST_IDS"]["classroom"],
                subject_id=app.config["TEST_IDS"]["subject"],
                date=tomorrow,
                start_time=time(9, 0),
                end_time=time(9, 50),
            )
        )
        db.session.commit()

    schedule = client.get("/sessions/mine/schedule")
    assert schedule.status_code == 200
    assert b"Upcoming classes" in schedule.data
    assert b"CS601" in schedule.data

    calendar_page = client.get("/sessions/mine/calendar")
    assert calendar_page.status_code == 200
    assert b"Attendance calendar" in calendar_page.data
    assert b"scheduled" in calendar_page.data

    long_bio = " ".join(["word"] * 51)
    response = client.post(
        "/sessions/mine/bio", data={"bio": long_bio}, follow_redirects=True
    )
    assert b"50 words or fewer" in response.data
    with app.app_context():
        user = User.query.filter_by(username="1hk24cs001").one()
        assert user.bio is None

    response = client.post(
        "/sessions/mine/bio",
        data={"bio": "I enjoy databases, cricket and building small web apps."},
        follow_redirects=True,
    )
    assert b"Bio updated" in response.data
    with app.app_context():
        user = User.query.filter_by(username="1hk24cs001").one()
        assert user.bio == "I enjoy databases, cricket and building small web apps."

    assert client.post("/sessions/timetable/add", data={}).status_code == 403
    assert client.get("/admin/students").status_code == 403


def test_student_day_popup_shows_present_absent_pending_scheduled(client, app):
    today = date.today()
    ids = app.config["TEST_IDS"]
    with app.app_context():
        extra_subjects = [
            Subject(code="CS602", name="Operating Systems"),
            Subject(code="CS603", name="Networks"),
            Subject(code="CS604", name="Compilers"),
        ]
        db.session.add_all(extra_subjects)
        db.session.flush()
        sessions = [
            AttendanceSession(
                classroom_id=ids["classroom"],
                subject_id=ids["subject"],
                date=today,
                start_time=time(9, 0),
            ),
            AttendanceSession(
                classroom_id=ids["classroom"],
                subject_id=extra_subjects[0].id,
                date=today,
                start_time=time(10, 0),
            ),
            AttendanceSession(
                classroom_id=ids["classroom"],
                subject_id=extra_subjects[1].id,
                date=today,
                start_time=time(11, 0),
            ),
        ]
        db.session.add_all(sessions)
        db.session.flush()
        db.session.add_all(
            [
                AttendanceRecord(
                    session_id=sessions[0].id,
                    student_id=ids["students"][0],
                    status="present",
                    source="face",
                ),
                AttendanceRecord(
                    session_id=sessions[1].id,
                    student_id=ids["students"][0],
                    status="absent",
                    source="auto",
                ),
                TimetableSlot(
                    classroom_id=ids["classroom"],
                    subject_id=extra_subjects[2].id,
                    date=today,
                    start_time=time(13, 50),
                    end_time=time(14, 40),
                ),
            ]
        )
        db.session.commit()

    login(client, "1hk24cs001", "student123")
    body = client.get(f"/sessions/mine/day/{today.isoformat()}").get_json()
    assert body["ok"] is True
    statuses = [row["status"] for row in body["classes"]]
    assert statuses == ["present", "absent", "pending", "scheduled"]
    assert body["summary"] == {
        "present": 1,
        "absent": 1,
        "pending": 1,
        "scheduled": 1,
    }
    absent_row = body["classes"][1]
    assert absent_row["status"] == "absent"
    assert absent_row["code"] == "CS602"


def test_staff_upcoming_grouped_by_day(admin_client, app):
    tomorrow = date.today() + timedelta(days=1)
    ids = app.config["TEST_IDS"]
    with app.app_context():
        other_class = Classroom(name="CSE 6B")
        other_subject = Subject(code="CS999", name="Elective")
        db.session.add_all([other_class, other_subject])
        db.session.flush()
        db.session.add_all(
            [
                TimetableSlot(
                    classroom_id=ids["classroom"],
                    subject_id=ids["subject"],
                    date=tomorrow,
                    start_time=time(9, 0),
                    end_time=time(9, 50),
                ),
                TimetableSlot(
                    classroom_id=other_class.id,
                    subject_id=other_subject.id,
                    date=tomorrow,
                    start_time=time(9, 0),
                    end_time=time(9, 50),
                ),
            ]
        )
        db.session.commit()

    admin_page = admin_client.get("/sessions/upcoming")
    assert admin_page.status_code == 200
    assert b"CS601" in admin_page.data
    assert b"CS999" in admin_page.data
    assert tomorrow.strftime("%a, %d %b %Y").encode() in admin_page.data

    teacher_client = app.test_client()
    login(teacher_client, "teacher1", "teacher123")
    teacher_page = teacher_client.get("/sessions/upcoming")
    assert teacher_page.status_code == 200
    assert b"CS601" in teacher_page.data
    assert b"CS999" in teacher_page.data


def test_student_dashboard_overview_and_redirect(client, app):
    ids = app.config["TEST_IDS"]
    tomorrow = date.today() + timedelta(days=1)
    with app.app_context():
        sess = AttendanceSession(
            classroom_id=ids["classroom"],
            subject_id=ids["subject"],
            date=date.today(),
            start_time=time(8, 0),
            status="closed",
        )
        db.session.add(sess)
        db.session.flush()
        db.session.add(
            AttendanceRecord(
                session_id=sess.id,
                student_id=ids["students"][0],
                status="present",
                source="face",
            )
        )
        db.session.add(
            TimetableSlot(
                classroom_id=ids["classroom"],
                subject_id=ids["subject"],
                date=tomorrow,
                start_time=time(9, 0),
                end_time=time(9, 50),
            )
        )
        db.session.commit()

    login(client, "1hk24cs001", "student123")
    response = client.get("/sessions/mine/dashboard")
    assert response.status_code == 200
    assert b"Student dashboard" in response.data
    assert b"Welcome back, Asha" in response.data
    assert b"100.0%" in response.data
    assert b"Next class" in response.data
    assert b"CS601" in response.data

    redirect = client.get("/")
    assert redirect.status_code == 302
    assert redirect.headers["Location"].endswith("/sessions/mine/dashboard")


def test_student_correction_request_validation(client, app):
    login(client, "1hk24cs001", "student123")
    page = client.get("/sessions/mine/dashboard")
    assert b"Request a correction" in page.data

    response = client.post(
        "/sessions/mine/corrections",
        data={
            "field": "name",
            "requested_value": "Asha R. Rao",
            "reason": "Spelling on ID card",
        },
        follow_redirects=True,
    )
    assert b"Correction request sent" in response.data
    with app.app_context():
        req = CorrectionRequest.query.one()
        assert req.field == "name"
        assert req.current_value == "Asha Rao"
        assert req.requested_value == "Asha R. Rao"
        assert req.status == "pending"

    duplicate = client.post(
        "/sessions/mine/corrections",
        data={"field": "name", "requested_value": "Asha R. Rao"},
        follow_redirects=True,
    )
    assert b"already have a pending name correction request" in duplicate.data

    same = client.post(
        "/sessions/mine/corrections",
        data={"field": "usn", "requested_value": "1hk24cs001"},
        follow_redirects=True,
    )
    assert b"already set to that value" in same.data

    invalid = client.post(
        "/sessions/mine/corrections",
        data={"field": "class", "requested_value": "CSE 6B"},
        follow_redirects=True,
    )
    assert b"Choose name, USN or username" in invalid.data

    with app.app_context():
        assert CorrectionRequest.query.count() == 1


def test_admin_approves_name_then_username_correction(admin_client, app):
    ids = app.config["TEST_IDS"]
    student_client = app.test_client()
    login(student_client, "1hk24cs001", "student123")

    student_client.post(
        "/sessions/mine/corrections",
        data={
            "field": "name",
            "requested_value": "Asha R. Rao",
            "reason": "ID card spelling",
        },
    )
    with app.app_context():
        req_id = CorrectionRequest.query.one().id

    page = admin_client.get("/admin/corrections")
    assert page.status_code == 200
    assert b"Correction requests" in page.data
    assert b"Asha R. Rao" in page.data

    response = admin_client.post(
        f"/admin/corrections/{req_id}/approve",
        data={"note": "Checked ID card"},
        follow_redirects=True,
    )
    assert b"updated to Asha R. Rao" in response.data

    with app.app_context():
        student = db.session.get(Student, ids["students"][0])
        user = db.session.get(User, ids["student_user"])
        req = db.session.get(CorrectionRequest, req_id)
        assert student.name == "Asha R. Rao"
        assert user.name == "Asha R. Rao"
        assert req.status == "approved"
        assert req.review_note == "Checked ID card"
        assert AuditLog.query.filter_by(action="correction.approve").count() == 1

    student_client.post(
        "/sessions/mine/corrections",
        data={"field": "username", "requested_value": "asha.rao"},
    )
    with app.app_context():
        req_id = CorrectionRequest.query.filter_by(
            field="username", status="pending"
        ).one().id

    response = admin_client.post(
        f"/admin/corrections/{req_id}/approve", data={}, follow_redirects=True
    )
    assert b"updated to asha.rao" in response.data
    with app.app_context():
        assert db.session.get(User, ids["student_user"]).username == "asha.rao"

    fresh = app.test_client()
    assert b"Student dashboard" in login(fresh, "asha.rao", "student123").data


def test_admin_rejects_correction_request(admin_client, app):
    ids = app.config["TEST_IDS"]
    with app.app_context():
        req = CorrectionRequest(
            user_id=ids["student_user"],
            field="usn",
            current_value="1HK24CS001",
            requested_value="1HK24CS999",
            reason="Typo",
        )
        db.session.add(req)
        db.session.commit()
        req_id = req.id

    response = admin_client.post(
        f"/admin/corrections/{req_id}/reject",
        data={"note": "ID card shows 1HK24CS001"},
        follow_redirects=True,
    )
    assert b"rejected" in response.data.lower()
    with app.app_context():
        req = db.session.get(CorrectionRequest, req_id)
        assert req.status == "rejected"
        assert req.review_note == "ID card shows 1HK24CS001"
        assert db.session.get(Student, ids["students"][0]).usn == "1HK24CS001"


def test_teacher_reviews_student_usn_correction(teacher_client, app):
    ids = app.config["TEST_IDS"]
    student_client = app.test_client()
    login(student_client, "1hk24cs001", "student123")
    student_client.post(
        "/sessions/mine/corrections",
        data={"field": "usn", "requested_value": "1hk24cs011"},
    )
    with app.app_context():
        req_id = CorrectionRequest.query.one().id

    page = teacher_client.get("/admin/corrections")
    assert page.status_code == 200
    assert b"1HK24CS011" in page.data

    response = teacher_client.post(
        f"/admin/corrections/{req_id}/approve", data={}, follow_redirects=True
    )
    assert b"updated to 1HK24CS011" in response.data
    with app.app_context():
        assert db.session.get(Student, ids["students"][0]).usn == "1HK24CS011"

    assert student_client.get("/admin/corrections").status_code == 403
    assert (
        student_client.post(
            f"/admin/corrections/{req_id}/approve", data={}
        ).status_code
        == 403
    )


def test_correction_approval_blocks_conflicting_usn(admin_client, app):
    ids = app.config["TEST_IDS"]
    with app.app_context():
        req = CorrectionRequest(
            user_id=ids["student_user"],
            field="usn",
            current_value="1HK24CS001",
            requested_value="1HK24CS099",
        )
        db.session.add(req)
        db.session.add(
            Student(usn="1HK24CS099", name="Other Student", classroom_id=ids["classroom"])
        )
        db.session.commit()
        req_id = req.id

    response = admin_client.post(
        f"/admin/corrections/{req_id}/approve", data={}, follow_redirects=True
    )
    assert b"already used by another student" in response.data
    with app.app_context():
        assert db.session.get(CorrectionRequest, req_id).status == "pending"
        assert db.session.get(Student, ids["students"][0]).usn == "1HK24CS001"


def test_deleting_student_login_removes_its_corrections(admin_client, app):
    ids = app.config["TEST_IDS"]
    with app.app_context():
        db.session.add(
            CorrectionRequest(
                user_id=ids["student_user"],
                field="name",
                current_value="Asha Rao",
                requested_value="Asha",
            )
        )
        db.session.commit()

    admin_client.post(
        f"/admin/users/{ids['student_user']}/delete",
        data={"confirm": "remove"},
        follow_redirects=True,
    )
    with app.app_context():
        assert db.session.get(User, ids["student_user"]) is None
        assert CorrectionRequest.query.count() == 0
