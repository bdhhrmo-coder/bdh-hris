from django.urls import path

from . import views

app_name = "formkit"
urlpatterns = [
    path("drafts/save/", views.save, name="draft_save"),
    path("drafts/<int:pk>/discard/", views.discard, name="draft_discard"),
]
