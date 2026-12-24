"""Kaagapay form framework (formkit), Phase 2: the shared three-pane form layout.

A form is described ONCE, in Python, with a FormSpec: its sections (which fields each holds),
the header text, the route shown in the summary pane and the guidance text. Fields stay ordinary
Django form fields, so validation, saving and every business rule stay in the module's own form
and view (nothing here decides who may act or what is valid).

What this file does: turn a FormSpec + a bound Django form into the data the shared templates
draw (sections with their fields and server errors, the error summary). What it does NOT do yet
(later phases, see the plan doc): drafts and auto-save (Phase 3), attachments (Phase 4),
review/certify/submit and routing actions (Phase 5).

Usage in a view:
    spec = LEAVE_SPEC                     # a FormSpec
    ctx = formkit_context(spec, form)     # add to the template context
and in the template: {% extends "formkit/shell.html" %}, filling the section blocks.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Section:
    key: str                       # short id used in the page ("details", "dates")
    title: str
    description: str = ""
    fields: tuple = ()             # names of the Django form fields shown in this section
    template: str = ""             # the module's template holding this section's fields
    review: bool = False           # the last, read-only "Review and submit" section (drawn by formkit)


@dataclass(frozen=True)
class FormSpec:
    key: str                       # "leave"
    title: str                     # page heading
    description: str = ""
    breadcrumb: tuple = ()         # (("My Requests", url_name_or_None), ("Leave", None))
    request_type: str = ""         # shown in the summary pane
    sections: tuple = ()
    guidance: tuple = ()           # short help lines for the summary pane
    certification: str = ""        # text of a required "I certify..." tick on the review step; blank = none
    labels: dict = field(default_factory=dict)   # screen wording for a field, when fk_field(label=...) changes it

    def section_of(self, field_name):
        for s in self.sections:
            if field_name in s.fields:
                return s
        return None


@dataclass
class BoundSection:
    spec: Section
    number: int
    errors: list = field(default_factory=list)   # [(field id, label, message)]

    @property
    def key(self):
        return self.spec.key


def error_summary(spec, form, more_forms=()):
    """Every server error, grouped by section, in page order: [(section, [(field_id, label, message)])].
    Errors not tied to a field (non-field errors) go first, under no section."""
    sections = [BoundSection(s, i) for i, s in enumerate(spec.sections, start=1)]
    by_key = {b.key: b for b in sections}
    if form is None:            # a page made only of repeating lines (their errors come as extra_errors)
        return sections, []
    general = []
    for one in (form, *more_forms):       # a page with two forms (e.g. a document and its first revision)
        if one is None or not one.is_bound:
            continue
        general += list(one.non_field_errors())
        for name, errs in one.errors.items():
            if name == "__all__" or name not in one.fields:
                continue
            bf = one[name]
            sec = spec.section_of(name)
            target = by_key[sec.key] if sec else (sections[0] if sections else None)
            for msg in errs:
                if target is not None:
                    target.errors.append((bf.id_for_label, str(spec.labels.get(name, bf.label)), str(msg)))
                else:
                    general.append(msg)
    return sections, general


def certification_error(spec, data):
    """Server-side check of the certification tick (the browser check is only a convenience)."""
    if spec.certification and not data.get("fk_certify"):
        return "Tick the certification before submitting."
    return ""


LONG_SECTIONS = 4      # Part D (owner 2026-12-13): "very long" = 4+ sections or 15+ required items
LONG_REQUIRED = 15


def enabled(key):
    """True when the form `key` uses formkit (settings.FORMKIT_FORMS, env BDH_HRIS_FORMKIT_FORMS).
    Off = the module's old page, unchanged."""
    from django.conf import settings
    return key in getattr(settings, "FORMKIT_FORMS", ())


def form_first(key):
    """True when the form `key` uses the wide form-first layout (settings.FORMKIT_WIDE_FORMS, env
    BDH_HRIS_FORMKIT_WIDE_FORMS): step row on top, summary that can be hidden, buttons always in view.
    "all" = every form; "-key" leaves that one out."""
    from django.conf import settings
    wide = getattr(settings, "FORMKIT_WIDE_FORMS", ())
    return ("all" in wide or key in wide) and f"-{key}" not in wide


def formkit_context(spec, form, *, status_html="", reference="", requestor="", filed_html="", route=(),
                    cancel_url="", extra_errors=(), more_forms=()):
    """The template context for formkit/shell.html. `route` is a list of step names shown in the summary
    pane (display only, written by the module from its own routing rules). `form` may be None for a page
    made only of repeating lines; their errors go in `extra_errors` (plain text, listed first)."""
    sections, general = error_summary(spec, form, more_forms)
    general = general + list(extra_errors)   # e.g. errors of repeating lines: "Date 2: ..."
    first_error = next((s.key for s in sections if s.errors), "")
    from .drafts import allowed_for     # Part C: drafts only on new filings of the listed forms
    has_files = any(getattr(f.widget, "input_type", "") == "file" for one in (form, *more_forms) if one is not None
                    for f in one.fields.values())
    error_count = len(general) + sum(len(s.errors) for s in sections)
    return {
        "fk": spec,
        "fk_sections": sections,
        "fk_general_errors": general,
        "fk_error_count": error_count,
        "fk_start": first_error or (sections[0].key if sections else ""),
        "fk_status_html": status_html,
        "fk_reference": reference,
        "fk_requestor": requestor,
        "fk_filed_html": filed_html,
        "fk_route": list(route),
        "fk_cancel_url": cancel_url,
        "fk_draftable": allowed_for(spec.key, form),
        # Part D: the completion ring shows on very long forms: 4+ sections to fill in (the review step not
        # counted) here, or 15+ required items (counted in the browser, formkit.js).
        "fk_long": sum(1 for s in spec.sections if not s.review) >= LONG_SECTIONS,
        "fk_has_files": has_files,
        "fk_wide": form_first(spec.key),
    }


def embedded(key, spec, form, **kwargs):
    """Context for formkit/_embedded.html when the form `key` is switched on; {} otherwise (the page then
    draws its old form). Pages use {% if fk %}...{% else %}old form{% endif %}."""
    if not enabled(key):
        return {}
    return formkit_context(spec, form, **kwargs)


def fields_spec(key, title, fields, *, description="", labels=None, section_title=""):
    """A one-section FormSpec for a short form whose fields are drawn by the default loop."""
    return FormSpec(key=key, title=title, description=description, labels=labels or {},
                    sections=(Section("main", section_title or title, fields=tuple(fields)),))


def render_page(request, key, old_template, context, spec, form, *, template="formkit/single.html", breadcrumb=(),
                cancel_url="", submit="", status="", **kwargs):
    """Render the module's old page when `key` is off, else the formkit page (one column by default) with the
    same context plus the formkit data. `status` = plain text for the status badge (blank = none)."""
    from dataclasses import replace

    from django.shortcuts import render
    from django.utils.html import format_html

    if not enabled(key):
        return render(request, old_template, context)
    if breadcrumb:
        spec = replace(spec, breadcrumb=tuple(breadcrumb))
    status_html = format_html('<span class="badge fk-badge-new">{}</span>', status) if status else ""
    ctx = dict(context)
    ctx.setdefault("form", form)
    ctx.update(formkit_context(spec, form, status_html=status_html, cancel_url=cancel_url, **kwargs))
    ctx["fk_submit"] = submit
    return render(request, template, ctx)


def form_spec(key, title, form, *, description="", exclude=(), labels=None):
    """A one-section FormSpec listing every visible field of `form` in its own order (short forms whose old page
    drew `form.as_p` or looped over the form)."""
    names = tuple(n for n in form.fields if n not in exclude and not form.fields[n].widget.is_hidden)
    return fields_spec(key, title, names, description=description, labels=labels)
