"""Domain 1: Workforce and Staffing (WF-01 to WF-11)."""

from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Q, Sum
from django.urls import reverse

from .base import Measure, Result, pct, register


def _emp_link(e):
    return reverse("employees:employee_detail", args=[e.pk])


def _emp_rows(qs, extra=None):
    cols = ["Employee ID", "Name", "Position", "Status", "Section"] + ([extra[0]] if extra else [])
    rows = []
    for e in qs.prefetch_related("sections").order_by("surname", "first_name"):
        cells = [e.employee_id, str(e), e.position, e.get_employment_status_display(),
                 ", ".join(s.name for s in e.sections.all())]
        if extra:
            cells.append(extra[1](e))
        rows.append({"cells": cells, "link": _emp_link(e)})
    return cols, rows


# WF-01 ------------------------------------------------------------------------

def wf01(ctx):
    n = len(ctx.employee_ids())
    return Result(value=n, count=n)


def wf01_records(ctx):
    return _emp_rows(ctx.employees())


# WF-02 ------------------------------------------------------------------------

def wf02(ctx):
    from employees.models import Employee

    qs = ctx.employees()
    reg = qs.filter(employment_status=Employee.EMPLOYMENT_STATUS_REGULAR)
    cosp = qs.filter(employment_status=Employee.EMPLOYMENT_STATUS_COSP)
    permanent = reg.filter(appointment_type__iexact="permanent").count()
    c = Counter(cosp.values_list("cosp_under", flat=True))
    br = [("Permanent", permanent), ("Other regular", reg.count() - permanent),
          ("COSP - PGP", c.get(Employee.COSP_UNDER_PGP, 0)), ("COSP - LGU", c.get(Employee.COSP_UNDER_LGU, 0)),
          ("COSP - PGSS", c.get(Employee.COSP_UNDER_PGSS, 0)), ("COSP - funding not set", c.get("", 0))]
    total = reg.count() + cosp.count()
    return Result(value=cosp.count(), count=cosp.count(), base=total,
                  note=f"{reg.count()} regular, {cosp.count()} COSP", breakdown=br)


# WF-03 ------------------------------------------------------------------------

def wf03(ctx):
    from dashboard.models import SectionGroup

    groups = dict(SectionGroup.objects.values_list("section_id", "group"))
    if not groups:
        return Result(note="Tag each section Clinical or Non-clinical in Settings.")
    counts = Counter()
    for e in ctx.employees().prefetch_related("sections"):
        gs = {groups.get(s.pk) for s in e.sections.all()} - {None}
        counts["Clinical" if "CLINICAL" in gs else ("Non-clinical" if gs else "Not tagged")] += 1
    total = sum(counts.values())
    return Result(value=pct(counts["Clinical"], total), count=counts["Clinical"], base=total,
                  note=f"{counts['Clinical']} clinical, {counts['Non-clinical']} non-clinical"
                       + (f", {counts['Not tagged']} in untagged sections" if counts["Not tagged"] else ""),
                  breakdown=[(k, counts[k]) for k in ("Clinical", "Non-clinical", "Not tagged")])


# WF-04 ------------------------------------------------------------------------

def _scope(ctx, qs):
    ids = ctx.section_ids()
    return qs if ids is None else qs.filter(sections__in=ids).distinct()


def wf04(ctx):
    from employees.models import Employee

    qs = _scope(ctx, Employee.objects.filter(archived_at__isnull=True, date_hired__range=(ctx.start, ctx.as_of)))
    n = qs.count()
    return Result(value=n, count=n)


def wf04_records(ctx):
    from employees.models import Employee

    qs = _scope(ctx, Employee.objects.filter(archived_at__isnull=True, date_hired__range=(ctx.start, ctx.as_of)))
    return _emp_rows(qs, ("Hire date", lambda e: e.date_hired))


# WF-05 ------------------------------------------------------------------------

def _separations(ctx):
    from employees.models import Employee

    return _scope(ctx, Employee.objects.filter(separation_date__range=(ctx.start, ctx.end)))


def wf05(ctx):
    seps = _separations(ctx)
    n = seps.count()
    begin = len(ctx.employee_ids(ctx.start - timedelta(days=1)))
    finish = len(ctx.employee_ids(ctx.as_of))
    avg = Decimal(begin + finish) / 2
    reasons = Counter(seps.values_list("separation_status", flat=True))
    labels = {"RESIGNED": "Resigned", "RETIRED": "Retired", "NOT_RENEWING": "Not renewing (COSP)", "": "Not given"}
    return Result(value=pct(n, avg), count=n, base=avg.quantize(Decimal("0.1")),
                  note=f"{n} separated; average staff {avg:.0f}",
                  breakdown=[(labels.get(k, k), v) for k, v in reasons.items()])


def wf05_records(ctx):
    return _emp_rows(_separations(ctx), ("Separated", lambda e: f"{e.separation_date} {e.get_separation_status_display()}"))


# WF-06 ------------------------------------------------------------------------

def _age_on(birth, day):
    return day.year - birth.year - ((day.month, day.day) < (birth.month, birth.day))


def _retiring(ctx):
    from employees.models import Employee

    horizon = ctx.as_of + timedelta(days=365)
    out = []
    for e in ctx.employees().filter(employment_status=Employee.EMPLOYMENT_STATUS_REGULAR,
                                    date_of_birth__isnull=False):
        if _age_on(e.date_of_birth, horizon) >= 65:
            out.append(e)
    return out


def wf06(ctx):
    r = _retiring(ctx)
    sixty = sum(1 for b in ctx.employees().exclude(date_of_birth=None).values_list("date_of_birth", flat=True)
                if _age_on(b, ctx.as_of) >= 60)
    return Result(value=len(r), count=len(r), note=f"{sixty} staff aged 60 or over")


def wf06_records(ctx):
    from employees.models import Employee

    ids = [e.pk for e in _retiring(ctx)]
    return _emp_rows(Employee.objects.filter(pk__in=ids),
                     ("Turns 65 on", lambda e: _add_years(e.date_of_birth, 65)))


def _add_years(d, n):
    try:
        return d.replace(year=d.year + n)
    except ValueError:
        return d.replace(year=d.year + n, day=28)


# WF-07 ------------------------------------------------------------------------

def wf07(ctx):
    from dashboard.workforce import AGE_BRACKETS, SEX_LABELS, age_of

    qs = ctx.employees()
    sex = Counter(qs.values_list("sex_at_birth", flat=True))
    br = [(f"Sex: {label}", sex.get(code, 0)) for code, label in SEX_LABELS]
    ages = Counter()
    for b in qs.values_list("date_of_birth", flat=True):
        if b is None:
            ages["Not recorded"] += 1
            continue
        a = age_of(b, ctx.as_of)
        for low, high, label in AGE_BRACKETS:
            if (low is None or a >= low) and (high is None or a <= high):
                ages[label] += 1
                break
    br += [(f"Age {label}", ages.get(label, 0)) for _, _, label in AGE_BRACKETS] + [("Age not recorded",
                                                                                     ages.get("Not recorded", 0))]
    missing = sex.get("", 0) + ages.get("Not recorded", 0)
    return Result(value=qs.count(), count=qs.count(), note=f"{missing} blank sex or birth date entries",
                  breakdown=br)


# WF-08 ------------------------------------------------------------------------

def away_pairs(employee_ids, start, end):
    """(employee_id, date) pairs on approved time away (counted leave, approved
    CTO, approved Official Business / Travel / Errand)."""
    from dashboard.workforce import _excused_days

    return _excused_days(list(employee_ids), start, end)


def _minimums(day):
    from dashboard.models import MinimumStaffing

    best = {}
    for m in MinimumStaffing.objects.filter(effective_from__lte=day).order_by("effective_from", "pk"):
        best[(m.section_id, m.unit_id, m.shift_id)] = m.minimum
    return best


def coverage_gaps(ctx, start=None, end=None):
    """[(date, section, unit, shift, scheduled, away, on_duty, minimum)] for shifts below minimum,
    from approved or recorded duty schedules. None when no minimum is set at all."""
    from dashboard.models import MinimumStaffing
    from schedules.models import DutySchedule, ScheduleCell

    if not MinimumStaffing.objects.exists():
        return None
    start, end = start or ctx.start, end or ctx.end
    mins = _minimums(end)
    sched = DutySchedule.objects.filter(status__in=[DutySchedule.APPROVED, DutySchedule.RECORDED])
    ids = ctx.section_ids()
    if ids is not None:
        sched = sched.filter(section_id__in=ids)
    cells = ScheduleCell.objects.filter(row__schedule__in=sched, date__range=(start, end), shift__is_duty=True) \
        .values_list("date", "row__schedule__section_id", "row__schedule__unit_id", "shift_id", "row__employee_id")
    groups = defaultdict(set)
    emp_ids = set()
    for d, sec, unit, shift, emp in cells:
        groups[(d, sec, unit, shift)].add(emp)
        emp_ids.add(emp)
    away = away_pairs(emp_ids, start, end) if emp_ids else set()
    gaps = []
    for (d, sec, unit, shift), emps in groups.items():
        minimum = mins.get((sec, unit, shift), mins.get((sec, None, shift)))
        if minimum is None:
            continue
        off = sum(1 for e in emps if (e, d) in away)
        on = len(emps) - off
        if on < minimum:
            gaps.append((d, sec, unit, shift, len(emps), off, on, minimum))
    return sorted(gaps)


def wf08(ctx):
    gaps = coverage_gaps(ctx)
    if gaps is None:
        return Result(note="Set minimum staff per unit and shift in Settings.")
    return Result(value=len(gaps), count=len(gaps),
                  note=f"shifts below minimum in {ctx.label}" if gaps else "every scheduled shift meets its minimum")


def wf08_records(ctx):
    from orgstructure.models import Section, Unit
    from schedules.models import ShiftCode

    gaps = coverage_gaps(ctx) or []
    secs = {s.pk: s.name for s in Section.objects.all()}
    units = {u.pk: u.name for u in Unit.objects.all()}
    shifts = {s.pk: s.code for s in ShiftCode.objects.all()}
    cols = ["Date", "Section", "Unit", "Shift", "Scheduled", "Away", "On duty", "Minimum"]
    return cols, [{"cells": [d, secs.get(s, ""), units.get(u, ""), shifts.get(sh, ""), n, off, on, m], "link": ""}
                  for d, s, u, sh, n, off, on, m in gaps]


# WF-09 ------------------------------------------------------------------------

def late_schedules(ctx):
    """Units/sections that had a duty schedule in the 3 months before the
    as-of month but have no approved or recorded schedule for that month."""
    from schedules.models import DutySchedule

    y, m = ctx.as_of.year, ctx.as_of.month
    first = date(y, m, 1)
    back = date(first.year - (1 if first.month <= 3 else 0), (first.month - 4) % 12 + 1, 1)
    recent = DutySchedule.objects.filter(
        Q(year__gt=back.year) | Q(year=back.year, month__gte=back.month)).filter(
        Q(year__lt=y) | Q(year=y, month__lt=m))
    ids = ctx.section_ids()
    if ids is not None:
        recent = recent.filter(section_id__in=ids)
    expected = set(recent.values_list("section_id", "unit_id"))
    done = set(DutySchedule.objects.filter(year=y, month=m, status__in=[DutySchedule.APPROVED,
                                                                      DutySchedule.RECORDED])
               .values_list("section_id", "unit_id"))
    return sorted(expected - done, key=lambda x: (x[0], x[1] or 0))


def wf09(ctx):
    late = late_schedules(ctx)
    return Result(value=len(late), count=len(late), note=f"for {ctx.as_of:%B %Y}")


def wf09_records(ctx):
    from orgstructure.models import Section, Unit
    from schedules.models import DutySchedule

    y, m = ctx.as_of.year, ctx.as_of.month
    secs = {s.pk: s.name for s in Section.objects.all()}
    units = {u.pk: u.name for u in Unit.objects.all()}
    rows = []
    for sec, unit in late_schedules(ctx):
        s = DutySchedule.objects.filter(year=y, month=m, section_id=sec, unit_id=unit).first()
        rows.append({"cells": [secs.get(sec, ""), units.get(unit, ""), s.get_status_display() if s else "Not started"],
                     "link": reverse("schedules:detail", args=[s.pk]) if s else ""})
    return ["Section", "Unit", "Schedule for the month"], rows


# WF-10 ------------------------------------------------------------------------

def _ot(ctx):
    from official_requests.models import OfficialRequest

    qs = OfficialRequest.objects.filter(request_type=OfficialRequest.OT_RESTDAY_HOLIDAY,
                                        status__in=[OfficialRequest.APPROVED, OfficialRequest.RECORDED],
                                        start_date__range=(ctx.start, ctx.end))
    return ctx.scope_employees(qs)


def wf10(ctx):
    from cto.models import CTOClaimLine

    hours = _ot(ctx).aggregate(h=Sum("hours_requested"))["h"] or Decimal(0)
    cto = ctx.scope_employees(CTOClaimLine.objects.filter(work_date__range=(ctx.start, ctx.end),
                                                          state="CREDITED"), field="claim__employee")
    credited = cto.aggregate(h=Sum("credited_hours"))["h"] or Decimal(0)
    return Result(value=hours, count=hours, note=f"{credited:.1f} CTO hours credited for work in the period")


def wf10_records(ctx):
    cols = ["Employee", "Date", "Hours", "Kind"]
    rows = [{"cells": [str(r.employee), r.start_date, r.hours_requested, r.get_request_type_display()],
             "link": reverse("official_requests:request_detail", args=[r.pk])}
            for r in _ot(ctx).select_related("employee").order_by("start_date")]
    return cols, rows


register(
    Measure("WF-01", "Active staff", "workforce", "Employees active on the period end (or today).",
            "Count of employees who are not archived, were hired on or before the day, and are active or separated "
            "after it.", "Employee", point_in_time=True, compute=wf01, records=wf01_records),
    Measure("WF-02", "Staff by status and funding", "workforce", "Active staff split by appointment and COSP funding.",
            "WF-01 split by Permanent, other regular, and COSP by PGP / LGU / PGSS / not set. Value = COSP count.",
            "Employee", point_in_time=True, compute=wf02, records=wf01_records),
    Measure("WF-03", "Clinical share of staff", "workforce", "Share of active staff in sections tagged Clinical.",
            "Staff in Clinical sections / active staff x 100 (staff in two sections count as Clinical if either is).",
            "Employee, Section tag (Settings)", unit="%", point_in_time=True, compute=wf03, records=wf01_records),
    Measure("WF-04", "New hires", "workforce", "Employees whose hire date falls in the period.",
            "Count of employees with date hired from the period start to the period end (or today). "
            "COSP renewals keep their first hire date, so they are not counted again.",
            "Employee", compute=wf04, records=wf04_records),
    Measure("WF-05", "Turnover rate", "workforce", "Separations in the period against the average workforce.",
            "Separations dated in the period / average of active staff the day before the start and on the end x 100.",
            "Employee (separation date and status)", unit="%", better="lower", target_key="target.WF-05",
            compute=wf05, records=wf05_records),
    Measure("WF-06", "Retiring within 12 months", "workforce",
            "Regular staff who reach 65 (compulsory retirement age) within 12 months.",
            "Count of active regular staff whose 65th birthday is on or before the day plus 365 days.",
            "Employee (birth date)", point_in_time=True, compute=wf06, records=wf06_records),
    Measure("WF-07", "Workforce profile", "workforce", "Sex and age make-up of active staff.",
            "Counts of active staff by sex at birth and age bracket; value = active staff.",
            "Employee", point_in_time=True, compute=wf07, records=wf01_records, card=False),
    Measure("WF-08", "Shifts below minimum staffing", "workforce",
            "Scheduled shifts where staff on duty (after approved leave, CTO and official business) fall below the "
            "minimum set for the unit and shift.",
            "Per date, unit and shift in approved or recorded duty schedules: scheduled staff minus those away; "
            "counted when below the minimum in Settings.",
            "Duty schedules, leave, CTO, official requests, minimum staffing (Settings)", problem_level="ACT",
            compute=wf08, records=wf08_records),
    Measure("WF-09", "Units without an approved duty schedule", "workforce",
            "Units that had a schedule recently but have no approved or recorded schedule for the current month.",
            "Sections/units with a schedule in the previous 3 months minus those with an approved or recorded "
            "schedule for the month of the period end.", "Duty schedules", point_in_time=True, problem_level="ACT",
            compute=wf09, records=wf09_records),
    Measure("WF-10", "Overtime hours", "workforce", "Authorized OT, rest-day and holiday work hours approved.",
            "Sum of hours on approved or recorded OT / rest-day / holiday requests dated in the period.",
            "Official requests (OT), CTO claim lines", unit="hours", better="lower", target_key="target.WF-10",
            compute=wf10, records=wf10_records),
    Measure("WF-11", "Vacant positions", "workforce", "Plantilla items without an incumbent.",
            "Count of vacant plantilla items.", "None yet", needs="Recruitment (plantilla list)"),
)
