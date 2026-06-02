import os
import uuid
import numpy as np
from datetime import date, datetime, time as dtime
from flask import render_template, redirect, url_for, flash, request, jsonify, abort, current_app
from flask_login import login_required, current_user
from sqlalchemy.exc import IntegrityError
from . import attendance
from ..models import db, Batch, Student, Attendance


# ── Tuning constants ───────────────────────────────────────────────────────────
# Lower = stricter matching = fewer false positives
# 0.45 is tighter than default 0.6, good balance for classroom scenarios
TOLERANCE = 0.45


# ── helpers ────────────────────────────────────────────────────────────────────

def get_batch_or_404(batch_id):
    batch = Batch.query.get_or_404(batch_id)
    if batch.teacher_id != current_user.id:
        abort(403)
    return batch

def get_batch_encodings(batch_id):
    """Return list of (student, numpy_encoding) for all encoded students in batch."""
    students = Student.query.filter_by(batch_id=batch_id).all()
    result = []
    for s in students:
        enc = s.get_encoding()
        if enc is not None:
            result.append((s, enc))
    return result

def mark_student(student_id, batch_id, status, method, target_date=None):
    """
    Insert or update attendance record.
    Returns ('created'|'updated'|'unchanged', record).
    """
    today = target_date or date.today()
    now   = datetime.now().time()

    existing = Attendance.query.filter_by(
        student_id=student_id, batch_id=batch_id, date=today
    ).first()

    if existing:
        if existing.status == status:
            return "unchanged", existing
        existing.status = status
        existing.method = method
        existing.time   = now
        db.session.commit()
        return "updated", existing
    else:
        record = Attendance(
            student_id=student_id,
            batch_id=batch_id,
            date=today,
            time=now,
            status=status,
            method=method,
        )
        db.session.add(record)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return "unchanged", existing
        return "created", record


# ── Take Attendance landing page ───────────────────────────────────────────────

@attendance.route("/batches/<int:batch_id>/attendance")
@login_required
def take_attendance(batch_id):
    batch    = get_batch_or_404(batch_id)
    students = Student.query.filter_by(batch_id=batch_id).order_by(Student.roll_no).all()
    today    = date.today()

    records = Attendance.query.filter_by(batch_id=batch_id, date=today).all()
    att_map = {r.student_id: r for r in records}

    return render_template(
        "attendance/take.html",
        batch    = batch,
        students = students,
        att_map  = att_map,
        today    = today,
    )


# ── Mode 1: Manual Attendance ──────────────────────────────────────────────────

@attendance.route("/batches/<int:batch_id>/attendance/manual", methods=["POST"])
@login_required
def manual_attendance(batch_id):
    batch    = get_batch_or_404(batch_id)
    students = Student.query.filter_by(batch_id=batch_id).all()

    for student in students:
        status = request.form.get(f"status_{student.id}", "Absent")
        if status not in ("Present", "Absent"):
            status = "Absent"
        mark_student(student.id, batch_id, status, "Manual")

    flash(f"Manual attendance saved for {len(students)} students.", "success")
    return redirect(url_for("attendance.take_attendance", batch_id=batch_id))


# ── Mode 2: Scan One by One (webcam) — JSON API ────────────────────────────────

@attendance.route("/batches/<int:batch_id>/attendance/scan_frame", methods=["POST"])
@login_required
def scan_frame(batch_id):
    """Receives a base64 webcam frame, returns recognised faces + marks attendance."""
    import face_recognition
    import cv2
    import base64

    batch = get_batch_or_404(batch_id)

    try:
        image_data = request.get_json()["image"]
        img_bytes  = base64.b64decode(image_data.split(",")[1])
        nparr      = np.frombuffer(img_bytes, np.uint8)
        img        = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        rgb        = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    except Exception as e:
        return jsonify({"error": f"Image decode failed: {e}", "faces": []})

    enc_pairs = get_batch_encodings(batch_id)
    if not enc_pairs:
        return jsonify({"faces": [], "message": "No encoded students in this batch."})

    known_students  = [s   for s, _ in enc_pairs]
    known_encodings = [enc for _, enc in enc_pairs]

    # HOG is fine for webcam — faces are close and clear
    face_locs = face_recognition.face_locations(rgb, model="hog")
    face_encs = face_recognition.face_encodings(rgb, face_locs)

    today   = date.today()
    records = Attendance.query.filter_by(batch_id=batch_id, date=today).all()
    already = {r.student_id: r.status for r in records}

    results = []
    for enc, loc in zip(face_encs, face_locs):
        distances = face_recognition.face_distance(known_encodings, enc)
        matches   = face_recognition.compare_faces(known_encodings, enc, tolerance=TOLERANCE)
        name      = "Unknown"
        status    = "unknown"
        roll_no   = ""

        if True in matches:
            best = int(np.argmin(distances))
            # Double-check: best match must also be within tolerance
            if matches[best] and distances[best] <= TOLERANCE:
                student = known_students[best]
                name    = student.name
                roll_no = student.roll_no

                if student.id not in already:
                    mark_student(student.id, batch_id, "Present", "Face Scan")
                    status = "marked"
                elif already[student.id] == "Present":
                    status = "already_marked"
                else:
                    status = "was_absent"

        top, right, bottom, left = loc
        results.append({
            "name":     name,
            "roll_no":  roll_no,
            "status":   status,
            "distance": float(np.min(distances)) if len(distances) else 1.0,
            "box":      {"top": top, "right": right, "bottom": bottom, "left": left},
        })

    return jsonify({"faces": results})


# ── Mode 3: Upload Class Photo ─────────────────────────────────────────────────

@attendance.route("/batches/<int:batch_id>/attendance/upload_photo", methods=["POST"])
@login_required
def upload_photo(batch_id):
    """
    Teacher uploads one group photo.
    Uses CNN model (better at small/blurry/angled faces) with upsampling.
    Marks Present for matched students, Absent for unmatched enrolled students.
    Strangers (not enrolled) are automatically ignored.
    """
    import face_recognition

    batch = get_batch_or_404(batch_id)
    photo = request.files.get("photo")

    if not photo or not photo.filename:
        flash("Please select a photo to upload.", "danger")
        return redirect(url_for("attendance.take_attendance", batch_id=batch_id))

    # Save uploaded photo
    ext      = photo.filename.rsplit(".", 1)[-1].lower()
    tmp_name = f"{uuid.uuid4().hex}.{ext}"
    tmp_dir  = os.path.join(current_app.config["UPLOAD_FOLDER"], "class_photos")
    os.makedirs(tmp_dir, exist_ok=True)
    tmp_path = os.path.join(tmp_dir, tmp_name)
    photo.save(tmp_path)

    try:
        image = face_recognition.load_image_file(tmp_path)

        # ── FIX 1: CNN model — much better at small, blurry, angled faces
        # ── FIX 2: number_of_times_to_upsample=2 — upscales image before detection
        #           catches faces that are far from camera / small in frame
        face_locs = face_recognition.face_locations(
            image,
            model="cnn",
            number_of_times_to_upsample=2
        )
        face_encs = face_recognition.face_encodings(image, face_locs)

    except Exception as e:
        flash(f"Could not process image: {e}", "danger")
        return redirect(url_for("attendance.take_attendance", batch_id=batch_id))

    if not face_encs:
        # Fallback: try HOG with upsample if CNN found nothing
        try:
            face_locs = face_recognition.face_locations(
                image,
                model="hog",
                number_of_times_to_upsample=2
            )
            face_encs = face_recognition.face_encodings(image, face_locs)
        except Exception:
            pass

    if not face_encs:
        flash("No faces detected in the uploaded photo. Tips: ensure good lighting, faces are visible and not too small.", "warning")
        return redirect(url_for("attendance.take_attendance", batch_id=batch_id))

    enc_pairs = get_batch_encodings(batch_id)
    if not enc_pairs:
        flash("No students with face encodings found in this batch.", "warning")
        return redirect(url_for("attendance.take_attendance", batch_id=batch_id))

    known_students  = [s   for s, _ in enc_pairs]
    known_encodings = [enc for _, enc in enc_pairs]

    # ── FIX 3: tighter tolerance (0.45) — reduces false positives
    # For each detected face, find best matching enrolled student
    matched_ids = set()
    for face_enc in face_encs:
        distances = face_recognition.face_distance(known_encodings, face_enc)
        matches   = face_recognition.compare_faces(known_encodings, face_enc, tolerance=TOLERANCE)

        if True in matches:
            best = int(np.argmin(distances))
            # Extra guard: best match distance must be within tolerance
            if matches[best] and distances[best] <= TOLERANCE:
                matched_ids.add(known_students[best].id)
                # Note: strangers simply never match anyone → automatically ignored ✅

    # Mark Present for matched, Absent for unmatched enrolled students
    present_count = 0
    absent_count  = 0
    all_students  = Student.query.filter_by(batch_id=batch_id).all()

    for student in all_students:
        if student.id in matched_ids:
            result, _ = mark_student(student.id, batch_id, "Present", "Photo Upload")
            if result in ("created", "updated"):
                present_count += 1
        else:
            # Only mark Absent if student has a face encoding
            # (students without encoding are skipped — can't be detected anyway)
            if student.get_encoding() is not None:
                result, _ = mark_student(student.id, batch_id, "Absent", "Photo Upload")
                if result in ("created", "updated"):
                    absent_count += 1

    total_faces    = len(face_encs)
    unknown_faces  = total_faces - len(matched_ids)

    flash(
        f"✅ Photo processed! {total_faces} face(s) detected — "
        f"{present_count} marked Present, {absent_count} marked Absent. "
        f"({unknown_faces} unknown/non-enrolled face(s) ignored)",
        "success"
    )
    return redirect(url_for("attendance.take_attendance", batch_id=batch_id))


# ── Attendance History ─────────────────────────────────────────────────────────

@attendance.route("/batches/<int:batch_id>/attendance/history")
@login_required
def history(batch_id):
    batch = get_batch_or_404(batch_id)

    dates = db.session.query(Attendance.date)\
                      .filter_by(batch_id=batch_id)\
                      .distinct()\
                      .order_by(Attendance.date.desc())\
                      .all()
    dates = [d[0] for d in dates]

    selected_date = request.args.get("date")
    if selected_date:
        try:
            selected_date = datetime.strptime(selected_date, "%Y-%m-%d").date()
        except ValueError:
            selected_date = date.today()
    elif dates:
        selected_date = dates[0]
    else:
        selected_date = date.today()

    students = Student.query.filter_by(batch_id=batch_id).order_by(Student.roll_no).all()
    records  = Attendance.query.filter_by(batch_id=batch_id, date=selected_date).all()
    att_map  = {r.student_id: r for r in records}

    present = sum(1 for r in records if r.status == "Present")
    absent  = sum(1 for r in records if r.status == "Absent")

    return render_template(
        "attendance/history.html",
        batch         = batch,
        students      = students,
        att_map       = att_map,
        dates         = dates,
        selected_date = selected_date,
        present       = present,
        absent        = absent,
    )


# ── Per-student attendance summary ────────────────────────────────────────────

@attendance.route("/batches/<int:batch_id>/attendance/report")
@login_required
def report(batch_id):
    from collections import OrderedDict
    batch     = get_batch_or_404(batch_id)
    students  = Student.query.filter_by(batch_id=batch_id).order_by(Student.roll_no).all()
    threshold = 75

    all_dates = db.session.query(Attendance.date)\
                          .filter_by(batch_id=batch_id)\
                          .distinct()\
                          .order_by(Attendance.date.asc()).all()
    all_dates  = [d[0] for d in all_dates]
    total_days = len(all_dates)

    # Per-student summary
    summary = []
    for s in students:
        records      = Attendance.query.filter_by(student_id=s.id, batch_id=batch_id).all()
        present_days = sum(1 for r in records if r.status == "Present")
        absent_days  = sum(1 for r in records if r.status == "Absent")
        percentage   = round(present_days / total_days * 100, 1) if total_days > 0 else None
        flagged      = percentage is not None and percentage < threshold
        summary.append({
            "student": s, "present_days": present_days, "absent_days": absent_days,
            "unmarked": total_days - present_days - absent_days,
            "percentage": percentage, "flagged": flagged,
        })
    summary.sort(key=lambda x: (not x["flagged"], x["percentage"] or 100))
    flagged_count = sum(1 for r in summary if r["flagged"])

    # Trend chart — present/absent count per date (safe lists, never None)
    trend_labels  = [d.strftime("%d %b") for d in all_dates]
    trend_present = []
    trend_absent  = []
    for d in all_dates:
        recs = Attendance.query.filter_by(batch_id=batch_id, date=d).all()
        trend_present.append(sum(1 for r in recs if r.status == "Present"))
        trend_absent.append(sum(1 for r in recs if r.status == "Absent"))

    # Monthly tabs
    monthly_tabs = list(OrderedDict.fromkeys(d.strftime("%B %Y") for d in all_dates))

    # month_data[month_str][student_id] = {present, absent}
    month_data = {}
    for row in summary:
        s       = row["student"]
        records = Attendance.query.filter_by(student_id=s.id, batch_id=batch_id).all()
        for r in records:
            mk = r.date.strftime("%B %Y")
            month_data.setdefault(mk, {})
            month_data[mk].setdefault(s.id, {"present": 0, "absent": 0})
            if r.status == "Present":
                month_data[mk][s.id]["present"] += 1
            else:
                month_data[mk][s.id]["absent"]  += 1

    return render_template(
        "attendance/report.html",
        batch         = batch,
        summary       = summary,
        total_days    = total_days,
        all_dates     = all_dates,
        flagged_count = flagged_count,
        threshold     = threshold,
        trend_labels  = trend_labels,
        trend_present = trend_present,
        trend_absent  = trend_absent,
        monthly_tabs  = monthly_tabs,
        month_data    = month_data,
    )


# ── Export attendance as CSV ───────────────────────────────────────────────────

@attendance.route("/batches/<int:batch_id>/attendance/export")
@login_required
def export_csv(batch_id):
    import csv
    import io
    from flask import Response

    batch    = get_batch_or_404(batch_id)
    students = Student.query.filter_by(batch_id=batch_id).order_by(Student.roll_no).all()

    # All unique dates
    all_dates = db.session.query(Attendance.date)\
                          .filter_by(batch_id=batch_id)\
                          .distinct()\
                          .order_by(Attendance.date.asc())\
                          .all()
    all_dates = [d[0] for d in all_dates]

    # Build attendance map: {student_id: {date: status}}
    all_records = Attendance.query.filter_by(batch_id=batch_id).all()
    att_map = {}
    for r in all_records:
        att_map.setdefault(r.student_id, {})[r.date] = r.status

    output = io.StringIO()
    writer = csv.writer(output)

    # Header row
    header = ["Roll No.", "Name", "Email", "Total Present", "Total Absent", "Attendance %"]
    header += [d.strftime("%d-%b-%Y") for d in all_dates]
    writer.writerow(header)

    # Data rows
    for s in students:
        s_att        = att_map.get(s.id, {})
        present_days = sum(1 for v in s_att.values() if v == "Present")
        absent_days  = sum(1 for v in s_att.values() if v == "Absent")
        percentage   = round(present_days / len(all_dates) * 100, 1) if all_dates else 0

        row = [s.roll_no, s.name, s.email or "", present_days, absent_days, f"{percentage}%"]
        row += [s_att.get(d, "—") for d in all_dates]
        writer.writerow(row)

    output.seek(0)
    filename = f"{batch.name.replace(' ', '_')}_attendance.csv"
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )