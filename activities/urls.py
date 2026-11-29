from django.urls import path

from . import views

app_name = "activities"

urlpatterns = [
    path("", views.calendar_view, name="calendar"),
    path("manage/", views.manage, name="manage"),
    path("new/", views.create, name="create"),
    path("week-sheet/", views.week_sheet, name="week_sheet"),
    path("venues/", views.venues, name="venues"),
    path("venues/<int:pk>/", views.venue_edit, name="venue_edit"),
    path("<int:pk>/", views.detail, name="detail"),
    path("<int:pk>/edit/", views.edit, name="edit"),
    path("<int:pk>/cancel/", views.cancel, name="cancel"),
]
