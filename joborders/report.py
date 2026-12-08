"""Monthly Job Order report (plan section 10): Excel and PDF, scoped by role (access.report_scope). No ranking
of individual technicians."""

from collections import Counter
from datetime import date

from django.db.models import Q
from django.utils import timezone

from dashboard.exports import _pdf_response, _xlsx_response

from . import clocks, pm
from .models import JobOrder as J, PriorityTarget


def _scoped(qs, scope):
    if scope == "all":
        return qs
    q = Q(pk__in=[])
    if scope.get("offices"):
        q |= Q(service_type__receiving_office__in=scope["offices"])
    if scope.get("section_ids"):
        q |= Q(section_id__in=scope["section_ids"])
    return qs.filter(q)


def _rate(states):
    met = states.count("met")
    late = states.count("late")
    return f"{round(100 * met / (met + late), 1)}% ({met} of {met + late})" if met + late else "-"


def build(year, month, scope):
    start = date(year, month, 1)
    end = date(year + (month == 12), month % 12 + 1, 1)
    base = _scoped(J.objects.select_related("service_type", "section", "unit", "employee", "pm_line"), scope)
    tz = timezone.get_current_timezone()
    filed = [j for j in base.filter(filed_at__date__gte=start, filed_at__date__lt=end, pm_line__isnull=True)]
    filed = [j for j in filed if start <= timezone.localtime(j.filed_at, tz).date() < end]
    pm_jobs = list(base.filter(pm_scheduled_date__gte=start, pm_scheduled_date__lt=end))
    now = timezone.now()
    open_jobs = list(base.filter(status__in=J.WORK_STATUSES + (J.FILED, J.ENDORSED)))
    endorse_hours = []
    for j in filed:
        if j.endorsed_at:
            endorse_hours.append((j.endorsed_at - j.filed_at).total_seconds() / 3600)
    return {
        "label": f"{start:%B %Y}",
        "count": len(filed),
        "by_office": Counter(str(j.office) for j in filed).most_common(),
        "by_service": Counter(str(j.service_type) for j in filed).most_common(),
        "by_priority": [(lbl, sum(1 for j in filed if j.priority == code))
                        for code, lbl in PriorityTarget.PRIORITY_CHOICES],
        "arta": _rate([clocks.arta_state(j) for j in filed]),
        "response": _rate([clocks.response_state(j) for j in filed]),
        "completion": _rate([clocks.completion_state(j) for j in filed]),
        "endorse_avg": f"{sum(endorse_hours) / len(endorse_hours):.1f} h" if endorse_hours else "-",
        "emergency": sum(1 for j in filed if j.priority == PriorityTarget.EMERGENCY or j.reclassified),
        "reclassified": sum(1 for j in filed if j.reclassified),
        "status": Counter(j.get_status_display() for j in filed).most_common(),
        "overdue": [j for j in open_jobs if clocks.is_overdue(j, now)],
        "on_hold": [j for j in open_jobs if j.status == J.ON_HOLD],
        "not_confirmed": list(base.filter(status=J.DONE)),
        "pm": pm.compliance(pm_jobs),
        "pm_jobs": pm_jobs,
    }


def export(r, fmt):
    summary = [["Job orders filed", r["count"]], ["ARTA on time (3 working days)", r["arta"]],
               ["Response on time", r["response"]], ["Completion on time (hold time excluded)", r["completion"]],
               ["Office head time to note (average)", r["endorse_avg"]],
               ["Emergency (incl. reclassified)", r["emergency"]], ["Emergency, reclassified", r["reclassified"]],
               ["PM due / on time / late / not done",
                f"{r['pm']['due']} / {r['pm']['on_time']} / {r['pm']['late']} / {r['pm']['not_done']}"],
               ["PM compliance", f"{r['pm']['pct']}%" if r["pm"]["pct"] is not None else "-"]]
    tables = [
        ("Summary", ["Measure", "Value"], summary),
        ("By requesting office", ["Office", "Job orders"], r["by_office"]),
        ("By service", ["Service", "Job orders"], r["by_service"]),
        ("By priority", ["Priority", "Job orders"], r["by_priority"]),
        ("Open and overdue (now)", ["Reference", "Office", "Service", "Status"],
         [[j.reference, str(j.office), str(j.service_type), j.get_status_display()] for j in r["overdue"]]),
        ("On hold (now)", ["Reference", "Office", "Service", "Reason"],
         [[j.reference, str(j.office), str(j.service_type), j.hold_reason] for j in r["on_hold"]]),
        ("Done, not yet confirmed", ["Reference", "Office", "Service", "Done on"],
         [[j.reference, str(j.office), str(j.service_type), f"{timezone.localtime(j.done_at):%b %d, %Y}"]
          for j in r["not_confirmed"]]),
    ]
    name = f"BDH-HRMS_Job_Order_Report_{r['label'].replace(' ', '_')}"
    if fmt == "xlsx":
        return _xlsx_response(name, tables)
    return _pdf_response(name, f"BDH HRMS - Job Order Report, {r['label']}", tables)
