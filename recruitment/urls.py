from django.urls import path

from . import plantilla_views as pv
from . import request_views as rv

app_name = "recruitment"

urlpatterns = [
    path("plantilla/", pv.plantilla_list, name="plantilla"),
    path("plantilla/<int:pk>/", pv.item_detail, name="item"),
    path("plantilla/load/", pv.import_copy, name="import"),
    path("plantilla/load/template/", pv.import_template, name="import_template"),
    path("plantilla/load/cancel/", pv.import_cancel, name="import_cancel"),
    path("requests/", rv.request_list, name="requests"),
    path("requests/new/", rv.request_new, name="request_new"),
    path("requests/<int:pk>/", rv.request_detail, name="request"),
    path("requests/<int:pk>/edit/", rv.request_edit, name="request_edit"),
    path("requests/<int:pk>/act/", rv.request_act, name="request_act"),
]
