"""HR Documents, staff side (plan stage D2). Staff see only the current revision of a document that is not
retired and whose level allows them (D1 = A, D9 = B). Anything else answers "not found", so nobody learns
that a restricted document exists. Downloads go through these checks; files have no public address and
reading or downloading is never logged."""

from accounts import branding
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from employees.permissions import get_acting_employee

from . import rules
from .models import HRDocument
from .views_manage import file_response

TABS = {"policies": ("Policies and Manuals", HRDocument.POLICY_KINDS),
        "forms": ("Forms and Templates", HRDocument.FORM_KINDS)}


def _visible_qs(acting):
    return HRDocument.objects.filter(retired_on__isnull=True, visibility__in=rules.levels_for(acting)) \
        .prefetch_related("revisions")


def _with_current(docs, today):
    rows = []
    for d in docs:
        revs = list(d.revisions.all())
        cur = rules.current_revision(d, today, revs)
        if cur:
            rows.append({"doc": d, "rev": cur})
    return rows


@login_required
def library(request):
    acting = get_acting_employee(request.user)
    today = timezone.localdate()
    tab = request.GET.get("tab") if request.GET.get("tab") in TABS else "policies"
    q = request.GET.get("q", "").strip()
    category = request.GET.get("category", "")
    base = _visible_qs(acting)
    counts = {key: len(_with_current(base.filter(kind__in=kinds), today)) for key, (_, kinds) in TABS.items()}
    docs = base.filter(kind__in=TABS[tab][1])
    if q:
        docs = docs.filter(Q(title__icontains=q) | Q(code__icontains=q))
    if category:
        docs = docs.filter(category=category)
    rows = _with_current(docs.select_related("parent"), today)
    if tab == "policies":
        visible_ids = {d.pk for d in base}
        child_counts = {}
        for c in HRDocument.objects.filter(parent__in=[r["doc"] for r in rows], pk__in=visible_ids) \
                .prefetch_related("revisions"):
            if rules.current_revision(c, today):
                child_counts[c.parent_id] = child_counts.get(c.parent_id, 0) + 1
        for r in rows:
            r["children"] = child_counts.get(r["doc"].pk, 0)
    return render(request, "hrdocs/library.html", {
        "rows": rows, "tab": tab, "tabs": [(k, v[0], counts[k]) for k, v in TABS.items()], "q": q,
        "category": category, "categories": getattr(settings, "HR_DOCUMENT_CATEGORIES", []),
        "is_hr": rules.is_hr(acting),
    })


def _staff_document(request, pk):
    acting = get_acting_employee(request.user)
    doc = get_object_or_404(HRDocument.objects.select_related("parent"), pk=pk)
    revs = list(doc.revisions.all())
    if not rules.staff_may_see(doc, acting, revisions=revs):
        raise Http404("No such document.")
    return acting, doc, rules.current_revision(doc, revisions=revs)


@login_required
def document(request, pk):
    acting, doc, rev = _staff_document(request, pk)
    today = timezone.localdate()
    related = _with_current(_visible_qs(acting).filter(parent=doc).order_by("title"), today)
    parent = None
    if doc.parent_id and rules.staff_may_see(doc.parent, acting):
        parent = doc.parent
    return render(request, "hrdocs/document.html", {"doc": doc, "rev": rev, "related": related, "parent": parent,
                                                    "is_hr": rules.is_hr(acting)})


@login_required
def current_file(request, pk):
    """The current revision's file, untouched: PDFs open in the browser, DOCX/XLSX download."""
    _, doc, rev = _staff_document(request, pk)
    if doc.online_page:
        raise Http404(f"This form is filed in {branding.short()}.")
    return file_response(rev)
