"""File checks for HR Documents (plan section 6).

Policies and manuals: PDF only. Forms and templates: PDF, DOCX or XLSX. The type is checked by the file's
content, not only its name: a PDF must start with %PDF-; a DOCX/XLSX must be a real Office Open XML package.
Refused: old binary formats (DOC, XLS), macro files (DOCM, XLSM, or a vbaProject.bin inside), ActiveX parts,
embedded objects, and packages that unpack to more than HR_DOCUMENT_MAX_UNPACKED_MB (zip bombs). Uses only
Python's built-in zipfile: nothing is installed. Files are stored and served exactly as uploaded.
"""

import hashlib
import zipfile

from django.conf import settings
from django.core.exceptions import ValidationError

from .models import HRDocumentRevision as Rev

EXT_TYPE = {"pdf": Rev.PDF, "docx": Rev.DOCX, "xlsx": Rev.XLSX}
OOXML_MAIN = {Rev.DOCX: "word/document.xml", Rev.XLSX: "xl/workbook.xml"}


def max_bytes():
    return getattr(settings, "HR_DOCUMENT_MAX_MB", 25) * 1024 * 1024


def _ext(name):
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _check_ooxml(f, file_type):
    f.seek(0)
    if not zipfile.is_zipfile(f):
        raise ValidationError("This file's content doesn't match its extension; it may be damaged or a "
                              "different format.")
    f.seek(0)
    try:
        with zipfile.ZipFile(f) as z:
            infos = z.infolist()
            names = {i.filename for i in infos}
            if "[Content_Types].xml" not in names or OOXML_MAIN[file_type] not in names:
                raise ValidationError(f"This is not a valid {file_type} file.")
            limit = getattr(settings, "HR_DOCUMENT_MAX_UNPACKED_MB", 100) * 1024 * 1024
            if sum(i.file_size for i in infos) > limit:
                raise ValidationError("This file is too large when opened. Save it again in Word or Excel "
                                      "and upload that copy.")
            lowered = [n.lower() for n in names]
            if any(n.endswith("vbaproject.bin") for n in lowered) or \
                    b"macroenabled" in z.read("[Content_Types].xml").lower():
                raise ValidationError("Files with macros are not accepted. Save it as a plain .docx or .xlsx.")
            if any("/activex/" in n for n in lowered):
                raise ValidationError("Files with ActiveX controls are not accepted.")
            if any("/embeddings/" in n for n in lowered):
                raise ValidationError("Files with embedded objects (another file inside) are not accepted. "
                                      "Remove the object and upload again.")
    except zipfile.BadZipFile:
        raise ValidationError(f"This is not a valid {file_type} file.")
    finally:
        f.seek(0)


def validate(kind, f):
    """Return the file type (PDF/DOCX/XLSX) or raise ValidationError. `kind` is the document's kind."""
    from .models import HRDocument

    if f.size > max_bytes():
        raise ValidationError(f"File is too large; the limit is {max_bytes() // (1024 * 1024)} MB.")
    file_type = EXT_TYPE.get(_ext(f.name))
    if file_type is None:
        raise ValidationError("Only PDF, DOCX or XLSX files are accepted (no DOC, XLS or macro files).")
    if kind in HRDocument.POLICY_KINDS and file_type != Rev.PDF:
        raise ValidationError("Policies and manuals are uploaded as PDF only.")
    if file_type == Rev.PDF:
        f.seek(0)
        head = f.read(8)
        f.seek(0)
        if not head.startswith(b"%PDF-"):
            raise ValidationError("This file's content doesn't match its extension; it may be damaged or a "
                                  "different format.")
    else:
        _check_ooxml(f, file_type)
    return file_type


def sha256_of(f):
    h = hashlib.sha256()
    f.seek(0)
    for chunk in iter(lambda: f.read(1024 * 1024), b""):
        h.update(chunk)
    f.seek(0)
    return h.hexdigest()
