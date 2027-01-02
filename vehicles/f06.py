"""Vehicle Request and Dispatch Slip, BDH-ADM-GS-01F06 Rev 0 (fix-r5 item 7; owner decisions 2026-12-17:
7-1 = A, 7-2 = A, 7-3 = B).

BDH's own blank form (`printouts/assets/f06_base.docx`) is filled in as it is: the recorded values go under
each label and the boxes of what applies are ticked (the form's own "☐" becomes "☒"). PDF through LibreOffice,
like the Travel Order and F59. One A4 page.

Part B prints the name, position and date of each step that happened, above a blank signature line, and
nothing for a step that has not happened. For a trip linked to a Local Official Errand or a Travel Order the
approval is that errand / Travel Order (decision 1 of the Vehicles plan), so Part B shows its steps (7-1 = A);
the AO's step on a Travel Order reads "Endorsed the Travel Order". A trip with no traveller prints its purpose
as the "No traveller" reason (7-2 = A). Printable from approval onward (7-3 = B). No patient details: the
record holds none. The driver's "Acknowledged" box is not recorded and stays blank.
"""

from datetime import datetime

from django.conf import settings
from django.utils import timezone
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from accounts import branding
from leave.pdf_convert import docx_to_pdf
from printouts.stamps import actor_name, actor_position

from .models import VehicleRequest as V

BASE = settings.BASE_DIR / "printouts" / "assets" / "f06_base.docx"
VALUE = Pt(9)
SMALL = Pt(8)
EMPTY, TICK = "☐", "☒"
PRINTABLE = (V.APPROVED, V.ASSIGNED, V.OUT, V.COMPLETED, V.NOT_SERVED)
NURSING_UNITS = ("OPD", "ER", "Isolation/Medical", "Pediatric", "OB/Surgical", "OR/DR")
PURPOSE_BOX = {V.TRANSFER: "Patient transfer / referral", V.CONDUCTION: "Patient conduction (home)",
               V.OTHER_MEDICAL: "Other medical transport:"}
HANDLING_BOX = {V.WAITED: "Waited", V.OTHER_FACILITY: "Another facility's ambulance", V.MDRRMO: "MDRRMO",
                V.OTHER_HANDLING: "Other:"}
INCIDENT_BOX = {V.NONE: "None", V.CRASH: "Crash / collision", V.OTHER: "Other"}


def printable(vr):
    return vr.status in PRINTABLE


# -- values ---------------------------------------------------------------------------------------------------

def _dt(value):
    if value is None:
        return ""
    if isinstance(value, datetime):
        value = timezone.localtime(value)
        return f"{value:%b} {value.day}, {value.year} {value:%I:%M %p}".replace(" 0", " ")
    return f"{value:%b} {value.day}, {value.year}"


def _time(value):
    return f"{timezone.localtime(value):%I:%M %p}".lstrip("0") if value else ""


def _who(user, when, prefix=""):
    """'Name, Position - date' for a step that happened."""
    if user is None:
        return ""
    pos = actor_position(user)
    text = actor_name(user) + (f", {pos}" if pos else "")
    return f"{prefix}{text} - {_dt(when)}" if when else prefix + text


def _last(actions, *names):
    found = [a for a in actions if a.action in names]
    return found[-1] if found else None


def _first(actions, *names):
    return next((a for a in actions if a.action in names), None)


def _cycle(actions):
    starts = [i for i, a in enumerate(actions) if a.action in ("submit", "file", "resubmit", "edit")]
    return actions[starts[-1]:] if starts else actions


def _parent_steps(parent):
    """Part B for a trip linked to an errand / Travel Order (7-1 = A): that request's own steps."""
    from official_requests.models import OfficialRequest as OR, OfficialRequestBatch as OB

    acts = _cycle(list(parent.actions.select_related("acted_by__employee").order_by("acted_at", "pk")))
    filed = _last(acts, "submit", "file", "resubmit", "edit")
    if isinstance(parent, OB):
        filer, filed_at = parent.filed_by, parent.filed_at
    else:
        filer, filed_at = parent.employee.user if parent.employee_id else None, parent.submitted_at
    requested = _who(filed.acted_by, filed.acted_at) if filed else _who(filer, filed_at)
    endorse = _first(acts, "endorse", "endorse_unit")  # the immediate supervisor (unit head before section head)
    noted = _who(endorse.acted_by, endorse.acted_at) if endorse else ""
    if not noted and isinstance(parent, OB) and parent.filer_role in (OB.FILER_SUPERVISOR, OB.FILER_UNIT_HEAD):
        noted = _who(parent.filed_by, parent.filed_at, "Filed by the Supervisor: ")
    if parent.request_type == OR.OFFICIAL_BUSINESS:  # Travel Order: the AO endorses (recommends) it
        rec = _last(acts, "recommend")
        approved = _who(rec.acted_by, rec.acted_at, "Endorsed the Travel Order: ") if rec else ""
    else:
        app = _last(acts, "approve")
        approved = _who(app.acted_by, app.acted_at) if app else ""
    return requested, noted, approved


def data_for(vr):
    from official_requests.travel_order import reference_no

    acts = list(vr.actions.select_related("acted_by__employee").order_by("acted_at", "pk"))
    amb = vr.is_ambulance
    d = {"vr": vr, "amb": amb}
    if amb:
        rec = _last(acts, "record_ambulance", "record_unavailable")
        d["requested"] = _who(rec.acted_by, rec.acted_at) if rec else _who(vr.filed_by, vr.filed_at)
        d["noted"] = ""
        d["approved"] = _who(vr.ao_noted_by, vr.ao_noted_at, "Noted: ") if vr.ao_noted_by_id else ""
    elif vr.parent is not None:
        d["requested"], d["noted"], d["approved"] = _parent_steps(vr.parent)
    else:
        cyc = _cycle(acts)
        filed = _last(cyc, "file", "resubmit")
        d["requested"] = _who(filed.acted_by, filed.acted_at) if filed else _who(vr.filed_by, vr.filed_at)
        endorse = _last(cyc, "endorse")
        d["noted"] = _who(endorse.acted_by, endorse.acted_at) if endorse else ""
        app = _last(cyc, "approve")
        d["approved"] = _who(app.acted_by, app.acted_at) if app else ""
    if vr.official_batch_id:
        d["ta_no"] = reference_no(batch=vr.official_batch)
    elif vr.official_request_id:
        d["ta_no"] = reference_no(req=vr.official_request)
    else:
        d["ta_no"] = ""
    assign = _last(acts, "assign", "reassign") or (_last(acts, "record_ambulance") if amb else None)
    d["assigned"] = _who(assign.acted_by, assign.acted_at) if assign else ""
    d["passengers"] = list(vr.passengers.order_by("surname", "first_name"))
    return d


# -- document -------------------------------------------------------------------------------------------------

def _cells(row):
    seen, out = [], []
    for c in row.cells:
        if c._tc not in seen:
            seen.append(c._tc)
            out.append(c)
    return out


def _run(p, text, bold=True, size=VALUE, color=None):
    r = p.add_run(text)
    r.bold = bold
    r.font.size = size
    if color is not None:
        r.font.color.rgb = color
    return r


def _put(cell, text, size=VALUE):
    """The value under the cell's label: in its first blank line, else a new line."""
    if not text:
        return
    target = next((p for p in cell.paragraphs[1:] if not p.text.strip()), None) or cell.add_paragraph()
    for r in target.runs:
        r.text = ""
    for i, line in enumerate(str(text).splitlines()):
        if i:
            target.add_run().add_break()
        _run(target, line, size=size)


def _after(cell, label, text, size=VALUE):
    """A value right after a label on the same line (e.g. "Reason:")."""
    if not text:
        return
    for p in cell.paragraphs:
        if label in p.text:
            p.add_run(" ")
            _run(p, text, size=size)
            return


def _replace_in(cell, old, new):
    for p in cell.paragraphs:
        for r in p.runs:
            if old in r.text:
                r.text = r.text.replace(old, new, 1)
                return True
    return False


def _tick(cell, label):
    """Tick the box in front of this label."""
    return _replace_in(cell, f"{EMPTY} {label}", f"{TICK} {label}")


def _blank_to(cell, after, text):
    """Put text over the blank line that follows a label, e.g. "Other: ______"."""
    for p in cell.paragraphs:
        for r in p.runs:
            i = r.text.find(after)
            if i >= 0:
                j = r.text.find("_", i)
                if j >= 0:
                    k = j
                    while k < len(r.text) and r.text[k] == "_":
                        k += 1
                    r.text = r.text[:j] + text + r.text[k:]
                    return True
    return False


def _sign(cell, text):
    """Part B: name and date above the blank signature line; nothing if the step has not happened."""
    if text:
        p = cell.paragraphs[2]
        for r in p.runs:
            r.text = ""
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _run(p, text, size=SMALL)


def _fill(table, d):
    vr, rows = d["vr"], table.rows
    # Part A
    filed, name, desig, office = _cells(rows[2])
    _put(filed, _dt(timezone.localtime(vr.filed_at).date()))
    _put(name, vr.employee.full_name if vr.employee_id else "")
    _put(desig, (vr.employee.position or "") if vr.employee_id else "")
    _put(office, str(vr.office))
    kind = _cells(rows[3])[0]
    if d["amb"]:
        _tick(kind, "Ambulance (medical transport)")
        if vr.unit_id and vr.unit.name in NURSING_UNITS:
            _tick(kind, vr.unit.name)
        if vr.medical_purpose:
            _tick(kind, PURPOSE_BOX[vr.medical_purpose])
            if vr.medical_purpose == V.OTHER_MEDICAL:
                _blank_to(kind, "Other medical transport:", vr.purpose or "")
    else:
        _tick(kind, "Service vehicle")
    ta, needed, time_out, ret = _cells(rows[4])
    if not d["amb"]:
        _after(ta, "Travel Authorization No.", d["ta_no"])
        if vr.is_standalone:
            _tick(ta, "No traveller")
            _after(ta, "Reason:", vr.purpose)  # 7-2 = A
    _put(needed, _dt(vr.received_at) if d["amb"] and vr.received_at else _dt(vr.depart_at))
    _put(time_out, _time(vr.depart_at))
    _put(ret, _dt(vr.return_by) if vr.return_by and not d["amb"] else "")  # an ambulance has no planned return
    pickup, dest, count = _cells(rows[5])
    _put(pickup, vr.pickup)
    _put(dest, vr.destination)
    if not d["amb"]:
        _put(count, str(len(d["passengers"])))
        purpose, names = _cells(rows[6])
        _after(purpose, "Purpose (service vehicle):", vr.purpose)
        listed = [p.full_name for p in d["passengers"]]
        if vr.other_passengers:
            listed.append(vr.other_passengers)
        _after(names, "Names of Passengers (service vehicle):", "; ".join(listed), size=SMALL)
    # Part B
    requested, noted, approved = _cells(rows[8])
    _sign(requested, d["requested"])
    _sign(noted, d["noted"])
    _sign(approved, d["approved"])
    # Part C
    vehicle, driver, assigned = _cells(rows[10])
    if vr.vehicle_id:
        _put(vehicle, f"{vr.vehicle.name} / {vr.vehicle.plate_no}")
    if vr.driver_id:
        _put(driver, vr.driver.full_name)
    _put(assigned, d["assigned"], size=SMALL)
    notes = _cells(rows[11])[0]
    if vr.override_reason:
        _tick(notes, "Vehicle already booked")
        _after(notes, "Reason:", vr.override_reason)
    if vr.unavailable_handling:
        _tick(notes, HANDLING_BOX[vr.unavailable_handling])
    # Part D
    out, back, odo_out, odo_in, fuel, _ack = _cells(rows[13])
    _put(out, _dt(vr.actual_out))
    _put(back, _dt(vr.actual_back))
    _put(odo_out, "" if vr.odometer_out is None else f"{vr.odometer_out:,}")
    _put(odo_in, "" if vr.odometer_in is None else f"{vr.odometer_in:,}")
    if vr.fuel_litres is not None:
        _put(fuel, f"{vr.fuel_litres:g} L" + (f" (slip {vr.fuel_ref})" if vr.fuel_ref else ""))
    inc = _cells(rows[14])[0]
    if vr.incident:
        _tick(inc, INCIDENT_BOX[vr.incident])
        text = "; ".join(x for x in (vr.incident_text, f"ref. {vr.incident_ref}" if vr.incident_ref else "") if x)
        if text:
            _blank_to(inc, "Description and report reference no.:", text)


def _effective(table):
    """The header's "__/2027 (effective date)" takes the setting once HRMO sets it."""
    value = getattr(settings, "F06_EFFECTIVE", "")
    if value:
        code = _cells(table.rows[0])[-1]
        _replace_in(code, "__/2027", value)


def build_document(vr):
    from docx.text.paragraph import Paragraph

    d = data_for(vr)
    doc = Document(str(BASE))
    table = doc.tables[0]
    _fill(table, d)
    _effective(table)
    body = doc.element.body
    new_p = body.makeelement(qn("w:p"), {})
    table._tbl.addnext(new_p)
    line = Paragraph(new_p, doc._body)
    _run(line, f"{branding.short()}  |  {vr.reference}  |  printed {_dt(timezone.now())}", bold=False, size=Pt(7),
         color=RGBColor(0x55, 0x55, 0x55))
    if getattr(settings, "TEST_SYSTEM", False):
        top = body.makeelement(qn("w:p"), {})
        table._tbl.addprevious(top)
        _run(Paragraph(top, doc._body), "TEST SYSTEM PRINTOUT - NOT A VALID F06", color=RGBColor(0xC9, 0x36, 0x3E))
    return doc


def render_pdf(vr):
    return docx_to_pdf(build_document(vr), "F06 Vehicle Request and Dispatch Slip")
