"""Master list of HR documents (Excel), for HR and internal audit (plan stage D3).

One row per revision that was not withdrawn (drafts, scheduled, current, superseded), plus retired documents,
with its effective date, the date it was replaced and how long it is kept (3 years, Records Officer, Dec 6).
"""

from accounts import branding
import io

from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import rules
from .models import HRDocument, HRDocumentRevision as Rev

COLUMNS = [("Title", 40), ("Kind", 10), ("Code", 20), ("Revision", 9), ("Status", 12), ("Effective", 12),
           ("Replaced / retired on", 14), ("Keep until (3 years)", 14), ("Approved by", 22),
           ("Approval reference", 32), ("Kept by", 24), ("Category", 22), ("Visible to", 24),
           ("Belongs to", 34), (f"Filed in {branding.short()}", 22), ("Format", 8), ("Size (KB)", 10),
           ("Uploaded", 12), ("Uploaded by", 18), ("Published", 12), ("Published by", 18), ("Retired reason", 34)]


def _who(user):
    from accounts.processors import user_short_name

    return user_short_name(user) if user else ""


def build(today=None):
    today = today or timezone.localdate()
    wb = Workbook()
    ws = wb.active
    ws.title = "Master list"
    ws["A1"] = f"{branding.full()}: HR Documents master list, as of {today:%B %d, %Y}"
    ws["A1"].font = Font(name="Arial", bold=True, size=13, color="173D72")
    ws["A2"] = ("Staff see only the current revision. Superseded and retired versions are kept at least 3 years "
                "(Records Officer); " + branding.short() + " never deletes them.")
    ws["A2"].font = Font(name="Arial", size=9, italic=True)
    head = PatternFill("solid", fgColor="173D72")
    for i, (name, width) in enumerate(COLUMNS, start=1):
        c = ws.cell(row=4, column=i, value=name)
        c.font = Font(name="Arial", bold=True, color="FFFFFF", size=10)
        c.fill = head
        c.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = width
    r = 5
    docs = HRDocument.objects.select_related("parent").prefetch_related(
        "revisions__uploaded_by__employee", "revisions__published_by__employee").order_by("title", "pk")
    for d in docs:
        revs = [v for v in d.revisions.all() if v.status != Rev.WITHDRAWN]
        current = rules.current_revision(d, today, revs)
        for v in sorted(revs, key=lambda v: (v.effective_date or today, v.uploaded_at), reverse=True):
            state = rules.revision_state(v, current, today)
            replaced = rules.replaced_on(v, revs, today) if state == "Superseded" else None
            if d.retired_on and state in ("Current", "Superseded"):
                replaced = replaced or d.retired_on
                state = "Retired" if state == "Current" else state
            row = [d.title, d.get_kind_display(), d.code, v.revision, state, v.effective_date, replaced,
                   rules.keep_until(replaced), v.approved_by, v.approval_reference, d.owner, d.category,
                   d.get_visibility_display(), str(d.parent) if d.parent else "", d.online_label,
                   v.file_type, round(v.file_size / 1024) if v.file_size else None,
                   timezone.localtime(v.uploaded_at).date(), _who(v.uploaded_by),
                   timezone.localtime(v.published_at).date() if v.published_at else None, _who(v.published_by),
                   d.retired_reason if d.retired_on else ""]
            for i, value in enumerate(row, start=1):
                c = ws.cell(row=r, column=i, value=value)
                c.font = Font(name="Arial", size=10)
                if hasattr(value, "year"):
                    c.number_format = "yyyy-mm-dd"
            r += 1
        if not revs:
            ws.cell(row=r, column=1, value=d.title).font = Font(name="Arial", size=10)
            ws.cell(row=r, column=5, value="Retired" if d.retired_on else "Nothing published").font = Font(name="Arial", size=10)
            r += 1
    ws.freeze_panes = "B5"
    ws.auto_filter.ref = f"A4:{get_column_letter(len(COLUMNS))}{max(r - 1, 4)}"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
