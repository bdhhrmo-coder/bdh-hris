"""CTO application on the Kaagapay form framework (formkit, one-column layout; Part B, owner approval
2026-12-13). Layout only: the same CTOUsageApplicationForm, the same POST and every CTO rule in
cto_apply (balance, 5 days a month, no 3+ days in a row, use deadline) are unchanged. The old page
stays available: settings.FORMKIT_FORMS without "cto"."""

from formkit.spec import FormSpec, Section

CTO_APPLY_SPEC = FormSpec(
    key="cto",
    title="Apply for CTO",
    description="Choose the dates you will use your CTO. Nothing is sent until you press Submit.",
    request_type="CTO application",
    sections=(
        Section("dates", "Dates and days", fields=("start_date", "end_date", "number_of_days", "reason"),
                template="cto/fk/_apply_fields.html"),
    ),
    guidance=(
        "CTO is used in half-day (0.5) or whole-day blocks.",
        "At most 5 CTO days a month, and not 3 or more days in a row (separating employees excepted).",
        "Only credit that is already usable counts, and it must be used by its use deadline (normally Dec 15).",
    ),
)

# Display only (CLAUDE.md 6.2). Who acts at each step still comes from leave/permissions.py.
CTO_ROUTE = ("You submit", "Supervisor endorses (Nursing: Unit Head, then Chief Nurse)", "HR processes", "AO recommends", "COH approves")


# CTO claim start pages (key "cto_claim"): the employee's new claim (one field) and HR's exception claim.
# Both only create a DRAFT claim; lines, documents and Submit stay on the claim page, unchanged.
CLAIM_SPEC = FormSpec(
    key="cto_claim",
    title="New CTO claim",
    description=("OT claims and Medical Transport claims are always separate. After creating the claim you add "
                 "its lines, upload the documents, then submit."),
    request_type="CTO claim",
    sections=(Section("type", "Type of duty", fields=("duty_type",), template="cto/fk/_claim_fields.html"),),
)
EXCEPTION_SPEC = FormSpec(
    key="cto_claim",
    title="Exception CTO claim (no OT request)",
    description=("For work with no OT request. The typed reason is the justification; it goes to the AO, then the "
                 "COH. After creating the claim you add its lines, upload the documents, then submit."),
    request_type="Exception CTO claim",
    sections=(
        Section("claim", "Employee and reason", fields=("employee", "duty_type", "exception_reason"),
                template="cto/fk/_exception_fields.html"),
        Section("correction", "Correction of a rejected carry-over (optional)",
                fields=("corrects_reason", "error_kind", "error_reference"),
                template="cto/fk/_exception_correction.html"),
    ),
)
CLAIM_ROUTE = ("You create the claim, add lines and documents, then submit", "Supervisor", "HR", "AO", "COH approves")
EXCEPTION_ROUTE = ("HR Administrator files", "AO", "COH approves")
