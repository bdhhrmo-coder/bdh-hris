from django.conf import settings
from django.contrib import messages
from django.contrib.auth.views import LoginView, LogoutView, PasswordChangeView
from django.shortcuts import redirect
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme

from .forms import BDHAuthenticationForm

SESSION_EXPIRED_MESSAGE = "Session expired. Please log in again."

# Owner 2026-12-10 (presentation only): a one-time cookie set by Log out so the login page shows the thank-you
# message once; and a session key telling Home to show the welcome on the first login of the day.
GOODBYE_COOKIE = "kg_signed_out"
WELCOME_SESSION_KEY = "kg_welcome"

def landing_url(user):
    """Where a signed-in person starts: the homepage, for every role
    (Batch 4, owner decision 2026-10-09). The Dashboard stays as the
    analytics page."""
    return reverse("homepage:home")


def home(request):
    """'/' (and /hris/): signed in -> your landing page, otherwise the login page."""
    if request.user.is_authenticated:
        return redirect(landing_url(request.user))
    return redirect("login")


def csrf_failure(request, reason=""):
    """
    Replaces Django's "403 Forbidden - CSRF verification failed" page
    (CSRF_FAILURE_VIEW). That page appeared when someone submitted a login
    form loaded long ago (from browser history, the Back button, or a tab
    left open) whose security token had expired. Now they simply get a
    fresh login page with a short message, or, if they are still signed
    in, are sent back to the page they came from.
    """
    if request.user.is_authenticated:
        messages.warning(request, "This page had expired. Please try again.")
        back = request.META.get("HTTP_REFERER", "")
        if back and url_has_allowed_host_and_scheme(back, allowed_hosts={request.get_host()}):
            return redirect(back)
        return redirect(landing_url(request.user))
    messages.warning(request, SESSION_EXPIRED_MESSAGE)
    return redirect("login")


class BDHLoginView(LoginView):
    """
    Drop-in replacement for the default auth LoginView (still used for
    /login/ in bdh_hris/urls.py) — adds the "Remember me" behavior the
    redesigned login page (2026-09-28) needs. Everything else (session
    auth, CSRF, redirect handling) is unchanged Django.
    """

    form_class = BDHAuthenticationForm
    template_name = "registration/login.html"
    redirect_authenticated_user = True

    REMEMBER_ME_SECONDS = 60 * 60 * 24 * 14  # 2 weeks

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["login_banner"] = getattr(settings, "LOGIN_BANNER_IMAGE", "")  # Batch 9: display only
        context["hris_version"] = getattr(settings, "HRIS_VERSION", "")
        context["signed_out"] = getattr(self, "signed_out", False)
        return context

    def get_redirect_url(self):
        """Always the homepage after logging in (owner, 2026-12-06: "every time the employee logs in, it will
        land on the homepage"). A ?next= page (a bookmark, or the page open when the session timed out) is no
        longer followed; the person goes on from Home. Replaces "return to the ?next= page" (Batch 2)."""
        return ""

    def get_default_redirect_url(self):
        return landing_url(self.request.user)

    def get(self, request, *args, **kwargs):
        # Say why the login page is showing. A leftover session cookie with
        # no signed-in user means the session timed out (a normal logout
        # deletes the cookie); a ?next= alone means an inner-page bookmark.
        # The thank-you message shows only right after Log out (one-time cookie), never after a timeout.
        self.signed_out = False
        if not request.user.is_authenticated:
            if request.COOKIES.get(GOODBYE_COOKIE) and not request.COOKIES.get(settings.SESSION_COOKIE_NAME):
                self.signed_out = True
            elif request.COOKIES.get(settings.SESSION_COOKIE_NAME):
                messages.warning(request, SESSION_EXPIRED_MESSAGE)
            elif request.GET.get("next"):
                messages.info(request, "Please log in to continue.")
        response = super().get(request, *args, **kwargs)
        if request.COOKIES.get(GOODBYE_COOKIE):
            response.delete_cookie(GOODBYE_COOKIE)  # once only: a reload shows the plain login page
        return response

    def form_invalid(self, form):
        response = super().form_invalid(form)
        response.context_data["login_failed"] = True  # the card gives one small shake (display only)
        return response

    def form_valid(self, form):
        # Welcome overlay on Home (owner 2026-12-10): the first login of the day only (judged from the previous
        # login time, before Django updates it), and never when the person came from a ?next= link.
        user = form.get_user()
        previous = user.last_login
        first_today = previous is None or timezone.localdate(previous) != timezone.localdate()
        came_from_link = bool(self.request.POST.get("next") or self.request.GET.get("next"))
        response = super().form_valid(form)
        if first_today and not came_from_link:
            self.request.session[WELCOME_SESSION_KEY] = True
        if form.cleaned_data.get("remember_me"):
            # Never longer than the session timeout setting (rebrand-1 work order, 2026-12-09: shared ward PCs).
            self.request.session.set_expiry(min(self.REMEMBER_ME_SECONDS, settings.SESSION_COOKIE_AGE))
        else:
            self.request.session.set_expiry(0)  # expires when the browser closes
        return response


class BDHLogoutView(LogoutView):
    """Django's logout (POST only, unchanged) plus a one-time cookie so the login page says thank you once."""

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        response.set_cookie(GOODBYE_COOKIE, "1", max_age=60, httponly=True, samesite="Lax")
        return response


class BDHPasswordChangeView(PasswordChangeView):
    """Change password (any logged-in user). Also the page a person is sent
    to when their account has a temporary password (Employee.
    must_change_password, set by the employee import) - saving a new
    password here clears that flag."""

    template_name = "registration/password_change.html"
    success_url = reverse_lazy("homepage:home")  # owner 2026-12-06: Home after login, incl. the first password change

    def form_valid(self, form):
        response = super().form_valid(form)
        employee = getattr(self.request.user, "employee", None)
        if employee is not None and employee.must_change_password:
            employee.must_change_password = False
            employee.save(update_fields=["must_change_password", "updated_at"])
        messages.success(self.request, "Your password has been changed.")
        return response


def help_page(request, template_name="registration/help_it_support.html"):
    """Public IT Support and Privacy Notice page (p1-login, owner text of
    2026-11-29). Contacts come from settings.HELP_CONTACTS (.env), never from
    the code. No login needed; nothing is collected or stored."""
    from django.shortcuts import render

    return render(request, template_name, {"contacts": getattr(settings, "HELP_CONTACTS", {})})


def pms_notice_context():
    """Contacts and the approval history of the PMS Privacy Notice (settings.PMS_PRIVACY_NOTICE). Names come
    from the server .env; dates are turned into date objects for the template."""
    from datetime import date

    contacts = getattr(settings, "HELP_CONTACTS", {})
    notice = getattr(settings, "PMS_PRIVACY_NOTICE", {"effective": "2026-12-04", "history": []})
    history = []
    for step in notice["history"]:
        name = contacts.get(step["name_from"], "") if step.get("name_from") else step.get("name", "")
        history.append({"step": step["step"], "position": step["position"], "name": name,
                        "date": date.fromisoformat(step["date"])})
    return {"contacts": contacts,
            "pms_notice": {"effective": date.fromisoformat(notice["effective"]), "history": history}}


def help_privacy_pms(request):
    """Public Privacy Notice for the Performance Management System (owner decision 2026-12-07, 1 = B).
    Linked from the help pages, Help & Support and the "Before you rate" step. Nothing is stored."""
    from django.shortcuts import render

    return render(request, "registration/help_privacy_pms.html", pms_notice_context())


# -- Homepage plan Stage 1 (owner, 2026-12-06) -----------------------------------------------------

def settings_page(request):
    """Settings: Appearance (light / dark / device), Change password (link to the existing page) and the
    profile photo (the existing upload / change / remove). Nothing new is stored here."""
    from django.shortcuts import render

    from employees.models import EmployeePhoto
    from employees.permissions import get_acting_employee

    me = get_acting_employee(request.user)
    return render(request, "accounts/settings.html", {
        "me": me,
        "has_photo": me is not None and EmployeePhoto.objects.filter(employee=me).exists(),
        "photo_max_mb": getattr(settings, "PROFILE_PHOTO_MAX_MB", 2),
    })


def help_support(request):
    """Help & Support inside the HRMS: two blocks, HR assistance and IT Support. Same contacts as the public
    help page (settings.HELP_CONTACTS from the server .env; blank shows "[to be confirmed]")."""
    from django.shortcuts import render

    return render(request, "accounts/help_support.html", {"contacts": getattr(settings, "HELP_CONTACTS", {})})
