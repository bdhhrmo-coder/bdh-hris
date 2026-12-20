"""Plantilla list: who sees it, who keeps it, the import of the Provincial HRMO copy, and the checks.

D4 (owner, 2026-12-14): the Provincial HRMO owns the plantilla; BDH keeps copies for reference and file. So
the list here is loaded from those copies (Excel, one row per item) and kept current by the HR Administrator.
Kaagapay never authors or approves an item. Nothing is deleted: an item no longer in force is marked
Abolished, and a change of holder closes one dated line and opens another.
"""

from dataclasses import dataclass, field
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounts.models import RoleAssignment as R
from dataimport.common import SheetError, parse_date, read_sheet, text
from employees.models import Employee
from orgstructure.models import Section

from .models import PlantillaChange, PlantillaItem, PlantillaOccupancy

SHEET = "Plantilla"
COLUMNS = [
    ("item_no", "Item No."),
    ("position", "Position Title"),
    ("sg", "Salary Grade"),
    ("section", "Section"),
    ("holder", "Employee ID of Holder"),
    ("holder_since", "Holder Since"),
    ("vacant_since", "Vacant Since"),
    ("remarks", "Remarks"),
]
OPTIONAL = ("sg", "section", "holder", "holder_since", "vacant_since", "remarks")


# --- who ----------------------------------------------------------------------------------------------

def is_hr(acting):
    return acting is not None and (acting.has_role(R.HR_PROCESSOR) or acting.has_role(R.HR_ADMINISTRATOR))


def may_keep(acting):
    """Load copies and change items: the HR Administrator only (D4: a reference copy, kept by HR)."""
    return acting is not None and acting.has_role(R.HR_ADMINISTRATOR)


def sees_list(acting):
    """HR, the AO, the COH (view-only OIC cover included) and the HRMPSB secretariat."""
    if acting is None:
        return False
    return any(acting.has_role(r, viewing=True) for r in (
        R.HR_PROCESSOR, R.HR_ADMINISTRATOR, R.ADMINISTRATIVE_OFFICER, R.CHIEF_OF_HOSPITAL,
        R.HRMPSB_SECRETARIAT))


def _log(user, item, action, txt):
    PlantillaChange.objects.create(item=item, action=action, text=txt[:500], changed_by=user)


def _clean(s):
    return " ".join((s or "").split())


def find_section(raw):
    """A section by its stored name, short label or code (case and spacing ignored); None if blank."""
    key = _clean(raw).lower()
    if not key:
        return None
    for s in Section.objects.all():
        if key in {s.name.lower(), (s.code or "").lower(), s.display_name.lower()}:
            return s
    raise ValidationError(f'Section "{_clean(raw)}" is not on the list of sections.')


# --- holder lines -------------------------------------------------------------------------------------

def _close(occ, last_day):
    occ.end_date = last_day
    occ.save(update_fields=["end_date"])
    occ.item.vacant_since = last_day + timedelta(days=1)
    occ.item.save(update_fields=["vacant_since"])


def set_holder(user, item, employee, effective, note=""):
    """`employee` holds `item` from `effective` (None = the item is vacant from `effective`). Closes the old
    line the day before; if the new holder held another item, that line closes too (that item becomes vacant).
    """
    if effective is None:
        raise ValidationError("Enter the date the change took effect.")
    cur = item.occupancies.filter(end_date__isnull=True).first()
    if cur and employee and cur.employee_id == employee.pk:
        return False
    if cur:
        if cur.start_date and effective <= cur.start_date:
            raise ValidationError(f"{item.item_no}: the date must be after {cur.start_date:%b %d, %Y}, "
                                  "when the present holder started.")
        _close(cur, effective - timedelta(days=1))
    if employee is None:
        if not cur:
            return False
        item.vacant_since = effective
        item.save(update_fields=["vacant_since"])
        _log(user, item, "holder", f"{item.item_no}: {cur.employee.full_name} no longer holds it; vacant from "
                                   f"{effective:%b %d, %Y}. {note}".strip())
        return True
    other = PlantillaOccupancy.objects.filter(employee=employee, end_date__isnull=True).select_related("item").first()
    if other:
        if other.start_date and effective <= other.start_date:
            raise ValidationError(f"{employee.full_name} started on item {other.item.item_no} on "
                                  f"{other.start_date:%b %d, %Y}; the date must be after that.")
        _close(other, effective - timedelta(days=1))
        _log(user, other.item, "holder", f"{other.item.item_no}: vacant from {effective:%b %d, %Y} "
                                         f"({employee.full_name} moved to item {item.item_no}).")
    PlantillaOccupancy.objects.create(item=item, employee=employee, start_date=effective)
    item.vacant_since = None
    item.save(update_fields=["vacant_since"])
    was = f"{cur.employee.full_name}" if cur else "vacant"
    _log(user, item, "holder", f"{item.item_no}: holder {was} -> {employee.full_name} from "
                               f"{effective:%b %d, %Y}. {note}".strip())
    return True


# --- single-item changes (HR Administrator) --------------------------------------------------------------

def save_item(acting, user, item, item_no, position_title, salary_grade, section, remarks):
    if not may_keep(acting):
        raise ValidationError("Only the HR Administrator changes the plantilla list.")
    item_no, position_title = _clean(item_no), _clean(position_title)
    if not item_no or not position_title:
        raise ValidationError("Item No. and Position title are required.")
    clash = PlantillaItem.objects.filter(item_no__iexact=item_no)
    if item is not None:
        clash = clash.exclude(pk=item.pk)
    if clash.exists():
        raise ValidationError(f"Item {item_no} is already on the list.")
    new = item is None
    before = None if new else _describe(item)
    if new:
        item = PlantillaItem(vacant_since=timezone.localdate())
    item.item_no, item.position_title = item_no, position_title
    item.salary_grade, item.section, item.remarks = _clean(salary_grade)[:10], section, _clean(remarks)[:255]
    item.save()
    if new:
        _log(user, item, "add", f"{item.item_no} added: {_describe(item)} (vacant from {item.vacant_since:%b %d, %Y}).")
    elif before != _describe(item):
        _log(user, item, "edit", f"{item.item_no}: {before} -> {_describe(item)}")
    return item


def _describe(item):
    return (f"{item.position_title}, SG {item.salary_grade or '-'}, "
            f"{item.section.display_name if item.section else 'no section'}")


def set_status(acting, user, item, abolish, reason):
    if not may_keep(acting):
        raise ValidationError("Only the HR Administrator changes the plantilla list.")
    reason = _clean(reason)
    if not reason:
        raise ValidationError("Type the reason (for example the Capitol's letter or the copy it came from).")
    if abolish:
        if item.status == PlantillaItem.ABOLISHED:
            raise ValidationError("Already abolished.")
        if item.current:
            raise ValidationError("Someone holds this item. Record the change of holder first.")
        from .requests import live_request_for

        if live_request_for(item):
            raise ValidationError("A recruitment request for this item is still open. Cancel it first.")
        item.status = PlantillaItem.ABOLISHED
    else:
        if item.status == PlantillaItem.ACTIVE:
            raise ValidationError("Already active.")
        item.status = PlantillaItem.ACTIVE
    item.save(update_fields=["status"])
    _log(user, item, "abolish" if abolish else "restore", f"{item.item_no}: {reason}")


# --- import of a Provincial HRMO copy ------------------------------------------------------------------

@dataclass
class Row:
    line: int
    item_no: str
    position: str = ""
    sg: str = ""
    section: object = None
    remarks: str = ""
    holder: object = None
    holder_since: object = None
    vacant_since: object = None
    item: object = None
    kind: str = ""          # new / changed / same
    changes: list = field(default_factory=list)
    holder_change: str = ""
    errors: list = field(default_factory=list)


def build_plan(data, as_of):
    """Read the file and say what loading it would do. Nothing is saved."""
    raw = read_sheet(data, SHEET, COLUMNS, optional=OPTIONAL)
    if not raw:
        raise SheetError(f'The sheet "{SHEET}" has no rows.')
    existing = {i.item_no.lower(): i for i in PlantillaItem.objects.select_related("section")}
    by_emp_id = {e.employee_id.lower(): e for e in Employee.objects.exclude(employee_id="")}
    current = {o.item_id: o for o in PlantillaOccupancy.objects.filter(end_date__isnull=True).select_related("employee")}
    rows, seen, holder_rows = [], {}, {}
    for line, rec in raw:
        r = Row(line=line, item_no=_clean(text(rec["item_no"])), position=_clean(text(rec["position"])),
                sg=_clean(text(rec["sg"]))[:10], remarks=_clean(text(rec["remarks"]))[:255])
        if not r.item_no:
            r.errors.append("Item No. is blank.")
        elif r.item_no.lower() in seen:
            r.errors.append(f"Item No. {r.item_no} is also on row {seen[r.item_no.lower()]}.")
        else:
            seen[r.item_no.lower()] = line
        if not r.position:
            r.errors.append("Position Title is blank.")
        try:
            r.section = find_section(text(rec["section"]))
        except ValidationError as exc:
            r.errors.append(exc.messages[0])
        for key, label in (("holder_since", "Holder Since"), ("vacant_since", "Vacant Since")):
            val, err = parse_date(rec[key])
            if err:
                r.errors.append(f"{label}: {err}")
            setattr(r, key, val)
        hid = text(rec["holder"])
        if hid:
            r.holder = by_emp_id.get(hid.lower())
            if r.holder is None:
                r.errors.append(f'No employee with Employee ID "{hid}".')
            elif r.holder.pk in holder_rows:
                r.errors.append(f"{r.holder.full_name} is also the holder on row {holder_rows[r.holder.pk]}.")
            else:
                holder_rows[r.holder.pk] = line
            if r.vacant_since:
                r.errors.append("A row with a holder cannot have Vacant Since.")
        elif r.holder_since:
            r.errors.append("Holder Since is filled but there is no holder.")
        for d in (r.holder_since, r.vacant_since):
            if d and d > as_of:
                r.errors.append(f"{d:%b %d, %Y} is after the copy's date ({as_of:%b %d, %Y}).")
        r.item = existing.get(r.item_no.lower())
        if r.item is None:
            r.kind = "new"
        else:
            if r.item.position_title != r.position:
                r.changes.append(f"Position: {r.item.position_title} -> {r.position}")
            if r.item.salary_grade != r.sg:
                r.changes.append(f"SG: {r.item.salary_grade or '-'} -> {r.sg or '-'}")
            if r.item.section_id != (r.section.pk if r.section else None):
                r.changes.append(f"Section: {r.item.section or '-'} -> {r.section or '-'}")
            if r.item.remarks != r.remarks:
                r.changes.append("Remarks changed")
            if r.item.status == PlantillaItem.ABOLISHED:
                r.changes.append("Abolished -> Active (it is on this copy)")
            r.kind = "changed" if r.changes else "same"
        cur = current.get(r.item.pk) if r.item else None
        if (cur.employee if cur else None) != r.holder:
            was = cur.employee.full_name if cur else "vacant"
            now = r.holder.full_name if r.holder else "vacant"
            if r.item is not None or r.holder is not None:
                r.holder_change = f"{was} -> {now}"
            if cur and r.holder is None:
                eff = r.vacant_since or as_of
            else:
                eff = r.holder_since or as_of
            if cur and cur.start_date and eff <= cur.start_date:
                r.errors.append(f"The change date {eff:%b %d, %Y} is not after {cur.start_date:%b %d, %Y}, when "
                                f"{cur.employee.full_name} started.")
            if r.kind == "same":
                r.kind = "changed"
        rows.append(r)
    # A holder who keeps an item that is NOT on this copy cannot also be the holder of an item on it.
    in_file = {r.item.pk for r in rows if r.item}
    for r in rows:
        if r.holder is None:
            continue
        other = next((o for o in current.values() if o.employee_id == r.holder.pk), None)
        if other and other.item_id not in in_file and (r.item is None or other.item_id != r.item.pk):
            r.errors.append(f"{r.holder.full_name} holds item {other.item.item_no}, which is not on this copy. "
                            "Record that change on the item's page first, or add the item to the file.")
    missing = list(PlantillaItem.objects.filter(status=PlantillaItem.ACTIVE).exclude(pk__in=in_file))
    return rows, missing


@transaction.atomic
def apply_plan(acting, user, rows, as_of, reference, file_name):
    if not may_keep(acting):
        raise ValidationError("Only the HR Administrator loads a copy of the plantilla.")
    if any(r.errors for r in rows):
        raise ValidationError("Some rows have errors, so nothing was saved.")
    added = changed = holders = 0
    # Vacate first, so a holder who moves between two items on this copy is free before being placed again.
    ordered = sorted(rows, key=lambda r: r.holder is not None)
    for r in ordered:
        item = r.item
        if item is None:
            item = PlantillaItem.objects.create(
                item_no=r.item_no, position_title=r.position, salary_grade=r.sg, section=r.section,
                remarks=r.remarks, as_of=as_of, vacant_since=None if r.holder else (r.vacant_since or as_of))
            _log(user, item, "add", f"{item.item_no} added from the copy as of {as_of:%b %d, %Y}: {_describe(item)}.")
            added += 1
            if r.holder:
                PlantillaOccupancy.objects.create(item=item, employee=r.holder, start_date=r.holder_since)
                _log(user, item, "holder", f"{item.item_no}: holder {r.holder.full_name}"
                                           + (f" from {r.holder_since:%b %d, %Y}" if r.holder_since else "") + ".")
                holders += 1
            continue
        if r.changes:
            item.position_title, item.salary_grade, item.section, item.remarks = r.position, r.sg, r.section, r.remarks
            item.status = PlantillaItem.ACTIVE
            item.save()
            _log(user, item, "edit", f"{item.item_no} (copy as of {as_of:%b %d, %Y}): " + "; ".join(r.changes))
            changed += 1
        item.as_of = as_of
        item.save(update_fields=["as_of"])
        if r.holder_change:
            eff = (r.holder_since or as_of) if r.holder else (r.vacant_since or as_of)
            set_holder(user, item, r.holder, eff, note=f"(copy as of {as_of:%b %d, %Y})")
            holders += 1
    summary = (f"Copy as of {as_of:%b %d, %Y} loaded from {file_name}"
               + (f", ref. {reference}" if reference else "")
               + f": {len(rows)} rows, {added} new, {changed} changed, {holders} holder changes.")
    _log(user, None, "import", summary)
    return added, changed, holders


# --- checks against the Employee Masterlist ------------------------------------------------------------

def masterlist_checks():
    """Where the list and the employee records disagree. Display only; HR decides what to correct."""
    from employees.headcount import current_staff

    out = []
    lines = PlantillaOccupancy.objects.filter(end_date__isnull=True).select_related("item", "employee")
    holding = set()
    for o in lines:
        e = o.employee
        holding.add(e.pk)
        if not e.is_active or e.archived_at:
            out.append((o.item, e, "Holder is no longer active in Kaagapay. Record the change of holder."))
        elif _clean(e.item_plantilla_no).lower() != o.item.item_no.lower():
            out.append((o.item, e, f'Employee record says Item No. "{e.item_plantilla_no or "blank"}".'))
        if o.item.status == PlantillaItem.ABOLISHED:
            out.append((o.item, e, "Item is abolished but still has a holder."))
    regular = current_staff().filter(employment_status=Employee.EMPLOYMENT_STATUS_REGULAR).exclude(pk__in=holding)
    for e in regular.order_by("surname", "first_name"):
        note = f' (employee record says Item No. "{e.item_plantilla_no}")' if e.item_plantilla_no else ""
        out.append((None, e, "Regular employee who holds no item on this list" + note + "."))
    return out


def vacant_items():
    held = PlantillaOccupancy.objects.filter(end_date__isnull=True).values("item_id")
    return PlantillaItem.objects.filter(status=PlantillaItem.ACTIVE).exclude(pk__in=held).select_related(
        "section").order_by("vacant_since", "item_no")


def search(qs, q):
    q = _clean(q)
    if not q:
        return qs
    return qs.filter(Q(item_no__icontains=q) | Q(position_title__icontains=q)
                     | Q(occupancies__end_date__isnull=True, occupancies__employee__surname__icontains=q)).distinct()
