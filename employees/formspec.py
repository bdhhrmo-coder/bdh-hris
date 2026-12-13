"""My Profile change request on the Kaagapay form framework (Part B, owner approval 2026-12-13). The page keeps
its other cards (display, photo, salary, recent requests); only the request form uses the formkit fields and
error summary. Same SelfServiceProfileForm and POST; changes still wait for the HR Administrator.
Key in settings.FORMKIT_FORMS: "profile". No draft: the form holds a few short fields and changes nothing
until HR approves."""

from formkit.spec import FormSpec, Section

PROFILE_SPEC = FormSpec(
    key="profile",
    title="Request a change",
    request_type="Profile change request",
    sections=(
        Section("contact", "Contact", fields=("telephone_mobile", "email"), template="employees/fk/_profile_contact.html"),
        Section("address", "Address and civil status", fields=("residential_address", "permanent_address", "civil_status"),
                template="employees/fk/_profile_address.html"),
    ),
)
