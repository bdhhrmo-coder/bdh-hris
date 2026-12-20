"""Single Official Business (Travel Order) / Local Official Errand / COH's own OT request on the Kaagapay
form framework (formkit, one-column layout; Part B, owner approval 2026-12-13). Layout only: the same
OfficialRequestForm and POST; fields show by type exactly as before (x-if, so a hidden field is never
posted); routes and rules unchanged. Key in settings.FORMKIT_FORMS: "official_request"."""

from formkit.spec import FormSpec, Section

REQUEST_SPEC = FormSpec(
    key="official_request",
    title="File a request",
    description="Choose the type first: only the details that type needs are shown.",
    request_type="Official Business / Local Official Errand",
    sections=(
        Section("what", "Type and dates", fields=("request_type", "start_date", "end_date", "time_from", "time_to"),
                template="official_requests/fk/_what.html"),
        Section("details", "Details", fields=("destination", "vehicle", "expenses_authorized",
                                              "transportation_allowed", "purpose", "hours_requested",
                                              "is_restday_or_holiday"),
                template="official_requests/fk/_details.html"),
    ),
    guidance=(
        "Official Business (Travel Order): an official trip outside the area, approved by the Governor (with or "
        "without per diem).",
        "Local Official Errand: official work away from your workstation during office hours, nearby (for example "
        "the Municipal Hall or a bank).",
        "Authorized OT / rest day / holiday work is filed for you by your Supervisor, HR or the AO (the COH files "
        "their own here).",
    ),
)

# Display only (CLAUDE.md 6.2), by type. Who acts still comes from official_requests/routing.
ROUTES = {
    "OFFICIAL_BUSINESS": ("You file", "Supervisor endorses", "HR", "AO", "COH recommends approval",
                          "Forwarded to the Capitol", "HR records the Governor's decision"),
    "TRAVEL": ("You file", "Supervisor endorses", "AO approves"),
}
ROUTE_RECORDED = ("You file", "HR records it (approved outside BDH)")


# File for a Group (key "batch"), three panes (Part B inventory). Same BatchForm, editor and POST.
BATCH_SPEC = FormSpec(
    key="batch",
    title="File for a group",
    description=("Travel, Official Business, or Authorized OT / rest-day / holiday work for several employees and "
                 "dates at once. It is saved as one group request; each approver approves or returns the whole group."),
    request_type="Group request",
    sections=(
        Section("type", "Type and purpose", fields=("kind", "destination", "expenses_authorized",
                                                    "transportation_allowed", "vehicle", "purpose", "past_date_reason"),
                template="official_requests/fk/_batch_type.html"),
        Section("people", "Employees", fields=("employees",), template="official_requests/fk/_batch_people.html"),
        Section("lines", "Dates and times", fields=("apply_same",), template="official_requests/fk/_batch_lines.html"),
        Section("review", "Review and file", "Check what you entered. Use Edit to change a section.", review=True),
    ),
    guidance=(
        "You cannot include yourself or the COH.",
        "Lines already on a pending, returned or approved request are listed as conflicts before anything is filed.",
        "OT, rest-day and holiday work never creates CTO by itself.",
    ),
)


def batch_kind_routes(acting_employee, kinds):
    """Display only: the route each type would take for this filer (from batch.ROUTES, unchanged)."""
    from . import batch as rules
    from .models import OfficialRequestBatch as B
    out = {}
    for kind in kinds:
        role = rules.filing_role_for(acting_employee, kind)
        if not role:
            continue
        request_type = rules.KINDS[kind][1]
        steps = rules.ROUTES.get(rules._route_key(request_type, role), [])
        out[kind] = ["Filed by you (" + dict(B.FILER_ROLE_CHOICES).get(role, role) + ")"] + [
            rules.step_action(request_type, s)[2] for s in steps]
    return out


def batch_line_errors(form):
    """Errors of the date lines, as plain text for the error summary ('Line 2: ...')."""
    fs = getattr(form, "line_formset", None)
    if fs is None or not fs.is_bound:
        return []
    out = [str(e) for e in fs.non_form_errors()]
    for i, f in enumerate(fs.forms, start=1):
        for errs in f.errors.values():
            out.extend(f"Line {i}: {e}" for e in errs)
    return out
