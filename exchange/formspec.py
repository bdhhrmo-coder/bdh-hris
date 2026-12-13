"""Exchange of Duty request on the Kaagapay form framework (formkit, one-column layout; Part B, owner
approval 2026-12-13). Layout only: the same DutyExchangeRequestForm and POST; the kind (regular / change /
emergency), the partner, duty and rest checks and the route are unchanged. The old page stays
available: settings.FORMKIT_FORMS without "exchange"."""

from formkit.spec import FormSpec, Section

EXCHANGE_SPEC = FormSpec(
    key="exchange",
    title="Request duty exchange",
    description=("One-for-one only: you take the other employee's date, they take yours. The other employee "
                 "must consent before this goes for endorsement."),
    request_type="Exchange of Duty",
    labels={"employee_b": "Exchange with", "is_emergency": "Documented emergency"},
    sections=(
        Section("swap", "Partner and dates", fields=("employee_b", "date_a", "shift_a", "date_b", "shift_b"),
                template="exchange/fk/_swap.html"),
        Section("reason", "Reason", fields=("reason", "is_emergency", "emergency_justification"),
                template="exchange/fk/_reason.html"),
    ),
    guidance=(
        "Your partner must be in your section (any unit) and hold a position in the same Exchange group as yours.",
        "Both duties must be the same length: an exchange never creates OT or CTO. Coverage of a longer duty is "
        "filed as OT by your Chief Nurse or HR.",
        "The system refuses a swap that leaves either of you with a straight duty, a PM duty followed by an AM duty "
        "the next day, or too little rest between duties.",
    ),
)

# Display only (CLAUDE.md 6.2, 8.1). Who acts at each step still comes from exchange/permissions.py.
EXCHANGE_ROUTE = ("You file", "Your partner consents", "Unit Head (both, if different units)",
                  "Chief Nurse / Section Head", "HR", "AO", "COH approves")
