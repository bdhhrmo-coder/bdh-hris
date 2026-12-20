"""Draft rules (Part C, owner decisions 2026-12-13). See formkit/models.py.

- Offered only on forms in settings.FORMKIT_DRAFT_FORMS that are also switched on (FORMKIT_FORMS), and
  only for a NEW filing (a form editing an existing record has no draft).
- Kept FORMKIT_DRAFT_DAYS (15) calendar days after the last change, then deleted (daily job
  formkit_purge_drafts; expired drafts are also hidden before the job runs).
- Only the owner can see, continue, save or discard it. Nothing is kept in the browser."""

import json
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from .models import FormDraft
from .spec import enabled

MAX_BYTES = 64 * 1024          # a draft larger than this is refused (forms are far smaller)
SKIP_NAMES = {"csrfmiddlewaretoken"}


def keep_days():
    return int(getattr(settings, "FORMKIT_DRAFT_DAYS", 15))


def draft_forms():
    return tuple(getattr(settings, "FORMKIT_DRAFT_FORMS", ()))


def offered(key):
    return enabled(key) and key in draft_forms()


def allowed_for(key, form):
    """Drafts on this page: the form is switched on, listed for drafts, and files something new."""
    instance = getattr(form, "instance", None)
    return offered(key) and getattr(instance, "pk", None) is None


def cutoff(now=None):
    return (now or timezone.now()) - timedelta(days=keep_days())


def live_for(user):
    """The user's own drafts that have not expired, newest first."""
    if not getattr(user, "is_authenticated", False):
        return FormDraft.objects.none()
    return FormDraft.objects.filter(owner=user, updated_at__gt=cutoff())


def delete_on(draft):
    """The calendar date the draft is deleted if nobody changes it."""
    return timezone.localtime(draft.updated_at + timedelta(days=keep_days())).date()


def clean_data(post):
    """The posted values worth keeping: every field except the security token and formkit's own."""
    out = {}
    for name, values in post.lists():
        if name in SKIP_NAMES or name.startswith("fk_"):
            continue
        out[name] = values if len(values) > 1 else values[0]
    return out


def too_big(data):
    return len(json.dumps(data)) > MAX_BYTES


def save(user, *, key, title, url, data, draft_id=None, version=None):
    """Create or update a draft. Returns (draft, conflict). conflict=True when the draft was changed in
    another window since this one last saved it (nothing is saved then)."""
    now = timezone.now()
    if draft_id:
        draft = live_for(user).filter(pk=draft_id, form_key=key).first()
        if draft is None:
            return None, True          # discarded or expired in another window
        if version is not None and int(version) != draft.version:
            return draft, True
        updated = FormDraft.objects.filter(pk=draft.pk, version=draft.version).update(
            data=data, version=draft.version + 1, updated_at=now, title=title[:120])
        if not updated:
            return draft, True
        draft.refresh_from_db()
        return draft, False
    draft = FormDraft.objects.create(owner=user, form_key=key, title=title[:120], url=url[:255], data=data,
                                     updated_at=now)
    return draft, False


def purge(now=None):
    """Delete drafts untouched for FORMKIT_DRAFT_DAYS. Returns how many."""
    count, _ = FormDraft.objects.filter(updated_at__lte=cutoff(now)).delete()
    return count
