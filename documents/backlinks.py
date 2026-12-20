"""Where "Back" goes from the Documents and Upload pages (fix-r4 item 2, owner 2026-12-09).

One entry per transaction type that has documents: the page the person came from (its own detail page). A type
not listed falls back to the record's own get_absolute_url, or to no button at all. Display only; who may open
the page is decided by that page as before."""

from django.urls import NoReverseMatch, reverse

# "app_label.model_name": (url name, button text)
BACK = {
    "leave.leaveapplication": ("leave:leave_detail", "Back to leave application"),
    "cto.ctoclaim": ("cto:claim_detail", "Back to CTO claim"),
    "cto.ctousageapplication": ("cto:cto_detail", "Back to CTO application"),
    "exchange.dutyexchangerequest": ("exchange:exchange_detail", "Back to Exchange of Duty"),
    "attendance.attendancecorrectionrequest": ("attendance:correction_detail", "Back to attendance correction"),
    "official_requests.officialrequest": ("official_requests:request_detail", "Back to request"),
    "performance.deduction": ("performance:incident", "Back to incident"),
    "outonpass.outonpass": ("outonpass:detail", "Back to Out-on-Pass"),
    "joborders.joborder": ("joborders:detail", "Back to job order"),
}


def back_link(obj):
    """(url, label) for the record's own page, or (None, None)."""
    key = f"{obj._meta.app_label}.{obj._meta.model_name}"
    if key in BACK:
        name, label = BACK[key]
        try:
            return reverse(name, args=[obj.pk]), label
        except NoReverseMatch:
            pass
    if hasattr(obj, "get_absolute_url"):
        return obj.get_absolute_url(), "Back"
    return None, None
