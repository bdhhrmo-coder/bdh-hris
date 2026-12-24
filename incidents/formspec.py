"""Incident pages on the Kaagapay form framework, three panes (formkit/shell.html), like Leave and Activity: one
section at a time, a summary beside it and a review step. Layout only: forms.py and services.py keep every rule.
No drafts: an unsent report would sit unseen, and its text is confidential."""

from formkit.spec import FormSpec, Section

from .models import NOTIFIED

def _review(verb):
    return Section("check", f"Review and {verb}", "Check what you entered. Use Edit to change a section.", review=True)


_NAMES = "Never type a patient's or an employee's name. Use the case number or the role."

_PARTS = (
    Section("a", "A. Incident details", fields=("occurred_on", "occurred_time", "area", "place", "person",
            "patient_case_no", "patient_age", "patient_sex", "person_role", "person_unit"),
            template="incidents/fk/_a.html"),
    Section("b", "B. Type of incident", fields=("types", "other_type"), template="incidents/fk/_b.html"),
    Section("c", "C. What happened", description="Facts only. No opinions, no blame, no names: write the role instead "
            "(for example, \"the nurse on duty\").",
            fields=("what_happened", "immediate_action", "initial_harm", "item_kept", "item_kept_text",
                    *(f"{part}_{key}" for key, _ in NOTIFIED for part in ("told", "time"))),
            template="incidents/fk/_c.html"),
)
REPORT_SPEC = FormSpec(
    key="incident", title="Report an Incident", request_type="Incident report (AO-10F01)",
    description="Send within 24 hours. Report near misses too. Reports are for safety and learning, not for discipline.",
    sections=_PARTS + (Section("send", "Who will see it", fields=("pso_only",), template="incidents/fk/_send.html"),
                       _review("send")),
    guidance=("Severe harm or death: call first, then report.", _NAMES,
              "Nothing is saved until you send, so finish the report in one sitting.",
              "You cannot change a report after sending it."))
PAPER_SPEC = FormSpec(
    key="incident_paper", title="Encode a Paper Report", request_type="Paper incident report",
    description="Type the paper form as written, leaving out any name. It gets its IR number when you save.",
    sections=(Section("paper", "Paper form", fields=("received_on", "reporter", "pso_only"),
                      template="incidents/fk/_paper.html"),) + _PARTS
    + (Section("e", "E. Unit Head review", fields=("head_comments",), template="incidents/fk/_e.html"),
       _review("save")),
    guidance=(_NAMES, "Leave the reporter blank if the form is not signed.", "Nothing is saved until you finish."))
CORRECT_SPEC = FormSpec(
    key="incident_correct", title="Correct Report Details", request_type="Correction",
    description="Use this to fix a wrong entry or take out a name. The history shows which fields changed, not the text.",
    sections=_PARTS + (_review("save"),), guidance=(_NAMES,))
CLASSIFY_SPEC = FormSpec(
    key="incident_classify", title="Classify and Review", request_type="Patient Safety Officer's part",
    sections=(
        Section("class", "F. Classification", fields=("category", "description", "harm", "severity", "sentinel",
                "disclosed"), template="incidents/fk/_class.html"),
        Section("review", "Findings and SIR", fields=("system_cause", "sir_no", "external", "review_result", "roa_ref", "remarks"),
                template="incidents/fk/_review.html"),
        Section("close", "Status and feedback", fields=("status", "closed_on", "feedback"),
                template="incidents/fk/_close.html"),
        _review("save"),
    ),
    guidance=("You can save now and finish later. Only closing needs every required item, the date closed and the feedback.",))
