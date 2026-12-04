import urllib.request
from datetime import date, time, timedelta
from pathlib import Path

import click
from flask import current_app
from flask.cli import with_appcontext

from .extensions import db
from .models import (
    AttendanceSession,
    Classroom,
    Student,
    Subject,
    TeacherClass,
    TimetableSlot,
    User,
)
from .periods import PERIOD_ENDS

MODELS = {
    "face_detection_yunet_2023mar.onnx": (
        "https://github.com/opencv/opencv_zoo/raw/main/models/"
        "face_detection_yunet/face_detection_yunet_2023mar.onnx"
    ),
    "face_recognition_sface_2021dec.onnx": (
        "https://github.com/opencv/opencv_zoo/raw/main/models/"
        "face_recognition_sface/face_recognition_sface_2021dec.onnx"
    ),
}


@click.command("seed")
@with_appcontext
def seed_command():
    if User.query.filter_by(username="admin").first():
        click.echo("Seed skipped: an 'admin' account already exists.")
        return

    admin = User(name="System Administrator", username="admin", role="admin")
    admin.set_password("admin123")
    teacher = User(name="Demo Teacher", username="teacher1", role="teacher")
    teacher.set_password("teacher123")
    db.session.add_all([admin, teacher])

    classrooms = [Classroom(name=f"CSE 5{section}") for section in "ABCDEF"]
    classroom = classrooms[0]
    dbms = Subject(code="CS601", name="DBMS")
    os_subject = Subject(code="CS602", name="Operating Systems")
    sep = Subject(code="BCS501", name="Software Engineering and Project Management")
    db.session.add_all(classrooms + [dbms, os_subject, sep])
    db.session.flush()

    db.session.add(TeacherClass(teacher_id=teacher.id, classroom_id=classroom.id))

    students = [
        Student(usn=usn, name=name, classroom_id=classroom.id)
        for usn, name in [
            ("1HK24CS001", "Asha Rao"),
            ("1HK24CS002", "Rahul Sharma"),
            ("1HK24CS003", "Meera Iyer"),
            ("1HK24CS004", "Arjun Nair"),
            ("1HK24CS005", "Sneha Patil"),
            ("1HK24CS006", "Kiran Kumar"),
            ("1HK24CS007", "Divya Menon"),
            ("1HK24CS008", "Rohan Gupta"),
            ("1HK24CS009", "Ananya Shetty"),
            ("1HK24CS010", "Vikram Reddy"),
        ]
    ]
    db.session.add_all(students)
    db.session.flush()

    student_login = User(
        name=students[0].name,
        username="1hk24cs001",
        role="student",
        student_id=students[0].id,
    )
    student_login.set_password("student123")
    db.session.add(student_login)

    upcoming_weekdays = []
    cursor = date.today() + timedelta(days=1)
    while len(upcoming_weekdays) < 5:
        if cursor.weekday() < 5:
            upcoming_weekdays.append(cursor)
        cursor += timedelta(days=1)

    for class_day in upcoming_weekdays:
        for start, subject in [
            (time(8, 0), sep),
            (time(8, 50), dbms),
            (time(10, 0), os_subject),
        ]:
            start_label = start.strftime("%H:%M")
            db.session.add(
                TimetableSlot(
                    classroom_id=classroom.id,
                    subject_id=subject.id,
                    date=class_day,
                    start_time=start,
                    end_time=time.fromisoformat(PERIOD_ENDS[start_label]),
                )
            )

    db.session.add(
        AttendanceSession(
            classroom_id=classroom.id,
            subject_id=dbms.id,
            date=date.today(),
            start_time=time(9, 0),
            created_by_id=teacher.id,
        )
    )
    db.session.commit()

    click.echo("Seeded demo data:")
    click.echo("  admin / admin123          (administrator)")
    click.echo("  teacher1 / teacher123     (teacher, manages student logins)")
    click.echo("  1hk24cs001 / student123   (student login for Asha Rao, view-only)")
    click.echo("  Class CSE 5A–5F (10 demo students in 5A), subjects CS601, CS602 and BCS501")
    click.echo("  Date-wise timetable for the next 5 weekdays in CSE 5A:")
    click.echo("    08:00–08:50 BCS501, 08:50–09:40 CS601, 10:00–10:50 CS602")
    click.echo("  One open session today at 09:00 (DBMS)")
    click.echo("Change these demo passwords before any real use.")


@click.command("download-models")
@with_appcontext
def download_models_command():
    models_dir = Path(current_app.root_path) / "models"
    models_dir.mkdir(exist_ok=True)
    for name, url in MODELS.items():
        destination = models_dir / name
        if destination.exists():
            click.echo(f"{name} already present.")
            continue
        click.echo(f"Downloading {name} ...")
        urllib.request.urlretrieve(url, destination)
        click.echo(f"Saved {destination}")


def register_cli(app):
    app.cli.add_command(seed_command)
    app.cli.add_command(download_models_command)
