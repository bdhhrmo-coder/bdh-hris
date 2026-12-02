from django.urls import path

from . import deduction_views, monitoring_views, plan_views, result_views, views
from .availability import in_use_required as u

app_name = "performance"

# Every page except Setup and Deduction Criteria waits for the start date (availability.py, 2026-12-02).

urlpatterns = [
    path("setup/", views.setup, name="setup"),
    path("periods/", u(views.periods), name="periods"),
    path("periods/<int:pk>/", u(views.period_detail), name="period"),
    path("periods/all/<str:what>/", u(views.periods_bulk), name="periods_bulk"),
    path("tasks/", u(views.tasks), name="tasks"),
    path("rate/<int:pk>/", u(views.rate), name="rate"),
    path("rate/<int:pk>/autosave/", u(views.rate_autosave), name="rate_autosave"),
    path("deduction-criteria/", deduction_views.criteria, name="deduction_criteria"),
    path("results/", u(result_views.my_results), name="my_results"),
    path("results/<int:pk>/", u(result_views.result_detail), name="result"),
    path("results/<int:pk>/score-sheet/", u(result_views.score_sheet), name="score_sheet"),
    path("cosp-form/<int:pk>/", u(result_views.cosp_form), name="cosp_form"),
    path("reviews/", u(result_views.reviews), name="reviews"),
    path("plans/", u(plan_views.plans), name="plans"),
    path("plans/<int:pk>/", u(plan_views.plan), name="plan"),
    path("incidents/", u(deduction_views.incidents), name="incidents"),
    path("incidents/register/", u(deduction_views.register), name="register"),
    path("incidents/<int:pk>/", u(deduction_views.incident), name="incident"),
    path("monitoring/", u(monitoring_views.monitoring), name="monitoring"),
    path("monitoring/rr-feed/", u(monitoring_views.rr_feed), name="rr_feed"),
    path("report/", u(monitoring_views.report), name="report"),
    path("report/renewal/", u(monitoring_views.renewal), name="renewal"),
]
