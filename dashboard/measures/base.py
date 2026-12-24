"""
The one place every dashboard figure is defined (plan section 4, KPI dictionary).

A Measure carries its definition next to its calculation, so the dictionary
on screen, the cards, the record lists and the monthly snapshots all read
the same thing. Each calculation returns a Result; the status word is decided
here, never in a template.

Status words (plan 3.3): On target / Watch / Act now / No data, plus
"No target set" when HR has not entered a target (no target is invented).
  lower is better:  value <= target -> On target; <= target x 1.2 -> Watch; else Act now
  higher is better: value >= target -> On target; >= target x 0.9 -> Watch; else Act now
  problem counts (target 0): 0 -> On target; otherwise the measure's own level.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Q
from django.utils import timezone

ON, WATCH, ACT, NO_DATA, NO_TARGET = "ON", "WATCH", "ACT", "NO_DATA", "NO_TARGET"
STATUS_LABELS = {ON: "On target", WATCH: "Watch", ACT: "Act now", NO_DATA: "No data", NO_TARGET: "No target set"}

DOMAINS = [
    ("workforce", "Workforce and Staffing"),
    ("recruitment", "Recruitment and Onboarding"),
    ("talent", "Performance and Development"),
    ("processing", "Processing Time and SLA"),
    ("attendance", "Attendance and Availability"),
    ("compliance", "Compliance and Governance"),
]
# Not in DOMAINS on purpose: incident figures are confidential, so they never reach the Overview, the Action
# Center, Settings or the saved months, which HR and the AO read (permissions.can_view_safety).
SAFETY = "safety"
DOMAIN_LABELS = {**dict(DOMAINS), SAFETY: "Patient Safety"}


def pct(part, whole):
    """part / whole x 100, one decimal; None when whole is 0 or missing (never 0%)."""
    if not whole:
        return None
    return (Decimal(part) / Decimal(whole) * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


@dataclass
class Result:
    value: object = None  # number or None (= no data)
    count: object = None  # the top number of a rate
    base: object = None  # the bottom number of a rate
    note: str = ""  # shown under the value, e.g. "9 leave, 3 CTO, 2 OB"
    breakdown: list = field(default_factory=list)  # [(label, value)]


@dataclass
class Measure:
    id: str
    name: str
    domain: str
    definition: str
    formula: str
    sources: str
    unit: str = ""  # "%", "days", "hours", "" (count)
    better: str = ""  # "lower" / "higher" / "" (no direction)
    refresh: str = "Live (when the page loads); saved monthly"
    target_key: str = ""  # store key; "" = no target
    problem_level: str = ""  # WATCH / ACT for counts of problems (target 0)
    needs: str = ""  # module this measure waits for ("" = data exists)
    point_in_time: bool = False  # True: as of the period end (or today), not over the period
    compute: object = None  # fn(ctx) -> Result
    records: object = None  # fn(ctx) -> (columns, rows); rows = [{"cells": [...], "link": url}]
    card: bool = True  # shown as a card on its domain page

    def target(self, ctx):
        if self.problem_level:
            return Decimal(0)
        if not self.target_key:
            return None
        from dashboard import store

        return store.get(self.target_key, ctx.as_of)

    def run(self, ctx):
        """(Result, status, target). Cached per context."""
        key = ("measure", self.id)
        if key in ctx.cache:
            return ctx.cache[key]
        if self.needs or self.compute is None:
            out = (Result(note=f"Waits for the {self.needs} module." if self.needs else ""), NO_DATA, None)
        else:
            res = self.compute(ctx)
            target = self.target(ctx)
            out = (res, status_for(self, res.value, target), target)
        ctx.cache[key] = out
        return out


def status_for(measure, value, target):
    if value is None:
        return NO_DATA
    if measure.problem_level:
        return ON if Decimal(value) == 0 else measure.problem_level
    if target is None or not measure.better:
        return NO_TARGET
    v, t = Decimal(value), Decimal(target)
    if measure.better == "lower":
        if v <= t:
            return ON
        return WATCH if v <= t * Decimal("1.2") else ACT
    if v >= t:
        return ON
    return WATCH if v >= t * Decimal("0.9") else ACT


REGISTRY = {}


def register(*measures):
    for m in measures:
        if m.id in REGISTRY:
            raise ValueError(f"Duplicate measure id {m.id}")  # one definition per KPI
        REGISTRY[m.id] = m


def by_domain(domain):
    return [m for m in REGISTRY.values() if m.domain == domain]


# -- context ---------------------------------------------------------------------

class Ctx:
    """The filters of one page view: period, section, staff group."""

    def __init__(self, start, end, label, section=None, group="", today=None, period="month"):
        self.start, self.end, self.label = start, end, label
        self.section, self.group, self.period = section, group or "", period
        self.today = today or timezone.localdate()
        self.as_of = min(self.end, self.today)
        self.cache = {}

    def previous(self):
        """Same-length period just before this one (month -> month, quarter, year)."""
        from calendar import monthrange

        if self.period == "year":
            s, e, lab = date(self.start.year - 1, 1, 1), date(self.start.year - 1, 12, 31), str(self.start.year - 1)
        else:
            months = 3 if self.period == "quarter" else 1
            y, m = self.start.year, self.start.month - months
            while m <= 0:
                m += 12
                y -= 1
            em = m + months - 1
            s, e = date(y, m, 1), date(y, em, monthrange(y, em)[1])
            lab = f"Q{(m - 1) // 3 + 1} {y}" if months == 3 else s.strftime("%B %Y")
        return Ctx(s, e, lab, self.section, self.group, self.today, self.period)

    # scope ---------------------------------------------------------------
    def section_ids(self):
        """None = whole hospital; else the sections in scope."""
        if "section_ids" in self.cache:
            return self.cache["section_ids"]
        ids = None
        if self.section is not None:
            ids = {self.section.pk}
        if self.group:
            from dashboard.models import SectionGroup

            g = set(SectionGroup.objects.filter(group=self.group).values_list("section_id", flat=True))
            ids = g if ids is None else ids & g
        self.cache["section_ids"] = ids
        return ids

    def employees(self, on=None):
        """Staff active on `on` (default: as_of) in scope, as a queryset.
        Active on a day = not archived, hired on or before it (or no hire date),
        and either active now or separated after that day."""
        from employees.models import Employee

        on = on or self.as_of
        qs = Employee.objects.filter(archived_at__isnull=True).filter(
            Q(date_hired__isnull=True) | Q(date_hired__lte=on)).filter(
            Q(is_active=True, separation_date__isnull=True) | Q(separation_date__gt=on))
        ids = self.section_ids()
        if ids is not None:
            qs = qs.filter(sections__in=ids)
        return qs.distinct()

    def employee_ids(self, on=None):
        key = ("emp_ids", on or self.as_of)
        if key not in self.cache:
            self.cache[key] = set(self.employees(on).values_list("pk", flat=True))
        return self.cache[key]

    def scope_employees(self, qs, field="employee"):
        """Limit any queryset with an employee link to the scope (sections only)."""
        ids = self.section_ids()
        if ids is None:
            return qs
        return qs.filter(**{f"{field}__sections__in": ids}).distinct()

    def tracks(self):
        from dashboard import processing

        if "tracks" not in self.cache:
            since = processing.window_start(self.start)
            all_t = processing.all_tracks(since)
            sids = self.section_ids()
            self.cache["tracks"] = [t for t in all_t if processing.in_scope(t, None, sids)]
        return self.cache["tracks"]

    def calendar(self):
        from dashboard import processing

        if "cal" not in self.cache:
            self.cache["cal"] = processing.WorkCalendar(self.start - timedelta(days=400),
                                                        max(self.end, self.today) + timedelta(days=30))
        return self.cache["cal"]


def months_ago(day, n):
    y, m = day.year, day.month - n
    while m <= 0:
        m += 12
        y -= 1
    return y, m
