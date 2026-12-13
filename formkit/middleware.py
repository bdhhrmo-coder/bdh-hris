"""Delete a form's draft once the form it belongs to is submitted successfully (Part C).

The page adds fk_draft_id to the POST when a draft exists. Every form view redirects after a successful
save and re-shows the page (200) when the module's own checks refuse it, so a redirect = submitted. Only
the owner's own draft is touched; the module's view and rules are not involved."""


class DraftCleanupMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.method == "POST" and 300 <= response.status_code < 400:
            draft_id = request.POST.get("fk_draft_id", "")
            user = getattr(request, "user", None)
            if draft_id.isdigit() and getattr(user, "is_authenticated", False):
                from .models import FormDraft
                FormDraft.objects.filter(pk=int(draft_id), owner=user).delete()
        return response
