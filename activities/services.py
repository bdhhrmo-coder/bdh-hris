"""Encode, move and cancel activities; notices and the action log (E1)."""

import uuid
from django.db import transaction

from notifications.services import notify

from . import rules
from .models import Activity, ActivityAction, ActivityInvite

MOVE_FIELDS = ("start_date", "start_time", "end_date", "end_time", "venue", "other_venue")


def log(activity, action, user, notes=""):
    ActivityAction.objects.create(activity=activity, action=action, notes=notes[:500], acted_by=user)


def _url(activity):
    return f"/activities/{activity.pk}/"


def _notify(people, message, activity):
    notify(list(people), message, _url(activity))


def _copy_invites(lines, activity):
    for line in lines:
        ActivityInvite.objects.create(activity=activity, section_id=line["section"], unit_id=line["unit"],
                                      employee_id=line["employee"], required=line["required"])


@transaction.atomic
def create(data, invite_lines, user):
    """data: cleaned Activity fields (incl. repeat_rule / repeat_until).
    invite_lines: [{"section", "unit", "employee", "required"}] (ids or None).
    Returns the list of activities created (one per repeat date)."""
    starts = rules.repeat_dates(data["start_date"], data.get("repeat_rule"), data.get("repeat_until"))
    span = data["end_date"] - data["start_date"]
    series = uuid.uuid4() if len(starts) > 1 else None
    made = []
    for d in starts:
        a = Activity.objects.create(
            activity_type=data["activity_type"], title=data["title"], details=data.get("details", ""),
            start_date=d, start_time=data.get("start_time"), end_date=d + span, end_time=data.get("end_time"),
            venue=data.get("venue"), other_venue=data.get("other_venue", ""), hospital_wide=data.get("hospital_wide",
                                                                                                    False),
            series=series, repeat_rule=data.get("repeat_rule") or "", repeat_until=data.get("repeat_until"),
            created_by=user)
        _copy_invites(invite_lines, a)
        note = f"Repeats {a.get_repeat_rule_display().lower()} until {a.repeat_until:%b %d, %Y} " \
               f"({len(starts)} dates)" if series else ""
        log(a, "create", user, note)
        made.append(a)
    first = made[0]
    people = rules.invitee_map(first)
    more = f" (and {len(made) - 1} more date{'s' if len(made) > 2 else ''})" if len(made) > 1 else ""
    _notify(people, f"New activity: {first.title}, {first.when_label()}{more}", first)
    return made


def _describe_move(before, a):
    parts = []
    if (before["start_date"], before["start_time"], before["end_date"], before["end_time"]) != \
            (a.start_date, a.start_time, a.end_date, a.end_time):
        parts.append(f"now {a.when_label()}")
    if (before["venue"], before["other_venue"]) != (a.venue_id, a.other_venue):
        parts.append(f"venue: {a.venue_label or 'none'}")
    return "; ".join(parts)


@transaction.atomic
def edit(activity, data, invite_lines, user):
    """Change ONE date of an activity. Invitees are told if it moved (date,
    time or venue); people added are told it is new for them; people taken
    off are told they are no longer invited."""
    if Activity.objects.filter(pk=activity.pk, status=Activity.CANCELLED).exists():
        raise ValueError("A cancelled activity can't be changed.")
    # Read the stored values: a ModelForm has already copied the new ones onto `activity`.
    stored = Activity.objects.get(pk=activity.pk)
    before = {"start_date": stored.start_date, "start_time": stored.start_time,
              "end_date": stored.end_date, "end_time": stored.end_time,
              "venue": stored.venue_id, "other_venue": stored.other_venue}
    old_people = set(rules.invitee_map(stored))
    for f in ("activity_type", "title", "details", "start_date", "start_time", "end_date", "end_time", "venue",
              "other_venue", "hospital_wide"):
        setattr(activity, f, data[f])
    activity.save()
    activity.invites.all().delete()
    _copy_invites(invite_lines, activity)
    new_people = set(rules.invitee_map(activity))
    moved = _describe_move(before, activity)
    log(activity, "move" if moved else "edit", user, moved)
    if moved:
        _notify(old_people & new_people, f"Activity moved: {activity.title} - {moved}", activity)
    _notify(new_people - old_people, f"New activity: {activity.title}, {activity.when_label()}", activity)
    gone = old_people - new_people
    if gone:
        notify(list(gone), f"You are no longer invited to: {activity.title}, {activity.when_label()}", "")
    return moved


@transaction.atomic
def cancel(activity, reason, user, rest_of_series=False):
    """Cancel one date, or this date and the later ones of its series.
    A reason is required (E1). Returns the activities cancelled."""
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("Type the reason for cancelling.")
    targets = [activity]
    if rest_of_series and activity.series:
        targets = list(Activity.objects.filter(series=activity.series, start_date__gte=activity.start_date,
                                               status=Activity.ACTIVE))
    done = []
    for a in targets:
        if a.is_cancelled:
            continue
        a.status = Activity.CANCELLED
        a.cancelled_reason = reason[:255]
        a.save(update_fields=["status", "cancelled_reason", "updated_at"])
        log(a, "cancel", user, reason)
        done.append(a)
    if done:
        first = done[0]
        more = f" and {len(done) - 1} later date{'s' if len(done) > 2 else ''}" if len(done) > 1 else ""
        _notify(rules.invitee_map(first), f"Activity cancelled: {first.title}, {first.when_label()}{more} - {reason}",
                first)
    return done

