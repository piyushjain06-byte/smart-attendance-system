from flask import render_template, redirect, url_for, flash, request, abort, jsonify
from flask_login import login_required, current_user
from . import students
from ..models import db, Batch, Student, Attendance
from datetime import date, datetime


def get_student_or_404(student_id):
    student = Student.query.get_or_404(student_id)
    # Verify ownership via batch → teacher
    if student.batch.teacher_id != current_user.id:
        abort(403)
    return student


# ── Student profile page ───────────────────────────────────────────────────────

@students.route("/students/<int:student_id>")
@login_required
def profile(student_id):
    student   = get_student_or_404(student_id)
    batch     = student.batch

    # All attendance records for this student in this batch
    records   = Attendance.query\
                           .filter_by(student_id=student_id, batch_id=batch.id)\
                           .order_by(Attendance.date.desc()).all()

    # All dates attendance was taken for this batch
    all_dates = db.session.query(Attendance.date)\
                          .filter_by(batch_id=batch.id)\
                          .distinct().all()
    total_days   = len(all_dates)
    present_days = sum(1 for r in records if r.status == "Present")
    absent_days  = sum(1 for r in records if r.status == "Absent")
    percentage   = round(present_days / total_days * 100, 1) if total_days > 0 else None

    # Build calendar data: {date_str: status}
    calendar_data = {r.date.strftime("%Y-%m-%d"): r.status for r in records}

    # Monthly breakdown
    monthly = {}
    for r in records:
        key = r.date.strftime("%B %Y")
        monthly.setdefault(key, {"present": 0, "absent": 0})
        if r.status == "Present":
            monthly[key]["present"] += 1
        else:
            monthly[key]["absent"]  += 1

    return render_template(
        "students/profile.html",
        student       = student,
        batch         = batch,
        records       = records,
        total_days    = total_days,
        present_days  = present_days,
        absent_days   = absent_days,
        percentage    = percentage,
        calendar_data = calendar_data,
        monthly       = monthly,
        threshold     = 75,
    )


# ── Edit single attendance record ─────────────────────────────────────────────

@students.route("/students/<int:student_id>/attendance/edit", methods=["POST"])
@login_required
def edit_attendance(student_id):
    student    = get_student_or_404(student_id)
    batch      = student.batch
    date_str   = request.form.get("date")
    new_status = request.form.get("status")

    if new_status not in ("Present", "Absent"):
        flash("Invalid status.", "danger")
        return redirect(url_for("students.profile", student_id=student_id))

    try:
        target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        flash("Invalid date.", "danger")
        return redirect(url_for("students.profile", student_id=student_id))

    record = Attendance.query.filter_by(
        student_id=student_id, batch_id=batch.id, date=target_date
    ).first()

    if record:
        record.status = new_status
        record.method = "Manual (Edited)"
        record.time   = datetime.now().time()
    else:
        record = Attendance(
            student_id=student_id,
            batch_id=batch.id,
            date=target_date,
            time=datetime.now().time(),
            status=new_status,
            method="Manual (Edited)",
        )
        db.session.add(record)

    db.session.commit()
    flash(f"Attendance updated to {new_status} for {target_date.strftime('%d %b %Y')}.", "success")
    return redirect(url_for("students.profile", student_id=student_id))


# ── Edit attendance from history page (JSON) ──────────────────────────────────

@students.route("/batches/<int:batch_id>/attendance/edit_record", methods=["POST"])
@login_required
def edit_record(batch_id):
    batch = Batch.query.get_or_404(batch_id)
    if batch.teacher_id != current_user.id:
        abort(403)

    data       = request.get_json()
    student_id = data.get("student_id")
    date_str   = data.get("date")
    new_status = data.get("status")

    if new_status not in ("Present", "Absent"):
        return jsonify({"success": False, "message": "Invalid status."})

    try:
        target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return jsonify({"success": False, "message": "Invalid date."})

    record = Attendance.query.filter_by(
        student_id=student_id, batch_id=batch_id, date=target_date
    ).first()

    if record:
        record.status = new_status
        record.method = "Manual (Edited)"
        record.time   = datetime.now().time()
    else:
        record = Attendance(
            student_id=student_id,
            batch_id=batch_id,
            date=target_date,
            time=datetime.now().time(),
            status=new_status,
            method="Manual (Edited)",
        )
        db.session.add(record)

    db.session.commit()
    return jsonify({"success": True, "new_status": new_status})
