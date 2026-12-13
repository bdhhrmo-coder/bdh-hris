"""Test helpers for moving a form onto formkit (Part B rule: the new page must save exactly what the
old one saved). Used by each module's test_formkit tests."""

import re

from django.db import transaction
from django.forms.models import model_to_dict
from django.test import override_settings

SKIP = {"id", "submitted_at", "updated_at", "created_at", "filed_at"}


def field_names(html):
    """Names of the inputs a page would post (csrf left out)."""
    names = set(re.findall(r'<(?:input|select|textarea)[^>]*\bname="([^"]+)"', html))
    names.discard("csrfmiddlewaretoken")
    return names


def snapshot(qs, skip=()):
    """Every record in qs as a dict, without ids and timestamps, sorted for comparison."""
    out = []
    for obj in qs:
        d = model_to_dict(obj)
        for k in SKIP | set(skip):
            d.pop(k, None)
        if "*_at" in skip:        # clock times worked out from "now" (due times, ARTA start) differ by a few ms
            d = {k: v for k, v in d.items() if not k.endswith("_at")}
        out.append({k: (sorted(v, key=str) if isinstance(v, list) else v) for k, v in d.items()})
    return sorted(out, key=repr)


def same_save(test, client, url, data, qs_factory, key, skip=(), others=(), status=302):
    """POST `data` with formkit off, then on, and check both pages save identical records.
    qs_factory() returns {name: queryset} of what one submission creates (application, its lines, its log);
    the first run is rolled back.
    `others` = extra FORMKIT_FORMS keys to keep on in both runs (e.g. another migrated form).
    `data` may be a function returning the data, for posts with a file (a file can be read only once)."""
    get = data if callable(data) else (lambda: data)
    with override_settings(FORMKIT_FORMS=tuple(others)):
        test.assertEqual(field_names(client.get(url).content.decode()) - {"fk_certify"},
                         _names_on(client, url, key, others), "the new page posts different fields")
        with transaction.atomic():
            r = client.post(url, get())
            test.assertEqual(r.status_code, status, getattr(r, "content", b"")[:2000])
            old = {k: snapshot(q, skip) for k, q in qs_factory().items()}
            transaction.set_rollback(True)
    with override_settings(FORMKIT_FORMS=tuple(others) + (key,)):
        r = client.post(url, get())
        test.assertEqual(r.status_code, status, getattr(r, "content", b"")[:2000])
        new = {k: snapshot(q, skip) for k, q in qs_factory().items()}
    test.assertTrue(any(old.values()), "nothing was saved")
    test.assertEqual(old, new)
    return new


def _names_on(client, url, key, others):
    with override_settings(FORMKIT_FORMS=tuple(others) + (key,)):
        return field_names(client.get(url).content.decode()) - {"fk_certify"}
