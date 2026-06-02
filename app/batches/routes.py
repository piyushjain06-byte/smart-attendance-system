import os
import uuid
import numpy as np
from flask import render_template, redirect, url_for, flash, request, jsonify, abort, current_app
from flask_login import login_required, current_user
from . import batches
from ..models import db, Batch, Student, Attendance
from datetime import date


# ── helpers ────────────────────────────────────────────────────────────────────

def allowed_image(filename):
    return "." in filename and \
           filename.rsplit(".", 1)[1].lower() in {"jpg", "jpeg", "png", "webp"}

def save_photo(file, subfolder):
    """Save uploaded photo to static/uploads/<subfolder>/, return relative path."""
    upload_root = current_app.config["UPLOAD_FOLDER"]
    folder = os.path.join(upload_root, subfolder)
    os.makedirs(folder, exist_ok=True)
    ext      = file.filename.rsplit(".", 1)[1].lower()
    filename = f"{uuid.uuid4().hex}.{ext}"
    filepath = os.path.join(folder, filename)
    file.save(filepath)
    # return path relative to static/ for url_for('static', filename=...)
    return os.path.join("uploads", subfolder, filename).replace("\\", "/")

def get_batch_or_404(batch_id):
    """Fetch batch and verify it belongs to current teacher."""
    batch = Batch.query.get_or_404(batch_id)
    if batch.teacher_id != current_user.id:
        abort(403)
    return batch


# ── Batch CRUD ─────────────────────────────────────────────────────────────────

@batches.route("/batches/create", methods=["POST"])
@login_required
def create_batch():
    name    = request.form.get("name",    "").strip()
    subject = request.form.get("subject", "").strip()

    if not name:
        flash("Batch name is required.", "danger")
        return redirect(url_for("main.dashboard"))

    batch = Batch(teacher_id=current_user.id, name=name, subject=subject or None)
    db.session.add(batch)
    db.session.commit()
    flash(f'Batch "{name}" created successfully!', "success")
    return redirect(url_for("batches.batch_detail", batch_id=batch.id))


@batches.route("/batches/<int:batch_id>/delete", methods=["POST"])
@login_required
def delete_batch(batch_id):
    batch = get_batch_or_404(batch_id)
    name  = batch.name
    # cascade deletes students + attendance automatically (set in models)
    db.session.delete(batch)
    db.session.commit()
    flash(f'Batch "{name}" deleted.', "info")
    return redirect(url_for("main.dashboard"))


# ── Batch detail page ──────────────────────────────────────────────────────────

@batches.route("/batches/<int:batch_id>")
@login_required
def batch_detail(batch_id):
    batch    = get_batch_or_404(batch_id)
    students = Student.query.filter_by(batch_id=batch_id)\
                            .order_by(Student.roll_no).all()
    today    = date.today()

    # attendance summary for today
    present_today = Attendance.query.filter_by(
        batch_id=batch_id, date=today, status="Present"
    ).count()

    return render_template(
        "batches/detail.html",
        batch         = batch,
        students      = students,
        present_today = present_today,
        today         = today,
    )


# ── Student CRUD ───────────────────────────────────────────────────────────────

@batches.route("/batches/<int:batch_id>/students/add", methods=["POST"])
@login_required
def add_student(batch_id):
    batch = get_batch_or_404(batch_id)

    name    = request.form.get("name",    "").strip()
    roll_no = request.form.get("roll_no", "").strip()
    email   = request.form.get("email",   "").strip() or None
    photo   = request.files.get("photo")

    # ── Validation ─────────────────────────────────────────────────────────────
    if not name or not roll_no:
        flash("Name and Roll No. are required.", "danger")
        return redirect(url_for("batches.batch_detail", batch_id=batch_id))

    if not photo or not allowed_image(photo.filename):
        flash("A valid photo (jpg, jpeg, png, webp) is required.", "danger")
        return redirect(url_for("batches.batch_detail", batch_id=batch_id))

    # Duplicate roll no. within same batch
    existing = Student.query.filter_by(batch_id=batch_id, roll_no=roll_no).first()
    if existing:
        flash(f"Roll No. {roll_no} already exists in this batch.", "danger")
        return redirect(url_for("batches.batch_detail", batch_id=batch_id))

    # ── Face encoding ──────────────────────────────────────────────────────────
    photo_path = save_photo(photo, subfolder=f"batch_{batch_id}")

    # Build absolute path to the saved file
    abs_path   = os.path.join(current_app.static_folder, photo_path)

    import face_recognition
    image      = face_recognition.load_image_file(abs_path)
    encodings  = face_recognition.face_encodings(image)

    if not encodings:
        # Remove saved photo since we can't use it
        os.remove(abs_path)
        flash("No face detected in the photo. Please upload a clearer front-facing photo.", "danger")
        return redirect(url_for("batches.batch_detail", batch_id=batch_id))

    # ── Save student ───────────────────────────────────────────────────────────
    student = Student(
        batch_id   = batch_id,
        name       = name,
        roll_no    = roll_no,
        email      = email,
        photo_path = photo_path,
    )
    student.set_encoding(encodings[0])
    db.session.add(student)
    db.session.commit()

    flash(f"{name} enrolled successfully!", "success")
    return redirect(url_for("batches.batch_detail", batch_id=batch_id))


@batches.route("/batches/<int:batch_id>/students/<int:student_id>/delete", methods=["POST"])
@login_required
def delete_student(batch_id, student_id):
    batch   = get_batch_or_404(batch_id)  # ensures ownership
    student = Student.query.get_or_404(student_id)

    if student.batch_id != batch_id:
        abort(403)

    # Remove photo file if it exists
    if student.photo_path:
        abs_path = os.path.join(current_app.static_folder, student.photo_path)
        if os.path.exists(abs_path):
            os.remove(abs_path)

    db.session.delete(student)
    db.session.commit()
    flash(f"{student.name} removed from batch.", "info")
    return redirect(url_for("batches.batch_detail", batch_id=batch_id))


# ── Edit student ───────────────────────────────────────────────────────────────

@batches.route("/batches/<int:batch_id>/students/<int:student_id>/edit", methods=["POST"])
@login_required
def edit_student(batch_id, student_id):
    batch   = get_batch_or_404(batch_id)
    student = Student.query.get_or_404(student_id)

    if student.batch_id != batch_id:
        abort(403)

    name    = request.form.get("name",    "").strip()
    roll_no = request.form.get("roll_no", "").strip()
    email   = request.form.get("email",   "").strip() or None

    if not name or not roll_no:
        flash("Name and Roll No. are required.", "danger")
        return redirect(url_for("batches.batch_detail", batch_id=batch_id))

    # Check duplicate roll_no (excluding self)
    dup = Student.query.filter(
        Student.batch_id == batch_id,
        Student.roll_no  == roll_no,
        Student.id       != student_id
    ).first()
    if dup:
        flash(f"Roll No. {roll_no} already exists in this batch.", "danger")
        return redirect(url_for("batches.batch_detail", batch_id=batch_id))

    student.name    = name
    student.roll_no = roll_no
    student.email   = email

    # If a new photo is uploaded, re-encode
    photo = request.files.get("photo")
    if photo and photo.filename and allowed_image(photo.filename):
        # Remove old photo
        if student.photo_path:
            old_abs = os.path.join(current_app.static_folder, student.photo_path)
            if os.path.exists(old_abs):
                os.remove(old_abs)

        new_path  = save_photo(photo, subfolder=f"batch_{batch_id}")
        abs_path  = os.path.join(current_app.static_folder, new_path)
        import face_recognition
        image     = face_recognition.load_image_file(abs_path)
        encodings = face_recognition.face_encodings(image)

        if not encodings:
            os.remove(abs_path)
            flash("No face detected in the new photo. Other details saved.", "warning")
        else:
            student.photo_path = new_path
            student.set_encoding(encodings[0])

    db.session.commit()
    flash(f"{student.name} updated successfully.", "success")
    return redirect(url_for("batches.batch_detail", batch_id=batch_id))
