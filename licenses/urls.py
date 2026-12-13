from django.urls import path

from . import views

app_name = "licenses"

urlpatterns = [
    path("", views.register, name="register"),
    path("types/", views.types, name="types"),
]
