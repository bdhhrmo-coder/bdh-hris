"""Job Order Form BDH-ADM-AO-01F47 Revision 2 (approved by the owner, effective Jan 1, 2027).

BDH's own Word file (printouts/assets/f47_base.docx: the Rev 1 file with the Rev 2 changes - "Noted by
(Office Head)" and "Received/Assigned by (GSU Head / ICTU)" boxes, "User Account" and "concern" fixed) is filled
in as it is: two copies on one page. Signature lines carry digital stamps from the job order's log (decision
2 = A, CLAUDE.md 6.3.1); steps not reached print PENDING; a returned or disapproved job order prints a red line
with the remark. Printed only when needed (paperless).
"""

from pathlib import Path

from django.conf import settings
from django.utils import timezone
from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from leave.pdf_convert import docx_to_pdf
from printouts.stamps import actor_name, actor_position

from .models import JobOrder as J

BASE = Path(settings.BASE_DIR) / "printouts" / "assets" / "f47_base.docx"
FONT = "Arial Narrow"
VALUE = Pt(9)
STAMP = Pt(6.5)
BLUE = RGBColor(0x17, 0x3D, 0x72)
GREY = RGBColor(0x80, 0x80, 0x80)
RED = RGBColor(0xC9, 0x36, 0x3E)
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
BOXES = ("☐", "☒")


def _cycle(actions):
    starts = [i for i, a in enumerate(actions) if a.action in ("file", "resubmit", "pm_create")]
    return actions[starts[-1]:] if starts else actions


def _last(actions, *names):
    found = [a for a in actions if a.action in names]
    return found[-1] if found else None


def _first(actions, *names):
    found = [a for a in actions if a.action in names]
    return found[0] if found else None


def _stamp(action, word):
    if action is None or action.acted_by is None:
        return None
    return {"word": word, "name": actor_name(action.acted_by), "position": actor_position(action.acted_by),
            "when": timezone.localtime(action.acted_at)}


def _date(d):
    return f"{d:%B} {d.day}, {d.year}" if d else ""


def data_for(job):
    acts = _cycle(list(job.actions.select_related("acted_by__employee").order_by("acted_at", "pk")))
    filed = _last(acts, "file", "resubmit")
    d = {"job": job}
    if job.is_pm:
        line = job.pm_line
        d["requested"] = {"word": "FROM THE PM SCHEDULE", "name": str(job.office), "position": "Preventive maintenance",
                          "when": None}
        d["noted"] = {"note": "NOT REQUIRED (PM SCHEDULE)"}
        approver = getattr(line.approved_by, "employee", None) if line.approved_by_id else None
        d["approved"] = {"word": f"APPROVED (PM SCHEDULE LINE, {timezone.localtime(line.approved_at):%b %d, %Y})"
                         if line.approved_at else "APPROVED (PM SCHEDULE LINE)",
                         "name": actor_name(line.approved_by) if approver else "", "position":
                             actor_position(line.approved_by) if approver else "", "when": None}
    else:
        d["requested"] = _stamp(filed, "DIGITALLY FILED")
        endorse = _last(acts, "endorse")
        if endorse:
            d["noted"] = _stamp(endorse, "DIGITALLY NOTED")
        elif _needs_head(job):
            d["noted"] = None
        else:
            d["noted"] = {"note": "NOT REQUIRED (NEXT LEVEL UP IS THE AO)"}
        d["approved"] = _stamp(_last(acts, "approve"), "DIGITALLY APPROVED")
    d["received"] = _stamp(_first(acts, "assign"), "DIGITALLY RECEIVED AND ASSIGNED")
    tech = job.technician
    if tech is not None:
        done = _last(acts, "done")
        d["performed"] = {"word": f"DIGITALLY RECORDED DONE {timezone.localtime(done.acted_at):%b %d, %Y %I:%M %p}"
                          if done else ("WORK STARTED" if job.started_at else "ASSIGNED"),
                          "name": tech.full_name, "position": tech.position or "", "when": None}
    else:
        d["performed"] = None
    d["confirmed"] = _stamp(_last(acts, "confirm"), "DIGITALLY CONFIRMED")
    stop = acts[-1] if acts and acts[-1].action in ("return", "reject", "cancel") else None
    d["banner"] = ({"return": "RETURNED", "reject": "DISAPPROVED", "cancel": "CANCELLED"}[stop.action]
                   + (f": {stop.notes}" if stop.notes else "")) if stop else ""
    return d


def _needs_head(job):
    from .access import office_heads
    return bool(office_heads(job))


# -- document ----------------------------------------------------------------------------------------------

def _run(p, text, bold=False, size=VALUE, color=None, underline=False):
    r = p.add_run(text)
    r.bold, r.underline = bold, underline
    r.font.name, r.font.size = FONT, size
    r.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), FONT)
    if color is not None:
        r.font.color.rgb = color
    return r


def _cells(row):
    seen, out = [], []
    for c in row.cells:
        if c._tc not in seen:
            seen.append(c._tc)
            out.append(c)
    return out


def _plain(text):
    return "".join(ch for ch in text if ch not in BOXES).strip()


def _tick(table, label):
    """Tick the box in front of `label` (the paragraph whose text, without the box, is the label)."""
    from docx.text.paragraph import Paragraph

    want = _plain(label).lower()
    for p_el in table._tbl.iter(qn("w:p")):
        p = Paragraph(p_el, None)
        if _plain(p.text).lower().startswith(want) and any(b in p.text for b in BOXES):
            for el in p_el.xpath(".//*[local-name()='checked']"):
                el.set(f"{{{W14}}}val", "1")
            for t in p_el.iter(qn("w:t")):
                if t.text and "☐" in t.text:
                    t.text = t.text.replace("☐", "☒", 1)
                    return True
    return False


def _after(cell, label_start, value, bold=False):
    """Write `value` after the label in the cell's paragraph that starts with `label_start`."""
    for p in cell.paragraphs:
        if p.text.strip().startswith(label_start):
            if label_start == "Order Number":
                for r in p.runs:
                    if "#" in r.text or r.text.strip().endswith("-"):
                        r.text = r.text.split("#")[0] if "#" in r.text else ""
            _run(p, " " + value, bold=bold)
            return
    _run(cell.paragraphs[-1], " " + value, bold=bold)


def _below(cell, value):
    lines = str(value or "").splitlines() or [""]
    target = next((p for p in cell.paragraphs[1:] if not p.text.strip()), None) or cell.add_paragraph()
    for i, line in enumerate(lines):
        if i:
            target.add_run().add_break()
        _run(target, line)


def _stamp_into(label_cell, name_cell, stamp, pending="PENDING"):
    p = label_cell.add_paragraph()
    for r in name_cell.paragraphs[0].runs:
        r.text = ""
    if stamp is None:
        _run(p, pending, bold=True, size=STAMP, color=GREY)
        return
    if "note" in stamp:
        _run(p, stamp["note"], bold=True, size=STAMP, color=GREY)
        return
    when = f" {stamp['when']:%b %d, %Y %I:%M %p}" if stamp.get("when") else ""
    _run(p, f"{stamp['word']}{when}", bold=True, size=STAMP, color=BLUE)
    np = name_cell.paragraphs[0]
    if stamp.get("name"):
        _run(np, stamp["name"].upper(), bold=True, size=Pt(8))
    if stamp.get("position"):
        _run(name_cell.add_paragraph(), stamp["position"], size=Pt(7))


def _fill(table, d):
    job = d["job"]
    rows = table.rows
    order, dated, dept = _cells(rows[1])
    _after(order, "Order Number", job.reference, bold=True)
    _after(dated, "Date Requested", _date(timezone.localtime(job.filed_at).date()))
    _after(dept, "Department", str(job.office))
    req, due = _cells(rows[2])
    _after(req, "Requestor Name", job.employee.full_name if job.employee else f"{job.office} (PM schedule)")
    _after(due, "Requested Due Date", _date(job.requested_due_date))
    _tick(table, job.get_priority_display())
    st = job.service_type
    _tick(table, st.get_category_display())
    if st.it_box:
        _tick(table, dict(st.BOX_CHOICES)[st.it_box])
        if st.it_box == "OTHERS" and job.others_text:
            for c in _cells(rows[8]):
                if "Others" in c.text:
                    for p in c.paragraphs:
                        for r in p.runs:
                            if "_" in r.text:
                                r.text = r.text.replace("_" * 3, "", 1).rstrip("_")
                    _run(c.paragraphs[-1], " " + job.others_text, bold=True)
    loc, equip = _cells(rows[9])[1:3]
    _after(loc, "Location", job.location)
    _after(equip, "Equipment", job.equipment or "-")
    details = job.details + (f"\nIncident reference: {job.incident_ref}" if job.incident_ref else "")
    _below(_cells(rows[10])[1], details)
    if job.status in (J.DONE, J.CLOSED):
        _tick(table, "Completed")
    elif job.status == J.CANCELLED:
        _tick(table, "Cancelled")
    elif job.status not in (J.REJECTED, J.RETURNED):
        _tick(table, "Pending/ On-Hold")
    reason = job.hold_reason if job.status == J.ON_HOLD else ""
    if job.requisition_no and reason:
        reason += f" (Requisition Slip no. {job.requisition_no})"
    _after(_cells(rows[12])[1], "Reason for pending", reason)
    notes = job.work_notes + (f"\nMaterials: {job.materials}" if job.materials else "")
    _below(_cells(rows[13])[1], notes)
    labels, names, dates = _cells(rows[15]), _cells(rows[16]), _cells(rows[17])
    for i, key in enumerate(("requested", "noted", "approved", "received", "performed", "confirmed")):
        _stamp_into(labels[i], names[i], d[key])
    _after(dates[0], "Date Performed", _date(timezone.localtime(job.started_at).date()) if job.started_at else "")
    _after(dates[1], "Date Completed", _date(timezone.localtime(job.done_at).date()) if job.done_at else "")


def build_document(job):
    from docx.text.paragraph import Paragraph

    d = data_for(job)
    doc = Document(str(BASE))
    body = doc.element.body
    cut_kept = False
    for p in list(doc.paragraphs):
        if p._p.getparent() is not body or p.text.strip():
            continue
        is_cut = bool(p._p.xpath("./w:pPr/w:pBdr"))
        if is_cut and not cut_kept:
            cut_kept = True
            continue
        if p._p.getprevious() is not None:
            body.remove(p._p)
    for table in doc.tables:
        _fill(table, d)
        for row in table.rows:
            for cell in row.cells:
                for para in cell.paragraphs:
                    para.paragraph_format.keep_with_next = True
    notes = []
    if d["banner"]:
        notes.append(d["banner"])
    if getattr(settings, "TEST_SYSTEM", False):
        notes.append("TEST SYSTEM PRINTOUT - NOT A VALID 01F47")
    first = doc.tables[0]._tbl
    for text in notes:
        new_p = body.makeelement(qn("w:p"), {})
        first.addprevious(new_p)
        _run(Paragraph(new_p, doc._body), text[:300], bold=True, color=RED)
    return doc


def render_pdf(job):
    return docx_to_pdf(build_document(job), "01F47 Job Order")
