"""Who sees and keeps the register, the status of each line, and the 'missing' list."""

from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils import timezone

from accounts.models import RoleAssignment as R

from .models import Credential, CredentialType, RegisterChange

VALID, EXPIRING, EXPIRED, NO_EXPIRY = "Valid", "Expiring", "Expired", "No expiry"


def is_hr(acting):
    return acting is not None and (acting.has_role(R.HR_PROCESSOR) or acting.has_role(R.HR_ADMINISTRATOR))


def is_hr_admin(acting):
    return acting is not None and acting.has_role(R.HR_ADMINISTRATOR)


def sees_all(acting):
    """HR, the AO and the COH see everyone (view-only OIC cover included)."""
    return acting is not None and (is_hr(acting) or acting.has_role(R.HR_PROCESSOR, viewing=True)
                                   or acting.has_role(R.HR_ADMINISTRATOR, viewing=True)
                                   or acting.has_role(R.ADMINISTRATIVE_OFFICER, viewing=True)
                                   or acting.has_role(R.CHIEF_OF_HOSPITAL, viewing=True))


def staff_q(acting):
    """Employees this person may see: everyone, own sections/units (Supervisors, Part C), or only self."""
    if acting is None:
        return Q(pk__in=[])
    if sees_all(acting):
        return Q()
    q = Q(pk=acting.pk)
    for ra in acting.active_role_assignments(viewing=True).filter(role=R.SUPERVISOR):
        if ra.section_id:
            q |= Q(sections=ra.section_id)
        if ra.unit_id:
            q |= Q(units=ra.unit_id)
    return q


def may_enter(acting, employee):
    """HR enters and voids lines, never on their own record (another HR person does it)."""
    return is_hr(acting) and employee.pk != acting.pk


def status(c, today=None):
    today = today or timezone.localdate()
    if c.expires_on is None:
        return NO_EXPIRY
    if c.expires_on < today:
        return EXPIRED
    if c.expires_on <= today + timedelta(days=settings.LICENSE_RULES["EXPIRING_WITHIN_DAYS"]):
        return EXPIRING
    return VALID


def live():
    return Credential.objects.filter(voided_at__isnull=True)


def current_lines(qs):
    """The latest line per employee and type (renewals are new lines)."""
    best = {}
    for c in qs.order_by("employee_id", "ctype_id", "expires_on", "entered_at"):
        key = (c.employee_id, c.ctype_id)
        prev = best.get(key)
        if prev is None or prev.expires_on is not None and (c.expires_on is None or c.expires_on >= prev.expires_on):
            best[key] = c
    return list(best.values())


def missing(staff_qs, today=None):
    """(employee, type) where the employee's position needs the type and no line is on file or the latest has
    expired."""
    today = today or timezone.localdate()
    out = []
    types = CredentialType.objects.filter(is_active=True).prefetch_related("positions")
    held = {(c.employee_id, c.ctype_id): c for c in current_lines(live().filter(employee__in=staff_qs))}
    for t in types:
        pos_ids = {p.pk for p in t.positions.all()}
        if not pos_ids:
            continue
        for e in staff_qs.filter(position_ref_id__in=pos_ids).distinct().order_by("surname", "first_name"):
            c = held.get((e.pk, t.pk))
            if c is None:
                out.append((e, t, "None on file"))
            elif status(c, today) == EXPIRED:
                out.append((e, t, f"Expired {c.expires_on:%b %d, %Y}"))
    return out


def add_line(acting, user, employee, ctype, number, issued_on, expires_on, remarks=""):
    if not may_enter(acting, employee):
        raise ValidationError("Only HR enters licenses and certificates, and never on their own record.")
    if not ctype.is_active:
        raise ValidationError("That type is switched off.")
    if issued_on and expires_on and expires_on < issued_on:
        raise ValidationError("'Valid until' is before 'Issued on'.")
    return Credential.objects.create(employee=employee, ctype=ctype, number=(number or "").strip()[:60],
                                     issued_on=issued_on, expires_on=expires_on, remarks=(remarks or "")[:200],
                                     entered_by=user)


def void_line(acting, user, c, reason):
    reason = " ".join((reason or "").split())
    if not reason:
        raise ValidationError("Type the reason for voiding.")
    if not may_enter(acting, c.employee):
        raise ValidationError("Only HR voids lines, and never on their own record.")
    if c.voided_at:
        raise ValidationError("Already voided.")
    c.voided_at, c.voided_by, c.void_reason = timezone.now(), user, reason[:255]
    c.save(update_fields=["voided_at", "voided_by", "void_reason"])


def save_type(acting, user, ctype, name, kind, issued_by, position_ids):
    if not is_hr_admin(acting):
        raise ValidationError("Only the HR Administrator keeps the list of types.")
    name = " ".join((name or "").split())
    if not name:
        raise ValidationError("Type a name.")
    clash = CredentialType.objects.filter(name__iexact=name)
    if ctype is not None:
        clash = clash.exclude(pk=ctype.pk)
    if clash.exists():
        raise ValidationError("A type with that name already exists.")
    new = ctype is None
    if new:
        ctype = CredentialType.objects.create(name=name, kind=kind, issued_by=issued_by)
    else:
        ctype.name, ctype.kind, ctype.issued_by = name, kind, issued_by
        ctype.save()
    ctype.positions.set(position_ids)
    pos = ", ".join(p.title for p in ctype.positions.all()) or "none"
    RegisterChange.objects.create(changed_by=user, text=(f"{'Added' if new else 'Changed'} {ctype.name}; "
                                                          f"needed by: {pos}")[:255])
    return ctype


def toggle_type(acting, user, ctype):
    if not is_hr_admin(acting):
        raise ValidationError("Only the HR Administrator keeps the list of types.")
    ctype.is_active = not ctype.is_active
    ctype.save(update_fields=["is_active"])
    RegisterChange.objects.create(changed_by=user,
                                  text=f"{ctype.name} switched {'on' if ctype.is_active else 'off'}")
