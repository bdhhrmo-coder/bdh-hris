"""Card pages for the short sidebar (Part 1b, owner plan 2026-11-29).

One page per menu group, built from the same list as the sidebar
(employees/navigation.py), so a card shows only if the person may open that
page. The pages themselves still check permission; a card is never the
security."""

from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import render

from .navigation import sidebar_menu


@login_required
def menu_group(request, key):
    groups = sidebar_menu(request).get("nav_groups", [])
    group = next((g for g in groups if g["key"] == key), None)
    if group is None:
        raise Http404("No such menu group for you.")
    rows = []
    for item in group["items"]:
        if not rows or rows[-1]["label"] != item["row"]:
            rows.append({"label": item["row"], "items": []})
        rows[-1]["items"].append(item)
    return render(request, "employees/menu_group.html", {"group": group, "rows": rows})
