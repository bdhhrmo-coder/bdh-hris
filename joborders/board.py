"""Job Order board rows (fix-r5 item 3): the detail page's own actions, on the row. See accounts/board_actions.py."""
from django.utils import timezone

from accounts.board_actions import Act

from . import access
from .models import PriorityTarget


def row_actions(acting, job):
    from .views import action_flags  # the detail page's flags: same rules, nothing new decided here

    f = action_flags(acting, job)
    acts = []
    if f["endorse"]:
        acts.append(Act("endorse", "Note", "confirm", primary=True))
    if f["approve"]:
        acts.append(Act("approve", "Approve", "confirm", primary=True))
    if f["assign"]:
        acts.append(Act("assign", "Reassign" if job.technician_id else "Assign", "assign", primary=not job.technician_id,
                        extra={"technicians": access.technicians(job.service_type.receiving_office),
                               "current": job.technician_id}))
    if f["start"]:
        acts.append(Act("start", "Start work", "plain", primary=True))
    if f["resume"]:
        acts.append(Act("resume", "Resume work", "plain", primary=True))
    if f["done"]:
        needs = job.priority in (PriorityTarget.HIGH, PriorityTarget.EMERGENCY)
        acts.append(Act("done", "Mark done", "notes", required=needs, primary=True,
                        placeholder="Work done (required for High and Emergency)" if needs else "Work done (optional)",
                        extra={"materials": True}))
    if f["hold"]:
        acts.append(Act("hold", "Put on hold", "reason", required=True,
                        placeholder="Reason, e.g. waiting for parts (required)", extra={"requisition": True}))
    if f["confirm"]:
        acts.append(Act("confirm", "Confirm and close", "confirm", primary=True))
    if f["return"]:
        acts.append(Act("return", "Return", "reason", required=True, placeholder="Reason for returning (required)"))
    if f["reject"]:
        acts.append(Act("reject", "Disapprove", "reason", required=True,
                        placeholder="Reason for disapproving (required)"))
    return acts


def facts(job):
    """The main facts on the confirmation line."""
    when = job.pm_scheduled_date.strftime("%b %d, %Y") if job.is_pm and job.pm_scheduled_date else \
        (timezone.localtime(job.filed_at).strftime("%b %d, %Y") if job.filed_at else "")
    bits = [job.service_type.name, str(job.office), job.get_priority_display()]
    if job.location:
        bits.insert(1, job.location)
    return " · ".join(b for b in [when] + bits if b)
