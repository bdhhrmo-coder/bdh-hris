"""Incident Report Form BDH-ADM-AO-10F01 Rev 0, filled in from the record.

BDH's own blank form (printouts/assets/ao10f01_base.docx) is used as it is: values go in its cells and the
boxes that apply are ticked. PDF through LibreOffice. A long account runs on to a second page; it is never cut."""

from django.conf import settings
from django.utils import timezone
from docx import Document
from docx.enum.table import WD_ROW_HEIGHT_RULE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from accounts import branding
from leave.pdf_convert import docx_to_pdf
from printouts.stamps import actor_name, actor_position

from . import rules
from .models import NOTIFIED, IncidentReport as IR

BASE = settings.BASE_DIR / "printouts" / "assets" / "ao10f01_base.docx"
EMPTY, TICK = "☐", "☒"
VALUE, SMALL = Pt(9), Pt(8)


def _day(value):
    return f"{value:%b} {value.day}, {value.year}" if value else ""


def _clock(value):
    return f"{value:%I:%M %p}".lstrip("0") if value else ""


def _moment(value):
    value = timezone.localtime(value)
    return f"{_day(value)} {_clock(value)}"


def _put(cell, text, size=VALUE, new_line=False):
    """The value in an empty cell, or on a new line under the cell's label."""
    if not text:
        return
    p = cell.add_paragraph() if new_line else cell.paragraphs[0]
    for i, line in enumerate(str(text).splitlines()):
        run = p.add_run()
        if i:
            run.add_break()
        run.add_text(line)
        run.font.size = size


def _rewrite(cell, change):
    """Change the text of a cell's paragraphs, keeping the look of the first run (boxes may span runs)."""
    for p in cell.paragraphs:
        new = change(p.text)
        if new != p.text and p.runs:
            p.runs[0].text = new
            for run in p.runs[1:]:
                run.text = ""


def _tick(cell, label):
    _rewrite(cell, lambda t: t.replace(f"{EMPTY} {label}", f"{TICK} {label}", 1))


def _page_field(run, name):
    for kind, text in (("begin", None), (None, name), ("end", None)):
        el = OxmlElement("w:fldChar" if kind else "w:instrText")
        if kind:
            el.set(qn("w:fldCharType"), kind)
        else:
            el.text = text
        run._r.append(el)


def _real_page_numbers(doc):
    """The form's header says "Page 1 of 1" as plain text; a long report has more pages."""
    for table in doc.sections[0].header.tables:
        for cell in {id(c._tc): c for row in table.rows for c in row.cells}.values():
            for p in cell.paragraphs:
                if p.text.strip() == "Page 1 of 1" and p.runs:
                    size = p.runs[0].font.size
                    for run in p.runs[1:]:
                        run.text = ""
                    p.runs[0].text = "Page "
                    for text, field in (("", "PAGE"), (" of ", ""), ("", "NUMPAGES")):
                        run = p.add_run(text)
                        run.font.size = size
                        if field:
                            _page_field(run, field)


def build_document(r):
    doc = Document(str(BASE))
    t = doc.tables
    _real_page_numbers(doc)
    if r.ir_no:
        _rewrite(t[0].rows[0].cells[1], lambda _: r.ir_no)
    _put(t[0].rows[0].cells[3], _day(r.received_on) if r.source == IR.PAPER else _moment(r.submitted_at))
    # Part A
    a = t[2].rows
    _put(a[0].cells[1], _day(r.occurred_on))
    _put(a[0].cells[3], _clock(r.occurred_time))
    _put(a[1].cells[1], r.area_text)
    _put(a[1].cells[3], _day(r.received_on) if r.source == IR.PAPER else _moment(r.submitted_at))
    _tick(a[2].cells[1], r.person)
    _put(a[3].cells[1], r.patient_case_no)
    _put(a[3].cells[3], " / ".join(x for x in (r.patient_age, r.patient_sex) if x))
    _put(a[4].cells[1], r.person_role)
    _put(a[4].cells[3], r.person_unit)
    # Part B
    for row in t[4].rows:
        for cell in row.cells:
            for name in r.types_list:
                if cell.text.strip().startswith(f"{EMPTY} {name}"):
                    _tick(cell, name)
            if r.other_type and "Other:" in cell.text:
                _rewrite(cell, lambda text: f"{TICK} Other: {r.other_type}")
    # Part C
    for row, text in zip(t[6].rows, (r.what_happened, r.immediate_action)):
        _put(row.cells[0], text, new_line=True)
    for i, (key, label) in enumerate(NOTIFIED):
        if key in r.notified:
            _tick(t[7].rows[0].cells[i], label)
            at = _clock(rules.parse_time(r.notified[key]))
            if at:
                _rewrite(t[7].rows[1].cells[i], lambda _: f"Time: {at}")
    _tick(t[8].rows[0].cells[1], r.initial_harm)
    kept = {IR.YES: "Yes", IR.NO: "No", IR.NA: "Not applicable"}.get(r.item_kept)
    if kept:
        _tick(t[8].rows[1].cells[1], kept)
    if r.item_kept_text:
        _rewrite(t[8].rows[1].cells[1], lambda text: text.split("Item:")[0] + f"Item: {r.item_kept_text}")
    # Part D
    d = t[10].rows
    if r.reporter_id:
        _put(d[0].cells[1], r.reporter.full_name)
        _put(d[0].cells[3], r.reporter.position or "")
    else:
        _put(d[0].cells[1], "Anonymous")
    _put(d[1].cells[3], _day(r.received_on) if r.source == IR.PAPER else _day(timezone.localtime(r.submitted_at)))
    # Part E
    _put(t[12].rows[0].cells[0], r.head_comments, new_line=True)
    if r.head_by_id:
        pos = actor_position(r.head_by)
        _put(t[13].rows[0].cells[1], actor_name(r.head_by) + (f", {pos}" if pos else ""))
        _put(t[13].rows[0].cells[3], _day(timezone.localtime(r.head_at)))
    # Part F
    if r.is_logged:
        f = t[15].rows
        _put(f[0].cells[1], r.category)
        _put(f[0].cells[3], r.harm)
        _put(f[1].cells[1], str(r.severity or ""))
        if r.severity:
            _tick(f[1].cells[2], "Yes" if r.sentinel else "No")
        level = rules.review_level(r)
        if level:
            _tick(f[2].cells[1], {rules.TREND: "Trend only"}.get(level, level))
        _put(f[2].cells[3], r.sir_no)
        if r.severity:
            _tick(f[3].cells[1], r.external)
        if r.disclosed:
            _tick(f[3].cells[3], r.disclosed)
        _put(f[4].cells[1], _day(r.closed_on))
    # The writing space shrinks with a long report, so an ordinary one still fits on one page.
    if len(r.what_happened) + len(r.immediate_action) + len(r.head_comments) > 700:
        for row in (*t[6].rows, *t[12].rows):
            row.height, row.height_rule = Pt(24), WD_ROW_HEIGHT_RULE.AT_LEAST
    p = doc.sections[0].footer.paragraphs[0]
    run = p.add_run(f"{branding.short()}  |  {r.reference}  |  printed {_moment(timezone.now())}")
    run.font.size, run.font.color.rgb = Pt(7), RGBColor(0x55, 0x55, 0x55)
    if getattr(settings, "TEST_SYSTEM", False):
        run = p.add_run("     TEST SYSTEM PRINTOUT - NOT A VALID F01")
        run.font.size, run.font.color.rgb, run.bold = Pt(8), RGBColor(0xC9, 0x36, 0x3E), True
    return doc


def render_pdf(r):
    return docx_to_pdf(build_document(r), "10F01 Incident Report Form")
