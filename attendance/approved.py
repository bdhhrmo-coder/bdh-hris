"""fix-r3 item 4 (owner decisions 8 = A, 9 = A, 10 = A; 2026-12-07): "Approved Attendance Corrections".

A read-only list for HR Processors and HR Administrators only: one row per corrected date of an APPROVED
correction (minor or formal). The HRMS prepares and shows; HR still verifies and posts each one to the official
daily time record. No "posted to DTR" mark, no notification, nothing stored here."""

import calendar
from datetime import date

from django.db.models import Q
from django.utils import timezone

from accounts.processors import user_short_name
from orgstructure.models import Section, Unit

from .models import AttendanceCorrectionLine, AttendanceCorrectionRequest as C


def month_bounds(today=None):
    today = today or timezone.localdate()
    return date(today.year, today.month, 1), date(today.year, today.month, calendar.monthrange(today.year, today.month)[1])


def area_choices():
    """[(value, label)]: every section, and each unit under its section ("s<id>" / "u<id>")."""
    out = []
    for s in Section.objects.order_by("name"):
        out.append((f"s{s.pk}", str(s)))
        for u in Unit.objects.filter(section=s).order_by("name"):
            out.append((f"u{u.pk}", f"{s} — {u.name}"))
    return out


def _area_q(area):
    if area.startswith("u") and area[1:].isdigit():
        return Q(request__employee__units__pk=int(area[1:]))
    if area.startswith("s") and area[1:].isdigit():
        return Q(request__employee__sections__pk=int(area[1:]))
    return Q()


def _approval(correction):
    """(approver display, approval date) from the action log: the last 'approve'."""
    act = None
    for a in correction.actions.all():
        if a.action == "approve":
            act = a
    if act is None:
        return "", None
    return user_short_name(act.acted_by), timezone.localtime(act.acted_at).date()


def _area_label(employee):
    units = [u.name for u in employee.units.all()]
    sections = [str(s) for s in employee.sections.all()]
    return ", ".join(units) or ", ".join(sections) or "—"


def rows(date_from, date_to, area="", employee_id=None):
    qs = (AttendanceCorrectionLine.objects
          .filter(request__status=C.APPROVED, date__gte=date_from, date__lte=date_to)
          .filter(_area_q(area))
          .select_related("request__employee")
          .prefetch_related("request__actions__acted_by__employee", "request__employee__units",
                            "request__employee__sections")
          .order_by("date", "request__employee__surname", "request__employee__first_name", "pk")
          .distinct())
    if employee_id:
        qs = qs.filter(request__employee_id=employee_id)
    out = []
    for line in qs:
        c = line.request
        approver, approved_on = _approval(c)
        reason = line.get_reason_category_display() if line.reason_category else ""
        if line.reason:
            reason = f"{reason}: {line.reason}" if reason else line.reason
        out.append({
            "line": line, "request": c, "employee": c.employee, "area": _area_label(c.employee),
            "date": line.date,
            "earlier": line.earlier_entry if line.earlier_saved else "Not kept (approved before Dec 2026)",
            "corrected": line.corrected_entry,
            "reason": (reason or "—")[:120],
            "type": "Minor (HR)" if c.correction_type == C.MINOR else "Formal",
            "approver": approver, "approved_on": approved_on,
        })
    return out


def xlsx_rows(data):
    return [[r["employee"].full_name, r["employee"].employee_id, r["area"], r["date"], r["earlier"], r["corrected"],
             r["reason"], r["type"], r["approver"], r["approved_on"], f"#{r['request'].pk}"] for r in data]


XLSX_HEADER = ["Employee", "Employee ID", "Unit / section", "Corrected date", "Earlier entry", "Corrected entry",
               "Reason", "Type", "Approved by", "Approved on", "Request"]
