"""Personal Out-on-Pass on the Kaagapay form framework (formkit, one-column layout; Part B, owner approval
2026-12-13). Layout only: the same PassForm, proof upload, POST and every pass rule (rules.check_pass) and route.
Key in settings.FORMKIT_FORMS: "outonpass". No draft: a pass is filed right before leaving."""

from formkit.spec import FormSpec, Section

PASS_SPEC = FormSpec(
    key="outonpass",
    title="File a personal pass",
    description=("File before you leave. A pass may not be longer than 2 hours, and you are charged the actual "
                 "minutes from Tap Out to Tap In. A pass without approval is an unauthorized absence."),
    request_type="Out-on-Pass (BDH-ADM-AO-01F16)",
    sections=(
        Section("pass", "Type, date and time", fields=("kind", "pass_date", "time_out", "time_in"),
                template="outonpass/fk/_when.html"),
        Section("why", "Reason", fields=("reason_type", "reason", "proof"), template="outonpass/fk/_why.html"),
    ),
)
PASS_ROUTE = ("You file", "Supervisor endorses", "AO approves (the COH for third, exception and emergency passes)")
PASS_ROUTE_COH = ("You file", "HR records it")
