"""Every dashboard measure, registered once (see base.py)."""

from . import operations, people, safety, workforce  # noqa: F401  (registers the measures)
from .base import DOMAIN_LABELS, DOMAINS, REGISTRY, SAFETY, STATUS_LABELS, Ctx, by_domain  # noqa: F401
