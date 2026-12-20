"""Made-up test files and people for HR Documents tests. Never a real BDH document: titles are made up and
codes start with MOCK-. Files are built in memory."""

import io
import zipfile

from django.core.files.uploadedfile import SimpleUploadedFile

from accounts.models import RoleAssignment as R
from homepage.tests import emp  # noqa: F401  (re-exported for the tests)

PDF_BYTES = b"%PDF-1.4\n% made-up test file\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def pdf(name="mock.pdf", body=b""):
    return SimpleUploadedFile(name, PDF_BYTES + body, content_type="application/pdf")


def ooxml(kind="docx", extra=None, macro=False, name=None):
    """A minimal Word or Excel package. extra = {path: bytes} adds parts (e.g. an embedded object)."""
    buf = io.BytesIO()
    main = "word/document.xml" if kind == "docx" else "xl/workbook.xml"
    ctype = b"application/vnd.ms-word.document.macroEnabled.main+xml" if macro else b"made-up content types"
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", b'<?xml version="1.0"?><Types>' + ctype + b"</Types>")
        z.writestr(main, b"<made-up/>")
        for path, data in (extra or {}).items():
            z.writestr(path, data)
    return SimpleUploadedFile(name or f"mock.{kind}", buf.getvalue())


def hr_people(section=None):
    """An HR Administrator, an HR Processor and an ordinary employee (made-up)."""
    return (emp("hdadmin", section, R.HR_ADMINISTRATOR), emp("hdproc", section, R.HR_PROCESSOR),
            emp("hdstaff", section))
