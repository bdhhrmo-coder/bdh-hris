"""HR Documents forms on the Kaagapay form framework (Part B #18, owner approval 2026-12-13). Layout only: the same
DocumentForm and RevisionForm, file checks, POST and buttons (save as draft, save and add another, save and
publish for an HR Administrator). Key in settings.FORMKIT_FORMS: "hrdoc". Documents already have their own Draft
status, so no formkit draft."""

from formkit.spec import FormSpec, Section

# Add a document with its first revision: three panes (14 inputs).
ADD_SPEC = FormSpec(
    key="hrdoc",
    title="Add a document",
    description="Copy the code, revision and approval reference exactly as printed. If you don't know one, save a "
                "draft and finish it later. Never guess.",
    request_type="HR document",
    sections=(
        Section("doc", "The document", fields=("title", "kind", "code", "category", "owner", "parent", "visibility",
                                               "online_page")),
        Section("rev", "First revision", fields=("revision", "effective_date", "approved_by", "approval_reference",
                                                 "change_note", "file"), template="hrdocs/fk/_rev.html"),
        Section("review", "Review and save", "Check what you entered. Use Edit to change a section.", review=True),
    ),
    guidance=(
        "Nothing is shown to staff until an HR Administrator publishes it.",
        "Publishing needs the effective date, the approver and the approval reference.",
        "Nothing is ever deleted: a new revision is a new file.",
    ),
)

# Edit details of an existing document: one column.
EDIT_SPEC = FormSpec(
    key="hrdoc",
    title="Edit details",
    sections=(Section("doc", "The document", fields=("title", "kind", "code", "category", "owner", "parent",
                                                     "visibility", "online_page")),),
)

# Upload a new revision: one column, same buttons.
REVISION_SPEC = FormSpec(
    key="hrdoc",
    title="Upload a new revision",
    sections=(Section("rev", "New revision", fields=("revision", "effective_date", "approved_by", "approval_reference",
                                                     "change_note", "file")),),
)
