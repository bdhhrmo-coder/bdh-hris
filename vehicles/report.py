"""Vehicle report, Phase 2 step veh-3 (owner plan of Dec 12, 2026; earlier design D10; CLAUDE.md section 24C).

Same template as the Job Order report (joborders/report.py, owner decisions 2026-12-09): a month, a quarter or
a year; one set of figures (`build`) for the screen, the PDF and the Excel file, so their totals always agree;
the layout helpers (letterhead, tables, native bar charts, inline SVG charts) are reused from there.

Trips are counted by the date the vehicle leaves (planned "Leave at"), exactly like the Trip List, so the
report's total for a month equals the Trip List's row count for that month. Service trips and ambulance trips
are counted apart. No requester, passenger, driver or patient names; drivers are not ranked.

Who sees it: the Trip List people (AO, COH, Dispatcher, GSU head, HR), who already see every trip.
"""

from collections import Counter
from datetime import timedelta
from io import BytesIO
from statistics import median

from django.http import HttpResponse
from django.utils import timezone
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from accounts import branding
from joborders.report import (A4, COLS, FOUR, KINDS, MONTH, NAVY, QUARTER, YEAR, _chart, _keep, _note, _page_setup, _paginate, _section, _strip, _sub, _table,
                              period, readable, svg_bars)
from printouts.sheet import FONT, FormBuilder, merge_set

from .models import Vehicle, VehicleDowntime, VehicleRequest as V

__all__ = ["KINDS", "MONTH", "QUARTER", "YEAR", "build", "export", "screen_charts", "NOTES"]

NOTES = (
    "Trips are counted by the planned date the vehicle leaves, the same as the Trip List, so the totals "
    "match the Trip List for the same month.",
    "Service trips are requests for a service vehicle (with an errand / Travel Order, or with no traveller). "
    "Ambulance trips are those recorded in the Ambulance Log. They are counted apart.",
    "Kilometres, trip time, incidents and vehicle use count completed trips only.",
    "Days counted = days of the period up to the generated date. Days in service = days counted minus "
    "out-of-service days. Uptime = days in service out of days counted. Use = days the vehicle went out "
    "out of its days in service.",
    "Fleet uptime = all vehicles' days in service out of their days counted. Fleet use = all days out on a "
    "day in service, out of all days in service. Average km per trip = km of completed trips / completed "
    "trips. A dash means there is nothing to divide by (no trips, no km or no days).",
    "Not served = service requests with no vehicle or driver, plus ambulance calls when no ambulance was "
    "available. Backup = those ambulance calls covered by MDRRMO or another facility's ambulance.",
    "Ambulance response = minutes from the time the request was received to the time the ambulance left.",
    "Incidents per 100 trips and per 10,000 km use completed trips with an incident recorded "
    "(crash or collision, or other).",
    "\"After hours\" trips are for HR's review when an OT or CTO request is filed. A trip never creates OT "
    "or CTO by itself.",
    "No names of requesters, passengers, drivers or patients are shown. Drivers are not ranked.",
)


def _local_date(dt):
    return timezone.localtime(dt).date()


def _pct(a, b):
    return round(100 * a / b) if b else None


def _of(a, b):
    return f"{a} of {b} ({_pct(a, b)}%)" if b else "-"


def _days(first, last):
    """Dates first..last inclusive."""
    return {first + timedelta(days=i) for i in range((last - first).days + 1)} if last >= first else set()


def _minutes(m):
    return "-" if m is None else readable(m / 60)


def build(kind, year, n):
    start, end, title, words = period(kind, year, n)
    now = timezone.now()
    today = timezone.localdate()
    tz = timezone.get_current_timezone()
    from datetime import datetime, time

    qs = (V.objects.filter(depart_at__gte=timezone.make_aware(datetime.combine(start, time.min), tz),
                           depart_at__lt=timezone.make_aware(datetime.combine(end, time.min), tz))
          .select_related("section", "unit", "vehicle").order_by("depart_at", "pk"))
    trips = list(qs)
    service = [t for t in trips if not t.is_ambulance]
    amb = [t for t in trips if t.is_ambulance]
    done = [t for t in trips if t.status == V.COMPLETED]
    km = sum(t.km or 0 for t in done)
    incidents = [t for t in done if t.incident and t.incident != V.NONE]

    st = Counter()
    for t in service:
        if t.status == V.COMPLETED:
            st["completed"] += 1
        elif t.status == V.NOT_SERVED:
            st["not_served"] += 1
        elif t.status in (V.CANCELLED, V.REJECTED):
            st["stopped"] += 1
        else:
            st["open"] += 1
    amb_done = [t for t in amb if t.status == V.COMPLETED]
    amb_out = [t for t in amb if t.status == V.OUT]
    amb_na = [t for t in amb if t.status == V.NOT_SERVED]

    # Vehicles: use and uptime over the days counted (the period up to the generated date).
    last_counted = min(end - timedelta(days=1), today)
    counted = _days(start, last_counted)
    downs = list(VehicleDowntime.objects.filter(start_date__lte=last_counted).select_related("vehicle"))
    by_vehicle = []
    for v in Vehicle.objects.all():
        mine = [t for t in done if t.vehicle_id == v.pk]
        if not v.active and not mine:
            continue
        down = set()
        for d in downs:
            if d.vehicle_id == v.pk:
                down |= _days(max(d.start_date, start), min(d.end_date or last_counted, last_counted))
        in_service = counted - down
        used = set()
        for t in mine:
            out = _local_date(t.actual_out or t.depart_at)
            back = _local_date(t.actual_back or t.actual_out or t.depart_at)
            used |= _days(out, back) & counted
        vkm = sum(t.km or 0 for t in mine)
        by_vehicle.append({
            "pk": v.pk, "name": v.name, "kind": v.get_kind_display(), "trips": len(mine), "km": vkm,
            "avg_km": round(vkm / len(mine), 1) if mine else None, "oos": len(counted) - len(in_service),
            "used_in_service": len(used & in_service),
            "incidents": sum(1 for t in mine if t.incident and t.incident != V.NONE),
            "days_used": len(used), "in_service": len(in_service), "counted": len(counted),
            "use": _pct(len(used & in_service), len(in_service)), "uptime": _pct(len(in_service), len(counted)),
        })
    by_vehicle.sort(key=lambda r: (-r["trips"], r["name"]))

    # Fleet figures: sums over the vehicles listed, so the totals row equals the table.
    f_counted = sum(r["counted"] for r in by_vehicle)
    f_service = sum(r["in_service"] for r in by_vehicle)
    f_used = sum(r["used_in_service"] for r in by_vehicle)
    backup = sum(1 for t in amb_na if t.unavailable_handling in (V.MDRRMO, V.OTHER_FACILITY))
    after = [t for t in done if t.after_hours]

    hours = [(t.actual_back - t.actual_out).total_seconds() / 3600 for t in service
             if t.status == V.COMPLETED and t.actual_out and t.actual_back]
    resp = [t.response_minutes for t in amb if t.response_minutes is not None]
    return {
        "kind": kind, "year": year, "n": n, "start": start, "end": end, "title": title, "words": words,
        "generated": timezone.localtime(now), "trips": trips, "total": len(trips),
        "service_total": len(service), "amb_total": len(amb), "svc": st,
        "amb_done": len(amb_done), "amb_out": len(amb_out), "amb_na": len(amb_na),
        "done": len(done), "km": km, "incidents": len(incidents),
        "after_hours": after, "after_share": _pct(len(after), len(done)),
        "fleet": {"vehicles": len(by_vehicle), "counted": f_counted, "in_service": f_service,
                  "oos": f_counted - f_service, "days_out": sum(r["days_used"] for r in by_vehicle),
                  "uptime": _pct(f_service, f_counted), "use": _pct(f_used, f_service)},
        "avg_km": round(km / len(done), 1) if done else None,
        "fulfil": {"completed": len(done), "open": st["open"] + len(amb_out),
                   "not_served": st["not_served"] + len(amb_na), "stopped": st["stopped"]},
        "backup": backup,
        "per100": f"{100 * len(incidents) / len(done):.1f}" if done else "-",
        "per10k": f"{10000 * len(incidents) / km:.1f}" if km else "-",
        "by_vehicle": by_vehicle, "days_counted": len(counted),
        "by_office": [(o, c) for o, c in Counter(str(t.office) for t in service).most_common()],
        "duration_n": len(hours),
        "duration_avg": readable(sum(hours) / len(hours)) if hours else "-",
        "duration_median": readable(median(hours)) if hours else "-",
        "amb_purpose": [(lbl, sum(1 for t in amb if t.medical_purpose == code))
                        for code, lbl in V.MEDICAL_PURPOSE_CHOICES],
        "amb_unit": [(o, c) for o, c in Counter(str(t.office) for t in amb).most_common()],
        "amb_handling": [(lbl, sum(1 for t in amb_na if t.unavailable_handling == code))
                         for code, lbl in V.HANDLING_CHOICES],
        "resp_n": len(resp),
        "resp_median": _minutes(median(resp)) if resp else "-",
        "resp_avg": _minutes(sum(resp) / len(resp)) if resp else "-",
        "incident_rows": [(t.reference, "Ambulance" if t.is_ambulance else "Service",
                           f"{_local_date(t.actual_out or t.depart_at):%b %d, %Y}",
                           t.vehicle.name if t.vehicle else "-", t.get_incident_display(), t.incident_ref or "-")
                          for t in incidents],
    }


def screen_charts(d):
    return [
        svg_bars([(r["name"], r["trips"]) for r in d["by_vehicle"] if r["trips"]], "Completed trips by vehicle"),
        svg_bars(d["by_office"], "Service trips by requesting office"),
        svg_bars([(p, c) for p, c in d["amb_purpose"] if c], "Ambulance trips by purpose"),
        svg_bars([(r["name"], r["uptime"]) for r in d["by_vehicle"] if r["uptime"] is not None],
                 "Uptime by vehicle (% of days counted in service)", pct=True),
    ]


# -- workbook (PDF and Excel) --------------------------------------------------------------------------------

SIX = [("A", "A"), ("B", "B"), ("C", "C"), ("D", "D"), ("E", "E"), ("F", "G")]
SEVEN = [("A", "A"), ("B", "B"), ("C", "C"), ("D", "D"), ("E", "E"), ("F", "F"), ("G", "G")]


def report_sheet(d):
    f = FormBuilder("VEHICLE REPORT", "", subtitle=d["title"], paper=A4, column_widths=COLS)
    ws = f.ws
    ws.title = "Report"
    _page_setup(f, f"Vehicle Report, {d['title']}")
    for label, value in (("Reporting period:", f"{d['words']} (trips by the date the vehicle leaves)"),
                         ("Scope:", "All vehicles and ambulances"),
                         ("Generated:", f"{d['generated']:%B %d, %Y, %I:%M %p}"),
                         ("Source:", branding.full())):
        f.field(label, value)
    f.gap()

    def pct(v):
        return f"{v}%" if v is not None else "-"

    fl, fu = d["fleet"], d["fulfil"]
    _section(f, "1.  EXECUTIVE SUMMARY")
    if not d["total"]:
        _note(f, "No trips in this period.", size=11, italic=False)
    _sub(f, "Volume and fulfillment")
    _strip(f, [("All trips", d["total"]), ("Completed", fu["completed"]), ("Still open", fu["open"]),
               ("Not served", fu["not_served"]), ("Disapproved or cancelled", fu["stopped"]),
               ("After hours", f"{len(d['after_hours'])} ({pct(d['after_share'])})")], SIX)
    _sub(f, "Functionality and use")
    _strip(f, [("Fleet uptime", pct(fl["uptime"])), ("Out-of-service days", fl["oos"]),
               ("Fleet use", pct(fl["use"])), ("Kilometres", d["km"]),
               ("Avg km per trip", d["avg_km"] if d["avg_km"] is not None else "-"),
               ("Incidents (per 100 / per 10,000 km)", f"{d['incidents']} ({d['per100']} / {d['per10k']})")], SIX)
    _note(f, f"Ambulance not available: {d['amb_na']}, of which covered by MDRRMO or another facility: "
           f"{d['backup']}.  Days counted: {d['days_counted']}.")
    f.gap()

    _section(f, "2.  VEHICLES: USE AND FUNCTIONALITY")
    first = f.row + 1
    _table(f, ["Vehicle", "Completed trips", "km", "Avg km per trip", "Days out / in service", "Uptime %",
               "Use %"],
           [[f"{r['name']} ({r['kind']})", r["trips"], r["km"], r["avg_km"] if r["avg_km"] is not None else "-",
             f"{r['days_used']} / {r['in_service']}", pct(r["uptime"]), pct(r["use"])]
            for r in d["by_vehicle"]] or [["None", "", "", "", "", "", ""]], SEVEN,
           total=["Fleet", d["done"], d["km"], d["avg_km"] if d["avg_km"] is not None else "-",
                  f"{fl['days_out']} / {fl['in_service']}", pct(fl["uptime"]), pct(fl["use"])])
    if any(r["trips"] for r in d["by_vehicle"]):
        _chart(f, "Completed trips by vehicle", 1, 2, first, first + len(d["by_vehicle"]) - 1,
               top=max(r["trips"] for r in d["by_vehicle"]))

    f.gap()
    _section(f, "3.  SERVICE TRIPS")
    s = d["svc"]
    _table(f, ["Requested", "Completed", "Not served", "Disapproved or cancelled"],
           [[d["service_total"], s["completed"], s["not_served"], s["stopped"]]], FOUR)
    _note(f, f"Still open: {s['open']}.  Trip time (time out to time back, {d['duration_n']} completed): "
           f"average {d['duration_avg']}, median {d['duration_median']}.")
    first = f.row + 1
    spans = [("A", "D"), ("E", "G")]
    if d["by_office"]:
        _table(f, ["Requesting office", "Service trips"], [list(x) for x in d["by_office"]], spans,
               total=["Total", d["service_total"]])
        _chart(f, "Service trips by requesting office", 1, 5, first, first + len(d["by_office"]) - 1,
               top=max(c for _, c in d["by_office"]))

    f.gap()
    _section(f, "4.  AMBULANCE TRIPS")
    _table(f, ["Recorded", "Completed", "Still out", "Ambulance not available"],
           [[d["amb_total"], d["amb_done"], d["amb_out"], d["amb_na"]]], FOUR)
    _note(f, f"Response (request received to departure, {d['resp_n']} trips): median {d['resp_median']}, "
           f"average {d['resp_avg']}.")
    if d["amb_total"]:
        first = f.row + 1
        _table(f, ["Purpose", "Ambulance trips"], [list(x) for x in d["amb_purpose"]], spans,
               total=["Total", d["amb_total"]])
        if any(c for _, c in d["amb_purpose"]):
            _chart(f, "Ambulance trips by purpose", 1, 5, first, first + len(d["amb_purpose"]) - 1,
                   top=max(c for _, c in d["amb_purpose"]))
        _table(f, ["Requesting unit", "Ambulance trips"], [list(x) for x in d["amb_unit"]] or [["None", 0]], spans,
               total=["Total", d["amb_total"]])
        _sub(f, "Ambulance not available, how it was handled")
        _table(f, ["Handled by", "Times"], [list(x) for x in d["amb_handling"]], spans, total=["Total", d["amb_na"]])
    else:
        _note(f, "No ambulance trips recorded in this period.", italic=False)
    f.gap()

    _section(f, "5.  INCIDENTS")
    if d["incident_rows"]:
        _table(f, ["Reference", "Kind", "Date", "Vehicle", "Incident", "Report ref."],
               [list(x) for x in d["incident_rows"]], SIX)
    else:
        _note(f, "No incidents in this period.", italic=False)
        _keep(f, f.row - 2)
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
    ds = wb.create_sheet("Trips")
    head = ["Reference", "Kind", "Leave at (planned)", "Requesting office", "Destination", "Vehicle", "Status",
            "Time out", "Time back", "km", "Fuel (L)", "Incident", "After hours"]
    ds.append(head)
    for t in d["trips"]:
        ds.append([t.reference, "Ambulance" if t.is_ambulance else "Service",
                   timezone.localtime(t.depart_at).replace(tzinfo=None), str(t.office), t.destination,
                   t.vehicle.name if t.vehicle else "", t.get_status_display(),
                   timezone.localtime(t.actual_out).replace(tzinfo=None) if t.actual_out else None,
                   timezone.localtime(t.actual_back).replace(tzinfo=None) if t.actual_back else None,
                   t.km, float(t.fuel_litres) if t.fuel_litres is not None else None,
                   t.get_incident_display() if t.incident else "", "Yes" if t.after_hours else ""])
    last = len(d["trips"]) + 1
    ds.append([])
    ds.append(["Total trips", len(d["trips"])])
    for i, w in enumerate([14, 11, 17, 28, 30, 18, 26, 17, 17, 8, 9, 18, 11], 1):
        ds.column_dimensions[get_column_letter(i)].width = w
    for c in ds[1]:
        c.font = Font(bold=True, name=FONT, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=NAVY)
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for row in ds.iter_rows(min_row=2, max_row=last, min_col=3, max_col=9):
        for c in row:
            if c.column in (3, 8, 9):
                c.number_format = "mmm d, yyyy h:mm AM/PM"
    ds.freeze_panes = "A2"
    ds.auto_filter.ref = f"A1:{get_column_letter(len(head))}{last}"
    ds.page_setup.orientation = "landscape"
    ds.page_setup.paperSize = A4
    ds.sheet_properties.pageSetUpPr.fitToPage = True
    ds.page_setup.fitToWidth, ds.page_setup.fitToHeight = 1, 0
    ds.print_title_rows = "1:1"


def filename(d):
    tag = {MONTH: f"{d['start']:%Y-%m}", QUARTER: f"{d['year']}-Q{d['n']}", YEAR: f"{d['year']}"}[d["kind"]]
    return f"{branding.file_prefix()}_Vehicle_Report_{tag}"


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
    response = HttpResponse(workbook_to_pdf(wb, "Vehicle Report"), content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="{filename(d)}.pdf"'
    return response
