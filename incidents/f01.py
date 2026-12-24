"""Incident Report Form BDH-ADM-AO-10F01 Rev 0, filled in from the record.

BDH's own blank form (printouts/assets/ao10f01_base.docx) is used as it is: values go in its cells and the
boxes that apply are ticked. PDF through LibreOffice. Two pages, as the form is laid out; a very long account
runs on and is never cut."""

from django.conf import settings
from django.utils import timezone
from docx import Document
from docx.shared import Cm, Pt, RGBColor

from accounts import branding
from leave.pdf_convert import docx_to_pdf
from printouts.stamps import actor_name, actor_position

from . import rules
from .models import NOTIFIED, IncidentReport as IR

BASE = settings.BASE_DIR / "printouts" / "assets" / "ao10f01_base.docx"
EMPTY, TICK = "☐", "☒"
VALUE = Pt(8.5)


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
        run.font.size, run.font.name = size, "Arial"


def _rewrite(cell, change):
    """Change the text of a cell's paragraphs, keeping the look of its main run (boxes may span runs)."""
    for p in cell.paragraphs:
        new = change(p.text)
        if new != p.text and p.runs:
            main = max(p.runs, key=lambda run: len(run.text))
            for run in p.runs:
                run.text = new if run._r is main._r else ""


def _tick(cell, label):
    _rewrite(cell, lambda t: t.replace(f"{EMPTY} {label}", f"{TICK} {label}", 1))


def build_document(r):
    doc = Document(str(BASE))
    t = doc.tables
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
    # The form puts Parts E and F on page 2. A long account uses up the blank writing space before it runs over.
    if len(r.what_happened) + len(r.immediate_action) > 600:
        for row in t[6].rows:
            row.height = Cm(1)
    p = doc.sections[0].footer.paragraphs[0]
    run = p.add_run(f"{branding.short()}  |  {r.reference}  |  printed {_moment(timezone.now())}")
    run.font.size, run.font.name, run.font.color.rgb = Pt(7), "Arial", RGBColor(0x55, 0x55, 0x55)
    if getattr(settings, "TEST_SYSTEM", False):
        run = p.add_run("     TEST SYSTEM PRINTOUT - NOT A VALID F01")
        run.font.size, run.font.color.rgb, run.bold = Pt(8), RGBColor(0xC9, 0x36, 0x3E), True
    return doc


def render_pdf(r):
    return docx_to_pdf(build_document(r), "10F01 Incident Report Form")
