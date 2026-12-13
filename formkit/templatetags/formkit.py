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
