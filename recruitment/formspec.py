"""Appointment and handover page in the Kaagapay form layout (owner 2027-01-02: "use the principle and template
used in the system"). Look only: the sections draw the same inputs with the same names and post to the same
view (appointment_act, one action per button, `what`); every check stays in recruitment/appointment.py.
Key in settings.FORMKIT_FORMS: "rec_appointment" (off = the old one-page layout)."""

from django.urls import reverse
from django.utils.html import format_html

from formkit.spec import FormSpec, Section, enabled, formkit_context

SPEC = FormSpec(
    key="rec_appointment", title="Appointment and handover", request_type="New hire",
    description="Kaagapay records these steps until the Onboarding and Offboarding Module exists. It does not "
                "change the Plantilla List or make a login account.",
    sections=(
        Section("appointment", "Appointment", template="recruitment/fk/_appt_record.html"),
        Section("requirements", "Pre-employment requirements (F51)", template="recruitment/fk/_appt_reqs.html"),
        Section("employee", "Employee record", template="recruitment/fk/_appt_employee.html"),
        Section("orientation", "Orientation (F18)", template="recruitment/fk/_appt_orientation.html"),
        Section("handover", "Handover", template="recruitment/fk/_appt_handover.html"),
    ),
    guidance=("Each step has its own Save button at the bottom; Continue moves on without saving.",
              "A step counts as complete once it is saved and done: requirements all submitted or not applicable, "
              "orientation signed and confirmed.",
              "Only an HR Administrator creates or links the employee record and marks the handover."),
)


def context(s, a, done, start):
    """formkit data for the appointment page, or None when the form is switched off. `done` = {section: bool}
    (worked out by the server from the saved record), `start` = the section to open."""
    if not enabled("rec_appointment"):
        return None
    sections = SPEC.sections if a is not None else SPEC.sections[:1]   # the rest need a recorded appointment
    from dataclasses import replace
    spec = replace(SPEC, sections=sections, breadcrumb=(
        ("New Hires", reverse("recruitment:appointments")), (s.application.control_no, None)))
    from .appointment import status_text
    ctx = formkit_context(
        spec, None,
        status_html=format_html('<span class="badge fk-badge-new">{}</span>',
                                status_text(a) if a else "Waiting: appointment details"),
        reference=s.application.control_no, requestor=s.application.applicant.full_name,
        filed_html=a.recorded_at.strftime("%b %d, %Y") if a else "",
        route=[t for _k, t in [(x.key, x.title) for x in SPEC.sections]],
        cancel_url=reverse("recruitment:appointments"))
    ctx["fk_done"] = done
    if start in [x.key for x in sections]:
        ctx["fk_start"] = start
    return ctx
