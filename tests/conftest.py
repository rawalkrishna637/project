import pytest

from smartattend import create_app
from smartattend.extensions import db
from smartattend.models import Classroom, Student, Subject, TeacherClass, User


@pytest.fixture
def app():
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite://",
            "WTF_CSRF_ENABLED": False,
            "SECRET_KEY": "test-secret",
        }
    )
    with app.app_context():
        admin = User(name="Admin", username="admin", role="admin")
        admin.set_password("admin123")
        teacher = User(name="Teacher", username="teacher1", role="teacher")
        teacher.set_password("teacher123")
        outsider = User(name="Outsider", username="teacher2", role="teacher")
        outsider.set_password("teacher123")

        classroom = Classroom(name="CSE 5A")
        subject = Subject(code="CS601", name="DBMS")
        db.session.add_all([admin, teacher, outsider, classroom, subject])
        db.session.flush()

        db.session.add(TeacherClass(teacher_id=teacher.id, classroom_id=classroom.id))
        students = [
            Student(usn="1HK24CS001", name="Asha Rao", classroom_id=classroom.id),
            Student(usn="1HK24CS002", name="Rahul Sharma", classroom_id=classroom.id),
            Student(usn="1HK24CS003", name="Meera Iyer", classroom_id=classroom.id),
        ]
        db.session.add_all(students)
        db.session.flush()

        student_user = User(
            name="Asha Rao",
            username="1hk24cs001",
            role="student",
            student_id=students[0].id,
        )
        student_user.set_password("student123")
        db.session.add(student_user)
        db.session.commit()

        app.config["TEST_IDS"] = {
            "admin": admin.id,
            "teacher": teacher.id,
            "outsider": outsider.id,
            "classroom": classroom.id,
            "subject": subject.id,
            "students": [s.id for s in students],
            "student_user": student_user.id,
        }

    yield app

    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def login(client, username="admin", password="admin123"):
    return client.post(
        "/login",
        data={"username": username, "password": password},
        follow_redirects=True,
    )


@pytest.fixture
def admin_client(client):
    login(client)
    return client


@pytest.fixture
def teacher_client(client):
    login(client, "teacher1", "teacher123")
    return client
