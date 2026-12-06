"""Changes to HR Documents. Every change is logged (HRDocumentAction -> Audit Log "HR Documents")."""

from django.db import transaction
from django.utils import timezone

from .models import HRDocumentAction, HRDocumentRevision as Rev


def log(document, action, user, revision=None, note=""):
    HRDocumentAction.objects.create(document=document, revision=revision, action=action, acted_by=user,
                                    note=note[:2000])


def publish_problems(rev):
    """Why a revision can't be published yet (empty list = it can)."""
    doc = rev.document
    problems = []
    if rev.status != Rev.DRAFT:
        problems.append("Only a draft can be published.")
    if doc.retired_on:
        problems.append("The document is retired. Restore it first.")
    if not rev.effective_date:
        problems.append("Effective date is missing.")
    if not rev.approved_by:
        problems.append("Approved by is missing.")
    if not rev.approval_reference:
        problems.append("Approval reference is missing.")
    if not doc.online_page and not rev.file:
        problems.append("The file is missing.")
    return problems


@transaction.atomic
def publish(rev, user):
    rev.status = Rev.PUBLISHED
    rev.published_by = user
    rev.published_at = timezone.now()
    rev.save(update_fields=["status", "published_by", "published_at"])
    when = "now" if rev.effective_date <= timezone.localdate() else f"from {rev.effective_date:%b %d, %Y}"
    log(rev.document, "publish", user, rev,
        f"Rev {rev.revision}, effective {rev.effective_date:%Y-%m-%d} (shown to staff {when}); "
        f"approved by {rev.approved_by}, {rev.approval_reference}")


def withdraw(rev, user, note=""):
    rev.status = Rev.WITHDRAWN
    rev.save(update_fields=["status"])
    log(rev.document, "withdraw", user, rev, f"Rev {rev.revision}" + (f": {note}" if note else ""))


def retire(doc, user, reason):
    doc.retired_on = timezone.localdate()
    doc.retired_reason = reason
    doc.save(update_fields=["retired_on", "retired_reason"])
    log(doc, "retire", user, note=reason)


def restore(doc, user, reason):
    doc.retired_on = None
    doc.retired_reason = ""
    doc.save(update_fields=["retired_on", "retired_reason"])
    log(doc, "restore", user, note=reason)
