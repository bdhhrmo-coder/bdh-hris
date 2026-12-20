"""Announcement form on the Kaagapay form framework (formkit, one column; Part B #17, owner approval 2026-12-13).
Layout only: the same AnnouncementForm, PDF checks, POST, Draft -> Published -> Archived rules and Audit Log.
Key in settings.FORMKIT_FORMS: "announcement". It already has its own Draft status, so no formkit draft."""

from formkit.spec import FormSpec, Section

ANNOUNCEMENT_SPEC = FormSpec(
    key="announcement",
    title="New announcement",
    description="Saved as a draft. Staff see it only after you publish it, and they are notified then.",
    request_type="Announcement",
    sections=(
        Section("what", "The announcement", fields=("announcement_type", "title", "reference_no", "date_issued",
                                                    "effective_date", "expiry_date", "summary", "pdf")),
        Section("who", "Who sees it", fields=("visibility", "sections", "units"),
                template="announcements/fk/_who.html"),
    ),
)
