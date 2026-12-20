"""Job Order report (plan section 10; owner decisions 2026-12-09, fix-r4 work order item 1).

One set of figures (`build`) feeds the screen, the PDF and the Excel file, so their totals always agree.
Period: a month, a quarter or a year (decision 3 = B). Scope by role (access.report_scope), then narrowed
to the job orders the viewer may open (access.can_view), so a report never shows a job order its reader
could not open. No requester names, no technician names, no ranking of technicians.

Layout: the HRMS letterhead (printouts.sheet.FormBuilder) on A4, a summary strip with the count beside
every rate ("9 of 11 (82%)"), tables with totals, three bar charts (decision 2 = A), plain notes and blank
"Prepared by" / "Noted by" lines (decision 1 = A). PDF through LibreOffice (leave.pdf_convert); Excel =
the same Report sheet plus a "Job orders" data sheet with a frozen header and filters. Screen charts are
inline SVG (dashboard.charts helpers). Nothing new is installed or loaded from the internet.
"""

from collections import Counter
from datetime import date
from io import BytesIO

from django.http import HttpResponse
from django.utils import timezone
from django.utils.html import escape
from openpyxl.chart import BarChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.pagebreak import Break

from accounts import branding
from printouts.sheet import FONT, FormBuilder, box_outline, merge_set

from . import access, clocks, pm
from .models import JobOrder as J, PriorityTarget, ServiceType

MONTH, QUARTER, YEAR = "month", "quarter", "year"
KINDS = ((MONTH, "Month"), (QUARTER, "Quarter"), (YEAR, "Year"))
A4 = 9  # openpyxl paper size code
WORDS = {"met": "On time", "late": "Late", "running": "Running", "overdue": "Overdue", "paused": "On hold",
         "suspended": "Suspended"}
THIN = Side(style="thin", color="999999")
BOX = Border(top=THIN, bottom=THIN, left=THIN, right=THIN)
HEAD_FILL = PatternFill("solid", fgColor="DDDDDD")
STRIP_FILL = PatternFill("solid", fgColor="F2F2F2")
COLS = [23, 11, 11, 12, 12, 11, 10]  # A..G, A4 portrait: about 500 pt, the full text width at 100% (fix-r5 item 6)
NAVY = "173D72"
NOTES = (
    "Working day = Monday to Friday, minus the holidays on the Holidays list.",
    "ARTA on time = the AO approved, returned or disapproved the job order within 3 working days of the office "
    "head's note. This is BDH's own service standard for internal job orders; this report does not certify "
    "compliance with any law.",
    "Response on time = a technician was assigned within the priority's response time, counted from approval.",
    "Completion target = the shorter of the priority target and the service-type target. Time on hold is "
    "excluded from the on-time rates.",
    "A rate counts only job orders whose clock has stopped: \"18 of 20\" means 18 on time out of 20 decided.",
    "Preventive maintenance counts only scheduled dates already reached; on time = done on or before the "
    "scheduled date.",
    "Technicians are not ranked or compared. No requester names are shown.",
    "Every table's total equals the number of job orders filed in the period.",
)


# -- period --------------------------------------------------------------------------------------------------

def period(kind, year, n):
    """(start, end exclusive, title line, period words)."""
    if kind == YEAR:
        start, end = date(year, 1, 1), date(year + 1, 1, 1)
        return start, end, f"Annual report, {year}", f"January 1 to December 31, {year}"
    if kind == QUARTER:
        m = 3 * (n - 1) + 1
        start = date(year, m, 1)
        end = date(year + (m == 10), (m + 3 - 1) % 12 + 1, 1)
        last = date.fromordinal(end.toordinal() - 1)
        return (start, end, f"Quarterly report, Q{n} {year} ({start:%B} to {last:%B})",
                f"{start:%B} 1 to {last:%B} {last.day}, {year}")
    start = date(year, n, 1)
    end = date(year + (n == 12), n % 12 + 1, 1)
    last = date.fromordinal(end.toordinal() - 1)
    return start, end, f"Monthly report, {start:%B %Y}", f"{start:%B} 1 to {last.day}, {year}"


# -- figures -------------------------------------------------------------------------------------------------

def _scoped(qs, scope):
    from django.db.models import Q

    if scope == "all":
        return qs
    q = Q(pk__in=[])
    if scope.get("all_offices"):  # HR Administrator: never a sensitive IT service
        q |= Q(service_type__sensitive=False)
    if scope.get("offices"):
        q |= Q(service_type__receiving_office__in=scope["offices"])
    if scope.get("section_ids"):
        q |= Q(section_id__in=scope["section_ids"])
    return qs.filter(q)


def scope_words(scope):
    from orgstructure.models import Section

    if scope == "all":
        return "All offices"
    if scope.get("all_offices"):
        return "All offices"
    parts = []
    for off in scope.get("offices", []):
        parts.append("GSU job orders" if off == ServiceType.GSU else "ICTU (IT) job orders")
    if scope.get("section_ids"):
        names = [str(s) for s in Section.objects.filter(pk__in=scope["section_ids"]).order_by("name")]
        parts.append("Job orders of " + ", ".join(names))
    return "; ".join(parts)


def _rate(states):
    met, late = states.count("met"), states.count("late")
    n = met + late
    pct = round(100 * met / n) if n else None
    return {"met": met, "n": n, "pct": pct, "text": f"{met} of {n} ({pct}%)" if n else "None decided yet"}


def readable(hours):
    if hours is None:
        return "-"
    mins = int(round(hours * 60))
    if mins < 60:
        return f"{mins} min"
    if mins < 24 * 60:
        h, m = divmod(mins, 60)
        return f"{h} h {m} min" if m else f"{h} h"
    d, rest = divmod(mins, 24 * 60)
    days = f"{d} day{'s' if d > 1 else ''}"
    return f"{days} {rest // 60} h" if rest // 60 else days


def _days_since(when, today):
    return (today - timezone.localtime(when).date()).days if when else ""


def build(kind, year, n, scope, viewer=None):
    start, end, title, words = period(kind, year, n)
    base = _scoped(J.objects.select_related("service_type", "section", "unit", "pm_line"), scope)
    jobs = list(base)
    if scope != "all":  # narrowing only: never a job order the reader may not open
        everyone = scope.get("all_offices")  # HR Administrator: all but the sensitive IT services
        jobs = [j for j in jobs if (everyone and not j.service_type.sensitive) or access.can_view(viewer, j)]
    now = timezone.now()
    today = timezone.localdate()
    filed = [j for j in jobs if not j.is_pm and start <= timezone.localtime(j.filed_at).date() < end]
    filed.sort(key=lambda j: j.filed_at)
    pm_jobs = [j for j in jobs if j.is_pm and start <= j.pm_scheduled_date < end]
    pm_due = [j for j in pm_jobs if j.pm_scheduled_date <= today]
    open_all = [j for j in jobs if j.status in J.WORK_STATUSES + (J.FILED, J.ENDORSED, J.RETURNED)]
    status = Counter()
    for j in filed:
        if j.status == J.CLOSED:
            status["closed"] += 1
        elif j.status == J.DONE:
            status["done"] += 1
        elif j.status in (J.REJECTED, J.CANCELLED):
            status["stopped"] += 1
        else:
            status["open"] += 1
    endorse = [(j.endorsed_at - j.filed_at).total_seconds() / 3600 for j in filed if j.endorsed_at]
    pmc = pm.compliance(pm_due)
    pmc["text"] = (f"{pmc['on_time']} of {pmc['due']} ({round(pmc['pct'])}%)" if pmc["due"]
                   else "No preventive maintenance scheduled")
    total = len(filed)
    by_type = [(lbl, sum(1 for j in filed if j.service_type.category == code))
               for code, lbl in ServiceType.CATEGORY_CHOICES]
    rates = [("ARTA (AO decision)", _rate([clocks.arta_state(j) for j in filed if not j.emergency_path])),
             ("Response (assigned)", _rate([clocks.response_state(j) for j in filed])),
             ("Completion (work done)", _rate([clocks.completion_state(j) for j in filed])),
             ("Preventive maintenance", {"met": pmc["on_time"], "n": pmc["due"],
                                         "pct": round(pmc["pct"]) if pmc["pct"] is not None else None,
                                         "text": pmc["text"]})]
    overdue = sorted([j for j in open_all if clocks.is_overdue(j, now)], key=lambda j: j.filed_at)
    return {
        "kind": kind, "year": year, "n": n, "start": start, "end": end, "title": title, "words": words,
        "scope_text": scope_words(scope), "generated": timezone.localtime(now), "filed": filed,
        "total": total, "status": status, "pm": pmc, "pm_jobs": pm_jobs, "rates": rates,
        "by_office": [(o, c, f"{round(100 * c / total)}%") for o, c in
                      Counter(str(j.office) for j in filed).most_common()],
        "by_type": [(t, c) for t, c in by_type if c],
        "by_service": Counter(f"{j.service_type.get_category_display()} - {j.service_type.name}"
                              for j in filed).most_common(),
        "by_priority": [(lbl, sum(1 for j in filed if j.priority == code and not j.reclassified))
                        for code, lbl in PriorityTarget.PRIORITY_CHOICES]
        + [("Emergency, reclassified", sum(1 for j in filed if j.reclassified))],
        "endorse_avg": readable(sum(endorse) / len(endorse)) if endorse else "-", "endorse_n": len(endorse),
        "overdue": [(j.reference, str(j.office), j.service_type.name, j.get_status_display(),
                     _days_since(j.filed_at, today)) for j in overdue],
        "on_hold": [(j.reference, str(j.office), j.hold_reason, j.requisition_no or "-",
                     _days_since(j.on_hold_since, today)) for j in open_all if j.status == J.ON_HOLD],
        "not_confirmed": [(j.reference, str(j.office), j.service_type.name,
                           f"{timezone.localtime(j.done_at):%b %d, %Y}", _days_since(j.done_at, today))
                          for j in jobs if j.status == J.DONE],
    }


# -- screen charts (inline SVG) ----------------------------------------------------------------------------

def svg_bars(rows, title, pct=False):
    """Horizontal bars with the value written at the end of each bar; readable in black and white."""
    from dashboard.charts import _empty, _fmt, _nice_max, _svg

    if not rows:
        return _empty(640, 90, title, "No data in this period.", "chart-bars-h")
    width, left, right_pad, top, row_h = 640, 200, 70, 34, 28
    plot_w = width - left - right_pad
    height = top + row_h * len(rows) + 30
    vmax = 100 if pct else _nice_max(max(v for _, v in rows) * 1.1)
    scale = plot_w / vmax
    out = []
    for i, (label, v) in enumerate(rows):
        y = top + i * row_h
        w = v * scale
        text = f"{_fmt(v)}%" if pct else _fmt(v)
        out.append(
            f'<text class="chart-label" x="{left - 8}" y="{y + 18}" text-anchor="end">{escape(label)}</text>'
            f'<rect class="bar bar-h" style="--i:{i}" x="{left}" y="{y + 6}" width="{w:.1f}" height="{row_h - 12}" '
            f'fill="#{NAVY}"><title>{escape(label)}: {text}</title></rect>'
            f'<text class="chart-value" x="{left + w + 6:.1f}" y="{y + 18}">{text}</text>')
    base = top + row_h * len(rows) + 4
    out.append(f'<line class="chart-baseline" x1="{left}" y1="{top}" x2="{left}" y2="{base}"/>')
    return _svg(width, height, title, "".join(out), "chart-bars-h")


def screen_charts(d):
    return [
        svg_bars([(lbl, r["pct"]) for lbl, r in d["rates"] if r["n"]], "Are we meeting the time targets? "
                 "(% on time)", pct=True),
        svg_bars([(o, c) for o, c, _ in d["by_office"]], "Where does the work come from?"),
        svg_bars(d["by_type"], "What kind of work is it?"),
    ]


# -- workbook (PDF and Excel) --------------------------------------------------------------------------------

def _row(ws, r, values, spans, *, bold=False, fill=None, size=9):
    for text, (c1, c2) in zip(values, spans):
        rng = f"{c1}{r}:{c2}{r}"
        value = "" if text is None else text
        if c1 != c2:
            merge_set(ws, rng, value, bold=bold, size=size, border=BOX)
        else:
            ws[f"{c1}{r}"] = value
        for c in ws[rng][0]:
            c.border = BOX
            c.font = Font(bold=bold, size=size, name=FONT)
            if fill is not None:
                c.fill = fill
            c.alignment = Alignment(horizontal="left" if c1 == "A" else "center", vertical="center",
                                    wrap_text=True)


def _table(f, headers, rows, spans, *, total=None, keep=True):
    """A table; its header row (and the heading just above it, see _keep) never ends a page alone."""
    start = getattr(f, "sub_start", None) or f.row
    f.sub_start = None
    f.last_table_start = start
    _row(f.ws, f.row, headers, spans, bold=True, fill=HEAD_FILL, size=9)
    f.row += 1
    for values in rows:
        _row(f.ws, f.row, values, spans)
        f.row += 1
    if total is not None:
        _row(f.ws, f.row, total, spans, bold=True)
        f.row += 1
    if keep:
        _keep(f, start)


# -- page layout (fix-r5 item 6) -----------------------------------------------------------------------------
# No forced page breaks. Each block (a heading with its table, a table with its chart) is kept on one page:
# a break goes in only before a block that would not fit in what is left of the page. Row heights are set
# here (worked out from the text and the column widths), so the layout is the same on every computer.

PAGE_PT = 742  # A4 (842 pt) minus the top and bottom margins (43 + 54 pt), with 3 pt to spare
MARGINS = {"left": 0.63, "right": 0.63, "top": 0.6, "bottom": 0.75, "header": 0.3, "footer": 0.3}  # inches
CHART_ROW_PT = 14.25  # about 0.5 cm (19 screen pixels); chart rows get this height so a chart covers exactly the rows counted for it
CHART_W_CM = 17.6  # the full text width


def _page_setup(f, footer_title):
    """Margins about 16 mm and a footer on every page: the report title, the printed time and "Page X of Y"."""
    ws = f.ws
    ws.sheet_properties.pageSetUpPr.fitToPage = False  # printed at 100%, so the page breaks worked out here hold
    ws.page_setup.scale = 100
    for side, inches in MARGINS.items():
        setattr(ws.page_margins, side, inches)
    ws.oddFooter.left.text = f"{branding.short()}  |  {footer_title}"
    ws.oddFooter.center.text = f"printed {timezone.localtime():%b %d, %Y %I:%M %p}"
    ws.oddFooter.right.text = "Page &P of &N"
    for part in (ws.oddFooter.left, ws.oddFooter.center, ws.oddFooter.right):
        part.size, part.font = 8, "Arial,Regular"
    f.blocks = []


def _keep(f, start):
    """Keep rows start .. f.row - 1 together on one page (if they fit on a page at all)."""
    if f.row > start:
        f.blocks.append((start, f.row - 1))


def _note(f, text, *, size=8.5, italic=True):
    f.note(text, size=size, italic=italic)


def _sub(f, text):
    """A small heading over a table; kept with the table below it."""
    prev = getattr(f, "sub_start", None)
    f.note(text, size=10, italic=False)
    f.ws[f"A{f.row - 1}"].font = Font(bold=True, size=10, name=FONT)
    f.sub_start = prev if prev == f.row - 2 else f.row - 1  # a section heading just above stays with it


def _section(f, text):
    f.section(text)
    f.sub_start = f.row - 1


def _strip(f, items, spans):
    """The summary as a compact strip of boxes: a small label over a large figure."""
    ws, r = f.ws, f.row
    start = getattr(f, "sub_start", None) or r
    for (label, value), (c1, c2) in zip(items, spans):
        merge_set(ws, f"{c1}{r}:{c2}{r}", label, size=8.5, align="center", color="444444")
        text = "" if value is None else str(value)
        merge_set(ws, f"{c1}{r + 1}:{c2}{r + 1}", text, bold=True, size=13 if len(text) <= 9 else 10,
                  align="center")
        box_outline(ws, r, r + 1, c1, c2, color="777777")
        for c in ws[f"{c1}{r}:{c2}{r}"][0]:
            c.fill = STRIP_FILL
    f.row = r + 2
    f.blocks.append((start, f.row - 1))
    f.sub_start = None


def _text_width(ws):
    widths = {col: ws.column_dimensions[col].width or 8.43 for col in "ABCDEFG"}
    span = {}
    for mr in ws.merged_cells.ranges:
        if mr.min_row == mr.max_row:
            span[(mr.min_row, mr.min_col)] = sum(widths[get_column_letter(c)]
                                                 for c in range(mr.min_col, mr.max_col + 1) if c <= 7)
    return widths, span


def _lines(text, width, size):
    per_line = max(4, int(12.0 * width / size))  # Arial: about 12 characters per width unit at 1 pt
    n = 0
    for part in str(text).split("\n"):
        words, line = part.split(" "), 0
        n += 1
        for w in words:
            add = len(w) + (1 if line else 0)
            if line and line + add > per_line:
                n, line = n + 1, len(w)
            else:
                line += add
    return n


def _set_heights(ws, last):
    """Give every row an explicit height worked out from its text, font size and width."""
    widths, span = _text_width(ws)
    heights = {}
    for r in range(1, last + 1):
        dim = ws.row_dimensions[r]
        if dim.height:
            heights[r] = dim.height = round(dim.height / 0.75 + 0.49) * 0.75
            continue
        need = 0
        for c in ws[r][:7]:
            if c.value in (None, ""):
                continue
            size = (c.font.sz if c.font and c.font.sz else 11)
            width = span.get((r, c.column), widths[get_column_letter(c.column)])
            lines = _lines(c.value, width, size) if (c.alignment and c.alignment.wrap_text) else 1
            need = max(need, lines * size * 1.2 + 3)
        h = max(need, 11.0) if need else 7.5  # an empty row is a small gap
        heights[r] = dim.height = round(h / 0.75 + 0.49) * 0.75  # whole screen pixels, as LibreOffice stores them
    return heights


def _paginate(f):
    """Insert a page break only before a block that would not fit on the rest of the page."""
    ws, last = f.ws, f.row - 1
    heights = _set_heights(ws, last)
    starts = {}
    for a, b in f.blocks:
        starts[a] = max(starts.get(a, a), b)
    used, breaks = 0.0, []
    for r in range(1, last + 1):
        if r in starts and used > 0:
            block = sum(heights[x] for x in range(r, starts[r] + 1))
            if block > PAGE_PT:  # too long for one page: keep the heading with the first rows at least
                block = sum(heights[x] for x in range(r, min(starts[r], r + 5) + 1))
            if used + block > PAGE_PT:
                breaks.append(r - 1)
                used = 0.0
        if used + heights[r] > PAGE_PT:  # a long table runs on to the next page by itself
            used = 0.0
        used += heights[r]
    for r in breaks:
        ws.row_breaks.append(Break(id=r))
    f.page_breaks = breaks
    return breaks


def _chart(f, title, label_col, value_col, first, last, *, pct=False, top=None, start=None):
    """A native horizontal bar chart under the table it reads (rows first..last), at full text width.
    Navy bars with the value printed on each bar, so it reads in black and white."""
    ws = f.ws
    n = last - first + 1
    if n < 2:  # one bar says no more than the table above it
        return
    h_cm = 0.7 * n + 1.7
    rows_used = int(h_cm / 0.5) + 1
    ch = BarChart()
    ch.type = "bar"
    ch.style = 10
    ch.title = title
    ch.legend = None
    ch.roundedCorners = False
    ch.y_axis.majorGridlines = None
    ch.y_axis.delete = False
    ch.x_axis.delete = False
    ch.x_axis.scaling.orientation = "maxMin"  # bars in the same order as the table above
    ch.x_axis.tickLblSkip = 1  # a name beside every bar
    if pct:
        ch.y_axis.scaling.min, ch.y_axis.scaling.max = 0, 100
    elif top is not None and top <= 10:
        ch.y_axis.majorUnit = 1  # whole numbers only
    ch.add_data(Reference(ws, min_col=value_col, min_row=first, max_row=last), titles_from_data=False)
    ch.set_categories(Reference(ws, min_col=label_col, min_row=first, max_row=last))
    s = ch.series[0]
    s.graphicalProperties.solidFill = NAVY
    s.graphicalProperties.line.solidFill = "000000"
    ch.gapWidth = 60
    ch.dataLabels = DataLabelList()
    ch.dataLabels.showVal = True
    ch.dataLabels.position = "outEnd"
    ch.dataLabels.showCatName = ch.dataLabels.showSerName = ch.dataLabels.showLegendKey = False
    ch.width, ch.height = CHART_W_CM, h_cm
    anchor = f.row + 1
    ws.add_chart(ch, f"A{anchor}")
    for r in range(anchor, anchor + rows_used + 1):
        ws.row_dimensions[r].height = CHART_ROW_PT
    f.row = anchor + rows_used + 1
    f.blocks.append((start if start is not None else anchor, f.row - 1))  # the chart is never cut; it may
    # start a new page below its table, so a page is not left half empty


STRIP = [("A", "A"), ("B", "B"), ("C", "C"), ("D", "D"), ("E", "F"), ("G", "G")]
FOUR = [("A", "A"), ("B", "C"), ("D", "E"), ("F", "G")]
FIVE = [("A", "A"), ("B", "C"), ("D", "E"), ("F", "F"), ("G", "G")]


def report_sheet(d):
    f = FormBuilder("JOB ORDER REPORT", "", subtitle=d["title"], paper=A4, column_widths=COLS)
    ws = f.ws
    ws.title = "Report"
    _page_setup(f, f"Job Order Report, {d['title']}")
    for label, value in (("Reporting period:", f"{d['words']} (job orders filed in the period)"),
                         ("Scope:", d["scope_text"]),
                         ("Generated:", f"{d['generated']:%B %d, %Y, %I:%M %p}"),
                         ("Source:", branding.full())):
        f.field(label, value)
    f.gap()

    _section(f, "1.  SUMMARY")
    if not d["total"] and not d["pm_jobs"]:
        _note(f, "No job orders in this period.", size=11, italic=False)
    st = d["status"]
    _strip(f, [("Filed", d["total"]), ("Closed", st["closed"]), ("Done, not confirmed", st["done"]),
               ("Still open", st["open"]), ("Disapproved or cancelled", st["stopped"]),
               ("Overdue now*", len(d["overdue"]))], STRIP)
    _strip(f, [(lbl, r["text"]) for lbl, r in d["rates"]], FOUR)
    _note(f, f"Office head's time to note a job order (average of {d['endorse_n']}): {d['endorse_avg']}. "
           "Shown apart from the ARTA clock, which starts at the office head's note.")
    _note(f, "* Overdue now: open job orders of any period that are past their target on the generated date.")
    f.gap()

    _section(f, "2.  ARE WE MEETING THE TIME TARGETS?")
    first = f.row + 1
    _table(f, ["Time target", "On time", "Of", "% on time"],
           [[lbl, r["met"], r["n"], r["pct"] if r["pct"] is not None else "-"] for lbl, r in d["rates"]], FOUR)
    shown = len(d["rates"]) if d["pm"]["due"] else len(d["rates"]) - 1  # no empty PM bar
    if any(r["n"] for _, r in d["rates"]):
        _chart(f, "Percent on time (counts in the table above)", 1, 6, first, first + shown - 1, pct=True)

    f.gap()
    _section(f, "3.  WHERE DOES THE WORK COME FROM? (by requesting office)")
    first = f.row + 1
    spans = [("A", "C"), ("D", "E"), ("F", "G")]
    _table(f, ["Requesting office", "Job orders", "Share"], [list(x) for x in d["by_office"]], spans,
           total=["Total", d["total"], "100%" if d["total"] else "-"])
    if d["by_office"]:
        _chart(f, "Job orders by requesting office", 1, 4, first, first + len(d["by_office"]) - 1,
               top=max(c for _, c, _ in d["by_office"]))
    f.gap()

    _section(f, "4.  WHAT KIND OF WORK IS IT? (by type of service)")
    first = f.row + 1
    spans = [("A", "D"), ("E", "G")]
    _table(f, ["Type of service", "Job orders"], [list(x) for x in d["by_type"]], spans,
           total=["Total", d["total"]])
    if d["by_type"]:
        _chart(f, "Job orders by type of service", 1, 5, first, first + len(d["by_type"]) - 1,
               top=max(c for _, c in d["by_type"]))

    f.gap()
    _section(f, "5.  BY SERVICE")
    _table(f, ["Service", "Job orders"], [list(x) for x in d["by_service"]] or [["None", 0]], spans,
           total=["Total", d["total"]])
    f.gap()
    _section(f, "6.  BY PRIORITY")
    _table(f, ["Priority", "Job orders"], [list(x) for x in d["by_priority"]], spans,
           total=["Total", d["total"]])
    _note(f, "\"Emergency, reclassified\": filed as Emergency, then lowered by the AO; counted on that line only.")

    f.gap()
    _section(f, "7.  OPEN WORK ON THE GENERATED DATE (all periods)")
    _sub(f, "Open and overdue")
    if d["overdue"]:
        _table(f, ["Reference", "Office", "Service", "Status", "Days open"], [list(x) for x in d["overdue"]], FIVE)
    else:
        _note(f, "None.", italic=False)
        _keep(f, f.sub_start)
        f.sub_start = None
    _sub(f, "On hold, with reasons")
    if d["on_hold"]:
        _table(f, ["Reference", "Office", "Reason", "Requisition no.", "Days held"], [list(x) for x in d["on_hold"]], FIVE)
    else:
        _note(f, "None.", italic=False)
        _keep(f, f.sub_start)
        f.sub_start = None
    _sub(f, "Done, not yet confirmed by the office")
    if d["not_confirmed"]:
        _table(f, ["Reference", "Office", "Service", "Done on", "Days waiting"], [list(x) for x in d["not_confirmed"]], FIVE)
    else:
        _note(f, "None.", italic=False)
        _keep(f, f.sub_start)
        f.sub_start = None
    _note(f, "Days are calendar days up to the generated date.")
    f.gap()

    _section(f, "8.  PREVENTIVE MAINTENANCE")
    pmc = d["pm"]
    if pmc["due"]:
        _table(f, ["Due by the generated date", "Done on time", "Done late", "Not done"],
               [[pmc["due"], pmc["on_time"], pmc["late"], pmc["not_done"]]], FOUR)
        _note(f, f"Compliance: {pmc['text']}.")
    else:
        _note(f, "No preventive maintenance scheduled in this period.", italic=False, size=10)
    f.gap()

    _section(f, "NOTES")
    f.sub_start = None
    notes_start = f.row - 1
    for text in NOTES:
        _note(f, "•  " + text)
    f.blocks.append((notes_start, notes_start + 2))
    r = f.row + 1
    for c1, c2, label in (("A", "C", "Prepared by"), ("E", "G", "Noted by")):
        merge_set(ws, f"{c1}{r}:{c2}{r}", label + ":", size=9)
        merge_set(ws, f"{c1}{r + 3}:{c2}{r + 3}", "", border=Border(bottom=Side(style="thin")))
        for x in (r + 1, r + 2, r + 3):
            ws.row_dimensions[x].height = 12.75  # room to sign
        merge_set(ws, f"{c1}{r + 4}:{c2}{r + 4}", "Signature over printed name, position, date", italic=True,
                  size=8.5, align="center")
    f.row = r + 5
    f.blocks.append((r, f.row - 1))  # the signature lines stay together
    _paginate(f)
    wb = f.finish()
    ws.page_setup.fitToHeight = 0
    return wb


def data_sheet(wb, d):
    ds = wb.create_sheet("Job orders")
    head = ["Reference", "Date filed", "Requesting office", "Type of service", "Service", "Priority", "Status",
            "ARTA", "Response", "Completion", "Days on hold"]
    ds.append(head)
    for j in d["filed"]:
        ds.append([j.reference, timezone.localtime(j.filed_at).date(), str(j.office),
                   j.service_type.get_category_display(), j.service_type.name,
                   "Emergency, reclassified" if j.reclassified else j.get_priority_display(),
                   j.get_status_display(), WORDS.get(clocks.arta_state(j), "-"),
                   WORDS.get(clocks.response_state(j), "-"), WORDS.get(clocks.completion_state(j), "-"),
                   round(j.held_seconds / 86400, 1) if j.held_seconds else 0])
    last = len(d["filed"]) + 1
    ds.append([])
    ds.append(["Total filed", len(d["filed"])])
    for i, w in enumerate([14, 13, 30, 14, 30, 22, 30, 10, 10, 11, 10], 1):
        ds.column_dimensions[get_column_letter(i)].width = w
    for c in ds[1]:
        c.font = Font(bold=True, name=FONT, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=NAVY)
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for row in ds.iter_rows(min_row=2, max_row=last, min_col=2, max_col=2):
        for c in row:
            c.number_format = "mmm d, yyyy"
    ds.freeze_panes = "A2"
    ds.auto_filter.ref = f"A1:{get_column_letter(len(head))}{last}"
    ds.page_setup.orientation = "landscape"
    ds.page_setup.paperSize = A4
    ds.sheet_properties.pageSetUpPr.fitToPage = True
    ds.page_setup.fitToWidth, ds.page_setup.fitToHeight = 1, 0
    ds.print_title_rows = "1:1"


def filename(d):
    tag = {MONTH: f"{d['start']:%Y-%m}", QUARTER: f"{d['year']}-Q{d['n']}", YEAR: f"{d['year']}"}[d["kind"]]
    return f"{branding.file_prefix()}_Job_Order_Report_{tag}"


def export(d, fmt):
    """fmt 'xlsx' or 'pdf'. The PDF holds the Report sheet only; raises RuntimeError if the PDF converter
    is not working."""
    from leave.pdf_convert import workbook_to_pdf

    wb = report_sheet(d)
    if fmt == "xlsx":
        data_sheet(wb, d)
        buffer = BytesIO()
        wb.save(buffer)
        response = HttpResponse(buffer.getvalue(),
                                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        response["Content-Disposition"] = f'attachment; filename="{filename(d)}.xlsx"'
        return response
    response = HttpResponse(workbook_to_pdf(wb, "Job Order Report"), content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="{filename(d)}.pdf"'
    return response
