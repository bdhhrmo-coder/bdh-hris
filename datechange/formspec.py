"""Date change of an approved leave or CTO on the Kaagapay form framework (formkit, one-column layout;
Part B, owner approval 2026-12-13). Layout only: the same DateChangeForm and POST; every date-change rule
(same number of days, same year, no overlap, CTO limits) and the route are unchanged.
Key in settings.FORMKIT_FORMS: "datechange". No draft: it is a short form on an approved request."""

from formkit.spec import FormSpec, Section

DATECHANGE_SPEC = FormSpec(
    key="datechange",
    title="Request date change",
    description=("Your approved dates stay in force until this change is approved. The number of days does not "
                 "change, and your balance does not change. If the change is returned or rejected, the approved "
                 "dates stay."),
    request_type="Date change",
    sections=(
        Section("dates", "New dates", fields=("new_start_date", "new_end_date"), template="datechange/fk/_dates.html"),
        Section("why", "Justification", fields=("justification",), template="datechange/fk/_why.html"),
    ),
    guidance=("It follows the same approval route as the original request.",),
)
