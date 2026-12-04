from datetime import datetime

from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="teacher")
    active = db.Column(db.Boolean, nullable=False, default=True)
    student_id = db.Column(
        db.Integer, db.ForeignKey("students.id"), unique=True, index=True
    )
    bio = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    assignments = db.relationship(
        "TeacherClass", back_populates="teacher", cascade="all, delete-orphan"
    )
    student = db.relationship("Student", back_populates="account", uselist=False)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self):
        return self.role in ("admin", "teacher")

    @property
    def is_student(self):
        return self.role == "student"


class Classroom(db.Model):
    __tablename__ = "classrooms"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), unique=True, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    students = db.relationship("Student", back_populates="classroom")
    assignments = db.relationship(
        "TeacherClass", back_populates="classroom", cascade="all, delete-orphan"
    )


class Subject(db.Model):
    __tablename__ = "subjects"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(30), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)


class TeacherClass(db.Model):
    __tablename__ = "teacher_classes"
    __table_args__ = (db.UniqueConstraint("teacher_id", "classroom_id"),)

    id = db.Column(db.Integer, primary_key=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    classroom_id = db.Column(db.Integer, db.ForeignKey("classrooms.id"), nullable=False)

    teacher = db.relationship("User", back_populates="assignments")
    classroom = db.relationship("Classroom", back_populates="assignments")


class Student(db.Model):
    __tablename__ = "students"

    id = db.Column(db.Integer, primary_key=True)
    usn = db.Column(db.String(30), unique=True, nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    classroom_id = db.Column(db.Integer, db.ForeignKey("classrooms.id"), nullable=False)
    email = db.Column(db.String(120))
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    classroom = db.relationship("Classroom", back_populates="students")
    account = db.relationship("User", back_populates="student", uselist=False)
    samples = db.relationship(
        "FaceSample", back_populates="student", cascade="all, delete-orphan"
    )
    attendance = db.relationship(
        "AttendanceRecord", back_populates="student", cascade="all, delete-orphan"
    )

    @property
    def enrolled(self):
        return len(self.samples) > 0


class FaceSample(db.Model):
    __tablename__ = "face_samples"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(
        db.Integer, db.ForeignKey("students.id"), nullable=False, index=True
    )
    image = db.Column(db.LargeBinary, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    student = db.relationship("Student", back_populates="samples")


class TimetableSlot(db.Model):
    __tablename__ = "timetable_slots"
    __table_args__ = (
        db.UniqueConstraint("classroom_id", "date", "start_time"),
    )

    id = db.Column(db.Integer, primary_key=True)
    classroom_id = db.Column(
        db.Integer, db.ForeignKey("classrooms.id"), nullable=False, index=True
    )
    subject_id = db.Column(db.Integer, db.ForeignKey("subjects.id"), nullable=False)
    date = db.Column(db.Date, nullable=False, index=True)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    classroom = db.relationship("Classroom")
    subject = db.relationship("Subject")


class AttendanceSession(db.Model):
    __tablename__ = "attendance_sessions"
    __table_args__ = (
        db.UniqueConstraint("classroom_id", "subject_id", "date", "start_time"),
    )

    id = db.Column(db.Integer, primary_key=True)
    classroom_id = db.Column(
        db.Integer, db.ForeignKey("classrooms.id"), nullable=False, index=True
    )
    subject_id = db.Column(db.Integer, db.ForeignKey("subjects.id"), nullable=False)
    date = db.Column(db.Date, nullable=False, index=True)
    start_time = db.Column(db.Time, nullable=False)
    status = db.Column(db.String(10), nullable=False, default="open")
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    classroom = db.relationship("Classroom")
    subject = db.relationship("Subject")
    created_by = db.relationship("User")
    records = db.relationship(
        "AttendanceRecord", back_populates="session", cascade="all, delete-orphan"
    )

    @property
    def is_open(self):
        return self.status == "open"


class AttendanceRecord(db.Model):
    __tablename__ = "attendance_records"
    __table_args__ = (db.UniqueConstraint("session_id", "student_id"),)

    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(
        db.Integer, db.ForeignKey("attendance_sessions.id"), nullable=False, index=True
    )
    student_id = db.Column(
        db.Integer, db.ForeignKey("students.id"), nullable=False, index=True
    )
    status = db.Column(db.String(10), nullable=False, default="present")
    source = db.Column(db.String(10), nullable=False, default="face")
    confidence = db.Column(db.Float)
    marked_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    marked_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    session = db.relationship("AttendanceSession", back_populates="records")
    student = db.relationship("Student", back_populates="attendance")
    marked_by = db.relationship("User")


class CorrectionRequest(db.Model):
    __tablename__ = "correction_requests"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=False, index=True
    )
    field = db.Column(db.String(20), nullable=False)
    current_value = db.Column(db.String(120), nullable=False)
    requested_value = db.Column(db.String(120), nullable=False)
    reason = db.Column(db.String(300))
    status = db.Column(db.String(10), nullable=False, default="pending", index=True)
    reviewed_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    review_note = db.Column(db.String(300))
    reviewed_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    user = db.relationship("User", foreign_keys=[user_id])
    reviewed_by = db.relationship("User", foreign_keys=[reviewed_by_id])


class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    action = db.Column(db.String(60), nullable=False)
    entity = db.Column(db.String(40), nullable=False)
    entity_id = db.Column(db.Integer)
    old_value = db.Column(db.String(60))
    new_value = db.Column(db.String(60))
    reason = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.now)

    actor = db.relationship("User")
