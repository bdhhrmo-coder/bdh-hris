"""Incident pages on the Kaagapay form framework, one column (formkit). No drafts: an unsent report would sit
unseen, and its text is confidential."""

from formkit.spec import FormSpec, Section

_PARTS = (
    Section("a", "A. Incident details", fields=("occurred_on", "occurred_time", "area", "place", "person",
            "patient_case_no", "patient_age", "patient_sex", "person_role", "person_unit"),
            template="incidents/fk/_a.html"),
    Section("b", "B. Type of incident", fields=("types", "other_type"), template="incidents/fk/_b.html"),
    Section("c", "C. What happened", description="Facts only. No opinions, no blame, no names: write the role instead "
            "(for example, \"the nurse on duty\").",
            fields=("what_happened", "immediate_action", "initial_harm", "item_kept", "item_kept_text"),
            template="incidents/fk/_c.html"),
)
REPORT_SPEC = FormSpec(
    key="incident", title="Report an Incident",
    description="Send within 24 hours. Report near misses too. Reports are for safety and learning, not for discipline.",
    sections=_PARTS + (Section("send", "Send", fields=("pso_only",), template="incidents/fk/_send.html"),))
PAPER_SPEC = FormSpec(
    key="incident_paper", title="Encode a Paper Report",
    description="Type the paper form as written, leaving out any name. It gets its IR number when you save.",
    sections=(Section("paper", "Paper form", fields=("received_on", "reporter", "pso_only"),
                      template="incidents/fk/_paper.html"),) + _PARTS
    + (Section("e", "E. Unit Head review", fields=("head_comments",), template="incidents/fk/_e.html"),))
CORRECT_SPEC = FormSpec(
    key="incident_correct", title="Correct Report Details",
    description="Use this to fix a wrong entry or take out a name. The history shows which fields changed, not the text.",
    sections=_PARTS)
CLASSIFY_SPEC = FormSpec(
    key="incident_classify", title="Classify and Review",
    sections=(
        Section("class", "F. Classification", fields=("category", "description", "harm", "severity", "sentinel",
                "disclosed"), template="incidents/fk/_class.html"),
        Section("review", "Review", fields=("system_cause", "sir_no", "external", "review_result", "roa_ref", "remarks"),
                template="incidents/fk/_review.html"),
        Section("close", "Status", fields=("status", "closed_on", "feedback"), template="incidents/fk/_close.html"),
    ))
