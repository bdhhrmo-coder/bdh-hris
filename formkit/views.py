"""Draft endpoints (Part C). Owner only; nothing here touches a module's records."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import drafts


def _same_site_path(request, url):
    return bool(url) and url.startswith("/") and url_has_allowed_host_and_scheme(
        url, allowed_hosts={request.get_host()}, require_https=request.is_secure())


def draft_info(d):
    return {"id": d.pk, "version": d.version,
            "saved": timezone.localtime(d.updated_at).strftime("%I:%M %p").lstrip("0"),
            "delete_on": drafts.delete_on(d).strftime("%b %d, %Y")}


@login_required
@require_POST
def save(request):
    key = request.POST.get("fk_draft_key", "")
    url = request.POST.get("fk_draft_url", "")
    if not drafts.offered(key) or not _same_site_path(request, url):
        return JsonResponse({"error": "Drafts are not available for this form."}, status=400)
    data = drafts.clean_data(request.POST)
    if drafts.too_big(data):
        return JsonResponse({"error": "This draft is too large to save."}, status=400)
    draft, conflict = drafts.save(request.user, key=key, title=request.POST.get("fk_draft_title", "Form"),
                                  url=url, data=data, draft_id=request.POST.get("fk_draft_id") or None,
                                  version=request.POST.get("fk_draft_version") or None)
    if conflict:
        return JsonResponse({"conflict": True}, status=409)
    return JsonResponse(draft_info(draft))


@login_required
@require_POST
def discard(request, pk):
    draft = drafts.live_for(request.user).filter(pk=pk).first()
    if draft is None:
        raise Http404("No such draft.")
    draft.delete()
    if request.headers.get("X-Requested-With") == "fetch":
        return JsonResponse({"ok": True})
    messages.success(request, "Draft discarded.")
    nxt = request.POST.get("next", "")
    if _same_site_path(request, nxt):
        return redirect(nxt)
    return redirect("menu_group", key="mine")
