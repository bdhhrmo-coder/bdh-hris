"""Part 1d (owner plan 2026-11-29): optional profile photo. Made-up data only."""

import io
import shutil
import tempfile
from datetime import date

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from accounts.models import RoleAssignment as R
from employees.models import Employee, EmployeePhoto
from orgstructure.models import Section, Unit

MEDIA = tempfile.mkdtemp(prefix="photo_test_")


def person(username, role=None, section=None, unit=None, first="Test"):
    user = User.objects.create_user(username, password="x")
    e = Employee.objects.create(user=user, employee_id=username.upper(), surname=username.title(), first_name=first,
                                date_hired=date(2024, 1, 1), employment_status="REGULAR")
    if role:
        R.objects.create(employee=e, role=role, section=section, unit=unit)
    return e


def image_bytes(fmt="JPEG", size=(400, 300), exif=False):
    img = Image.new("RGB", size, (200, 30, 30))
    out = io.BytesIO()
    if exif:
        ex = Image.Exif()
        ex[0x010F] = "MadeUpCamera"  # Make
        ex[0x8825] = {2: (14.0, 35.0, 0.0)}  # GPS latitude
        img.save(out, format=fmt, exif=ex)
    else:
        img.save(out, format=fmt)
    return out.getvalue()


@override_settings(MEDIA_ROOT=MEDIA)
class PhotoTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        self.lab = Section.objects.get(name="Laboratory Section")
        self.nursing = Section.objects.get(name="Nursing Service Section")
        self.emp = person("ph_emp")
        self.emp.sections.add(self.lab)

    def upload(self, who, data, name="me.jpg", ctype="image/jpeg"):
        self.client.force_login(who.user)
        return self.client.post(reverse("employees:my_photo"),
                                {"photo": SimpleUploadedFile(name, data, content_type=ctype)}, follow=True)

    def test_upload_is_squared_and_exif_removed(self):
        self.upload(self.emp, image_bytes(exif=True))
        photo = EmployeePhoto.objects.get(employee=self.emp)
        self.assertTrue(photo.file.name.startswith("photos/"))
        self.assertNotIn("me", photo.file.name.split("/")[-1])  # random name, not the original
        with photo.file.open("rb") as f:
            img = Image.open(f)
            img.load()
            self.assertEqual(img.size, (256, 256))
            self.assertEqual(img.format, "JPEG")
            self.assertEqual(len(img.getexif()), 0)

    def test_png_accepted(self):
        self.upload(self.emp, image_bytes("PNG"), "me.png", "image/png")
        self.assertTrue(EmployeePhoto.objects.filter(employee=self.emp).exists())

    def test_too_large_refused(self):
        with override_settings(PROFILE_PHOTO_MAX_MB=0.0001):
            page = self.upload(self.emp, image_bytes())
        self.assertContains(page, "too large")
        self.assertFalse(EmployeePhoto.objects.filter(employee=self.emp).exists())

    def test_renamed_non_image_refused(self):
        page = self.upload(self.emp, b"%PDF-1.4 not a photo", "me.jpg")
        self.assertContains(page, "not a JPG or PNG")
        self.assertFalse(EmployeePhoto.objects.filter(employee=self.emp).exists())

    def test_gif_refused(self):
        out = io.BytesIO()
        Image.new("RGB", (50, 50)).save(out, format="GIF")
        page = self.upload(self.emp, out.getvalue(), "me.jpg")
        self.assertContains(page, "Only JPG or PNG")

    def test_change_deletes_old_file_and_remove_deletes_it(self):
        self.upload(self.emp, image_bytes())
        first = EmployeePhoto.objects.get(employee=self.emp).file
        storage, old_name = first.storage, first.name
        self.upload(self.emp, image_bytes("PNG"), "two.png", "image/png")
        self.assertFalse(storage.exists(old_name))
        new_name = EmployeePhoto.objects.get(employee=self.emp).file.name
        self.client.post(reverse("employees:my_photo"), {"remove": "1"})
        self.assertFalse(EmployeePhoto.objects.filter(employee=self.emp).exists())
        self.assertFalse(storage.exists(new_name))

    def test_who_may_see_the_photo(self):
        self.upload(self.emp, image_bytes())
        url = reverse("employees:photo_image", args=[self.emp.pk])
        allowed = [self.emp, person("ph_hrp", R.HR_PROCESSOR), person("ph_ao", R.ADMINISTRATIVE_OFFICER),
                   person("ph_coh", R.CHIEF_OF_HOSPITAL), person("ph_labhead", R.SUPERVISOR, section=self.lab)]
        refused = [person("ph_other"), person("ph_nursehead", R.SUPERVISOR, section=self.nursing),
                   person("ph_ictu", R.ICTU_STAFF)]
        for who in allowed:
            self.client.force_login(who.user)
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, who)
            self.assertEqual(r["Content-Type"], "image/jpeg")
        for who in refused:
            self.client.force_login(who.user)
            self.assertEqual(self.client.get(url).status_code, 403, who)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_initials_when_no_photo_or_not_allowed(self):
        self.client.force_login(self.emp.user)
        page = self.client.get(reverse("employees:my_profile_edit_request"))
        self.assertContains(page, "avatar-initials")
        self.assertContains(page, ">TP<")  # Test + Ph_emp

    def test_hr_administrator_may_remove_anyones_photo_processor_may_not(self):
        self.upload(self.emp, image_bytes())
        url = reverse("employees:photo_remove", args=[self.emp.pk])
        self.client.force_login(person("ph_hrp2", R.HR_PROCESSOR).user)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(person("ph_hra", R.HR_ADMINISTRATOR).user)
        self.client.post(url)
        self.assertFalse(EmployeePhoto.objects.filter(employee=self.emp).exists())

    def test_photo_never_on_queues_or_printouts(self):
        from pathlib import Path
        from django.conf import settings
        base = Path(settings.BASE_DIR)
        for p in base.rglob("*.html"):
            if "queue" in p.name or "print" in p.name or "auditlog" in p.parts:
                self.assertNotIn("{% avatar", p.read_text(), p)
