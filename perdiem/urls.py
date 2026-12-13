from django.urls import path

from . import views

app_name = "perdiem"

urlpatterns = [
    path("", views.tracker, name="tracker"),
    path("mine/", views.mine, name="mine"),
]
