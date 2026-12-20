"""New / change an activity on the Kaagapay form framework (three panes; Part B #19, owner approval 2026-12-13).
Layout only: the same ActivityForm with its invite lines, POST, notifications and warnings. Key in
settings.FORMKIT_FORMS: "activity". No draft: saving notifies the invitees at once, so it is saved when ready."""

from formkit.spec import FormSpec, Section

ACTIVITY_SPEC = FormSpec(
    key="activity",
    title="New activity",
    description="Saving notifies everyone invited. There is no approval step.",
    request_type="Activity",
    sections=(
        Section("when", "What and when", fields=("activity_type", "title", "details", "start_date", "start_time",
                                                 "end_date", "end_time")),
        Section("where", "Where", fields=("venue", "other_venue")),
        Section("who", "Who is invited", "Pick sections, units or people, or the whole hospital.",
                fields=("hospital_wide", "req_sections", "req_units", "req_people", "opt_sections", "opt_units",
                        "opt_people"), template="activities/fk/_who.html"),
        Section("repeat", "Repeat", "Weekly or monthly, up to one year ahead. Each date can later be changed alone.",
                fields=("repeat_rule", "repeat_until")),
        Section("review", "Review and save", "Check what you entered. Use Edit to change a section.", review=True),
    ),
    guidance=(
        "Warnings (leave, duty, another activity, the same venue) show on the activity page after saving. They never stop you.",
        "Anyone picked as both Required and Optional counts as Required.",
        "Cancelling later needs a reason; nothing is deleted.",
    ),
)
