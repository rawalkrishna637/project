from collections import defaultdict

from flask import Blueprint, abort, render_template

from .extensions import db
from .models import Subject, TimetableSlot
from .periods import period_label
from .utils import roles_required

bp = Blueprint("classroom", __name__, url_prefix="/classroom")

DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _period_sort(label):
    try:
        return int(label.rsplit(" ", 1)[-1])
    except (TypeError, ValueError):
        return 99


def _summary(slots):
    return {
        "days": sorted(
            {DAY_NAMES[slot.date.weekday()] for slot in slots},
            key=DAY_NAMES.index,
        ),
        "periods": sorted(
            {period_label(slot.start_time) for slot in slots} - {""},
            key=_period_sort,
        ),
        "classes": sorted({slot.classroom.name for slot in slots}),
    }


@bp.get("")
@roles_required("admin", "teacher")
def index():
    subjects = Subject.query.order_by(Subject.code).all()
    grouped = defaultdict(list)
    for slot in TimetableSlot.query.order_by(
        TimetableSlot.date, TimetableSlot.start_time
    ).all():
        grouped[slot.subject_id].append(slot)

    cards = []
    for subject in subjects:
        slots = grouped.get(subject.id, [])
        cards.append(
            {
                "subject": subject,
                "count": len(slots),
                **_summary(slots),
            }
        )
    return render_template("classroom.html", cards=cards)


@bp.get("/<int:subject_id>")
@roles_required("admin", "teacher")
def detail(subject_id):
    subject = db.session.get(Subject, subject_id) or abort(404)
    slots = (
        TimetableSlot.query.filter_by(subject_id=subject.id)
        .order_by(TimetableSlot.date, TimetableSlot.start_time)
        .all()
    )
    rows = [
        {
            "slot": slot,
            "weekday": slot.date.strftime("%A"),
            "period": period_label(slot.start_time),
            "time": f"{slot.start_time.strftime('%H:%M')} – {slot.end_time.strftime('%H:%M')}",
        }
        for slot in slots
    ]
    return render_template(
        "classroom_detail.html",
        subject=subject,
        rows=rows,
        **_summary(slots),
    )
