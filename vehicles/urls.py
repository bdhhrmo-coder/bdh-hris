from django.urls import path

from . import views

app_name = "vehicles"

urlpatterns = [
    path("", views.my_list, name="mine"),
    path("new/", views.new, name="new"),
    path("approvals/", views.approvals, name="approvals"),
    path("board/", views.board, name="board"),
    path("trips/", views.trips, name="trips"),
    path("report/", views.report, name="report"),
    path("<int:pk>/slip/", views.slip, name="slip"),
    path("ambulance/", views.ambulance, name="ambulance"),
    path("ambulance/new/", views.ambulance_new, name="ambulance_new"),
    path("ambulance/note/", views.ambulance_note, name="ambulance_note"),
    path("setup/", views.settings_page, name="settings"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/act/", views.act, name="act"),
    path("<int:pk>/edit/", views.edit, name="edit"),
]
