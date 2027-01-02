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

# Employee record (HR Administrator; employee_id and active status for the System Administrator), three panes
# (Part B inventory #15, owner approval 2026-12-13). Layout only: the same EmployeeForm with its field locks, the
# same education formset, the same "reason required for a change" rule and edit history. Key "employee_record".
# No draft: every change is logged with its reason, so a half-saved record would be misleading.
EMPLOYEE_SPEC = FormSpec(
    key="employee_record",
    title="Edit employee record",
    description="Change only what is wrong or out of date. Every change is kept in the record's history with your reason.",
    request_type="Employee master data",
    sections=(
        Section("account", "Account", "Employee ID and active status are changed by the System Administrator; the separation date also by HR.",
                fields=("employee_id", "is_active", "separation_date")),
        Section("personal", "Personal information", "As on the Personal Data Sheet (CS Form No. 212).",
                fields=("surname", "first_name", "middle_name", "name_extension", "date_of_birth", "sex_at_birth",
                        "civil_status")),
        Section("ids", "Government numbers and contact",
                fields=("sss_number", "pagibig_number", "philhealth_number", "tin_number", "gsis_number",
                        "residential_address", "permanent_address", "telephone_mobile", "email")),
        Section("employment", "Employment and assignment",
                fields=("position", "biometric_id", "item_plantilla_no", "salary_grade", "monthly_salary",
                        "appointment_type", "employment_status", "cosp_under", "date_of_appointment", "date_hired",
                        "original_appointment_date", "sections", "units")),
        Section("education", "Education history", template="employees/fk/_education.html"),
        Section("reason", "Reason for this change", fields=("reason",), template="employees/fk/_reason.html"),
        Section("review", "Review and save", "Check what you entered. Use Edit to change a section.", review=True),
    ),
    guidance=(
        "Fields you may not change are shown greyed out.",
        "Once an employee has Assignment History lines, sections and units change only there.",
        "The monthly salary is seen only by the HR Administrator and the employee.",
    ),
)

# New employee record (System Administrator; Part B #16): one column, same EmployeeCreateForm and POST.
NEW_EMPLOYEE_SPEC = FormSpec(
    key="employee_new", title="New employee record",
    description=("System Administrator only. This creates the account shell (ID, name, active status). An HR "
                 "Administrator fills in the rest of the master data afterward."),
    sections=(Section("main", "New employee record", fields=("employee_id", "surname", "first_name", "middle_name",
                                                              "name_extension", "is_active")),),
)
