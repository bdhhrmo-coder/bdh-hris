from accounts import branding
from django import forms
from django.conf import settings

from . import files
from .models import HRDocument, HRDocumentRevision as Rev


def _choices(setting_name):
    return [("", "Choose...")] + [(v, v) for v in getattr(settings, setting_name, [])]


class DocumentForm(forms.ModelForm):
    """The document's details. Visibility has no default (HR chooses on purpose); on an existing document only
    an HR Administrator may change it (D2 = A)."""

    class Meta:
        model = HRDocument
        fields = ["title", "kind", "code", "category", "owner", "parent", "visibility", "online_page"]

    def __init__(self, *args, can_change_visibility=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"] = forms.ChoiceField(choices=_choices("HR_DOCUMENT_CATEGORIES"))
        self.fields["owner"] = forms.ChoiceField(label="Kept by", choices=_choices("HR_DOCUMENT_OWNERS"))
        self.fields["visibility"].choices = [("", "Choose...")] + list(HRDocument.VISIBILITY_CHOICES)
        self.fields["online_page"].choices = [("", "No: a file is uploaded")] + list(
            self.fields["online_page"].choices)[1:]
        self.fields["online_page"].label = f"Filed in {branding.short()}"
        self.fields["online_page"].help_text = f"For a form {branding.short()} already handles: staff are sent to that page " \
                                               "and no file is offered."
        parents = HRDocument.objects.filter(kind__in=HRDocument.POLICY_KINDS, retired_on__isnull=True)
        if self.instance.pk:
            parents = parents.exclude(pk=self.instance.pk)
        self.fields["parent"].queryset = parents
        self.fields["parent"].required = False
        if self.instance.pk and not can_change_visibility:
            self.fields["visibility"].disabled = True
            self.fields["visibility"].help_text = "Only an HR Administrator changes the visibility."
        # A choice no longer in the settings list still shows for an existing document.
        for name in ("category", "owner"):
            value = getattr(self.instance, name, "")
            if value and value not in dict(self.fields[name].choices):
                self.fields[name].choices = self.fields[name].choices + [(value, value)]

    def clean(self):
        data = super().clean()
        kind = data.get("kind")
        if data.get("online_page") and kind not in HRDocument.FORM_KINDS:
            self.add_error("online_page", f"Only a form or template can be filed in {branding.short()}.")
        if data.get("parent") and kind not in HRDocument.FORM_KINDS:
            self.add_error("parent", "Only a form or template belongs to a policy or manual.")
        return data


class RevisionForm(forms.ModelForm):
    """A revision. A draft may be saved incomplete; publishing needs the effective date, the approver and the
    approval reference (typed from the signed approval; the HRMS does not approve)."""

    class Meta:
        model = Rev
        fields = ["revision", "effective_date", "approved_by", "approval_reference", "change_note", "file"]
        widgets = {"effective_date": forms.DateInput(attrs={"type": "date"})}
        help_texts = {
            "approval_reference": "Typed exactly as on the signed approval (Office Order or memo number). "
                                  f"{branding.short()} records it; it does not approve.",
            "approved_by": "Position of the approver as printed, e.g. Chief of Hospital.",
        }

    def __init__(self, *args, document=None, kind=None, online=False, publishing=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.document, self.kind, self.online, self.publishing = document, kind, online, publishing
        self.fields["file"].required = False
        self.fields["file"].help_text = (
            f"Not needed: this form is filed in {branding.short()}." if online else
            f"Policies and manuals: PDF only. Forms and templates: PDF, DOCX or XLSX (no macros). "
            f"Up to {files.max_bytes() // (1024 * 1024)} MB. The file is kept exactly as uploaded.")
        if online:
            self.fields["file"].disabled = True

    def clean_revision(self):
        label = self.cleaned_data["revision"].strip()
        if self.document is not None and self.document.revisions.exclude(status=Rev.WITHDRAWN).filter(
                revision__iexact=label).exists():
            raise forms.ValidationError("This document already has a revision with this label.")
        return label

    def clean_file(self):
        f = self.cleaned_data.get("file")
        if self.online or not f:
            return None
        self._file_type = files.validate(self.kind, f)
        return f

    def clean(self):
        data = super().clean()
        if not self.online and not data.get("file") and "file" not in self.errors:
            self.add_error("file", "Attach the final file.")
        if self.publishing:
            for name in ("effective_date", "approved_by", "approval_reference"):
                if not data.get(name):
                    self.add_error(name, "Needed to publish.")
        return data

    def save_revision(self, document, user):
        rev = self.save(commit=False)
        rev.document = document
        rev.uploaded_by = user
        f = self.cleaned_data.get("file")
        if f:
            rev.file_type = self._file_type
            rev.file_size = f.size
            rev.original_name = f.name[:255]
            rev.sha256 = files.sha256_of(f)
        else:
            rev.file = None
        rev.save()
        return rev


class ReasonForm(forms.Form):
    reason = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), max_length=1000)
