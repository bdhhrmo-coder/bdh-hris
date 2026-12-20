"""Vehicles tab strip (UI refresh, 2026-12-12): two tabs, Ambulance and Dispatch, built from the person's own
sidebar entries (so they never show a page the menu hides) plus "Record trip" for those who may record."""
from django import template
from django.urls import reverse

register = template.Library()

AMBULANCE_URLS = ("vehicles:ambulance", "vehicles:ambulance_new")


@register.inclusion_tag("vehicles/_tabs.html", takes_context=True)
def vehicle_tabs(context, active="dispatch", sub=""):
    request = context.get("request")
    group = next((g for g in context.get("nav_groups") or [] if g["key"] == "vehicles"), None)
    if group is None or request is None:
        return {"show": False}
    amb_url = reverse("vehicles:ambulance")
    amb, disp = [], []
    for item in group["items"]:
        entry = {"label": item["label"], "url": item["url"], "count": item["count"]}
        (amb if item["url"].startswith(amb_url) else disp).append(entry)
    if amb:
        from employees.permissions import get_acting_employee

        from .. import access

        amb[0]["label"] = "Log"
        if access.may_record_ambulance(get_acting_employee(request.user)):
            amb.insert(0, {"label": "Record trip", "url": reverse("vehicles:ambulance_new"), "count": 0,
                           "primary": True})
    path = request.path
    for e in amb + disp:
        e["current"] = path == e["url"] or (sub and sub == e["url"])
    tabs = []
    if amb:
        tabs.append({"key": "amb", "label": "Ambulance", "url": amb_url, "items": amb,
                     "count": sum(e["count"] for e in amb)})
    if disp:
        tabs.append({"key": "dispatch", "label": "Vehicle Dispatch", "url": disp[0]["url"], "items": disp,
                     "count": sum(e["count"] for e in disp)})
    if not tabs:
        return {"show": False}
    if active not in {t["key"] for t in tabs}:
        active = tabs[0]["key"]
    return {"show": True, "tabs": tabs, "active": active,
            "items": next(t["items"] for t in tabs if t["key"] == active)}
