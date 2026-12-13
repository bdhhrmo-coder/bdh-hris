"""Performance forms in the Kaagapay three-pane look (Part B, owner decision 2026-12-13 "Change the look
only"). These pages post plain HTML (no Django form), so the sections draw the same inputs by hand with the
same names; the views' POST handling and every check (dp.save_draft, results.save_cosp_form) are unchanged.
Keys in settings.FORMKIT_FORMS: "pm_plan", "pm_cosp". Shown only while the page can be edited."""

from django.urls import reverse
from django.utils.html import format_html

from formkit.spec import FormSpec, Section, enabled, formkit_context

PLAN_SPEC = FormSpec(
    key="pm_plan", title="Development plan", request_type="Development plan",
    description="Two commitments agreed with the employee after the feedback conference. Nothing is sent until "
                "you press Save and send.",
    sections=(
        Section("summary", "Strengths and growth areas", template="performance/fk/_plan_summary.html"),
        Section("goals", "Commitments", template="performance/fk/_plan_goals.html"),
        Section("dates", "Check-in dates", template="performance/fk/_plan_dates.html"),
        Section("review", "Review and send", review=True),
    ),
    guidance=("Save draft keeps the plan with you; the employee sees it only once it is sent.",
              "A check-in still planned 5 working days after its date is marked missed by the system."),
)

COSP_SPEC = FormSpec(
    key="pm_cosp", title="COSP Performance Form", request_type="COSP Performance Form",
    description="3 to 5 key outputs, each rated for quality, efficiency and timeliness.",
    sections=(
        Section("required", "Outputs 1 to 3", template="performance/fk/_cosp_outputs.html"),
        Section("optional", "Outputs 4 and 5 (optional)", template="performance/fk/_cosp_outputs.html"),
        Section("remark", "Remark", template="performance/fk/_cosp_remark.html"),
        Section("review", "Review and submit", review=True),
    ),
    guidance=("Save keeps the form with you; Submit sends it for review once the result is computed.",
              "A form score below 3.0 flags that a PIP under BDH-HR-PM-01 applies."),
)


def _status(text):
    return format_html('<span class="badge fk-badge-new">{}</span>', text)


def plan_context(period, plan):
    if not enabled("pm_plan"):
        return None
    status = "Draft" if plan is not None else "New, not yet sent"
    return formkit_context(PLAN_SPEC, None, status_html=_status(status), requestor=period.employee.full_name,
                           route=("You draft and send", "Employee agrees or asks for changes", "Check-ins", "Close"),
                           cancel_url=reverse("performance:plans"))


def cosp_context(period):
    if not enabled("pm_cosp"):
        return None
    return formkit_context(COSP_SPEC, None, status_html=_status("Not yet submitted"),
                           requestor=period.employee.full_name,
                           route=("You fill in and submit", "Next level up reviews", "Result released"),
                           cancel_url=reverse("performance:tasks"))
