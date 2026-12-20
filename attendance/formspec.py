"""Attendance corrections on the Kaagapay form framework (formkit, one-column layout; Part B, owner
approval 2026-12-13). Layout only: the same line editor (1 to 10 dates, a repeating line counts once),
the same formset, POST, validators by reason, route and the HR Administrator's self-authorization are
unchanged. Keys in settings.FORMKIT_FORMS: "attendance" (formal request and its returned edit) and
"attendance_minor" (HR's minor correction and its returned edit)."""

from formkit.spec import FormSpec, Section

FORMAL_SPEC = FormSpec(
    key="attendance",
    title="Request an attendance correction",
    description=("Missed Log Justification (Form BDH-ADM-AO-01F10). List up to 10 dates in one request, each with "
                 "its own times and reason."),
    request_type="Attendance correction (formal)",
    sections=(Section("lines", "Dates to correct", template="attendance/fk/_lines.html"),),
    guidance=(
        "Offline, Failed Attempt and Wrong Button/Invalid Entry are validated by ICTU; meetings, activities, "
        "trainings and other reasons are validated by HR. File those two kinds as separate requests.",
        "The Administrative Officer gives final approval.",
    ),
)
FORMAL_ROUTE = ("You submit", "ICTU or HR validates (by reason)", "AO approves")

MINOR_SPEC = FormSpec(
    key="attendance_minor",
    title="Minor administrative attendance correction",
    description=("For a straightforward fix, for example a biometric misread. Up to 10 dates for one employee."),
    request_type="Attendance correction (minor)",
    sections=(
        Section("employee", "Employee", fields=("employee",), template="attendance/fk/_minor_employee.html"),
        Section("lines", "Dates to correct", template="attendance/fk/_lines.html"),
    ),
    guidance=("Filed by an HR Processor, it takes effect once an HR Administrator authorizes it. Filed by an HR "
              "Administrator, it takes effect at once.",
              "Never on your own attendance: another HR staff member files it."),
)
MINOR_ROUTE = ("HR Processor files", "HR Administrator authorizes")


def line_errors(formset):
    """The formset's errors as plain lines for the error summary: 'Date 2: ...'."""
    if not formset.is_bound:
        return []
    out = [str(e) for e in formset.non_form_errors()]
    for i, f in enumerate(formset.forms, start=1):
        for errs in f.errors.values():
            out.extend(f"Date {i}: {e}" for e in errs)
    return out
