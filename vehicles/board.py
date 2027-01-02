"""Vehicle Requests to Act On rows (fix-r5 item 3): the detail page's own actions, on the row.
See accounts/board_actions.py."""
from django.utils import timezone

from accounts.board_actions import Act

from . import access, services


def row_actions(acting, vr):
    """Same flags as views.detail: note (office head), approve, return, disapprove."""
    acts = []
    if access.may_endorse(acting, vr):
        acts.append(Act("endorse", "Note", "confirm", primary=True))
    if access.may_approve(acting, vr):
        acts.append(Act("approve", "Approve", "confirm", primary=True))
    if services.may_return(acting, vr):
        acts.append(Act("return", "Return", "reason", required=True, placeholder="Reason for returning (required)"))
        acts.append(Act("reject", "Disapprove", "reason", required=True,
                        placeholder="Reason for disapproving (required)"))
    return acts


def facts(vr):
    """Date and time, office, destination: the main facts on the confirmation line."""
    out = timezone.localtime(vr.depart_at)
    back = timezone.localtime(vr.return_by) if vr.return_by else None
    when = out.strftime("%b %d, %I:%M %p").replace(" 0", " ")
    if back and back > out:
        when += " to " + (back.strftime("%I:%M %p") if back.date() == out.date() else back.strftime("%b %d, %I:%M %p")
                          ).lstrip("0").replace(" 0", " ")
    return " · ".join([when, str(vr.office), vr.destination])
