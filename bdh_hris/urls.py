"""
URL configuration for bdh_hris project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.urls import include, path
from django.views.generic import RedirectView

from accounts import oic, oic_hr, roles_hr
from accounts.views import (BDHLoginView, BDHLogoutView, BDHPasswordChangeView, help_page, help_privacy_pms, help_support, home,
                            settings_page)
from employees.menu_views import menu_group
from accounts.theme import set_theme

def favicon(request):
    """Batch 11: browsers also ask for /favicon.ico directly. The icon's address is
    looked up when asked (not when the server starts), so commands such as
    "migrate" work even before "collectstatic" has listed the new icon."""
    from django.shortcuts import redirect
    from django.templatetags.static import static

    return redirect(static("images/favicon.ico"))


urlpatterns = [
    # Batch 2, Item 1: one permanent login link, /hris/login/. "/" , "/hris/"
    # and the old "/login/" all lead there (or, if already signed in, to
    # the person's landing page). The old /login/ keeps any ?next= so
    # existing bookmarks still work.
    path("", home, name="home"),
    path("hris/", home),
    path("hris/login/", BDHLoginView.as_view(), name="login"),
    # p1-login (owner plan 2026-11-29): public help pages linked from the login page.
    path("hris/help/it-support/", help_page, name="help_it_support"),
    path("hris/help/privacy/", help_page, {"template_name": "registration/help_privacy.html"}, name="help_privacy"),
    path("hris/help/privacy/performance/", help_privacy_pms, name="help_privacy_pms"),  # owner 2026-12-07
    path("hris/home/", include("homepage.urls")),
    path("hris/menu/<slug:key>/", menu_group, name="menu_group"),  # Part 1b card pages
    path("hris/theme/", set_theme, name="set_theme"),  # Part 1c light / dark mode
    path("hris/settings/", login_required(settings_page), name="settings_page"),  # homepage Stage 1
    path("hris/help/support/", login_required(help_support), name="help_support"),  # homepage Stage 1
    path("login/", RedirectView.as_view(pattern_name="login", permanent=False, query_string=True)),
    path("admin/", admin.site.urls),
    # Batch 11: browsers also ask for /favicon.ico directly; send them to the BDH logo icon.
    path("favicon.ico", favicon),
    # Batch 7: Officer-in-Charge screen (accounts/oic.py)
    path("oic/", oic.oic_home, name="oic_home"),
    path("oic/<int:pk>/end/", oic.oic_end, name="oic_end"),
    path("oic/hr/", oic_hr.oic_hr_home, name="oic_hr_home"),
    path("oic/<int:pk>/instruction/", oic_hr.oic_instruction, name="oic_instruction"),
    # User roles for the HR Administrator (owner 2026-12-23, accounts/roles_hr.py)
    path("hris/roles/", roles_hr.role_list, name="roles_hr_list"),
    path("hris/roles/<int:pk>/", roles_hr.role_detail, name="roles_hr_detail"),
    path("hris/roles/line/<int:pk>/end/", roles_hr.role_end, name="roles_hr_end"),
    path("employees/", include("employees.urls")),
    path("leave/", include("leave.urls")),
    path("cto/", include("cto.urls")),
    path("date-changes/", include("datechange.urls")),
    path("exchange/", include("exchange.urls")),
    path("attendance/", include("attendance.urls")),
    path("official-requests/", include("official_requests.urls")),
    path("documents/", include("documents.urls")),
    path("forms/", include("formkit.urls")),  # Part C drafts
    path("notifications/", include("notifications.urls")),
    path("dashboard/", include("dashboard.urls")),
    path("audit-log/", include("auditlog.urls")),
    path("logout/", BDHLogoutView.as_view(), name="logout"),
    path("password/change/", login_required(BDHPasswordChangeView.as_view()), name="password_change"),
    path("data-import/", include("dataimport.urls")),
    path("announcements/", include("announcements.urls")),
    path("activities/", include("activities.urls")),
    path("job-orders/", include("joborders.urls")),
    path("vehicles/", include("vehicles.urls")),
    path("incidents/", include("incidents.urls")),
    path("licenses/", include("licenses.urls")),
    path("recruitment/", include("recruitment.urls")),
    path("per-diem/", include("perdiem.urls")),
    path("hr-documents/", include("hrdocs.urls")),  # HR Documents (owner plan 2026-12-06)
    path("schedules/", include("schedules.urls")),
    path("out-on-pass/", include("outonpass.urls")),
    path("performance/", include("performance.urls")),
]
