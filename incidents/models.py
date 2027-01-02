"""
Incident Reports (BDH-ADM-AO-10, Incident Reporting and Learning System; owner decision 2026-12-24, Option A;
CLAUDE.md §36). One record = one Incident Report Form (F01) and its line in the Incident Log (F02).

CONFIDENTIAL. Who reads what is in access.py. No patient or personnel names in any field: hospital/ case
number and roles only. These models are NOT registered in System Administration, never go to the 201 file and
are not linked to Performance or the Dashboard. Nothing is deleted.
"""

from django.conf import settings
from django.db import models


def _pairs(names):
    return [(n, n) for n in names]


# The lists of F01 and F02, word for word (the F02 Excel counts by these texts).
PERSONS = ["Patient", "Personnel", "Visitor/ watcher", "Student/ trainee", "None"]
CATEGORIES = [
    "Medication/ IV fluid", "Patient fall", "Patient identification", "Treatment/ procedure",
    "Diagnosis/ laboratory/ imaging", "Blood/ blood product", "Maternal/ newborn care",
    "Referral/ transfer/ transport", "Needlestick/ sharps injury", "Blood/ body fluid exposure",
    "Healthcare-associated infection", "Pressure injury", "Medical device/ equipment",
    "Utility (power/ water/ oxygen)", "Fire/ smoke", "Violence/ aggression", "Theft/ loss/ damage of property",
    "Missing patient/ left against advice", "Records/ data privacy/ EMR", "Other",
]
REPORTER_HARM = ["Near miss", "No harm", "Mild", "Moderate", "Severe", "Death"]
NOT_APPLICABLE = "Not applicable (non-patient)"
HARMS = REPORTER_HARM + [NOT_APPLICABLE]
EXTERNALS = ["None", "FDA", "NPC", "Surveillance", "Other"]
DISCLOSED = ["Yes", "No", "N/A"]
NOTIFIED = [("PHYSICIAN", "Attending physician"), ("UNIT_HEAD", "Unit Head"),
            ("PSO", "Patient Safety Officer"), ("COH", "Chief of Hospital")]


class IncidentReport(models.Model):
    # Before the PSO logs it
    SUBMITTED = "SUBMITTED"
    NOT_LOGGED = "NOT_LOGGED"
    # F02 status list
    OPEN = "OPEN"
    REVIEW = "REVIEW"
    ACTIONS = "ACTIONS"
    CLOSED = "CLOSED"
    STATUS_CHOICES = [
        (SUBMITTED, "Waiting for the Patient Safety Officer"), (NOT_LOGGED, "Not logged"),
        (OPEN, "Open"), (REVIEW, "Under review"), (ACTIONS, "Actions ongoing"), (CLOSED, "Closed"),
    ]
    LOG_STATUSES = [OPEN, REVIEW, ACTIONS, CLOSED]

    ONLINE, PAPER = "ONLINE", "PAPER"
    YES, NO, NA = "YES", "NO", "NA"

    ir_no = models.CharField("IR No.", max_length=12, unique=True, null=True, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=SUBMITTED)
    source = models.CharField(max_length=8, choices=[(ONLINE, "Kaagapay"), (PAPER, "Paper form")], default=ONLINE)
    # Blank reporter = an anonymous paper report.
    reporter = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    encoded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    submitted_at = models.DateTimeField(auto_now_add=True)
    received_on = models.DateField("Date received")
    pso_only = models.BooleanField("Send to the Patient Safety Officer only", default=False)

    # Part A
    occurred_on = models.DateField("Date of incident")
    occurred_time = models.TimeField("Time of incident", null=True, blank=True)
    section = models.ForeignKey("orgstructure.Section", on_delete=models.PROTECT, related_name="+")
    unit = models.ForeignKey("orgstructure.Unit", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    place = models.CharField("Exact place", max_length=100, blank=True)
    person = models.CharField("Person affected", max_length=20, choices=_pairs(PERSONS))
    patient_case_no = models.CharField("Hospital/ case no.", max_length=40, blank=True)
    patient_age = models.CharField("Age", max_length=20, blank=True)
    patient_sex = models.CharField("Sex", max_length=6, blank=True)
    person_role = models.CharField("Position or relationship (no name)", max_length=100, blank=True)
    person_unit = models.CharField("Unit/ address", max_length=100, blank=True)
    # Part B: stored as |type|type| so a filter works the same on every database
    types = models.TextField("Type of incident")
    other_type = models.CharField("Other type", max_length=100, blank=True)
    # Part C
    what_happened = models.TextField("What happened?")
    immediate_action = models.TextField("Immediate action taken")
    notified = models.JSONField("Who was told", default=dict, blank=True)  # {"PSO": "14:30"}; "" = time not given
    initial_harm = models.CharField("Harm (your first assessment)", max_length=20, choices=_pairs(REPORTER_HARM))
    item_kept = models.CharField(max_length=3, blank=True)
    item_kept_text = models.CharField("Item kept", max_length=100, blank=True)

    # Part E
    head_comments = models.TextField("Comments and immediate corrective action", blank=True)
    head_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    head_at = models.DateTimeField(null=True, blank=True)

    # Part F and F02 (Patient Safety Officer)
    logged_at = models.DateTimeField(null=True, blank=True)
    category = models.CharField("Final category", max_length=60, blank=True, choices=_pairs(CATEGORIES))
    description = models.CharField("Brief description (no names)", max_length=300, blank=True)
    harm = models.CharField("Harm level", max_length=30, blank=True, choices=_pairs(HARMS))
    severity = models.PositiveSmallIntegerField("A01 Severity (1-5)", null=True, blank=True)
    sentinel = models.BooleanField("Sentinel event", default=False)
    system_cause = models.CharField("System cause found?", max_length=3, blank=True)
    sir_no = models.CharField("SIR No. (AO-09F01)", max_length=50, blank=True)
    external = models.CharField("External report", max_length=15, default="None", choices=_pairs(EXTERNALS))
    disclosed = models.CharField("Disclosed to patient/ family", max_length=3, blank=True, choices=_pairs(DISCLOSED))
    review_result = models.TextField("Result of the review", blank=True)
    roa_ref = models.CharField("Linked ROA ref.", max_length=20, blank=True)
    remarks = models.TextField(blank=True)
    feedback = models.TextField("Feedback to the reporter", blank=True)
    closed_on = models.DateField("Date closed", null=True, blank=True)
    not_logged_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-received_on", "-id"]

    def __str__(self):
        return self.reference

    @property
    def reference(self):
        return self.ir_no or f"Report {self.pk}"

    @property
    def types_list(self):
        return [t for t in self.types.split("|") if t]

    @staticmethod
    def pack_types(names):
        return "|" + "|".join(c for c in CATEGORIES if c in names) + "|"

    @property
    def types_text(self):
        return ", ".join(f"Other: {self.other_type}" if t == "Other" and self.other_type else t for t in self.types_list)

    @property
    def area(self):
        return self.unit or self.section

    @property
    def area_text(self):
        name = f"{self.unit.name} ({self.section})" if self.unit_id else str(self.section)
        return f"{name}, {self.place}" if self.place else name

    @property
    def notified_list(self):
        return [(label, self.notified[key]) for key, label in NOTIFIED if key in self.notified]

    @property
    def is_open(self):
        return self.status in (self.SUBMITTED, self.OPEN, self.REVIEW, self.ACTIONS)

    @property
    def is_logged(self):
        return self.status in self.LOG_STATUSES

    @property
    def is_serious(self):
        """Severe harm, death or a sentinel event: tell the PSO, the Unit Head and the COH at once."""
        return self.sentinel or (self.harm or self.initial_harm) in ("Severe", "Death")


class IncidentFocal(models.Model):
    """Who reads only the reports of their own concern (AO-10 Sections 4-5). Set by the PSO on Incident Settings."""

    DPO, IPC, SAFETY = "DPO", "IPC", "SAFETY"
    KIND_CHOICES = [(DPO, "Data Protection Officer"), (IPC, "IPC Nurse"), (SAFETY, "Safety Officer")]

    kind = models.CharField(max_length=10, choices=KIND_CHOICES, unique=True)
    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, null=True, blank=True, related_name="+")


class IncidentAction(models.Model):
    """History. `notes` holds field names or a person's office only, NEVER what a report says: the Audit Log
    shows these rows to people who may not read incident reports."""

    LABELS = {
        "submit": "Report sent", "encode": "Paper report encoded", "log": "Received and numbered",
        "not_logged": "Not logged", "head": "Unit Head comments saved", "update": "PSO entries updated",
        "correct": "Report details corrected by the PSO", "close": "Closed", "reopen": "Reopened",
        "print_f01": "F01 printed", "print_f02": "Incident Log printed", "focal": "Incident Settings changed",
    }

    report = models.ForeignKey(IncidentReport, on_delete=models.PROTECT, null=True, blank=True, related_name="actions")
    action = models.CharField(max_length=12)
    notes = models.CharField(max_length=300, blank=True)
    acted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    acted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["acted_at", "id"]

    @property
    def label(self):
        return self.LABELS.get(self.action, self.action)
