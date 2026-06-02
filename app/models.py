from datetime import datetime
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from flask_bcrypt import Bcrypt
import pickle

db     = SQLAlchemy()
bcrypt = Bcrypt()


# ── Teacher ────────────────────────────────────────────────────────────────────
class Teacher(UserMixin, db.Model):
    __tablename__ = "teachers"

    id            = db.Column(db.Integer, primary_key=True)
    name          = db.Column(db.String(100), nullable=False)
    email         = db.Column(db.String(150), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at    = db.Column(db.DateTime, default=datetime.utcnow)

    # relationship: one teacher → many batches
    batches = db.relationship("Batch", backref="teacher", lazy=True,
                               cascade="all, delete-orphan")

    def set_password(self, password):
        self.password_hash = bcrypt.generate_password_hash(password).decode("utf-8")

    def check_password(self, password):
        return bcrypt.check_password_hash(self.password_hash, password)

    def __repr__(self):
        return f"<Teacher {self.email}>"


# ── Batch ──────────────────────────────────────────────────────────────────────
class Batch(db.Model):
    __tablename__ = "batches"

    id         = db.Column(db.Integer, primary_key=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("teachers.id"), nullable=False)
    name       = db.Column(db.String(100), nullable=False)      # e.g. "CS-A 2024"
    subject    = db.Column(db.String(100), nullable=True)       # e.g. "Mathematics"
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    # relationships
    students   = db.relationship("Student",    backref="batch", lazy=True,
                                  cascade="all, delete-orphan")
    attendance = db.relationship("Attendance", backref="batch", lazy=True,
                                  cascade="all, delete-orphan")

    @property
    def student_count(self):
        return len(self.students)

    def __repr__(self):
        return f"<Batch {self.name}>"


# ── Student ────────────────────────────────────────────────────────────────────
class Student(db.Model):
    __tablename__ = "students"

    id             = db.Column(db.Integer, primary_key=True)
    batch_id       = db.Column(db.Integer, db.ForeignKey("batches.id"), nullable=False)
    name           = db.Column(db.String(100), nullable=False)
    roll_no        = db.Column(db.String(30),  nullable=False)
    email          = db.Column(db.String(150), nullable=True)
    photo_path     = db.Column(db.String(255), nullable=True)   # relative path inside static/uploads
    face_encoding  = db.Column(db.LargeBinary, nullable=True)   # pickled numpy array
    enrolled_at    = db.Column(db.DateTime, default=datetime.utcnow)

    # relationships
    attendance = db.relationship("Attendance", backref="student", lazy=True,
                                  cascade="all, delete-orphan")

    def set_encoding(self, numpy_encoding):
        """Store a numpy face encoding as binary blob."""
        self.face_encoding = pickle.dumps(numpy_encoding)

    def get_encoding(self):
        """Retrieve the numpy face encoding from binary blob."""
        if self.face_encoding:
            return pickle.loads(self.face_encoding)
        return None

    def __repr__(self):
        return f"<Student {self.name} ({self.roll_no})>"


# ── Attendance ─────────────────────────────────────────────────────────────────
class Attendance(db.Model):
    __tablename__ = "attendance"

    id         = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("students.id"), nullable=False)
    batch_id   = db.Column(db.Integer, db.ForeignKey("batches.id"),   nullable=False)
    date       = db.Column(db.Date,    nullable=False, default=datetime.utcnow)
    time       = db.Column(db.Time,    nullable=True)
    status     = db.Column(db.String(20), nullable=False, default="Present")
    # status options: "Present" | "Absent"
    method     = db.Column(db.String(30), nullable=True)
    # method options: "Manual" | "Face Scan" | "Photo Upload"

    # Ensure one record per student per date per batch
    __table_args__ = (
        db.UniqueConstraint("student_id", "batch_id", "date",
                            name="uq_student_batch_date"),
    )

    def __repr__(self):
        return f"<Attendance {self.student_id} {self.date} {self.status}>"
