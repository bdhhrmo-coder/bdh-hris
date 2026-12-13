import calendar as pycal
from datetime import date, timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from employees.permissions import get_acting_employee

from . import feeds, rules, services, warnings
from .forms import ActivityForm, CancelForm, VenueForm
from .models import Activity, Venue, VenueChange


def _acting(request):
    return get_acting_employee(request.user)


def _require_encoder(request):
    acting = _acting(request)
    if not rules.can_encode(acting):
        raise PermissionDenied("Only HR encodes activities.")
    return acting


def _parse_day(value, default):
    try:
        return date.fromisoformat(value) if value else default
    except ValueError:
        return default


def _entries(acting, first, last):
    """Activities and Travel entries overlapping [first, last], as dicts."""
    out = []
    for a in rules.visible_qs(acting).filter(Activity.overlapping_q(first, last)).select_related("venue"):
        out.append({"is_trip": False, "activity": a, "title": a.title, "type_label": a.get_activity_type_display(),
                    "start_date": a.start_date, "end_date": a.end_date, "start_time": a.start_time,
                    "end_time": a.end_time, "cancelled": a.is_cancelled, "venue": a.venue_label,
                    "url": f"/activities/{a.pk}/"})
    out += feeds.trips(acting, first, last)
    out.sort(key=lambda e: (e["start_date"], e["start_time"] is not None, e["start_time"] or 0, e["title"]))
    return out


def _by_day(entries, first, last):
    days = {}
    d = first
    while d <= last:
        days[d] = []
        d += timedelta(days=1)
    for e in entries:
        d = max(e["start_date"], first)
        while d <= min(e["end_date"], last):
            days[d].append(e)
            d += timedelta(days=1)
    return days


@login_required
def calendar_view(request):
    acting = _acting(request)
    today = timezone.localdate()
    day = _parse_day(request.GET.get("date"), today)
    view = "week" if request.GET.get("view") == "week" else "month"
    if view == "week":
        first, last = rules.week_bounds(day)
        prev_day, next_day = first - timedelta(days=7), first + timedelta(days=7)
        weeks = None
        days = _by_day(_entries(acting, first, last), first, last)
        title = f"Week of {first:%b} {first.day} - {last:%b} {last.day}, {last.year}"
    else:
        month_first = day.replace(day=1)
        month_last = month_first.replace(day=pycal.monthrange(day.year, day.month)[1])
        first, _ = rules.week_bounds(month_first)
        _, last = rules.week_bounds(month_last)
        days = _by_day(_entries(acting, first, last), first, last)
        weeks = [[(d, days[d]) for d in (first + timedelta(days=w * 7 + i) for i in range(7))]
                 for w in range((last - first).days // 7 + 1)]
        prev_day = (month_first - timedelta(days=1)).replace(day=1)
        next_day = month_last + timedelta(days=1)
        title = f"{month_first:%B %Y}"
    return render(request, "activities/calendar.html", {
        "view": view, "title": title, "weeks": weeks, "week_days": list(days.items()) if view == "week" else None,
        "day": day, "today": today, "prev_day": prev_day, "next_day": next_day,
        "month": day.month, "can_encode": rules.can_encode(acting), "can_print": rules.sees_all(acting),
    })


def _viewable(request, pk):
    acting = _acting(request)
    a = get_object_or_404(Activity.objects.select_related("venue"), pk=pk)
    if not rules.may_view(acting, a):
        raise Http404("No such activity.")
    return acting, a


@login_required
def detail(request, pk):
    acting, a = _viewable(request, pk)
    invitees = rules.invitee_map(a)
    see_ids = warnings.visible_warning_ids(acting, {e.pk for e in invitees})
    person_warn = warnings.person_warnings(a, see_ids)
    full_list = rules.sees_all(acting)
    if full_list:
        shown = invitees
    else:
        # Supervisors see their own staff on it; an invitee sees only themself.
        shown = {e: r for e, r in invitees.items() if e.pk in see_ids}
    people = sorted(({"employee": e, "required": r, "warnings": [warnings.LABELS[c] for c in person_warn.get(e.pk, [])]}
                     for e, r in shown.items()), key=lambda x: (not x["required"], x["employee"].surname,
                                                                 x["employee"].first_name))
    series_rest = 0
    if a.series:
        series_rest = Activity.objects.filter(series=a.series, start_date__gt=a.start_date,
                                              status=Activity.ACTIVE).count()
    can_encode = rules.can_encode(acting)
    return render(request, "activities/detail.html", {
        "a": a, "lines": a.invites.select_related("section", "unit__section", "employee"),
        "people": people, "invitee_count": len(invitees), "full_list": full_list,
        "my_invite": invitees.get(acting) if acting in invitees else None, "is_invited": acting in invitees,
        "venue_clashes": warnings.venue_clashes(a) if full_list else [],
        "warning_count": sum(1 for p in people if p["warnings"]),
        "can_encode": can_encode, "cancel_form": CancelForm(), "series_rest": series_rest,
        "history": a.actions.select_related("acted_by__employee") if can_encode else None,
    })


def _form_page(request, form, a=None):
    from formkit.spec import enabled
    if not enabled("activity"):
        return render(request, "activities/form.html", {"form": form, "a": a})
    # Kaagapay form framework (three panes): same form, invite lines and POST; new layout only.
    from dataclasses import replace

    from django.urls import reverse
    from django.utils.html import format_html

    from formkit.spec import formkit_context

    from .formspec import ACTIVITY_SPEC
    back = reverse("activities:detail", args=[a.pk]) if a else reverse("activities:calendar")
    spec = ACTIVITY_SPEC
    if a:   # repeats are set when the activity is created; a change touches one date only
        spec = replace(spec, title="Change this activity", sections=tuple(s for s in spec.sections if s.key != "repeat"))
    spec = replace(spec, breadcrumb=(("Activity Calendar", reverse("activities:calendar")),
                                     ("Change activity" if a else "New activity", None)))
    status = "Scheduled" if a else "New, not yet saved"
    ctx = {"form": form, "a": a}
    ctx.update(formkit_context(spec, form, cancel_url=back,
                               status_html=format_html('<span class="badge fk-badge-new">{}</span>', status)))
    return render(request, "activities/form_fk.html", ctx)


@login_required
def create(request):
    _require_encoder(request)
    initial = {}
    if request.GET.get("date"):
        initial["start_date"] = _parse_day(request.GET.get("date"), None)
    form = ActivityForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        made = services.create(form.cleaned_data, form.invite_lines(), request.user)
        extra = f" {len(made)} dates were created." if len(made) > 1 else ""
        messages.success(request, f"Activity saved and the invitees were notified.{extra}")
        return redirect("activities:detail", pk=made[0].pk)
    return _form_page(request, form)


@login_required
def edit(request, pk):
    _require_encoder(request)
    a = get_object_or_404(Activity, pk=pk)
    if a.is_cancelled:
        messages.error(request, "A cancelled activity can't be changed. Encode a new one instead.")
        return redirect("activities:detail", pk=pk)
    form = ActivityForm(request.POST or None, instance=a, editing=True)
    if request.method == "POST" and form.is_valid():
        moved = services.edit(a, form.cleaned_data, form.invite_lines(), request.user)
        messages.success(request, "Activity moved; the invitees were told." if moved else "Activity updated.")
        return redirect("activities:detail", pk=pk)
    return _form_page(request, form, a)


@login_required
@require_POST
def cancel(request, pk):
    _require_encoder(request)
    a = get_object_or_404(Activity, pk=pk)
    form = CancelForm(request.POST)
    if not form.is_valid() or not form.cleaned_data["reason"].strip():
        messages.error(request, "Type the reason for cancelling. Nothing was changed.")
        return redirect("activities:detail", pk=pk)
    done = services.cancel(a, form.cleaned_data["reason"], request.user, form.cleaned_data["rest_of_series"])
    if done:
        messages.success(request, f"{len(done)} date{'s' if len(done) > 1 else ''} cancelled; the invitees were told.")
    return redirect("activities:detail", pk=pk)


@login_required
def manage(request):
    """HR's list: upcoming and recent activities. Activities that ended more
    than a year ago are hidden unless asked for (never deleted)."""
    _require_encoder(request)
    show_old = request.GET.get("older") == "1"
    qs = Activity.objects.select_related("venue").order_by("-start_date", "-start_time")
    if not show_old:
        qs = qs.filter(end_date__gte=rules.archive_cutoff())
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(details__icontains=q))
    return render(request, "activities/manage.html", {"activities": qs[:300], "show_old": show_old, "q": q})


@login_required
def week_sheet(request):
    """E5: a printable list of one week's activities (and trips)."""
    acting = _acting(request)
    if not rules.sees_all(acting):
        raise PermissionDenied("The weekly sheet is printed by HR, the AO or the COH.")
    first, last = rules.week_bounds(_parse_day(request.GET.get("date"), timezone.localdate()))
    days = _by_day([e for e in _entries(acting, first, last) if not e.get("cancelled")], first, last)
    return render(request, "activities/week_sheet.html", {
        "first": first, "last": last, "days": list(days.items()), "printed_at": timezone.localtime(),
        "prev_day": first - timedelta(days=7), "next_day": first + timedelta(days=7)})


@login_required
def venues(request):
    _require_encoder(request)
    form = VenueForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        v = form.save()
        VenueChange.objects.create(venue=v, action="add", notes=v.name, changed_by=request.user)
        messages.success(request, f"Venue added: {v.name}.")
        return redirect("activities:venues")
    return render(request, "activities/venues.html", {"form": form, "venues": Venue.objects.all()})


@login_required
def venue_edit(request, pk):
    _require_encoder(request)
    v = get_object_or_404(Venue, pk=pk)
    before = (v.name, v.is_active)
    form = VenueForm(request.POST or None, instance=v)
    if request.method == "POST" and form.is_valid():
        v = form.save()
        notes = []
        if before[0] != v.name:
            notes.append(f"renamed from {before[0]}")
        if before[1] != v.is_active:
            notes.append("switched on" if v.is_active else "switched off")
        VenueChange.objects.create(venue=v, action="edit", notes="; ".join(notes) or "order changed",
                                   changed_by=request.user)
        messages.success(request, "Venue updated.")
        return redirect("activities:venues")
    return render(request, "activities/venue_form.html", {"form": form, "v": v})


def this_week(acting, today=None):
    """E5: Home's "This week" box (activities and trips, not cancelled)."""
    today = today or timezone.localdate()
    first, last = rules.week_bounds(today)
    return [e for e in _entries(acting, first, last) if not e.get("cancelled")]

