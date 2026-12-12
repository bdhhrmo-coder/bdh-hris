"""
Vehicles and ambulance, Phase 2 step veh-1 (owner plan and decisions of Dec 12, 2026; CLAUDE.md section 24).
Earlier design: knowledge plan of Nov 29, 2026, decisions D1-D10, B2, B8, G1.

Owner decisions of Dec 12, 2026:
  1. The trip approval is the EXISTING Local Official Errand (F59: Supervisor notes, AO approves) or the
     Official Business (Travel Order). No new Travel Authorization record. A vehicle request either hangs off
     one of those (no approval of its own) or stands alone (no traveller, e.g. picking up supplies: the office
     head notes, the AO approves; the COH for the AO's own).
  2. Drivers come from a short Driver list kept on "Vehicles and Drivers". The system WARNS, never blocks,
     when the duty schedule shows the driver off duty.
  3. (D8) A trip never creates OT or CTO. A trip that ends after the driver's shift, overnight, or on a day
     with no duty shift gets an "After hours" label: it marks the trip for HR's review and consideration for
     OT/CTO through the existing OT and CTO process. The decision stays a person's.

The system numbers, checks (out of service, double booking), tells people, and counts. People note, approve,
assign, drive and record. The ambulance log (step veh-2) uses the same record with kind Ambulance; it never holds patient details.
"""

from django.conf import settings
from django.db import models


class Vehicle(models.Model):
    """The hospital's vehicles (D1). Kept by the HR Administrator and the Dispatcher; switched off, never
    deleted."""

    SERVICE = "SERVICE"
    AMBULANCE = "AMBULANCE"
    KIND_CHOICES = [(SERVICE, "Service vehicle"), (AMBULANCE, "Ambulance")]

    name = models.CharField(max_length=60, help_text="As people call it, e.g. Service Van 1.")
    plate_no = models.CharField("Plate no.", max_length=20, unique=True)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default=SERVICE)
    seats = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Passengers, not counting the driver.")
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["kind", "name"]

    def __str__(self):
        return f"{self.name} ({self.plate_no})"


class VehicleDowntime(models.Model):
    """Out of service (D10c): an out-of-service vehicle cannot be assigned on those dates."""

    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, related_name="downtimes")
    start_date = models.DateField("From")
    end_date = models.DateField("To", null=True, blank=True, help_text="Blank = until further notice.")
    reason = models.CharField(max_length=200)
    job_order_ref = models.CharField("Job Order no.", max_length=20, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-start_date", "-pk"]

    def __str__(self):
        until = self.end_date.strftime("%b %d, %Y") if self.end_date else "until further notice"
        return f"{self.vehicle.name}: {self.start_date:%b %d, %Y} to {until}"

    def covers(self, first_day, last_day):
        return self.start_date <= last_day and (self.end_date is None or self.end_date >= first_day)


class Driver(models.Model):
    """The Driver list (decision 2). The Dispatcher picks the driver from it."""

    employee = models.OneToOneField("employees.Employee", on_delete=models.PROTECT, related_name="driver_line")
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["employee__surname", "employee__first_name"]

    def __str__(self):
        return self.employee.full_name


class SettingChange(models.Model):
    """Every change to the vehicles, out-of-service dates and the driver list (Audit Log module "Vehicles")."""

    what = models.CharField(max_length=120)
    detail = models.CharField(max_length=255)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-changed_at"]


class VehicleRequest(models.Model):
    FILED = "FILED"
    NOTED = "NOTED"
    APPROVED = "APPROVED"
    ASSIGNED = "ASSIGNED"
    OUT = "OUT"
    COMPLETED = "COMPLETED"
    RETURNED = "RETURNED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    NOT_SERVED = "NOT_SERVED"
    STATUS_CHOICES = [
        (FILED, "Filed (for the office head)"), (NOTED, "Noted by the office head (for the AO)"),
        (APPROVED, "Approved (for the Dispatcher)"), (ASSIGNED, "Vehicle and driver assigned"),
        (OUT, "On the trip"), (COMPLETED, "Completed"), (RETURNED, "Returned"), (REJECTED, "Disapproved"),
        (CANCELLED, "Cancelled"), (NOT_SERVED, "Not served (no vehicle or driver)"),
    ]
    APPROVAL_STATUSES = (FILED, NOTED)
    OPEN_STATUSES = (FILED, NOTED, APPROVED, ASSIGNED, OUT, RETURNED)
    BOOKED_STATUSES = (ASSIGNED, OUT)  # holds a vehicle and a driver

    NONE, CRASH, OTHER = "NONE", "CRASH", "OTHER"
    INCIDENT_CHOICES = [(NONE, "None"), (CRASH, "Crash or collision"), (OTHER, "Other")]

    reference = models.CharField(max_length=20, unique=True, editable=False)
    kind = models.CharField(max_length=10, choices=Vehicle.KIND_CHOICES, default=Vehicle.SERVICE)
    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="vehicle_requests",
                                 help_text="The requester.")
    section = models.ForeignKey("orgstructure.Section", on_delete=models.PROTECT, related_name="+")
    unit = models.ForeignKey("orgstructure.Unit", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    # The trip approval (decision 1): a Local Official Errand / Travel Order, single or a group request.
    official_request = models.ForeignKey("official_requests.OfficialRequest", on_delete=models.PROTECT, null=True,
                                         blank=True, related_name="vehicle_requests")
    official_batch = models.ForeignKey("official_requests.OfficialRequestBatch", on_delete=models.PROTECT,
                                       null=True, blank=True, related_name="vehicle_requests")

    purpose = models.TextField()
    pickup = models.CharField("Pick-up point", max_length=150, default="BDH")
    destination = models.CharField(max_length=255)
    depart_at = models.DateTimeField("Leave at")
    return_by = models.DateTimeField("Back by (estimate)")
    passengers = models.ManyToManyField("employees.Employee", blank=True, related_name="vehicle_trips")
    other_passengers = models.CharField("Other passengers or cargo", max_length=200, blank=True)

    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=FILED)
    filed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    filed_at = models.DateTimeField(auto_now_add=True)
    noted_at = models.DateTimeField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    # Dispatch (D5, D6: one vehicle per request).
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, null=True, blank=True, related_name="trips")
    driver = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, null=True, blank=True,
                               related_name="driven_trips")
    assigned_at = models.DateTimeField(null=True, blank=True)
    override_reason = models.CharField("Double-booking override reason", max_length=255, blank=True)

    # The trip as it happened (D5, D10e).
    actual_out = models.DateTimeField("Time out", null=True, blank=True)
    actual_back = models.DateTimeField("Time back", null=True, blank=True)
    odometer_out = models.PositiveIntegerField(null=True, blank=True)
    odometer_in = models.PositiveIntegerField(null=True, blank=True)
    fuel_litres = models.DecimalField("Fuel (litres)", max_digits=6, decimal_places=2, null=True, blank=True)
    fuel_ref = models.CharField("Fuel slip no.", max_length=40, blank=True)
    incident = models.CharField(max_length=6, choices=INCIDENT_CHOICES, blank=True)
    incident_text = models.CharField("What happened", max_length=500, blank=True)
    incident_ref = models.CharField("Report reference", max_length=80, blank=True)
    # Ambulance trip log (step veh-2; Nov 29 D1a-D1d). Recorded after the fact, no approval; the AO notes it.
    # No patient name or details anywhere.
    TRANSFER, CONDUCTION, OTHER_MEDICAL = "TRANSFER", "CONDUCTION", "OTHER"
    MEDICAL_PURPOSE_CHOICES = [(TRANSFER, "Patient transfer / referral"), (CONDUCTION, "Patient conduction home"),
                               (OTHER_MEDICAL, "Other medical transport")]
    WAITED, OTHER_FACILITY, MDRRMO, OTHER_HANDLING = "WAITED", "OTHER_FACILITY", "MDRRMO", "OTHER"
    HANDLING_CHOICES = [(WAITED, "Waited for the ambulance"), (OTHER_FACILITY, "Another facility's ambulance"),
                        (MDRRMO, "MDRRMO"), (OTHER_HANDLING, "Other")]
    received_at = models.DateTimeField("Request received", null=True, blank=True)
    medical_purpose = models.CharField("Purpose", max_length=10, choices=MEDICAL_PURPOSE_CHOICES, blank=True)
    unavailable_handling = models.CharField("Ambulance not available: handled by", max_length=15,
                                            choices=HANDLING_CHOICES, blank=True)
    ao_noted_at = models.DateTimeField("Noted by the AO", null=True, blank=True)
    ao_noted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="+")

    # D8 (decision 3): information for HR's review only; never creates OT or CTO.
    after_hours = models.BooleanField(default=False)
    after_hours_note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-depart_at", "-pk"]
        indexes = [models.Index(fields=["status"]), models.Index(fields=["depart_at"])]

    def __str__(self):
        return f"{self.reference}: {self.destination}"

    @property
    def office(self):
        return self.unit or self.section

    @property
    def parent(self):
        """The errand or Travel Order this trip belongs to (single request or group request), or None."""
        return self.official_request or self.official_batch

    @property
    def is_standalone(self):
        return self.official_request_id is None and self.official_batch_id is None

    @property
    def is_ambulance(self):
        return self.kind == Vehicle.AMBULANCE

    @property
    def response_minutes(self):
        """Ambulance: minutes from the request to the time out (for the veh-3 report)."""
        if self.received_at and self.actual_out:
            return max(0, int((self.actual_out - self.received_at).total_seconds() // 60))
        return None

    @property
    def km(self):
        if self.odometer_out is not None and self.odometer_in is not None:
            return self.odometer_in - self.odometer_out
        return None

    def may_view_transaction(self, acting_employee):
        from .access import can_view
        return can_view(acting_employee, self)

    def may_view_document(self, acting_employee):
        from .access import can_view
        return can_view(acting_employee, self)

    def may_upload_document(self, acting_employee):
        return acting_employee is not None and acting_employee.pk in (self.employee_id, self.driver_id)


class VehicleRequestAction(models.Model):
    request = models.ForeignKey(VehicleRequest, on_delete=models.CASCADE, related_name="actions")
    action = models.CharField(max_length=30)
    resulting_status = models.CharField(max_length=12, choices=VehicleRequest.STATUS_CHOICES)
    notes = models.CharField(max_length=500, blank=True)
    acted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="+")
    acted_at = models.DateTimeField(auto_now_add=True)
    # Part A (display only, accounts/processors.py).
    acting_capacity = models.CharField(max_length=10, blank=True, default="")
    acting_for = models.ForeignKey("employees.Employee", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta:
        ordering = ["acted_at", "pk"]

    LABELS = {"file": "Filed", "resubmit": "Resubmitted", "endorse": "Noted (office head)", "approve": "Approved",
              "return": "Returned", "reject": "Disapproved", "cancel": "Cancelled", "assign": "Vehicle and driver assigned",
              "reassign": "Vehicle or driver changed", "not_served": "Not served", "depart": "Left (time out)",
              "complete": "Back (trip recorded)", "parent_cancelled": "Cancelled with its errand / Travel Order",
              "record_ambulance": "Ambulance trip recorded", "record_unavailable": "Ambulance not available (recorded)",
              "ao_note": "Noted by the AO"}

    @property
    def label(self):
        return self.LABELS.get(self.action, self.action.replace("_", " ").capitalize())
