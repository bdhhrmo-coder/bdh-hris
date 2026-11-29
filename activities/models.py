"""
Activity Scheduler (Phase 3 of the plan of 2026-11-29; owner decisions E1-E6).

A calendar, not a request: there is no approval step.
- E1. HR (HR Processor or HR Administrator) encodes, edits and cancels
  activities; cancelling needs a reason. Invitees get an in-app notice when an
  activity is created, moved or cancelled. Repeats are weekly or monthly, up to
  an end date; each date is its own Activity (same `series`), so one meeting
  can be moved or cancelled without touching the others.
- E2. Invite by section/unit and/or by person, each line Required or Optional.
  No RSVP and no attendance record.
- E3. HR keeps a short venue list, plus "Other" (typed). The venue clash
  warning works on listed venues only.
- E4. Who sees an activity: the COH, the AO and HR see all; Supervisors see
  the ones that invite their staff; employees see the ones they are invited
  to; "Hospital-wide" activities are visible to everyone.
- E5. "This week" box on Home and a printable weekly sheet. No email.
- E6. Approved trips show automatically, read-only, as Travel (feeds.py).
Warnings (leave/CTO, duty, other activity, venue) are worked out when shown,
never stored, and never block a save (warnings.py).
Nothing is deleted: a past activity is only hidden from the default lists
after ARCHIVE_AFTER_DAYS (CLAUDE.md §13: deletion needs the owner's go-ahead).
"""

from django.conf import settings
from django.db import models
from django.db.models import Q

ARCHIVE_AFTER_DAYS = 365


class Venue(models.Model):
    name = models.CharField(max_length=120, unique=True)
    is_active = models.BooleanField(default=True, help_text="Switch off instead of deleting.")
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name


class Activity(models.Model):
    MEETING = "MEETING"
    TRAVEL = "TRAVEL"
    TRAINING = "TRAINING"
    IN_HOUSE = "IN_HOUSE"
    OTHER = "OTHER"
    TYPE_CHOICES = [(MEETING, "Meeting"), (TRAVEL, "Travel"), (TRAINING, "Training"),
                    (IN_HOUSE, "In-House Program"), (OTHER, "Other")]

    ACTIVE = "ACTIVE"
    CANCELLED = "CANCELLED"
    STATUS_CHOICES = [(ACTIVE, "Scheduled"), (CANCELLED, "Cancelled")]

    REPEAT_NONE = ""
    REPEAT_WEEKLY = "WEEKLY"
    REPEAT_MONTHLY = "MONTHLY"
    REPEAT_CHOICES = [(REPEAT_NONE, "Does not repeat"), (REPEAT_WEEKLY, "Every week"),
                      (REPEAT_MONTHLY, "Every month (same date)")]

    activity_type = models.CharField("Type", max_length=10, choices=TYPE_CHOICES)
    title = models.CharField(max_length=200)
    details = models.TextField(blank=True, help_text="Optional: agenda, what to bring, who to contact.")
    start_date = models.DateField()
    start_time = models.TimeField(null=True, blank=True, help_text="Blank = whole day.")
    end_date = models.DateField()
    end_time = models.TimeField(null=True, blank=True)
    venue = models.ForeignKey(Venue, null=True, blank=True, on_delete=models.PROTECT, related_name="activities")
    other_venue = models.CharField("Other venue", max_length=150, blank=True,
                                   help_text='Only when the venue is not on the list.')
    hospital_wide = models.BooleanField("Hospital-wide", default=False,
                                        help_text="Everyone can see it and everyone is notified.")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=ACTIVE)
    cancelled_reason = models.CharField(max_length=255, blank=True)
    series = models.UUIDField(null=True, blank=True, db_index=True,
                              help_text="Dates created together by a repeat share this.")
    repeat_rule = models.CharField(max_length=10, choices=REPEAT_CHOICES, blank=True)
    repeat_until = models.DateField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["start_date", "start_time", "pk"]
        verbose_name_plural = "activities"

    def __str__(self):
        return f"{self.title} ({self.start_date:%b %d, %Y})"

    @property
    def is_cancelled(self):
        return self.status == self.CANCELLED

    @property
    def venue_label(self):
        return self.venue.name if self.venue_id else self.other_venue

    @property
    def is_whole_day(self):
        return self.start_time is None

    def when_label(self):
        """e.g. "Dec 3, 2026, 9:00 AM - 11:00 AM" or "Dec 3 - Dec 4, 2026"."""
        def t(x):
            return x.strftime("%I:%M %p").lstrip("0") if x else ""
        d1 = f"{self.start_date:%b} {self.start_date.day}, {self.start_date.year}"
        if self.end_date == self.start_date:
            if self.start_time:
                return f"{d1}, {t(self.start_time)}" + (f" - {t(self.end_time)}" if self.end_time else "")
            return f"{d1} (whole day)"
        d2 = f"{self.end_date:%b} {self.end_date.day}, {self.end_date.year}"
        return f"{d1}{(', ' + t(self.start_time)) if self.start_time else ''} - {d2}" \
               f"{(', ' + t(self.end_time)) if self.end_time else ''}"

    @classmethod
    def overlapping_q(cls, start_date, end_date):
        return Q(start_date__lte=end_date, end_date__gte=start_date)


class ActivityInvite(models.Model):
    """One line per section, unit or person invited (E2). Exactly one target."""

    activity = models.ForeignKey(Activity, on_delete=models.CASCADE, related_name="invites")
    section = models.ForeignKey("orgstructure.Section", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="+")
    unit = models.ForeignKey("orgstructure.Unit", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    employee = models.ForeignKey("employees.Employee", null=True, blank=True, on_delete=models.PROTECT,
                                 related_name="activity_invites")
    required = models.BooleanField(default=True)

    class Meta:
        ordering = ["pk"]
        constraints = [models.CheckConstraint(
            name="activity_invite_one_target",
            condition=(Q(section__isnull=False, unit__isnull=True, employee__isnull=True)
                       | Q(section__isnull=True, unit__isnull=False, employee__isnull=True)
                       | Q(section__isnull=True, unit__isnull=True, employee__isnull=False)))]

    def __str__(self):
        return f"{self.target_label} ({'Required' if self.required else 'Optional'})"

    @property
    def target_label(self):
        if self.section_id:
            return self.section.display_name
        if self.unit_id:
            return str(self.unit)
        return self.employee.full_name if self.employee_id else ""


class ActivityAction(models.Model):
    """Accountability log (create, edit, move, cancel). Shown in the Audit Log
    as module "Activities"."""

    activity = models.ForeignKey(Activity, on_delete=models.CASCADE, related_name="actions")
    action = models.CharField(max_length=30)
    notes = models.CharField(max_length=500, blank=True)
    acted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    acted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["acted_at", "pk"]

    def __str__(self):
        return f"{self.activity} - {self.action}"


class VenueChange(models.Model):
    """Venue list changes (add, rename, switch off/on), for the Audit Log."""

    venue = models.ForeignKey(Venue, on_delete=models.CASCADE, related_name="changes")
    action = models.CharField(max_length=30)
    notes = models.CharField(max_length=255, blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["changed_at", "pk"]
