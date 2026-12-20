"""Pilot Item 5: a banner on every page while the person is an OIC."""


def oic_banner(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    from .models import RoleAssignment as R

    lines = list(R.objects.filter(R.in_force_q(), is_oic=True, employee__user=user)
                 .select_related("delegated_by", "section", "unit").order_by("end_date"))
    if not lines:
        return {}
    labels = {R.ADMINISTRATIVE_OFFICER: "the AO", R.CHIEF_OF_HOSPITAL: "the COH"}
    items = []
    for ra in lines:
        who = labels.get(ra.role) or f"{ra.unit or ra.section}"
        until = f" until {ra.end_date:%b %d, %Y}" if ra.end_date else ""
        by = f" ({ra.delegated_by.full_name})" if ra.delegated_by_id else ""
        items.append(f"OIC for {who}{by}{until}")
    waits = any(ra.role in labels for ra in lines)
    # Audit fix F3: approval queues say which OIC role brings items into them.
    acting_as = []
    for ra in lines:
        label = f"OIC for {labels.get(ra.role) or (ra.unit or ra.section)}"
        if label not in acting_as:
            acting_as.append(label)
    return {"oic_banner": items, "oic_banner_waits": waits, "oic_queue_label": " and ".join(acting_as)}


def account_menu(request):
    """Homepage plan Stage 1 (2026-12-06): the roles listed in the top bar's account menu.
    Worked out only when the menu is drawn, once per page."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    cache = []

    def roles():
        if not cache:
            from employees.permissions import get_acting_employee

            me = get_acting_employee(user)
            labels = []
            if me is not None:
                for ra in me.active_role_assignments().select_related("section", "unit"):
                    label = ra.scope_label + (" (OIC)" if ra.is_oic else "")
                    if label not in labels:
                        labels.append(label)
            cache.append(labels or ["Employee"])
        return cache[0]

    return {"account_roles": roles}


def site_footer(request):
    """Page footer (owner 2026-12-09): copyright on the left; HRMS version and developer on the right.
    The version is settings.HRIS_VERSION (env BDH_HRIS_VERSION), raised at each deploy."""
    from django.conf import settings

    from django.utils import timezone

    footer = getattr(settings, "HRMS_FOOTER", {})
    year = timezone.localdate().year  # never typed in: the copyright year follows the date (rebrand-1)
    return {"site_footer": {"before": footer.get("copyright_before", "").replace("{year}", str(year)),
                            "year": year,
                            "organization": footer.get("organization", ""),
                            "after": footer.get("copyright_after", ""),
                            "developer": footer.get("developer", ""),
                            "version": getattr(settings, "HRIS_VERSION", "")}}


def system_name(request):
    """The system's name for every template (rebrand-1): {{ system.short }}, {{ system.descriptor }},
    {{ system.full }}, {{ system.former }} (login page transition line, '' when off)."""
    from . import branding

    from django.conf import settings

    secs = getattr(settings, "KG_OVERLAY_SECONDS", {})
    return {"system": {"short": branding.short(), "descriptor": branding.descriptor(), "full": branding.full(),
                       "former": branding.former_name_line()},
            # Welcome / thank-you message times in milliseconds (fix-r5 item 1; read by kg_overlay.html).
            "kg_overlay_ms": {k: int(round(float(secs.get(k, d)) * 1000))
                              for k, d in (("welcome", 2.5), ("goodbye", 3))}}
