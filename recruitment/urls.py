from django.urls import path

from . import applicant_views as av
from . import assessment_views as asv
from . import plantilla_views as pv
from . import posting_views as nv
from . import request_views as rv
from . import selection_views as sv
from . import appointment_views as amv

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
    path("postings/", nv.posting_list, name="postings"),
    path("postings/new/", nv.posting_new, name="posting_new"),
    path("postings/<int:pk>/", nv.posting_detail, name="posting"),
    path("postings/<int:pk>/edit/", nv.posting_edit, name="posting_edit"),
    path("postings/<int:pk>/act/", nv.posting_act, name="posting_act"),
    path("postings/<int:pk>/print/", nv.posting_print, name="posting_print"),
    path("postings/<int:pk>/receive/", av.receive, name="receive"),
    path("applicants/", av.applicant_list, name="applicants"),
    path("applicants/<int:pk>/", av.applicant_detail, name="applicant"),
    path("applications/<int:pk>/", av.application_detail, name="application"),
    path("applications/<int:pk>/act/", av.application_act, name="application_act"),
    path("postings/<int:pk>/assessment/", asv.assessment, name="assessment"),
    path("postings/<int:pk>/assessment/act/", asv.assessment_act, name="assessment_act"),
    path("postings/<int:pk>/shortlist/print/", asv.shortlist_print, name="shortlist_print"),
    path("applications/<int:pk>/rate/<int:member>/", asv.rate, name="rate"),
    path("applications/<int:pk>/screening/print/", av.screening_print, name="screening_print"),
    path("applications/<int:pk>/references/", sv.references, name="references"),
    path("applications/<int:pk>/references/act/", sv.reference_act, name="reference_act"),
    path("references/<int:pk>/print/", sv.reference_print, name="reference_print"),
    path("postings/<int:pk>/selection/", sv.selection, name="selection"),
    path("postings/<int:pk>/selection/act/", sv.selection_act, name="selection_act"),
    path("postings/<int:pk>/selection/print/<str:form>/", sv.deliberation_print, name="deliberation_print"),
    path("selections/", sv.selection_list, name="selections"),
    path("selections/<int:pk>/print/", sv.selection_print, name="selection_print"),
    path("selections/<int:pk>/appointment/", amv.appointment, name="appointment"),
    path("selections/<int:pk>/appointment/act/", amv.appointment_act, name="appointment_act"),
    path("selections/<int:pk>/appointment/f18/", amv.f18_print, name="f18_print"),
    path("appointments/", amv.appointment_list, name="appointments"),
]
