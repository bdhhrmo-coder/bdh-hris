"""Position titles that look wrong or duplicated (fix-r5 item 5). Read-only: it lists, HR decides.

Two titles are "possibly the same" when they match after ignoring capitals, spaces, dots, commas and the
spacing around "/" and "-" (e.g. "Nurse II/ Chief Nurse" and "NURSE II / CHIEF NURSE"). A title typed all in
capitals is listed too, since the rest of the list uses normal capitals."""
import re
from collections import defaultdict


def _key(title):
    t = title.casefold()
    t = re.sub(r"[.,]", " ", t)
    t = re.sub(r"\s*([/-])\s*", r"\1", t)
    return re.sub(r"\s+", " ", t).strip()


def suspicious_titles():
    """[(kind, [titles], staff count)] for HR: 'Possibly the same' groups and 'All capitals' titles."""
    from django.db.models import Count

    from employees.models import Position

    rows = list(Position.objects.annotate(n=Count("employees", distinct=True)).order_by("title"))
    groups = defaultdict(list)
    for p in rows:
        groups[_key(p.title)].append(p)
    out = []
    for items in groups.values():
        if len(items) > 1:
            out.append(("Possibly the same", [p.title for p in items], sum(p.n for p in items)))
    for p in rows:
        letters = re.sub(r"[^A-Za-z]", "", p.title)
        if len(letters) >= 4 and letters.isupper() and not re.fullmatch(r"[IVX]+", letters):
            out.append(("All capitals", [p.title], p.n))
    return out
