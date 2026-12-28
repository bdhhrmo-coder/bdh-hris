from django.urls import path

from . import views

app_name = "incidents"

urlpatterns = [
    path("", views.mine, name="mine"),
    path("new/", views.report_new, name="new"),
    path("area/", views.area, name="area"),
    path("log/", views.log, name="log"),
    path("log/print/", views.log_print, name="log_print"),
    path("paper/", views.paper_new, name="paper"),
    path("summary/", views.summary, name="summary"),
    path("settings/", views.focal_settings, name="settings"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/act/", views.act, name="act"),
    path("<int:pk>/classify/", views.classify, name="classify"),
    path("<int:pk>/correct/", views.correct, name="correct"),
    path("<int:pk>/f01/", views.f01_pdf, name="f01"),
]
