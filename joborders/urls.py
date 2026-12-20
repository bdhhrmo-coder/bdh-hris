from django.urls import path

from . import views

app_name = "joborders"

urlpatterns = [
    path("", views.my_list, name="mine"),
    path("new/", views.new, name="new"),
    path("due-preview/", views.due_preview, name="due_preview"),
    path("approvals/", views.approvals, name="approvals"),
    path("queue/", views.queue, name="queue"),
    path("report/", views.report, name="report"),
    path("pm/", views.pm_list, name="pm"),
    path("pm/new/", views.pm_edit, name="pm_new"),
    path("pm/<int:pk>/", views.pm_edit, name="pm_edit"),
    path("pm/<int:pk>/act/", views.pm_act, name="pm_act"),
    path("settings/", views.settings_page, name="settings"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/act/", views.act, name="act"),
    path("<int:pk>/edit/", views.edit, name="edit"),
    path("<int:pk>/print/", views.print_f47, name="print"),
]
