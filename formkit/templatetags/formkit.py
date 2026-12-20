"""{% fk_field form.name %}: one field in the shared formkit look (label, required/optional marker,
help text, error, character counter). Replaces the per-app _field.html copies over time."""

from django import forms, template

register = template.Library()


def _kind(widget):
    if isinstance(widget, forms.RadioSelect):
        return "radio"
    if isinstance(widget, forms.CheckboxSelectMultiple):
        return "checkboxes"
    if isinstance(widget, forms.CheckboxInput):
        return "checkbox"
    if isinstance(widget, forms.Textarea):
        return "textarea"
    if isinstance(widget, forms.ClearableFileInput) or isinstance(widget, forms.FileInput):
        return "file"
    if isinstance(widget, forms.Select):
        return "select"
    return getattr(widget, "input_type", "text") or "text"


@register.inclusion_tag("formkit/_field.html")
def fk_field(bf, required=None, help="", optional_label=True, wide=False, missing="", label=""):
    """required=None -> the Django field's own `required`; pass True/False when the module's rules
    decide it (e.g. a 6.B detail that is required only for one leave type). `missing` = what the review
    step says when the field is still blank (default "Not filled in yet"). `label` = clearer wording on
    screen only (the field, its name and what is saved are unchanged)."""
    req = bf.field.required if required is None else bool(required)
    kind = _kind(bf.field.widget)
    max_length = getattr(bf.field, "max_length", None)
    help_text = help or bf.help_text
    describedby = " ".join(x for x in (
        f"{bf.auto_id}_help" if help_text else "",
        f"{bf.auto_id}_error" if bf.errors else "",
    ) if x)
    return {
        "f": bf, "label": label or bf.label, "required": req, "kind": kind, "help": help_text, "max_length": max_length,
        "optional_label": optional_label, "describedby": describedby, "missing": missing,
        "wide": wide or kind in ("textarea", "radio", "checkboxes", "file"),
        "group": kind in ("radio", "checkboxes"),
    }


@register.filter
def fk_bf(form, name):
    """form|fk_bf:"name" -> the bound field, for the generic field loop (formkit/_auto_fields.html)."""
    return form[name] if name in form.fields else None


@register.inclusion_tag("formkit/_embedded.html", takes_context=True)
def fk_embedded(context, fkctx, form, heading="", submit="", hidden="", multipart=False, action="", cancel_url="",
                submit_name="", submit_value=""):
    """{% fk_embedded fk_vehicle vform heading="Add a vehicle" submit="Add" hidden="what=vehicle;v-active=on" %}:
    a short form inside an existing page (formkit/_embedded.html). `fkctx` = formkit.spec.embedded(...) for that
    form; `hidden` = the hidden inputs the old form posted, as name=value pairs separated by ';'."""
    from django.utils.html import format_html_join

    pairs = [p.split("=", 1) for p in hidden.split(";") if "=" in p]
    data = dict(fkctx)
    data.update({
        "form": form, "fk_heading": heading, "fk_submit": submit, "fk_multipart": multipart, "fk_action": action,
        "fk_cancel_url": cancel_url, "csrf_token": context.get("csrf_token"),
        "fk_submit_name": submit_name, "fk_submit_value": submit_value,
        "fk_hidden": format_html_join("", '<input type="hidden" name="{}" value="{}">', pairs),
    })
    return data


@register.simple_tag(takes_context=True)
def fk_draft_config(context):
    """Part C: what the draft script needs (formkit/_draft.html). The saved values are sent only when the
    owner opens the page from Continue (?draft=<id>); a page shown again after a refused submit keeps
    what was just typed and only carries the draft's id and version on."""
    from django.urls import reverse

    from formkit import drafts
    from formkit.views import draft_info

    request = context.get("request")
    spec = context.get("fk")
    user = getattr(request, "user", None)
    cfg = {"key": spec.key, "title": spec.request_type or spec.title, "url": request.path,
           "save_url": reverse("formkit:draft_save"),
           "discard_url": reverse("formkit:draft_discard", args=[0]),
           "after_discard": request.path, "days": drafts.keep_days(), "draft": None, "data": None,
           "missing": False}
    if request.method == "POST":
        raw = request.POST.get("fk_draft_id", "")
        data = False
    else:
        raw = request.GET.get("draft", "")
        data = True
    if raw:
        d = drafts.live_for(user).filter(pk=raw if raw.isdigit() else 0, form_key=spec.key, url=request.path).first()
        if d is None:
            cfg["missing"] = data
        else:
            cfg["draft"] = draft_info(d)
            if data:
                cfg["data"] = d.data
    return cfg
