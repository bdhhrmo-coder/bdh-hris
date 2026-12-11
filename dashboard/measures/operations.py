"""Domains 4 and 5: HR transaction processing and SLA (OP), Attendance,
leave and availability (AT)."""

from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone

from dashboard import processing as P

from .base import Measure, Result, pct, register


def _d(dt):
    return P._local_date(dt)


def _in_period(ctx, dt):
    return dt is not None and ctx.start <= _d(dt) <= ctx.end


def _finished(ctx, types=None):
    return [t for t in ctx.tracks() if _in_period(ctx, t.finished_at) and (types is None or t.type_code in types)]


def _fmt(v):
    if v is None:
        return None
    v = Decimal(v)
    return v.quantize(Decimal("0.1")) if v != v.to_integral() else v.quantize(Decimal("1"))


# SLA state of an open item ------------------------------------------------------

def sla_state(track, cal, today=None):
    """(step, days at step, target or None, 'BREACHED' / 'AT_RISK' / 'WITHIN' / 'PAUSED')."""
    from dashboard import store

    today = today or timezone.localdate()
    seg = P.open_segment(track)
    if seg is None:
        return None
    days = cal.between(_d(seg.start), today)
    if seg.step in P.PAUSED:
        return seg.step, (today - _d(seg.start)).days, None, "PAUSED"
    target = P.sla_days(track.type_code, seg.step, today)
    fallback = target is None
    if fallback:
        target = store.get("attention.step_days", today)
    watch = store.get("attention.watch_days", today) or Decimal(1)
    if target is None:
        return seg.step, days, None, "WITHIN"
    if days > target:
        state = "BREACHED"
    elif days >= target - watch:
        state = "AT_RISK"
    else:
        state = "WITHIN"
    return seg.step, days, (None if fallback else target), state


SLA_WORDS = {"BREACHED": "Past target", "AT_RISK": "Near target", "WITHIN": "Within target", "PAUSED": "Not BDH time"}


# OP-01 ------------------------------------------------------------------------

def op01(ctx):
    filed = [t for t in ctx.tracks() if _in_period(ctx, t.submitted_at)]
    c = Counter(t.outcome or "pending" for t in filed)
    by_type = Counter(P.TYPE_LABELS[t.type_code] for t in filed)
    return Result(value=len(filed), count=len(filed),
                  note=f"{c['pending']} pending, {c['approved']} approved, {c['not approved']} not approved, "
                       f"{c['capitol']} at or from the Capitol, {c['cancelled']} cancelled",
                  breakdown=sorted(by_type.items()))


def op01_records(ctx):
    filed = [t for t in ctx.tracks() if _in_period(ctx, t.submitted_at)]
    return ["Request", "Type", "Filed", "Outcome"], [
        {"cells": [t.label, P.TYPE_LABELS[t.type_code], _d(t.submitted_at), t.outcome or "pending"], "link": t.link}
        for t in sorted(filed, key=lambda t: t.submitted_at)]


# OP-02 ------------------------------------------------------------------------

def open_items(ctx):
    cal = ctx.calendar()
    out = []
    for t in ctx.tracks():
        st = sla_state(t, cal, ctx.today)
        if st and st[3] != "PAUSED":
            out.append((t, st))
    return out


def op02(ctx):
    items = open_items(ctx)
    by_step = Counter(P.STEP_LABELS[s[0]] for _, s in items)
    oldest = max((s[1] for _, s in items), default=None)
    late = sum(1 for _, s in items if s[3] == "BREACHED")
    note = f"oldest {oldest} working days at one step; {late} past target" if items else "none open"
    return Result(value=len(items), count=len(items), note=note,
                  breakdown=[(P.STEP_LABELS[s], by_step.get(P.STEP_LABELS[s], 0)) for s in P.BDH_STEPS])


def op02_records(ctx):
    items = sorted(open_items(ctx), key=lambda x: -x[1][1])
    return ["Request", "Type", "Waiting at", "Working days there", "Age bucket", "SLA (days)", "Status"], [
        {"cells": [t.label, P.TYPE_LABELS[t.type_code], P.STEP_LABELS[s[0]], s[1], P.aging_bucket(s[1]),
                   s[2] if s[2] is not None else "default", SLA_WORDS[s[3]]], "link": t.link,
         "hot": [3, 6] if s[3] == "BREACHED" else []}
        for t, s in items]


def aging_table(ctx):
    """{step: {bucket: count}} for the Processing page."""
    table = {s: {b: 0 for b in P.AGING_BUCKETS} for s in P.BDH_STEPS}
    for _, s in open_items(ctx):
        table[s[0]][P.aging_bucket(s[1])] += 1
    return table


# OP-03 / OP-04 ------------------------------------------------------------------

def _done(ctx):
    return [t for t in _finished(ctx) if t.outcome != "cancelled"]


def op03(ctx):
    cal = ctx.calendar()
    days = defaultdict(list)
    for t in _done(ctx):
        days[t.type_code].append(P.bdh_days(t, cal))
    allv = [d for v in days.values() for d in v]
    if not allv:
        return Result(note="no requests finished in the period")
    br = [(P.TYPE_LABELS[k], f"median {_fmt(P.median(v))}, 90% within {P.percentile(v, 90)} (n={len(v)})")
          for k, v in sorted(days.items())]
    return Result(value=_fmt(P.median(allv)), count=len(allv),
                  note=f"90% finished within {P.percentile(allv, 90)} working days; {len(allv)} requests",
                  breakdown=br)


def op03_records(ctx):
    cal = ctx.calendar()
    rows = []
    for t in sorted(_done(ctx), key=lambda t: t.finished_at):
        sd = P.step_days(t, cal)
        day = _d(t.finished_at)
        steps = []
        for k, v in sd.items():
            tgt = P.sla_days(t.type_code, k, day)
            steps.append({"label": P.STEP_LABELS[k].split(" (")[0], "days": v,
                          "over": tgt is not None and v > tgt})
        if steps and not any(x["over"] for x in steps) and len(steps) > 1:
            slowest = max(steps, key=lambda x: x["days"])
            if slowest["days"] > 0:
                slowest["slowest"] = True
        rows.append({"cells": [t.label, P.TYPE_LABELS[t.type_code], _d(t.submitted_at), day,
                               P.bdh_days(t, cal), P.calendar_days(t),
                               ", ".join(f"{P.STEP_LABELS[k].split(' (')[0]} {v}" for k, v in sd.items()),
                               "yes" if t.returned else ""], "link": t.link, "steps": steps, "steps_col": 6})
    return ["Request", "Type", "Filed", "BDH finished", "Working days (BDH)", "Calendar days", "Per step",
            "Returned"], rows


def step_medians(ctx, types=None):
    cal = ctx.calendar()
    per = defaultdict(list)
    for t in _done(ctx):
        if types and t.type_code not in types:
            continue
        for k, v in P.step_days(t, cal).items():
            per[k].append(v)
    return {k: (_fmt(P.median(v)), P.percentile(v, 90), len(v)) for k, v in per.items()}


def op04(ctx):
    med = step_medians(ctx)
    if not med:
        return Result(note="no requests finished in the period")
    slow = max(med.items(), key=lambda kv: (kv[1][0], kv[1][1]))
    return Result(value=slow[1][0], count=slow[1][2],
                  note=f"slowest step: {P.STEP_LABELS[slow[0]]}",
                  breakdown=[(P.STEP_LABELS[s], f"median {med[s][0]}, 90% within {med[s][1]} (n={med[s][2]})")
                             for s in P.BDH_STEPS if s in med])


# OP-05 ------------------------------------------------------------------------

def _sla_done(ctx):
    cal = ctx.calendar()
    rows = []
    for t in _done(ctx):
        target = P.sla_days(t.type_code, "TOTAL", _d(t.finished_at))
        if target is None:
            continue
        days = P.bdh_days(t, cal)
        rows.append((t, days, target, days <= target))
    return rows


def op05(ctx):
    rows = _sla_done(ctx)
    if not rows:
        return Result(note="Set SLA targets per request type in Settings.")
    ok = sum(1 for r in rows if r[3])
    return Result(value=pct(ok, len(rows)), count=ok, base=len(rows),
                  note=f"{ok} of {len(rows)} finished requests with a target")


def op05_records(ctx):
    return ["Request", "Type", "Working days", "Target", "Within"], [
        {"cells": [t.label, P.TYPE_LABELS[t.type_code], d, tg, "yes" if ok else "no"], "link": t.link}
        for t, d, tg, ok in _sla_done(ctx)]


# OP-06 ------------------------------------------------------------------------

def op06(ctx):
    done = _done(ctx)
    ret = [t for t in done if t.returned]
    by = Counter(P.STEP_LABELS.get(t.returned_at_step, "Unknown step") for t in ret)
    return Result(value=pct(len(ret), len(done)), count=len(ret), base=len(done),
                  note="returned at least once", breakdown=sorted(by.items()))


def op06_records(ctx):
    return ["Request", "Type", "Returned by"], [
        {"cells": [t.label, P.TYPE_LABELS[t.type_code], P.STEP_LABELS.get(t.returned_at_step, "")], "link": t.link}
        for t in _done(ctx) if t.returned]


# OP-07 ------------------------------------------------------------------------

def _capitol(ctx):
    out = []
    for t in ctx.tracks():
        seg = P.open_segment(t)
        if seg and seg.step == P.CAPITOL:
            out.append((t, (ctx.today - _d(seg.start)).days))
    return out


def op07(ctx):
    rows = _capitol(ctx)
    oldest = max((d for _, d in rows), default=None)
    return Result(value=len(rows), count=len(rows),
                  note=(f"oldest {oldest} calendar days; not counted as BDH time" if rows else "none waiting"))


def op07_records(ctx):
    return ["Request", "Calendar days at the Capitol"], [{"cells": [t.label, d], "link": t.link}
                                                         for t, d in sorted(_capitol(ctx), key=lambda x: -x[1])]


# OP-08 ------------------------------------------------------------------------

def op08(ctx):
    cal = ctx.calendar()
    v = [P.bdh_days(t, cal) for t in _finished(ctx, {"SCHEDULE"})]
    if not v:
        return Result(note="no schedule approved in the period")
    return Result(value=_fmt(P.median(v)), count=len(v), note=f"median of {len(v)} schedules approved")


def op08_records(ctx):
    cal = ctx.calendar()
    return ["Schedule", "Submitted", "Approved", "Working days"], [
        {"cells": [t.label, _d(t.submitted_at), _d(t.finished_at), P.bdh_days(t, cal)], "link": t.link}
        for t in _finished(ctx, {"SCHEDULE"})]


# AT-01 ------------------------------------------------------------------------

def away_on(ctx, day):
    """{employee_id: reason} for approved time away on `day` (one reason per person)."""
    from cto.models import CTOUsageApplication
    from leave.models import LeaveApplication
    from official_requests.models import OfficialRequest

    ids = ctx.employee_ids()
    out = {}
    for e in OfficialRequest.objects.filter(
            status__in=[OfficialRequest.APPROVED, OfficialRequest.RECORDED],
            request_type__in=[OfficialRequest.OFFICIAL_BUSINESS, OfficialRequest.OFFICIAL_TIME, OfficialRequest.TRAVEL],
            start_date__lte=day, end_date__gte=day, employee_id__in=ids).values_list("employee_id", flat=True):
        out[e] = "Official business / errand"
    for e in CTOUsageApplication.objects.filter(status=CTOUsageApplication.APPROVED, start_date__lte=day,
                                                end_date__gte=day, employee_id__in=ids).values_list("employee_id",
                                                                                                    flat=True):
        out[e] = "CTO"
    for e in LeaveApplication.objects.filter(LeaveApplication.counted_q(), start_date__lte=day, end_date__gte=day,
                                             employee_id__in=ids).values_list("employee_id", flat=True):
        out[e] = "Leave"
    return out


def at01(ctx):
    away = away_on(ctx, ctx.as_of)
    c = Counter(away.values())
    return Result(value=len(away), count=len(away), note=", ".join(f"{v} {k}" for k, v in sorted(c.items())),
                  breakdown=sorted(c.items()))


def at01_records(ctx):
    from employees.models import Employee

    away = away_on(ctx, ctx.as_of)
    return ["Employee", "Section", "Reason"], [
        {"cells": [str(e), ", ".join(s.name for s in e.sections.all()), away[e.pk]],
         "link": reverse("employees:employee_detail", args=[e.pk])}
        for e in Employee.objects.filter(pk__in=away).prefetch_related("sections").order_by("surname")]


# AT-02 ------------------------------------------------------------------------

def absenteeism(ctx):
    """Scheduled duty days from approved/recorded duty schedules; staff with no
    schedule in the period fall back to days with an attendance record (the
    method used before duty schedules existed)."""
    from attendance.models import AttendanceRecord
    from dashboard.workforce import _excused_days
    from schedules.models import DutySchedule, ScheduleCell

    ids = ctx.employee_ids()
    end = ctx.as_of
    sched = set(ScheduleCell.objects.filter(
        row__schedule__status__in=[DutySchedule.APPROVED, DutySchedule.RECORDED], row__employee_id__in=ids,
        date__range=(ctx.start, end), shift__is_duty=True).values_list("row__employee_id", "date"))
    scheduled_emps = {e for e, _ in sched}
    records = AttendanceRecord.objects.filter(employee_id__in=ids, date__range=(ctx.start, end))
    fallback_days = set(records.exclude(employee_id__in=scheduled_emps).values_list("employee_id", "date"))
    base = sched | fallback_days
    absent_marked = set(records.filter(is_absent=True).values_list("employee_id", "date"))
    absent_rows = {(e, d) for e, d in absent_marked if (e, d) in base}
    absent = absent_rows
    excused = _excused_days(list(ids), ctx.start, end) if absent else set()
    unplanned = sorted(p for p in absent if p not in excused)
    return {"unplanned": unplanned, "base": len(base), "fallback_staff": len({e for e, _ in fallback_days})}


def at02(ctx):
    a = absenteeism(ctx)
    if not a["base"]:
        return Result(note="no duty schedule or attendance records for the period")
    note = f"{len(a['unplanned'])} unplanned absence days of {a['base']} scheduled"
    if a["fallback_staff"]:
        note += f"; {a['fallback_staff']} staff without a schedule counted from attendance records"
    return Result(value=pct(len(a["unplanned"]), a["base"]), count=len(a["unplanned"]), base=a["base"], note=note)


def at02_records(ctx):
    from employees.models import Employee

    rows = absenteeism(ctx)["unplanned"]
    names = {e.pk: e for e in Employee.objects.filter(pk__in={e for e, _ in rows})}
    return ["Employee", "Date"], [{"cells": [str(names[e]), d],
                                   "link": reverse("employees:employee_detail", args=[e])} for e, d in rows]


# AT-03 ------------------------------------------------------------------------

def at03(ctx):
    from dashboard.workforce import UTILIZATION_LEAVE_CODES, _annual_entitlement
    from leave.models import LeaveApplication, LeaveType

    types = list(LeaveType.objects.filter(code__in=UTILIZATION_LEAVE_CODES, is_active=True))
    emps = list(ctx.employees())
    earned = Decimal(0)
    for emp in emps:
        first = max(ctx.start, emp.date_hired) if emp.date_hired else ctx.start
        last = min(ctx.end, emp.separation_date) if emp.separation_date else ctx.end
        if first > last:
            continue
        share = Decimal((last - first).days + 1) / Decimal(365)
        for lt in types:
            if lt.applicable_to in (LeaveType.APPLICABLE_BOTH, emp.employment_status):
                earned += _annual_entitlement(lt) * share
    used = LeaveApplication.objects.filter(LeaveApplication.counted_q(), employee__in=emps, leave_type__in=types,
                                           start_date__range=(ctx.start, ctx.end)).aggregate(
        d=Sum("number_of_days"))["d"] or Decimal(0)
    return Result(value=pct(used, earned), count=used.quantize(Decimal("0.01")),
                  base=earned.quantize(Decimal("0.01")), note=f"{used:.1f} days used of {earned:.1f} earned")


# AT-04 ------------------------------------------------------------------------

def _forced(ctx):
    from leave.forced import shortfall_list

    ids = ctx.employee_ids()
    return [(e, taken) for e, taken in shortfall_list(ctx.as_of.year, ctx.as_of) if e.pk in ids]


def at04(ctx):
    rows = _forced(ctx)
    return Result(value=len(rows), count=len(rows), note=f"for {ctx.as_of.year}")


def at04_records(ctx):
    return ["Employee", "Forced-leave days taken"], [
        {"cells": [str(e), t], "link": reverse("employees:employee_detail", args=[e.pk])} for e, t in _forced(ctx)]


# AT-05 ------------------------------------------------------------------------

def _corrections(ctx):
    from attendance.models import AttendanceCorrectionRequest as R

    return ctx.scope_employees(R.objects.filter(correction_type=R.FORMAL, submitted_at__date__range=(ctx.start, ctx.end)))


def at05(ctx):
    from attendance.models import AttendanceCorrectionLine, AttendanceCorrectionRequest as R

    qs = _corrections(ctx)
    n = qs.count()
    staff = len(ctx.employee_ids())
    lines = AttendanceCorrectionLine.objects.filter(request__in=qs)
    total_lines = lines.count()
    bio = lines.filter(reason_category__in=[R.REASON_OFFLINE, R.REASON_FAILED_ATTEMPT, R.REASON_WRONG_ENTRY]).count()
    value = (Decimal(n) / Decimal(staff) * 100).quantize(Decimal("0.1")) if staff else None
    return Result(value=value, count=n, base=staff,
                  note=f"{n} corrections; {pct(bio, total_lines) or 0}% of lines due to biometric problems")


def at05_records(ctx):
    return ["Request", "Employee", "Filed", "Status"], [
        {"cells": [f"Correction #{r.pk}", str(r.employee), _d(r.submitted_at), r.get_status_display()],
         "link": reverse("attendance:correction_detail", args=[r.pk])}
        for r in _corrections(ctx).select_related("employee")]


# AT-06 ------------------------------------------------------------------------

def expiring_cto(ctx):
    from cto.balances import _remaining_days
    from cto.models import CTOClaimLine
    from dashboard import store

    days = store.get_int("attention.cto_days", ctx.as_of, 30)
    lines = CTOClaimLine.objects.filter(state=CTOClaimLine.CREDITED,
                                        use_deadline__range=(ctx.as_of, ctx.as_of + timedelta(days=days)),
                                        claim__employee_id__in=ctx.employee_ids()).select_related("claim__employee")
    out = []
    for line in lines:
        left = _remaining_days(line)
        if left > 0:
            out.append((line, left))
    return out, days


def at06(ctx):
    rows, days = expiring_cto(ctx)
    total = sum((left for _, left in rows), Decimal(0))
    return Result(value=total, count=total, note=f"days of CTO credit expiring within {days} days, "
                                                 f"{len({l.claim.employee_id for l, _ in rows})} staff")


def at06_records(ctx):
    rows, _ = expiring_cto(ctx)
    return ["Employee", "Use by", "Days left"], [
        {"cells": [str(l.claim.employee), l.use_deadline, left], "link": reverse("cto:claim_detail", args=[l.claim_id])}
        for l, left in sorted(rows, key=lambda x: x[0].use_deadline)]


# AT-07 ------------------------------------------------------------------------

def biometric_freshness(ctx):
    from attendance.models import AttendanceRecord

    latest = AttendanceRecord.objects.filter(source=AttendanceRecord.SOURCE_BIOMETRIC).order_by("-date").values_list(
        "date", flat=True).first()
    return latest


def at07(ctx):
    latest = biometric_freshness(ctx)
    if latest is None:
        return Result(note="no biometric import yet")
    age = (ctx.today - latest).days
    return Result(value=age, count=age, note=f"latest biometric record: {latest:%b %d, %Y}")


register(
    Measure("OP-01", "Requests filed", "processing", "Requests filed in the period and where they ended.",
            "Count of requests (all types; a group request once) submitted in the period, by outcome.",
            "Request records and action logs", compute=op01, records=op01_records),
    Measure("OP-02", "Open requests at BDH", "processing", "Requests waiting now at a BDH step, with their age.",
            "Requests whose last segment is open at Endorsement, Validation, HR, AO or COH; age in working days at "
            "that step.", "Action logs, Holiday table", refresh="Live only (always as of now)",
            compute=op02, records=op02_records),
    Measure("OP-03", "Processing time (median)", "processing",
            "Working days BDH took to finish a request, without time returned to the requester or at the Capitol.",
            "For requests BDH finished in the period: working days at BDH steps; median and 90th percentile.",
            "Action logs, Holiday table", unit="days", compute=op03, records=op03_records),
    Measure("OP-04", "Slowest step (median days)", "processing",
            "The approval step where requests wait longest - the bottleneck.",
            "Median working days per step over requests finished in the period; the largest is shown.",
            "Action logs, Holiday table", unit="days", compute=op04, records=op03_records),
    Measure("OP-05", "Finished within SLA", "processing", "Requests finished within their SLA target.",
            "Requests finished in the period with a TOTAL target whose BDH working days are at or under it / those "
            "requests x 100.", "Action logs, SLA settings", unit="%", better="higher", target_key="target.OP-05",
            compute=op05, records=op05_records),
    Measure("OP-06", "Returned for correction", "processing", "Requests sent back to the requester at least once.",
            "Finished requests with a return / finished requests x 100, by the step that returned it.",
            "Action logs", unit="%", better="lower", target_key="target.OP-06", compute=op06, records=op06_records),
    Measure("OP-07", "Waiting at the Capitol", "processing",
            "Regular leave and Travel Orders recommended by the COH and not yet recorded back.",
            "Requests whose open segment is At the Capitol; age in calendar days. Not BDH time.",
            "Leave and official request action logs", refresh="Live only (always as of now)",
            compute=op07, records=op07_records),
    Measure("OP-08", "Duty schedule approval time", "processing",
            "Working days from first submission of a duty schedule to COH approval.",
            "Median working days at HR, AO and COH for schedules approved in the period.",
            "Duty schedule action log", unit="days", better="lower", target_key="target.OP-08",
            compute=op08, records=op08_records),
    Measure("AT-01", "Away today", "attendance", "Staff on approved leave, CTO or official business today.",
            "People (counted once) with counted leave, approved CTO, or approved Official Business / Errand "
            "covering the day.", "Leave, CTO, official requests", point_in_time=True, compute=at01,
            records=at01_records),
    Measure("AT-02", "Absenteeism rate", "attendance", "Unplanned absences against scheduled duty days.",
            "Unplanned absence days / scheduled duty days x 100. Duty days come from approved or recorded duty "
            "schedules (staff with none: days with an attendance record). Absences covered by leave, CTO or OB are "
            "excluded.", "Attendance records, duty schedules, leave, CTO, official requests", unit="%",
            better="lower", target_key="target.AT-02", compute=at02, records=at02_records),
    Measure("AT-03", "Leave utilization", "attendance", "Leave days used against leave days earned.",
            "VL, SL, COSP Leave and Wellness days used / days earned in the period (pro-rated) x 100.",
            "Leave applications, leave types", unit="%", better="higher", target_key="target.AT-03",
            compute=at03, records=None),
    Measure("AT-04", "Forced-leave shortfall", "attendance",
            "Regular staff with 10+ VL days who have taken fewer than 5 forced-leave days this year.",
            "Existing rule in leave/forced.py, limited to the scope.", "Leave records", point_in_time=True,
            problem_level="WATCH", compute=at04, records=at04_records),
    Measure("AT-05", "Attendance corrections per 100 staff", "attendance",
            "Formal attendance corrections filed, per 100 active staff.",
            "Corrections filed in the period / active staff x 100; share of lines due to biometric problems.",
            "Attendance corrections", better="lower", target_key="target.AT-05", compute=at05, records=at05_records),
    Measure("AT-06", "CTO credit expiring", "attendance", "CTO days that will lapse soon if not used.",
            "Unused days on credited CTO lines whose use deadline falls within the threshold (default 30 days).",
            "CTO claim lines", unit="days", point_in_time=True, problem_level="WATCH", compute=at06,
            records=at06_records),
    Measure("AT-07", "Days since the latest biometric record", "attendance",
            "How current the imported attendance data is.",
            "Today minus the date of the newest biometric attendance record.", "Attendance records",
            unit="days", better="lower", target_key="attention.biometric_days", point_in_time=True,
            compute=at07, records=None),
)
