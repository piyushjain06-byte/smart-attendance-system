from flask import render_template, redirect, url_for
from flask_login import login_required, current_user
from . import main
from ..models import Batch, Attendance, Student, db
from datetime import date, timedelta
from sqlalchemy import func


@main.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))
    return redirect(url_for("auth.login"))


@main.route("/dashboard")
@login_required
def dashboard():
    batches        = Batch.query.filter_by(teacher_id=current_user.id)\
                                .order_by(Batch.created_at.desc()).all()
    today          = date.today()
    total_students = sum(b.student_count for b in batches)

    present_today = (
        Attendance.query.join(Batch)
        .filter(Batch.teacher_id == current_user.id,
                Attendance.date  == today,
                Attendance.status == "Present").count()
    )
    absent_today = (
        Attendance.query.join(Batch)
        .filter(Batch.teacher_id == current_user.id,
                Attendance.date  == today,
                Attendance.status == "Absent").count()
    )

    # Per-batch today present count
    batch_stats = {}
    for b in batches:
        batch_stats[b.id] = Attendance.query.filter_by(
            batch_id=b.id, date=today, status="Present"
        ).count()

    # Weekly chart data — last 7 days present counts (across all batches)
    weekly_labels  = []
    weekly_present = []
    weekly_absent  = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        weekly_labels.append(d.strftime("%a %d"))
        p = (Attendance.query.join(Batch)
             .filter(Batch.teacher_id == current_user.id,
                     Attendance.date  == d,
                     Attendance.status == "Present").count())
        a = (Attendance.query.join(Batch)
             .filter(Batch.teacher_id == current_user.id,
                     Attendance.date  == d,
                     Attendance.status == "Absent").count())
        weekly_present.append(p)
        weekly_absent.append(a)

    # Recent activity — last 8 attendance records across all batches
    recent_activity = (
        Attendance.query.join(Student).join(Batch)
        .filter(Batch.teacher_id == current_user.id)
        .order_by(Attendance.date.desc(), Attendance.time.desc())
        .limit(8).all()
    )

    return render_template(
        "dashboard/index.html",
        batches         = batches,
        total_students  = total_students,
        present_today   = present_today,
        absent_today    = absent_today,
        batch_stats     = batch_stats,
        today           = today,
        weekly_labels   = weekly_labels,
        weekly_present  = weekly_present,
        weekly_absent   = weekly_absent,
        recent_activity = recent_activity,
    )