"""New / returned Job Order on the Kaagapay form framework (formkit, ONE column by the owner's exception of
2026-12-13). Layout only: the same JobOrderForm, tiles, due-date preview, duplicate warning and POST; the route,
targets and ARTA clock are unchanged. Key in settings.FORMKIT_FORMS: "joborder"."""

from formkit.spec import FormSpec, Section

JOBORDER_SPEC = FormSpec(
    key="joborder",
    title="New Job Order",
    description="Job Order Form BDH-ADM-AO-01F47. Nothing is sent until you press File job order.",
    request_type="Job Order",
    sections=(
        Section("office", "Requesting office", fields=("office", "requested_due_date"), template="joborders/fk/_office.html"),
        Section("service", "Type of Service", fields=("category", "service_type", "others_text", "incident_ref"),
                template="joborders/fk/_service.html"),
        Section("priority", "Priority", fields=("priority", "call_received_at"), template="joborders/fk/_priority.html"),
        Section("work", "Details of Work", fields=("location", "equipment", "details"), template="joborders/fk/_work.html"),
    ),
)
JOBORDER_ROUTE = ("You", "Office Head", "AO", "GSU / ICTU", "Your office confirms")
