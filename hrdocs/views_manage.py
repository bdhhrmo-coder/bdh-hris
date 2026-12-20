"""Manage HR Documents (HR side, plan stage D1). HR Processors and HR Administrators add documents and
upload revisions as drafts; only an HR Administrator publishes, retires, restores or changes visibility
(D2 = A). Nothing is ever deleted."""

from accounts import branding
import re
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from employees.permissions import get_acting_employee

from . import rules, services
from .forms import DocumentForm, ReasonForm, RevisionForm
from .models import HRDocument, HRDocumentRevision as Rev

KEEP_FOR_NEXT = ("category", "owner", "visibility", "approved_by", "approval_reference")


def _hr(request):
    acting = get_acting_employee(request.user)
    if not rules.is_hr(acting):
        raise PermissionDenied("Only HR manages HR Documents.")
    return acting


def _hr_admin(request):
    acting = _hr(request)
    if not rules.is_hr_admin(acting):
        raise PermissionDenied("Only an HR Administrator may do this.")
    return acting


def download_name(rev):
    doc = rev.document
    base = " ".join(p for p in [doc.code, f"Rev {rev.revision}" if rev.revision else "", "-", doc.title] if p)
    base = re.sub(r'[\\/:*?"<>|\r\n]+', " ", base).strip()
    return f"{base[:150]}.{rev.file_type.lower()}"


def file_response(rev):
    if not rev.file:
        raise Http404("No file.")
    try:
        handle = rev.file.open("rb")
    except FileNotFoundError:
        raise Http404("The file is missing on the server. Tell ICTU.")
    resp = FileResponse(handle, as_attachment=rev.file_type != Rev.PDF, filename=download_name(rev))
    resp["Cache-Control"] = "private, no-store"
    return resp


@login_required
def manage_list(request):
    acting = _hr(request)
    today = timezone.localdate()
    docs = HRDocument.objects.prefetch_related("revisions").select_related("parent")
    q = request.GET.get("q", "").strip()
    if q:
        docs = docs.filter(Q(title__icontains=q) | Q(code__icontains=q))
    kind = request.GET.get("kind", "")
    if kind in dict(HRDocument.KIND_CHOICES):
        docs = docs.filter(kind=kind)
    vis = request.GET.get("visibility", "")
    if vis in dict(HRDocument.VISIBILITY_CHOICES):
        docs = docs.filter(visibility=vis)
    want = request.GET.get("status", "")
    rows = []
    for d in docs:
        revs = list(d.revisions.all())
        state = rules.document_state(d, today, revs)
        if want and state != want:
            continue
        current = rules.current_revision(d, today, revs)
        latest = max(revs, key=lambda r: r.uploaded_at) if revs else None
        rows.append({"doc": d, "state": state, "current": current, "latest": latest,
                     "scheduled": rules.scheduled_revisions(d, today, revs),
                     "drafts": [r for r in revs if r.status == Rev.DRAFT]})
    return render(request, "hrdocs/manage_list.html", {
        "rows": rows, "q": q, "kind": kind, "visibility": vis, "status": want,
        "kinds": HRDocument.KIND_CHOICES, "levels": HRDocument.VISIBILITY_CHOICES,
        "states": ["Draft", "Scheduled", "Current", "Retired", "Nothing published"],
        "is_admin": rules.is_hr_admin(acting), "total": HRDocument.objects.count(),
    })


@login_required
def document_add(request):
    """A new document with its first revision. "Save and add another" keeps category, owner, visibility,
    approver and approval reference filled in (decision D8: documents are loaded one by one)."""
    acting = _hr(request)
    is_admin = rules.is_hr_admin(acting)
    action = request.POST.get("action", "draft")
    publishing = action == "publish"
    if publishing and not is_admin:
        raise PermissionDenied("Only an HR Administrator may publish.")
    if request.method == "POST":
        dform = DocumentForm(request.POST)
        kind = request.POST.get("kind")
        online = bool(request.POST.get("online_page"))
        rform = RevisionForm(request.POST, request.FILES, kind=kind, online=online, publishing=publishing,
                             prefix="rev")
        if dform.is_valid() and rform.is_valid():
            with transaction.atomic():
                doc = dform.save(commit=False)
                doc.created_by = request.user
                doc.save()
                services.log(doc, "add", request.user, note=f"{doc.get_kind_display()}; visible to "
                             f"{doc.get_visibility_display()}")
                rev = rform.save_revision(doc, request.user)
                services.log(doc, "upload", request.user, rev, f"Rev {rev.revision}"
                             + (f" ({rev.file_type}, {rev.original_name})" if rev.file else f" (filed in {branding.short()})"))
                if publishing:
                    services.publish(rev, request.user)
            messages.success(request, f"Saved: {doc}." + (" Published." if publishing else " Saved as a draft."))
            if action == "another":
                keep = {k: request.POST.get(k) or request.POST.get(f"rev-{k}", "") for k in KEEP_FOR_NEXT}
                return redirect(reverse("hrdocs:add") + "?" + urlencode({k: v for k, v in keep.items() if v}))
            return redirect("hrdocs:manage_document", doc.pk)
    else:
        initial = {k: request.GET[k] for k in ("category", "owner", "visibility") if request.GET.get(k)}
        dform = DocumentForm(initial=initial)
        rform = RevisionForm(prefix="rev", initial={k: request.GET[k] for k in ("approved_by", "approval_reference")
                                                    if request.GET.get(k)})
    ctx = {"dform": dform, "rform": rform, "is_admin": is_admin, "adding": True}
    from formkit.spec import enabled
    if not enabled("hrdoc"):
        return render(request, "hrdocs/document_form.html", ctx)
    # Kaagapay form framework (three panes): same two forms, buttons and POST; new layout only.
    from dataclasses import replace

    from django.utils.html import format_html

    from formkit.spec import formkit_context

    from .formspec import ADD_SPEC
    back = reverse("hrdocs:manage")
    ctx["form"] = dform
    ctx.update(formkit_context(replace(ADD_SPEC, breadcrumb=(("Manage HR Documents", back), ("Add a document", None))),
                               dform, more_forms=(rform,), cancel_url=back,
                               status_html=format_html('<span class="badge fk-badge-new">New, not yet saved</span>')))
    return render(request, "hrdocs/document_add_fk.html", ctx)


@login_required
def manage_document(request, pk):
    acting = _hr(request)
    doc = get_object_or_404(HRDocument.objects.select_related("parent"), pk=pk)
    today = timezone.localdate()
    revs = list(doc.revisions.select_related("uploaded_by__employee", "published_by__employee"))
    current = rules.current_revision(doc, today, revs)
    rev_rows = [{"rev": r, "state": rules.revision_state(r, current, today),
                 "replaced_on": rules.replaced_on(r, revs, today), "problems": services.publish_problems(r)}
                for r in sorted(revs, key=lambda r: (r.effective_date or today, r.uploaded_at), reverse=True)]
    announce = None
    if current and rules.is_hr_admin(acting):
        from urllib.parse import urlencode as _enc

        announce = reverse("announcements:create") + "?" + _enc({
            "announcement_type": "POLICY", "title": doc.title,
            "reference_no": current.approval_reference,
            "summary": f"{doc.get_kind_display()} {doc.code} revision {current.revision}, effective "
                       f"{current.effective_date:%B %d, %Y}. See HR Documents in " + branding.short() + " for the current copy."})
    return render(request, "hrdocs/manage_document.html", {
        "announce": announce,
        "doc": doc, "state": rules.document_state(doc, today, revs), "rev_rows": rev_rows, "current": current,
        "children": doc.children.order_by("title"), "is_admin": rules.is_hr_admin(acting),
        "history": doc.actions.select_related("acted_by__employee", "revision")[:200],
        "reason_form": ReasonForm(),
    })


@login_required
def document_edit(request, pk):
    acting = _hr(request)
    doc = get_object_or_404(HRDocument, pk=pk)
    is_admin = rules.is_hr_admin(acting)
    before = {f: getattr(doc, f) for f in DocumentForm.Meta.fields}
    if request.method == "POST":
        form = DocumentForm(request.POST, instance=doc, can_change_visibility=is_admin)
        if form.is_valid():
            if form.cleaned_data.get("online_page") and doc.revisions.exclude(file="").exclude(
                    status=Rev.WITHDRAWN).exists() and not before["online_page"]:
                messages.info(request, f"Staff will now be sent to the {branding.short()} page; the uploaded files stay kept for HR.")
            doc = form.save()
            changes = []
            for f in DocumentForm.Meta.fields:
                old, new = before[f], getattr(doc, f)
                if old != new and f != "visibility":
                    changes.append(f"{f}: {old or '-'} -> {new or '-'}")
            if changes:
                services.log(doc, "edit", request.user, note="; ".join(str(c) for c in changes))
            if before["visibility"] != doc.visibility:
                services.log(doc, "visibility", request.user,
                             note=f"{dict(HRDocument.VISIBILITY_CHOICES)[before['visibility']]} -> "
                                  f"{doc.get_visibility_display()}")
            messages.success(request, "Details saved.")
            return redirect("hrdocs:manage_document", doc.pk)
    else:
        form = DocumentForm(instance=doc, can_change_visibility=is_admin)
    from formkit.spec import render_page

    from .formspec import EDIT_SPEC
    back = reverse("hrdocs:manage_document", args=[doc.pk])
    return render_page(request, "hrdoc", "hrdocs/document_form.html", {"dform": form, "doc": doc, "editing": True},
                       EDIT_SPEC, form, template="hrdocs/document_edit_fk.html", cancel_url=back, submit="Save details",
                       breadcrumb=(("Manage HR Documents", reverse("hrdocs:manage")), (doc.title, back),
                                   ("Edit details", None)))


@login_required
def revision_add(request, pk):
    """A new revision always creates a new file; the earlier ones are kept unchanged."""
    acting = _hr(request)
    doc = get_object_or_404(HRDocument, pk=pk)
    is_admin = rules.is_hr_admin(acting)
    if doc.retired_on:
        messages.error(request, "This document is retired. An HR Administrator must restore it first.")
        return redirect("hrdocs:manage_document", doc.pk)
    action = request.POST.get("action", "draft")
    publishing = action == "publish"
    if publishing and not is_admin:
        raise PermissionDenied("Only an HR Administrator may publish.")
    if request.method == "POST":
        form = RevisionForm(request.POST, request.FILES, document=doc, kind=doc.kind, online=bool(doc.online_page),
                            publishing=publishing, prefix="rev")
        if form.is_valid():
            with transaction.atomic():
                rev = form.save_revision(doc, request.user)
                services.log(doc, "upload", request.user, rev, f"Rev {rev.revision}"
                             + (f" ({rev.file_type}, {rev.original_name})" if rev.file else f" (filed in {branding.short()})"))
                if publishing:
                    services.publish(rev, request.user)
            messages.success(request, f"Revision {rev.revision} " + ("published." if publishing else "saved as a draft."))
            return redirect("hrdocs:manage_document", doc.pk)
    else:
        last = doc.revisions.filter(status=Rev.PUBLISHED).order_by("-effective_date").first()
        form = RevisionForm(prefix="rev", document=doc, kind=doc.kind, online=bool(doc.online_page),
                            initial={"approved_by": last.approved_by} if last else {})
    current = rules.current_revision(doc)
    from formkit.spec import render_page

    from .formspec import REVISION_SPEC
    back = reverse("hrdocs:manage_document", args=[doc.pk])
    return render_page(request, "hrdoc", "hrdocs/revision_form.html",
                       {"form": form, "doc": doc, "current": current, "is_admin": is_admin}, REVISION_SPEC, form,
                       template="hrdocs/revision_form_fk.html", cancel_url=back,
                       breadcrumb=(("Manage HR Documents", reverse("hrdocs:manage")), (doc.title, back),
                                   ("Upload a new revision", None)))


@login_required
@require_POST
def revision_publish(request, rev_pk):
    _hr_admin(request)
    rev = get_object_or_404(Rev.objects.select_related("document"), pk=rev_pk)
    problems = services.publish_problems(rev)
    if problems:
        messages.error(request, "Not published: " + " ".join(problems))
    else:
        services.publish(rev, request.user)
        messages.success(request, f"Revision {rev.revision} published.")
    return redirect("hrdocs:manage_document", rev.document_id)


@login_required
@require_POST
def revision_withdraw(request, rev_pk):
    _hr(request)
    rev = get_object_or_404(Rev.objects.select_related("document"), pk=rev_pk)
    if rev.status != Rev.DRAFT:
        messages.error(request, "Only a draft can be withdrawn. A published revision is replaced by a new one.")
    else:
        services.withdraw(rev, request.user, request.POST.get("reason", "").strip())
        messages.success(request, f"Draft revision {rev.revision} withdrawn (kept in the history).")
    return redirect("hrdocs:manage_document", rev.document_id)


@login_required
@require_POST
def document_retire(request, pk):
    _hr_admin(request)
    doc = get_object_or_404(HRDocument, pk=pk)
    form = ReasonForm(request.POST)
    if doc.retired_on:
        messages.error(request, "Already retired.")
    elif not form.is_valid():
        messages.error(request, "Type the reason it is retired. Nothing was changed.")
    else:
        services.retire(doc, request.user, form.cleaned_data["reason"])
        messages.success(request, "Retired. Staff no longer see it; HR keeps it with the reason.")
    return redirect("hrdocs:manage_document", doc.pk)


@login_required
@require_POST
def document_restore(request, pk):
    _hr_admin(request)
    doc = get_object_or_404(HRDocument, pk=pk)
    form = ReasonForm(request.POST)
    if not doc.retired_on:
        messages.error(request, "This document is not retired.")
    elif not form.is_valid():
        messages.error(request, "Type the reason it is restored. Nothing was changed.")
    else:
        services.restore(doc, request.user, form.cleaned_data["reason"])
        messages.success(request, "Restored.")
    return redirect("hrdocs:manage_document", doc.pk)


@login_required
def revision_file_hr(request, rev_pk):
    """HR opens any revision (drafts, superseded, withdrawn). Downloads are not logged."""
    _hr(request)
    return file_response(get_object_or_404(Rev.objects.select_related("document"), pk=rev_pk))


@login_required
def master_list(request):
    """The master list (Excel) for HR and internal audit. Exporting is not logged."""
    from django.http import HttpResponse

    from .masterlist import build

    _hr(request)
    today = timezone.localdate()
    resp = HttpResponse(build(today),
                        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="{branding.file_prefix()}_HR_Documents_Master_List_{today:%Y-%m-%d}.xlsx"'
    return resp
