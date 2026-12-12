from django.urls import path

from . import views

app_name = "homepage"

urlpatterns = [
    path("", views.home, name="home"),
    path("absent-today/", views.absent_list, name="absent_list"),
    path("pending-leave-cto/", views.pending_leave_list, name="pending_leave_list"),
    path("pending-applications/", views.pending_applications_list, name="pending_applications_list"),
    path("role/<slug:key>/", views.role_tab, name="role_tab"),  # Stage 3b (replaces the Stage 2 role block)
    path("my-requests/", views.my_requests_block, name="my_requests_block"),  # Stage 2 extra
    path("month-lists/", views.month_lists, name="month_lists"),  # fix-r3 item 5
    path("calendar/", views.calendar_block, name="calendar_block"),  # Stage 3a
]
