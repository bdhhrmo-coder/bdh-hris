"""
Management Action Center rules (plan 3.5).

Each rule looks at today's records and returns the problems it sees. sync()
turns them into ActionItem rows: one item per cause (rule + record), so a
refresh never duplicates an item. When a cause is gone the item is marked
"Resolved" automatically, with a note. People then assign an owner, set a due
date, add notes and close items (views); approvals still happen in each
module's own queue.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from . import processing as P
from . import store
from .models import ActionItem, ActionNote

DOMAIN_OF_RULE = {}


@dataclass
class Problem:
    key: str
    rule: str
    domain: str
    severity: str
    title: str
    detail: str = ""
    link: str = ""
    section_id: int = None
    age_days: int = None
    over_by: int = None


def _section_of(employee_id):
    """An employee's first section (by id), so staff items show a section and follow the section filter."""
    from employees.models import Employee

    ids = list(Employee.objects.get(pk=employee_id).sections.values_list("pk", flat=True)) if employee_id else []
    return _first(ids)


def _first(ids):
    return min(ids) if ids else None


def _sla(ctx):
    from .measures.operations import open_items

    out = []
    for t, (step, days, target, state) in open_items(ctx):
        label = P.STEP_LABELS[step]
        if state in ("BREACHED", "AT_RISK"):
            sev = ActionItem.ACT if state == "BREACHED" else ActionItem.WATCH
            word = "past" if state == "BREACHED" else "near"
            tgt = f"target {target}" if target is not None else "default limit"
            limit = target if target is not None else store.get("attention.step_days", ctx.today)
            over = int(days - limit) if limit is not None else None
            out.append(Problem(f"sla:{t.type_code}:{t.pk}:{step}", "sla", "processing", sev,
                               f"{t.label} at {label} for {days} working days ({word} {tgt})",
                               P.TYPE_LABELS[t.type_code], t.link, _first(t.section_ids), int(days), over))
        elif step == P.COH:
            out.append(Problem(f"coh:{t.type_code}:{t.pk}", "coh_decision", "governance", ActionItem.WATCH,
                               f"{t.label} waiting for the COH's decision ({days} working days)",
                               P.TYPE_LABELS[t.type_code], t.link, _first(t.section_ids), int(days)))
    return out


def _schedules(ctx):
    from .measures.workforce import late_schedules

    out = []
    y, m = ctx.as_of.year, ctx.as_of.month
    from orgstructure.models import Section, Unit

    secs = {s.pk: s.name for s in Section.objects.all()}
    units = {u.pk: u.name for u in Unit.objects.all()}
    for sec, unit in late_schedules(ctx):
        where = units.get(unit) or secs.get(sec, "")
        out.append(Problem(f"schedule:{y}-{m}:{sec}:{unit}", "late_schedule", "workforce", ActionItem.ACT,
                           f"{where}: no approved duty schedule for {ctx.as_of:%B %Y}", "",
                           reverse("schedules:list"), sec))
    return out


def _has_url(name):
    from django.urls import NoReverseMatch

    try:
        reverse(name)
        return True
    except NoReverseMatch:
        return False


def _coverage(ctx):
    from .measures.workforce import coverage_gaps
    from orgstructure.models import Section, Unit
    from schedules.models import ShiftCode

    gaps = coverage_gaps(ctx, ctx.today, ctx.today + timedelta(days=14)) or []
    secs = {s.pk: s.name for s in Section.objects.all()}
    units = {u.pk: u.name for u in Unit.objects.all()}
    shifts = {s.pk: s.code for s in ShiftCode.objects.all()}
    return [Problem(f"coverage:{d}:{s}:{u}:{sh}", "coverage", "workforce", ActionItem.ACT,
                    f"{units.get(u) or secs.get(s, '')} {shifts.get(sh, '')} shift on {d:%b %d}: {on} on duty, "
                    f"minimum {mn}", f"{n} scheduled, {off} away", "", s)
            for d, s, u, sh, n, off, on, mn in gaps]


def _contracts(ctx):
    from .measures.people import contracts_ending

    return [Problem(f"contract:{c.pk}", "contract", "recruitment", ActionItem.WATCH,
                    f"{c.employee}: COSP contract ends {c.end_date:%b %d, %Y}, no next period entered", "",
                    reverse("employees:employee_detail", args=[c.employee_id]), _section_of(c.employee_id))
            for c in contracts_ending(ctx)]


def _performance(ctx):
    from .measures.people import _overdue_raters, pm05_qs

    out = []
    by_period = Counter(_overdue_raters(ctx).values_list("period_id", flat=True))
    for pid, n in by_period.items():
        out.append(Problem(f"raters:{pid}", "overdue_raters", "talent", ActionItem.WATCH,
                           f"{n} rater form(s) overdue for an evaluation", "",
                           reverse("performance:period", args=[pid]), None))
    for k in pm05_qs(ctx).select_related("goal__plan__period__employee"):
        out.append(Problem(f"checkin:{k.pk}", "missed_checkin", "talent", ActionItem.WATCH,
                           f"{k.goal.plan.period.employee}: development check-in of {k.planned_on:%b %d} missed",
                           "", reverse("performance:plan", args=[k.goal.plan_id]), None))
    return out


def _attendance(ctx):
    from .measures.operations import _forced, absenteeism, biometric_freshness, expiring_cto
    from employees.models import Employee

    out = []
    lines, days = expiring_cto(ctx)
    for line, left in lines:
        out.append(Problem(f"cto:{line.pk}", "cto_expiring", "attendance", ActionItem.WATCH,
                           f"{line.claim.employee}: {left} CTO day(s) to use by {line.use_deadline:%b %d, %Y}", "",
                           reverse("cto:claim_detail", args=[line.claim_id]),
                           _section_of(line.claim.employee_id)))
    if ctx.as_of.month >= store.get_int("attention.forced_leave_month", ctx.as_of, 10):
        for e, taken in _forced(ctx):
            out.append(Problem(f"forced:{ctx.as_of.year}:{e.pk}", "forced_leave", "attendance", ActionItem.WATCH,
                               f"{e}: {taken} of 5 forced-leave days taken in {ctx.as_of.year}", "",
                               reverse("employees:employee_detail", args=[e.pk]), _section_of(e.pk)))
    latest = biometric_freshness(ctx)
    limit = store.get_int("attention.biometric_days", ctx.as_of, 7)
    if latest is not None and (ctx.today - latest).days > limit:
        out.append(Problem(f"biometric:{latest}", "biometric_stale", "attendance", ActionItem.WATCH,
                           f"No biometric records after {latest:%b %d, %Y} ({(ctx.today - latest).days} days)", "",
                           reverse("attendance:biometric_import"),
                           None))
    month_start = date(ctx.as_of.year, ctx.as_of.month, 1)
    if month_start != ctx.start:
        from .measures.base import Ctx

        mctx = Ctx(month_start, ctx.as_of, "", ctx.section, ctx.group, ctx.today)
    else:
        mctx = ctx
    per = Counter(e for e, _ in absenteeism(mctx)["unplanned"])
    names = {e.pk: e for e in Employee.objects.filter(pk__in=[e for e, n in per.items() if n >= 3])}
    for e, n in per.items():
        if n >= 3:
            out.append(Problem(f"absence:{month_start:%Y-%m}:{e}", "absence", "attendance", ActionItem.WATCH,
                               f"{names[e]}: {n} unplanned absences in {month_start:%B %Y}", "",
                               reverse("employees:employee_detail", args=[e]), _section_of(e)))
    return out


def _compliance(ctx):
    from .measures.people import missing_uploads

    return [Problem(f"upload:{t.type_code}:{t.pk}", "missing_upload", "compliance", ActionItem.WATCH,
                    f"{t.label}: missing {', '.join(m)}", "", t.link, _first(t.section_ids))
            for t, m in missing_uploads(ctx)]


RULES = [_sla, _schedules, _coverage, _contracts, _performance, _attendance, _compliance]
RULE_LABELS = {"sla": "Request past or near its SLA", "coh_decision": "Pending COH decision",
               "late_schedule": "Duty schedule not approved", "coverage": "Shift below minimum staffing",
               "contract": "COSP contract ending", "overdue_raters": "Overdue rater forms",
               "missed_checkin": "Missed development check-in", "cto_expiring": "CTO credit expiring",
               "forced_leave": "Forced-leave shortfall", "biometric_stale": "Biometric data not current",
               "absence": "Repeated unplanned absence", "missing_upload": "Missing required upload"}


def problems(ctx):
    out = []
    for rule in RULES:
        out.extend(rule(ctx))
    return out


@transaction.atomic
def sync(ctx, now=None):
    """Open or refresh items for today's problems; resolve the ones whose cause is gone.
    Always run on the whole hospital, so a section filter never resolves another section's items."""
    now = now or timezone.now()
    found = {p.key: p for p in problems(ctx)}
    existing = {i.key: i for i in ActionItem.objects.filter(key__in=list(found))}
    for key, p in found.items():
        item = existing.get(key)
        if item is None:
            item = ActionItem.objects.create(key=key, rule=p.rule, domain=p.domain, severity=p.severity,
                                             title=p.title[:200], detail=p.detail[:255], link=p.link,
                                             section_id=p.section_id, age_days=p.age_days, over_by=p.over_by,
                                             first_seen=now, last_seen=now)
            ActionNote.objects.create(item=item, note="Opened automatically.", change="Opened")
            continue
        changed = []
        if item.status == ActionItem.RESOLVED and item.cause_gone_at:
            item.status = ActionItem.ASSIGNED if item.owner_id else ActionItem.OPEN
            item.cause_gone_at = None
            changed.append("Reopened automatically: the cause came back")
        if item.severity != p.severity:
            changed.append(f"Severity: {dict(ActionItem.SEVERITIES)[p.severity]}")
        item.severity, item.title, item.detail, item.link, item.last_seen = (
            p.severity, p.title[:200], p.detail[:255], p.link, now)
        item.section_id, item.age_days, item.over_by = p.section_id, p.age_days, p.over_by
        item.save()
        for c in changed:
            ActionNote.objects.create(item=item, note=c, change=c)
    gone = ActionItem.objects.filter(status__in=ActionItem.LIVE).exclude(key__in=list(found))
    for item in gone:
        item.status, item.cause_gone_at = ActionItem.RESOLVED, now
        item.save(update_fields=["status", "cause_gone_at"])
        ActionNote.objects.create(item=item, note="Resolved automatically: the cause is no longer present.",
                                  change="Status: Resolved")
    return len(found)
