"""Light / dark mode (Part 1c, owner plan 2026-11-29). Display only."""

from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .models import UserPreference


def theme_for(user):
    if user is None or not user.is_authenticated:
        return UserPreference.LIGHT
    pref = UserPreference.objects.filter(user=user).only("theme").first()
    return pref.theme if pref else UserPreference.LIGHT


def ui_theme(request):
    """Context processor: `ui_theme` for <html data-theme> and the choices for the profile page."""
    return {"ui_theme": theme_for(getattr(request, "user", None)), "ui_theme_choices": UserPreference.THEMES}


@login_required
@require_POST
def set_theme(request):
    value = request.POST.get("theme")
    if value in dict(UserPreference.THEMES):
        UserPreference.objects.update_or_create(user=request.user, defaults={"theme": value})
    nxt = request.POST.get("next", "")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        return redirect(nxt)
    return redirect("homepage:home")
