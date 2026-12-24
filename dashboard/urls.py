from django.urls import path

from . import views, views_v2

app_name = "dashboard"

urlpatterns = [
    # With DASHBOARD_V2 off, "" is today's page and every v2 URL answers 404.
    path("", views.dashboard_entry, name="dashboard_home"),
    path("classic/", views.dashboard_home, name="dashboard_classic"),
    path("reports/leave-balances/", views.leave_balance_report, name="leave_balance_report"),
    path("reports/application-summary/", views.application_summary_report, name="application_summary_report"),
    # Executive Dashboard v2 (owner decision 2026-12-11).
    path("d/safety/", views_v2.domain_page, {"domain": "safety"}, name="safety"),  # menu link of the PSO
    path("d/<str:domain>/", views_v2.domain_page, name="v2_domain"),
    path("list/<str:measure_id>/", views_v2.measure_list, name="v2_list"),
    path("trends/", views_v2.trends, name="v2_trends"),
    path("dictionary/", views_v2.dictionary, name="v2_dictionary"),
    path("actions/", views_v2.actions, name="v2_actions"),
    path("actions/<int:pk>/", views_v2.action_detail, name="v2_action"),
    path("actions/quick/", views_v2.actions_quick, name="v2_actions_quick"),
    path("gaps/<str:kind>/", views_v2.gaps_list, name="v2_gaps"),
    path("settings/", views_v2.settings_page, name="v2_settings"),
    path("access-log/", views_v2.access_log_page, name="v2_access_log"),
]
