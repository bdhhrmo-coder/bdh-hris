from django.urls import path

from . import views

app_name = "vehicles"

urlpatterns = [
    path("", views.my_list, name="mine"),
    path("new/", views.new, name="new"),
    path("approvals/", views.approvals, name="approvals"),
    path("board/", views.board, name="board"),
    path("trips/", views.trips, name="trips"),
    path("setup/", views.settings_page, name="settings"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/act/", views.act, name="act"),
    path("<int:pk>/edit/", views.edit, name="edit"),
]
