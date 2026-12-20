"""License and Certificate Register (owner decision D7, 2026-12-13).

One line per license or certificate an employee holds: number, dates, who
entered it. A renewal is a new line; a wrong line is voided with a reason.
Nothing is edited or deleted. Which positions need which credential is kept on
the type, so the register can list staff with none on file."""

from django.conf import settings
from django.db import models


class CredentialType(models.Model):
    LICENSE = "LICENSE"
    CERTIFICATE = "CERTIFICATE"
    KIND_CHOICES = [(LICENSE, "License"), (CERTIFICATE, "Certificate / training")]

    name = models.CharField(max_length=120, unique=True)
    kind = models.CharField(max_length=12, choices=KIND_CHOICES, default=LICENSE)
    issued_by = models.CharField("Issued by", max_length=120, blank=True)
    positions = models.ManyToManyField("employees.Position", blank=True, related_name="required_credentials",
                                       help_text="Positions that must hold it (for the 'missing' list).")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Credential(models.Model):
    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="credentials")
    ctype = models.ForeignKey(CredentialType, on_delete=models.PROTECT, related_name="credentials",
                              verbose_name="License or certificate")
    number = models.CharField("Number", max_length=60, blank=True)
    issued_on = models.DateField("Issued on", null=True, blank=True)
    expires_on = models.DateField("Valid until", null=True, blank=True, help_text="Blank = no expiry.")
    remarks = models.CharField(max_length=200, blank=True)
    entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    entered_at = models.DateTimeField(auto_now_add=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                  related_name="+")
    void_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["employee__surname", "employee__first_name", "ctype__name", "-expires_on"]

    def __str__(self):
        return f"{self.ctype} - {self.employee}"


class RegisterChange(models.Model):
    """Changes to the list of types (Audit Log, module "Licenses")."""

    text = models.CharField(max_length=255)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-changed_at"]


class ReminderSent(models.Model):
    """One reminder per credential per reminder point, so the daily job never repeats one."""

    credential = models.ForeignKey(Credential, on_delete=models.CASCADE, related_name="reminders")
    days_before = models.IntegerField()
    sent_on = models.DateField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["credential", "days_before"], name="one_reminder_per_point")]
