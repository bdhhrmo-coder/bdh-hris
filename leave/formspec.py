"""Leave application on the Kaagapay form framework (formkit, Phase 2; Leave is the reference form,
owner 2026-12-13). Layout only: the fields, LeaveApplicationForm's checks, the route and every leave
rule are unchanged. The old one-page form stays available: settings.FORMKIT_FORMS without "leave"."""

from formkit.spec import FormSpec, Section

LEAVE_SPEC = FormSpec(
    key="leave",
    title="Apply for leave",
    description="Fill in each section, check the review, then submit. Nothing is sent until you press Submit.",
    request_type="Leave application",
    sections=(
        Section("details", "Leave type and details",
                "Choose the type of leave. Only the details asked on CSC Form No. 6 for that type are shown.",
                fields=("leave_type", "location", "location_detail", "sick_leave_type", "illness",
                        "study_purpose", "wellness_reason", "other_purpose"),
                template="leave/fk/_details.html"),
        Section("dates", "Dates and days",
                "The working days you are applying for.",
                fields=("start_date", "end_date", "number_of_days", "use_cto", "cto_days", "cto_start_date", "cto_end_date"),
                template="leave/fk/_dates.html"),
        Section("reason", "Commutation and justification",
                fields=("commutation", "justification"),
                template="leave/fk/_reason.html"),
        Section("review", "Review and submit",
                "Check what you entered. Use Edit to change a section.", review=True),
    ),
    guidance=(
        "Your balance for the chosen leave type shows under Type of leave and in this summary.",
        "Returned applications start again from the first step when resubmitted.",
        "Illness and wellness reasons are confidential HR records.",
    ),
)

# Display only (CLAUDE.md 6.2). Who acts at each step still comes from leave/permissions.py.
ROUTE_COSP = ("You submit", "Supervisor endorses (Nursing: Unit Head, then Chief Nurse)", "HR processes",
              "AO recommends", "COH approves")
ROUTE_REGULAR = ("You submit", "Supervisor endorses (Nursing: Unit Head, then Chief Nurse)",
                 "HR records and verifies (days are taken here)", "AO reviews and endorses",
                 "COH recommends approval", "The Capitol approves")
