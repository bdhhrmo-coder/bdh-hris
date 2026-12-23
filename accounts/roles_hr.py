"""
User Accounts and Roles for the HR Administrator: ROLES ONLY (owner request 2026-12-23).

The HR Administrator can add a role line and end one. Accounts, passwords, Employee IDs and active status stay
with the System Administrator (Django admin). Limits, checked here on the server:
  - never their own roles (another HR Administrator or the System Administrator does it);
  - never a System Administrator line, to add or to end;
  - never an OIC line (the OIC screens do that).
A line is ended, never edited or deleted: to correct one, end it and add the right one. Each change needs a reason,
is kept in the employee's edit history (and so the Audit Log), and the employee is notified.
The scope rules (Supervisor needs a Section or a Unit, every other role has none) are those of accounts/admin.py.
"""

from datetime import timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Prefetch, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from employees.models import Employee, EmployeeEditHistory
from employees.permissions import get_acting_employee
from notifications.services import notify
from orgstructure.models import Section, Unit

from .admin import RoleAssignmentForm
from .models import RoleAssignment as R

DATE = forms.DateInput(attrs={"type": "date"})


def can_manage_roles(acting):
    return acting is not None and acting.is_hr_administrator()


def _acting_or_403(request):
    acting = get_acting_employee(request.user)
    if not can_manage_roles(acting):
        raise PermissionDenied("Only an HR Administrator can update user roles here.")
    return acting


def _live_q(today):
    """Lines in force now or starting later."""
    return Q(is_active=True) & (Q(end_date__isnull=True) | Q(end_date__gte=today))


def _label(ra):
    text = ra.scope_label
    if ra.start_date or ra.end_date:
        start = f"{ra.start_date:%b %d, %Y}" if ra.start_date else "the start"
        text += f" ({start} to {f'{ra.end_date:%b %d, %Y}' if ra.end_date else 'no end date'})"
    return text


def _log(ra, old, new, reason, user):
    EmployeeEditHistory.objects.create(employee=ra.employee, field_name="role", field_label="User role",
                                       old_value=old, new_value=new, reason=reason, changed_by=user)


class AddRoleForm(RoleAssignmentForm):
    """The admin form's scope rules, for a new line of one employee."""

    reason = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}),
                             help_text="For example, the Office Order or designation number.")

    class Meta:
        model = R
        fields = ["role", "section", "unit", "start_date", "end_date"]
        widgets = {"start_date": DATE, "end_date": DATE}
        help_texts = {
            "section": "Supervisor only: the whole section (Chief Nurse or section head).",
            "unit": "Supervisor only: that unit (unit head). Choose a Section or a Unit, not both.",
            "start_date": "Leave blank to start now.",
            "end_date": "Leave blank if there is no end date.",
        }

    def __init__(self, *args, employee, **kwargs):
        super().__init__(*args, **kwargs)
        self.employee = employee
        del self.fields["confirm_role_change"]  # a new line replaces nothing
        self.fields["role"].choices = [("", "Choose...")] + [
            c for c in R.ROLE_CHOICES if c[0] != R.SYSTEM_ADMINISTRATOR]
        self.fields["section"].queryset = Section.objects.filter(is_active=True)
        self.fields["unit"].queryset = Unit.objects.filter(is_active=True, section__is_active=True)

    def clean(self):
        data = super().clean()
        today = timezone.localdate()
        role, start, end = data.get("role"), data.get("start_date"), data.get("end_date")
        if end and end < today:
            self.add_error("end_date", "The end date is already past.")
        if role:
            same = R.objects.filter(_live_q(today), employee=self.employee, role=role, is_oic=False,
                                    section=data.get("section"), unit=data.get("unit"))
            if end:
                same = same.filter(Q(start_date__isnull=True) | Q(start_date__lte=end))
            if start:
                same = same.filter(Q(end_date__isnull=True) | Q(end_date__gte=start))
            if same.exists():
                raise ValidationError("This employee already has this role for these dates.")
        return data


@transaction.atomic
def add_role(form, user):
    ra = form.save(commit=False)
    ra.employee, ra.created_by = form.employee, user
    ra.save()
    _log(ra, "", _label(ra), form.cleaned_data["reason"].strip(), user)
    notify(ra.employee, f"HR gave you this role: {_label(ra)}.", url="/hris/home/")
    return ra


def end_error(acting, ra, today):
    """Why this HR Administrator cannot end this line, or ""."""
    if ra.employee_id == acting.pk:
        return "You cannot change your own roles. Another HR Administrator or the System Administrator must do it."
    if ra.role == R.SYSTEM_ADMINISTRATOR:
        return "Only the System Administrator can change a System Administrator role."
    if ra.is_oic:
        return "End an Officer-in-Charge designation on the OIC screen."
    if not ra.is_active or (ra.end_date and ra.end_date < today):
        return "This role has already ended."
    return ""


@transaction.atomic
def end_role(ra, reason, user, today):
    old = _label(ra)
    ra.is_active = False
    yesterday = today - timedelta(days=1)
    if ra.start_date is None or ra.start_date <= yesterday:
        ra.end_date = yesterday  # last day it counted
    ra.ended_by, ra.ended_at = user, timezone.now()
    ra.save()
    _log(ra, old, "Ended", reason, user)
    notify(ra.employee, f"HR ended this role of yours: {ra.scope_label}.", url="/hris/home/")


@login_required
def role_list(request):
    _acting_or_403(request)
    today = timezone.localdate()
    query, role = request.GET.get("q", "").strip(), request.GET.get("role", "")
    people = Employee.objects.filter(is_active=True, archived_at__isnull=True)
    if query:
        people = people.filter(Q(surname__icontains=query) | Q(first_name__icontains=query)
                               | Q(employee_id__icontains=query))
    if role in dict(R.ROLE_CHOICES):
        people = people.filter(pk__in=R.objects.filter(_live_q(today), role=role).values("employee"))
    people = people.prefetch_related(Prefetch(
        "role_assignments", to_attr="live_roles",
        queryset=R.objects.filter(_live_q(today)).select_related("section", "unit").order_by("role", "pk")))
    return render(request, "accounts/roles_hr_list.html",
                  {"people": people, "query": query, "selected_role": role, "roles": R.ROLE_CHOICES, "today": today})


@login_required
def role_detail(request, pk):
    acting = _acting_or_403(request)
    employee = get_object_or_404(Employee, pk=pk, is_active=True, archived_at__isnull=True)
    own = employee.pk == acting.pk
    if request.method == "POST" and own:
        raise PermissionDenied("You cannot change your own roles.")
    form = None if own else AddRoleForm(request.POST or None, employee=employee)
    if request.method == "POST" and form.is_valid():
        ra = add_role(form, request.user)
        messages.success(request, f"Role added for {employee.full_name}: {ra.scope_label}.")
        return redirect("roles_hr_detail", pk=employee.pk)

    today = timezone.localdate()
    rows = [{"ra": ra, "can_end": not end_error(acting, ra, today),
             "status": "Upcoming" if ra.start_date and ra.start_date > today else "In force"}
            for ra in employee.role_assignments.filter(_live_q(today)).select_related("section", "unit", "delegated_by")]
    fk = {}
    if form is not None:
        from formkit.spec import embedded, fields_spec
        ctx = embedded("oic", fields_spec("oic", "Add a role", tuple(form.fields)), form)
        fk = {"fk_form": ctx} if ctx else {}
    return render(request, "accounts/roles_hr_detail.html", {
        "employee": employee, "own": own, "rows": rows, "form": form,
        "history": employee.edit_history.filter(field_name="role").select_related("changed_by")[:30], **fk})


@login_required
@require_POST
def role_end(request, pk):
    acting = _acting_or_403(request)
    ra = get_object_or_404(R.objects.select_related("employee", "section", "unit"), pk=pk)
    today = timezone.localdate()
    reason = request.POST.get("reason", "").strip()
    error = end_error(acting, ra, today)
    if error:
        messages.error(request, error)
    elif not reason:
        messages.error(request, "Give the reason for ending this role. Nothing was changed.")
    else:
        end_role(ra, reason, request.user, today)
        messages.success(request, f"Role ended for {ra.employee.full_name}: {ra.scope_label}.")
        if R.objects.filter(_live_q(today), is_oic=True, delegated_by=ra.employee, role=ra.role,
                            section=ra.section, unit=ra.unit).exists():
            messages.warning(request, "An Officer-in-Charge designated for this role is still in force. "
                                      "Check whether it should be ended too.")
        if ra.role in (R.ADMINISTRATIVE_OFFICER, R.CHIEF_OF_HOSPITAL) and not R.objects.filter(
                R.in_force_q(), role=ra.role, employee__is_active=True, employee__archived_at__isnull=True).exists():
            messages.warning(request, f"Nobody holds the {dict(R.ROLE_CHOICES)[ra.role]} role now. "
                                      "Requests at that step will wait until someone does.")
    return redirect("roles_hr_detail", pk=ra.employee_id)
