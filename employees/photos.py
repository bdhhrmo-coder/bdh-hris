"""Profile photo (Part 1d, owner plan 2026-11-29).

Optional; initials are shown when there is none. The employee uploads,
changes or removes their own photo; an HR Administrator may remove anyone's.
JPG or PNG only, up to settings.PROFILE_PHOTO_MAX_MB (2), checked by opening
the file, not by its name. It is cropped square, resized to PROFILE_PHOTO_SIZE
(256) pixels and saved again as a new JPEG, which drops EXIF/GPS data. The
stored name is random; the old file is deleted on change. It is served only
through photo_image (no public URL) to: the employee, HR, the AO, the COH and
Supervisors over that employee (view-only OIC rule applies). It never appears
on approval steps, queues, printouts or the Audit Log. RA 10173: the photo is
the only new personal data; no face recognition."""

import io
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile

from accounts.models import RoleAssignment as R

ALLOWED = {"JPEG", "PNG"}


def max_bytes():
    return int(getattr(settings, "PROFILE_PHOTO_MAX_MB", 2) * 1024 * 1024)


def process(upload):
    """Return a cleaned square JPEG (ContentFile) or raise ValidationError."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    if upload is None:
        raise ValidationError("Choose a photo first.")
    if upload.size > max_bytes():
        raise ValidationError(f"The photo is too large. The limit is {getattr(settings, 'PROFILE_PHOTO_MAX_MB', 2)} MB.")
    try:
        upload.seek(0)
        probe = Image.open(upload)
        kind = probe.format
        probe.verify()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        raise ValidationError("That file is not a JPG or PNG photo.")
    if kind not in ALLOWED:
        raise ValidationError("Only JPG or PNG photos are accepted.")
    upload.seek(0)
    img = Image.open(upload)
    img = ImageOps.exif_transpose(img)  # keep it upright, then the EXIF is dropped on save
    if img.mode not in ("RGB", "L"):
        background = Image.new("RGB", img.size, (255, 255, 255))
        rgba = img.convert("RGBA")
        background.paste(rgba, mask=rgba.split()[-1])
        img = background
    img = img.convert("RGB")
    size = int(getattr(settings, "PROFILE_PHOTO_SIZE", 256))
    img = ImageOps.fit(img, (size, size), method=Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=85)
    return ContentFile(out.getvalue(), name=f"{uuid.uuid4().hex}.jpg")


def set_photo(employee, upload, by_user):
    from .models import EmployeePhoto

    content = process(upload)
    photo = EmployeePhoto.objects.filter(employee=employee).first()
    old = photo.file.name if photo and photo.file else None
    if photo is None:
        photo = EmployeePhoto(employee=employee)
    photo.uploaded_by = by_user
    photo.file.save(content.name, content, save=False)
    photo.save()
    if old and old != photo.file.name:
        photo.file.storage.delete(old)
    return photo


def remove_photo(employee):
    from .models import EmployeePhoto

    photo = EmployeePhoto.objects.filter(employee=employee).first()
    if photo is None:
        return False
    if photo.file:
        photo.file.storage.delete(photo.file.name)
    photo.delete()
    return True


def may_view(acting, employee):
    if acting is None or employee is None:
        return False
    if acting.pk == employee.pk:
        return True
    for role in (R.HR_PROCESSOR, R.HR_ADMINISTRATOR, R.ADMINISTRATIVE_OFFICER, R.CHIEF_OF_HOSPITAL):
        if acting.has_role(role, viewing=True):
            return True
    from leave.permissions import is_supervisor_of

    return is_supervisor_of(acting, employee, viewing=True)


def may_remove(acting, employee):
    return acting is not None and (acting.pk == employee.pk or acting.has_role(R.HR_ADMINISTRATOR))


def initials(employee):
    parts = [(employee.first_name or "").strip(), (employee.surname or "").strip()]
    return "".join(p[0] for p in parts if p).upper() or "?"
