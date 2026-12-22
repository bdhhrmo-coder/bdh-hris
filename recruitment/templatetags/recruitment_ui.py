"""The Recruitment tab row: only the pages this person may open."""

from django import template
from django.urls import reverse

from employees.permissions import get_acting_employee

register = template.Library()


@register.simple_tag(takes_context=True)
def rec_tabs(context):
    from recruitment import applications as AP
    from recruitment import postings as PQ
    from recruitment import requests as RQ
    from recruitment.plantilla import sees_list

    request = context.get("request")
    acting = get_acting_employee(request.user) if request is not None else None
    tabs = []
    if sees_list(acting):
        tabs.append(("plantilla", "Plantilla List", reverse("recruitment:plantilla")))
    if RQ.sees_all(acting) or RQ.may_prepare_any(acting):
        tabs.append(("requests", "Recruitment Requests", reverse("recruitment:requests")))
    if PQ.sees_postings(acting):
        tabs.append(("postings", "Notices of Vacancy", reverse("recruitment:postings")))
    if AP.sees_applicants(acting):
        tabs.append(("applicants", "Applicants", reverse("recruitment:applicants")))
    return tabs
