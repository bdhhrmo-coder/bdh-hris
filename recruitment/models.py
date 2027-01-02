"""Recruitment, Phase 1 (owner decisions D2, D4, D7 of 2026-12-14; CLAUDE.md §29).

Plantilla list: BDH's reference copy of the plantilla the Provincial HRMO keeps (D4). HR loads it from the
copies the Capitol sends (Excel) and keeps it current; every change is logged. Who holds an item is kept as
dated occupancy lines, never overwritten, so the vacancy date and history stay readable.

Recruitment request: BDH's request to fill a vacancy. A plantilla request goes up to the Capitol, where the
Governor is the appointing authority (D2); HR records what the Capitol did. A COSP request is decided inside
BDH. A vacancy on the list never authorizes anything by itself: only an approved request does.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q


class PlantillaItem(models.Model):
    ACTIVE = "ACTIVE"
    ABOLISHED = "ABOLISHED"
    STATUS_CHOICES = [(ACTIVE, "Active"), (ABOLISHED, "Abolished")]

    item_no = models.CharField("Item No.", max_length=50, unique=True)
    position_title = models.CharField("Position title", max_length=150)
    # The shared Position record for the title (employees/positions.py), for later phases (QS per position).
    position_ref = models.ForeignKey("employees.Position", on_delete=models.PROTECT, null=True, blank=True,
                                     related_name="plantilla_items", editable=False)
    salary_grade = models.CharField("Salary grade", max_length=10, blank=True)
    section = models.ForeignKey("orgstructure.Section", on_delete=models.PROTECT, null=True, blank=True,
                                related_name="plantilla_items")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=ACTIVE)
    remarks = models.CharField(max_length=255, blank=True)
    # First day with no holder; blank while someone holds it. Kept by recruitment/plantilla.py only.
    vacant_since = models.DateField("Vacant since", null=True, blank=True)
    as_of = models.DateField("Copy as of", null=True, blank=True,
                             help_text="Date of the Provincial HRMO copy this item was last loaded from.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["item_no"]

    def __str__(self):
        return f"{self.item_no} - {self.position_title}"

    def save(self, *args, **kwargs):
        from employees.positions import position_for

        self.position_ref = position_for(self.position_title)
        super().save(*args, **kwargs)

    @property
    def current(self):
        """The current occupancy line, or None (vacant)."""
        cached = getattr(self, "_current", "unset")
        if cached == "unset":
            cached = self.occupancies.filter(end_date__isnull=True).select_related("employee").first()
            self._current = cached
        return cached


class PlantillaOccupancy(models.Model):
    """Who held an item, from when to when. Never edited: a change closes the line and opens a new one."""

    item = models.ForeignKey(PlantillaItem, on_delete=models.PROTECT, related_name="occupancies")
    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="plantilla_lines")
    start_date = models.DateField(null=True, blank=True, help_text="Blank = before the list was loaded.")
    end_date = models.DateField(null=True, blank=True, help_text="Last day held. Blank = holds it now.")

    class Meta:
        ordering = ["item", "-start_date"]
        constraints = [
            models.UniqueConstraint(fields=["item"], condition=Q(end_date__isnull=True),
                                    name="one_current_holder_per_item"),
            models.UniqueConstraint(fields=["employee"], condition=Q(end_date__isnull=True),
                                    name="one_current_item_per_employee"),
        ]


class PlantillaChange(models.Model):
    """Log of every change to the list (Audit Log module "Recruitment")."""

    item = models.ForeignKey(PlantillaItem, on_delete=models.PROTECT, related_name="changes", null=True, blank=True)
    action = models.CharField(max_length=20)
    text = models.CharField(max_length=500)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-changed_at", "-pk"]

    LABELS = {"import": "Copy loaded", "add": "Item added", "edit": "Item changed", "holder": "Holder changed",
              "abolish": "Item abolished", "restore": "Item restored"}

    @property
    def label(self):
        return self.LABELS.get(self.action, self.action)


class RecruitmentRequest(models.Model):
    PLANTILLA = "PLANTILLA"
    COSP = "COSP"
    TRACK_CHOICES = [(PLANTILLA, "Plantilla item"), (COSP, "COSP")]

    SUBMITTED = "SUBMITTED"
    ENDORSED = "ENDORSED"  # Phase 1 only (HR Administrator step, removed 2026-12-22); never set now
    RECOMMENDED = "RECOMMENDED"
    APPROVED = "APPROVED"
    FILED = "FILED"
    FORWARDED = "FORWARDED"
    CAPITOL_APPROVED = "CAPITOL_APPROVED"
    RETURNED = "RETURNED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    ON_HOLD = "ON_HOLD"
    STATUS_CHOICES = [
        (SUBMITTED, "Submitted"), (ENDORSED, "Endorsed by HR"), (RECOMMENDED, "Recommended by the AO"),
        (APPROVED, "Approved by the COH"), (FILED, "Filed by HR"), (FORWARDED, "Forwarded to the Capitol"),
        (CAPITOL_APPROVED, "Approved by the Capitol"), (RETURNED, "Returned"), (REJECTED, "Disapproved"),
        (CANCELLED, "Cancelled"), (ON_HOLD, "On hold (HR)"),
    ]

    FUND_PGP = "PGP"
    FUND_LGU = "LGU"
    FUND_OTHER = "OTHER"
    FUNDING_CHOICES = [(FUND_PGP, "PGP (Provincial Government of Palawan)"), (FUND_LGU, "LGU (Local Government Unit)"),
                       (FUND_OTHER, "Other (state it in the justification)")]

    # BDH-ADM-HR-01F01 (Manpower Requisition Form) items 3, 7-10, 12-13 (owner decision P3, 2026-12-22).
    REASON_CHOICES = [("RESIGNATION", "Resignation"), ("RETIREMENT", "Retirement"), ("DEATH", "Death"),
                      ("TERMINATION", "Termination / dismissal"), ("TRANSFER", "Transfer"),
                      ("NEW", "New / newly created position"), ("OTHER", "Other")]
    NATURE_NEW = "NEW"
    NATURE_REPLACEMENT = "REPLACEMENT"
    NATURE_ADDITIONAL = "ADDITIONAL"
    NATURE_CHOICES = [(NATURE_NEW, "New"), (NATURE_REPLACEMENT, "Replacement"), (NATURE_ADDITIONAL, "Additional")]
    MODE_CHOICES = [("ORIGINAL", "Original appointment (no incumbent)"),
                    ("PROMOTION", "Promotion (next-in-rank considered first)"), ("TRANSFER", "Transfer"),
                    ("EXTERNAL", "External hiring")]

    reference = models.CharField(max_length=20, unique=True)
    track = models.CharField(max_length=10, choices=TRACK_CHOICES)
    item = models.ForeignKey(PlantillaItem, on_delete=models.PROTECT, null=True, blank=True, related_name="requests")
    section = models.ForeignKey("orgstructure.Section", on_delete=models.PROTECT, null=True, blank=True,
                                related_name="+")
    unit = models.ForeignKey("orgstructure.Unit", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    position_title = models.CharField("Position", max_length=150)
    date_required = models.DateField("Date required", null=True, blank=True)
    vacancy_reason = models.CharField("Reason for vacancy", max_length=15, choices=REASON_CHOICES, blank=True)
    vacancy_reason_other = models.CharField("Other reason", max_length=150, blank=True)
    nature = models.CharField("Nature of request", max_length=12, choices=NATURE_CHOICES, blank=True)
    replaces_name = models.CharField("Employee to replace", max_length=150, blank=True)
    hiring_mode = models.CharField("Recommended mode of hiring", max_length=10, choices=MODE_CHOICES, blank=True)
    education_req = models.TextField("Educational requirement", blank=True)
    preferred_quals = models.TextField("Preferred qualifications / experience", blank=True)
    workers_needed = models.PositiveSmallIntegerField("Number needed", default=1)
    funding = models.CharField("Funding source", max_length=10, choices=FUNDING_CHOICES, blank=True)
    duration_months = models.PositiveSmallIntegerField("Contract length (months)", null=True, blank=True)
    duties = models.TextField("Main duties", blank=True)
    justification = models.TextField("Why the post must be filled", blank=True)
    # F01 "For HRS use only": Hold (owner 2026-12-23). The status the request goes back to when released.
    held_from = models.CharField(max_length=20, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=SUBMITTED)
    filed_by = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="recruitment_requests")
    filed_at = models.DateTimeField(auto_now_add=True)
    # What HR recorded about the Capitol (plantilla only; D2: the Governor appoints).
    forwarded_on = models.DateField("Date forwarded to the Capitol", null=True, blank=True)
    forward_ref = models.CharField("Transmittal reference", max_length=120, blank=True)
    capitol_on = models.DateField("Date of the Capitol's action", null=True, blank=True)
    capitol_ref = models.CharField("Capitol reference", max_length=120, blank=True)

    class Meta:
        ordering = ["-filed_at", "-pk"]

    def __str__(self):
        return self.reference


class RecruitmentRequestAction(models.Model):
    request = models.ForeignKey(RecruitmentRequest, on_delete=models.CASCADE, related_name="actions")
    action = models.CharField(max_length=30)
    resulting_status = models.CharField(max_length=20, choices=RecruitmentRequest.STATUS_CHOICES)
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

    LABELS = {"file": "Filed", "resubmit": "Resubmitted", "endorse": "Endorsed (HR Administrator)",
              "recommend": "Recommended (AO)", "approve": "Approved (COH)", "mark_filed": "Filed by HR", "edit": "Edited", "return": "Returned",
              "reject": "Disapproved", "cancel": "Cancelled", "forward": "Forwarded to the Capitol (recorded by HR)",
              "capitol_approve": "Approved by the Capitol (recorded by HR)",
              "capitol_return": "Returned by the Capitol (recorded by HR)",
              "capitol_reject": "Disapproved by the Capitol (recorded by HR)", "hold": "Put on hold (HR)",
              "release": "Taken off hold (HR)"}

    @property
    def label(self):
        return self.LABELS.get(self.action, self.action.replace("_", " ").capitalize())


# --- Phase 2: Notice of Vacancy, applicants and applications (owner decisions P1-P3, 2026-12-22) -------------

# BDH-ADM-HR-01F03 Part A, in the form's order. HR ticks the ones a posting asks for (F02 "documents required").
DOCUMENTS = [
    ("letter", "Application letter"),
    ("pds", "Personal Data Sheet (CS Form No. 212) with Work Experience Sheet"),
    ("eligibility", "Certificate of Eligibility / PRC License (photocopy; original shown)"),
    ("tor", "Transcript of Records / Diploma"),
    ("training", "Certificates of relevant training or seminars"),
    ("employment", "Certificate of employment / service record"),
    ("clearance", "NBI or Police Clearance"),
    ("rating", "Most recent performance rating (promotion or transfer applicants)"),
]
DOCUMENT_LABELS = dict(DOCUMENTS)
DEFAULT_DOCUMENTS = ["letter", "pds", "eligibility", "tor", "training"]


class VacancyPosting(models.Model):
    """A Notice of Vacancy (BDH-ADM-HR-01F02): HR prepares it from an approved request, the COH approves it
    (P2). Open or closed is worked out from the dates, never stored."""

    DRAFT = "DRAFT"
    FOR_APPROVAL = "FOR_APPROVAL"
    RETURNED = "RETURNED"
    APPROVED = "APPROVED"
    CANCELLED = "CANCELLED"
    STATUS_CHOICES = [(DRAFT, "Draft"), (FOR_APPROVAL, "Waiting: COH"), (RETURNED, "Returned to HR"),
                      (APPROVED, "Approved by the COH"), (CANCELLED, "Cancelled")]

    vacancy_id = models.CharField("Vacancy ID", max_length=20, unique=True)
    request = models.ForeignKey(RecruitmentRequest, on_delete=models.PROTECT, related_name="postings")
    position_title = models.CharField("Position", max_length=150)
    item_no = models.CharField("Item No.", max_length=50, blank=True)
    salary_grade = models.CharField("Salary grade", max_length=10, blank=True)
    salary = models.CharField("Salary", max_length=80, blank=True, help_text='e.g. "27,000.00 / month"')
    vacancies = models.PositiveSmallIntegerField("Number of vacancies", default=1)
    section = models.ForeignKey("orgstructure.Section", on_delete=models.PROTECT, null=True, blank=True,
                                related_name="+")
    benefits = models.TextField("Benefits and other perks", blank=True)
    qs_education = models.TextField("Education", blank=True)
    qs_experience = models.TextField("Work experience", blank=True)
    qs_training = models.TextField("Training", blank=True)
    qs_eligibility = models.TextField("Eligibility", blank=True)
    qs_certification = models.TextField("Certification", blank=True)
    general_function = models.TextField("Brief description of the general function", blank=True)
    duties = models.TextField("Duties and responsibilities", blank=True)
    documents = models.JSONField("Documents required", default=list, blank=True)
    other_documents = models.CharField("Other position-specific requirements", max_length=300, blank=True)
    how_to_apply = models.TextField("How to submit", blank=True)
    posted_on = models.DateField("Posting starts")
    closing_date = models.DateField("Deadline for submission")
    # Phase 4: the interview context ticked on F05; it sets how many criteria each rater scores (7 or 11).
    TYPE_ORIGINAL = "A"
    TYPE_PROMOTION = "B"
    TYPE_EXECUTIVE = "C"
    TYPE_COSP = "COSP"
    TYPE_CHOICES = [(TYPE_ORIGINAL, "A - Original Appointment / Non-Supervisory"), (TYPE_PROMOTION, "B - Promotion"),
                    (TYPE_EXECUTIVE, "C - Division Chief / Executive-Managerial"), (TYPE_COSP, "COSP engagement")]
    assessment_type = models.CharField("Interview context (F05)", max_length=4, choices=TYPE_CHOICES, blank=True)
    status = models.CharField(max_length=15, choices=STATUS_CHOICES, default=DRAFT)
    prepared_by = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-posted_on", "-pk"]

    def __str__(self):
        return f"{self.vacancy_id} {self.position_title}"

    def checklist_items(self):
        """(key, label) of every document this posting asks for, "other" last."""
        out = [(k, DOCUMENT_LABELS[k]) for k, _ in DOCUMENTS if k in (self.documents or [])]
        if self.other_documents:
            out.append(("other", self.other_documents))
        return out


class VacancyPostingAction(models.Model):
    posting = models.ForeignKey(VacancyPosting, on_delete=models.CASCADE, related_name="actions")
    action = models.CharField(max_length=20)
    notes = models.CharField(max_length=500, blank=True)
    acted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="+")
    acted_at = models.DateTimeField(auto_now_add=True)
    acting_capacity = models.CharField(max_length=10, blank=True, default="")
    acting_for = models.ForeignKey("employees.Employee", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta:
        ordering = ["acted_at", "pk"]

    LABELS = {"create": "Draft prepared", "edit": "Draft edited", "submit": "Sent to the COH",
              "resubmit": "Sent again to the COH", "approve": "Approved (COH)", "return": "Returned to HR",
              "cancel": "Cancelled", "start_moved": "Posting start moved to the approval date",
              "assess_type": "Interview context set", "panel_add": "Panel member added (F14)",
              "panel_remove": "Panel member removed", "declare": "Conflict of interest declaration recorded (F14)",
              "schedule": "Interview schedule recorded (F04)",
              "deliberate": "Deliberation recorded (F13)", "rank": "Ranking line recorded (F15)",
              "rank_remove": "Ranking line removed", "rank_submit": "Ranking submitted to the COH (F15 / F06)",
              "rank_return": "Ranking returned to HR by the COH",
              "sel_prepare": "Selection prepared (F07)", "sel_edit": "Selection edited (F07)",
              "sel_resubmit": "Selection sent again (F07)", "sel_recommend": "Selection recommended (AO)",
              "sel_approve": "Selection approved (COH)", "sel_return": "Selection returned to HR",
              "sel_forward": "Appointment forwarded to the Capitol (recorded by HR)",
              "sel_appoint": "Appointed by the Governor (recorded by HR)",
              "sel_not_appoint": "Not appointed by the Governor (recorded by HR)",
              "sel_cancel": "Selection cancelled"}

    @property
    def label(self):
        return self.LABELS.get(self.action, self.action)


class Applicant(models.Model):
    """A person who applied, entered once by HR (D1: no public form). Kept 3 years when unsuccessful (D8,
    display only; nothing is deleted by the system)."""

    surname = models.CharField(max_length=80)
    first_name = models.CharField("First name", max_length=80)
    middle_name = models.CharField("Middle name", max_length=80, blank=True)
    name_ext = models.CharField("Name extension", max_length=10, blank=True)
    birth_date = models.DateField("Date of birth")
    mobile = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    address = models.CharField(max_length=255, blank=True)
    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="+", help_text="Only if the applicant works at BDH now.")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["surname", "first_name", "pk"]

    def __str__(self):
        return self.full_name

    @property
    def full_name(self):
        parts = [self.first_name, (self.middle_name[:1] + ".") if self.middle_name else "", self.surname,
                 self.name_ext]
        return " ".join(p for p in parts if p)


class Application(models.Model):
    RECEIVED = "RECEIVED"
    INCOMPLETE = "INCOMPLETE"
    COMPLETE = "COMPLETE"
    WITHDRAWN = "WITHDRAWN"
    STATUS_CHOICES = [(RECEIVED, "Received, documents not yet checked"), (INCOMPLETE, "Incomplete"),
                      (COMPLETE, "Documents complete"), (WITHDRAWN, "Withdrawn")]
    HOW_CHOICES = [("IN_PERSON", "In person"), ("EMAIL", "By email"), ("MAIL", "By mail or courier")]
    # Checklist values (F03 Part A).
    DOC_COMPLETE = "C"
    DOC_INCOMPLETE = "I"
    DOC_NA = "NA"
    DOC_CHOICES = [(DOC_COMPLETE, "Complete"), (DOC_INCOMPLETE, "Incomplete"), (DOC_NA, "Not applicable")]

    control_no = models.CharField("Control No.", max_length=12, unique=True)
    posting = models.ForeignKey(VacancyPosting, on_delete=models.PROTECT, related_name="applications")
    applicant = models.ForeignKey(Applicant, on_delete=models.PROTECT, related_name="applications")
    received_on = models.DateField("Date received")
    received_how = models.CharField("How received", max_length=10, choices=HOW_CHOICES)
    checklist = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=RECEIVED)
    complete_by = models.DateField("Complete the documents by", null=True, blank=True)
    # Phase 4 part 2: written consent to verify references and documents (F17 "Written consent on file?"). Kept
    # independent of the form used (F10 Rev 1 or a separate consent form; Athan has not chosen yet).
    consent_on = models.DateField("Consent signed on", null=True, blank=True)
    consent_record = models.CharField("Where the signed consent is kept", max_length=150, blank=True)
    consent_withdrawn_on = models.DateField("Consent withdrawn on", null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["control_no"]
        constraints = [models.UniqueConstraint(fields=["posting", "applicant"], name="one_application_per_posting")]

    def __str__(self):
        return self.control_no

    @property
    def late(self):
        """Received outside the posting period (F03 Part C); a flag for the HRMPSB, never a block."""
        p = self.posting
        return self.received_on > p.closing_date or self.received_on < p.posted_on


class ApplicationAction(models.Model):
    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="actions")
    action = models.CharField(max_length=20)
    notes = models.CharField(max_length=500, blank=True)
    acted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="+")
    acted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["acted_at", "pk"]

    LABELS = {"receive": "Application received", "checklist": "Documents checked", "withdraw": "Withdrawn",
              "applicant_edit": "Applicant details changed", "reopen": "Withdrawal undone",
              "screen": "Screened (F03)", "rescreen": "Screening changed",
              "rate": "Panel rating encoded (F05)", "rate_correct": "Panel rating corrected (F05)",
              "consent": "Written consent to verify recorded", "consent_withdraw": "Consent withdrawn",
              "refcheck": "Reference check recorded (F17)", "refcheck_void": "Reference check voided",
              "refcheck_resolve": "Reference check concerns resolved by the HRMPSB"}

    @property
    def label(self):
        return self.LABELS.get(self.action, self.action)


class Screening(models.Model):
    """Preliminary evaluation of one application (F03 Parts B and C, Recruitment Phase 3). The HRMPSB
    secretariat or HR judges each factor against the Notice of Vacancy's QS; the system only records it and
    suggests the overall result (owner decision 2026-12-23). Nothing is rejected automatically."""

    YES = "Y"
    NO = "N"
    YN = [(YES, "Yes"), (NO, "No")]
    QUALIFIED = "QUALIFIED"
    NOT_QUALIFIED = "NOT_QUALIFIED"
    INCOMPLETE = "INCOMPLETE"
    RESULT_CHOICES = [(QUALIFIED, "Qualified: proceed to comparative assessment"),
                      (NOT_QUALIFIED, "Not qualified"),
                      (INCOMPLETE, "Incomplete: applicant asked to complete the documents")]
    # F03 Part B factors and Part C items, in the form's order: (field, label).
    FACTORS = [("education", "Education"), ("training", "Training"), ("experience", "Experience"),
               ("eligibility", "Eligibility")]
    CHECKS = [("no_case", "No record of administrative case resulting in dismissal, or disqualification under "
                          "the BDH Re-Hiring Policy (BDH-ADM-HR-00)"),
              ("no_relation", "No undisclosed relationship with an HRMPSB member that would constitute nepotism "
                              "(cross-check with the Annex F disclosures on file)"),
              ("on_time", "Application submitted within the posting period")]

    application = models.OneToOneField(Application, on_delete=models.CASCADE, related_name="screening")
    education = models.CharField(max_length=1, choices=YN)
    education_note = models.CharField("Remarks / basis", max_length=300, blank=True)
    training = models.CharField(max_length=1, choices=YN)
    training_note = models.CharField("Remarks / basis", max_length=300, blank=True)
    experience = models.CharField(max_length=1, choices=YN)
    experience_note = models.CharField("Remarks / basis", max_length=300, blank=True)
    eligibility = models.CharField(max_length=1, choices=YN)
    eligibility_note = models.CharField("Remarks / basis", max_length=300, blank=True)
    no_case = models.CharField(max_length=1, choices=YN)
    no_relation = models.CharField(max_length=1, choices=YN)
    on_time = models.CharField(max_length=1, choices=YN)
    result = models.CharField(max_length=14, choices=RESULT_CHOICES)
    reason = models.CharField("Reason", max_length=500, blank=True)
    override = models.CharField("Why the result differs from the checks", max_length=500, blank=True)
    screened_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    screened_at = models.DateTimeField()

    def __str__(self):
        return f"{self.application.control_no}: {self.get_result_display()}"


# --- Phase 4, part 1: panel, conflict of interest, shortlist schedule, paper ratings -----------------------

class PanelMember(models.Model):
    """One person on the HRMPSB panel for one Notice of Vacancy, with their F14 declaration as signed on paper
    and encoded by HR or the secretariat. A member who is not a BDH employee is typed by name."""

    CHAIR = "CHAIR"
    MEMBER = "MEMBER"
    ALTERNATE = "ALTERNATE"
    SECRETARIAT = "SECRETARIAT"
    ROLE_CHOICES = [(CHAIR, "Chairperson"), (MEMBER, "Member"), (ALTERNATE, "Alternate"),
                    (SECRETARIAT, "Secretariat")]
    RATERS = (CHAIR, MEMBER, ALTERNATE)

    posting = models.ForeignKey(VacancyPosting, on_delete=models.CASCADE, related_name="panel")
    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="+")
    name = models.CharField("Name", max_length=150)
    designation = models.CharField("Position / designation", max_length=150, blank=True)
    role = models.CharField("Role in the HRMPSB", max_length=12, choices=ROLE_CHOICES)
    declared_on = models.DateField("F14 signed on", null=True, blank=True)
    has_relationship = models.BooleanField(default=False)
    declared_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="+")
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["role", "name", "pk"]
        constraints = [models.UniqueConstraint(fields=["posting", "employee"], name="one_panel_line_per_employee",
                                               condition=models.Q(employee__isnull=False))]

    def __str__(self):
        return self.name

    @property
    def rates(self):
        return self.role in self.RATERS

    @property
    def declared(self):
        return self.declared_on is not None


class Recusal(models.Model):
    """An applicant a panel member declared a relationship with on F14; that member never rates them."""

    member = models.ForeignKey(PanelMember, on_delete=models.CASCADE, related_name="recusals")
    application = models.ForeignKey(Application, on_delete=models.PROTECT, related_name="recusals")
    nature = models.CharField("Nature of relationship", max_length=150)
    degree = models.CharField("Degree (if by consanguinity or affinity)", max_length=40, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["member", "application"], name="one_recusal_per_pair")]


class Interview(models.Model):
    """The F04 panel interview schedule line of one shortlisted (qualified) application."""

    application = models.OneToOneField(Application, on_delete=models.CASCADE, related_name="interview")
    on = models.DateField("Interview date")
    start = models.TimeField("Start")
    end = models.TimeField("End", null=True, blank=True)
    venue = models.CharField("Venue / mode", max_length=150, help_text='e.g. "Face-to-Face - Conference Room"')


class PanelRating(models.Model):
    """One rater's paper F05, encoded (owner decision 2026-12-23: panel members score on paper; the scores are
    encoded in Kaagapay). Criterion scores 1-5; the raw rating is their mean, kept at full precision and shown
    with two decimals (no rounding until the final total, F19 §5.4.5)."""

    application = models.ForeignKey(Application, on_delete=models.PROTECT, related_name="ratings")
    member = models.ForeignKey(PanelMember, on_delete=models.PROTECT, related_name="ratings")
    scores = models.JSONField(default=list)
    remarks = models.CharField("Overall remarks", max_length=500, blank=True)
    rated_on = models.DateField("Date on the sheet", null=True, blank=True)
    encoded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    encoded_at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["application", "member"], name="one_rating_per_rater")]

    @property
    def raw(self):
        from decimal import Decimal
        s = [int(x) for x in self.scores or []]
        return Decimal(sum(s)) / Decimal(len(s)) if s else None


# --- Phase 4, part 2: reference check, deliberation, ranking, selection (2027-01-02) ------------------------

class ReferenceCheck(models.Model):
    """One reference contacted for one application (BDH-ADM-HR-01F17). Needs written consent on file. Saved =
    locked; a wrong entry is voided with a reason, never edited or deleted."""

    QUESTIONS = [
        "Can you confirm the applicant's position, dates of employment, and key responsibilities?",
        "How would you describe the applicant's job performance and work quality?",
        "How would you describe the applicant's attendance, punctuality, and reliability?",
        "How did the applicant work with colleagues, supervisors, and (if applicable) patients/clients?",
        "What were the applicant's key strengths?",
        "Were there any performance, conduct, or disciplinary concerns during employment?",
        "What was the reason for separation from this employer (if applicable)?",
        "Would you re-hire or recommend this applicant for a similar position? Why or why not?",
    ]
    FAVORABLE = "FAVORABLE"
    CONCERNS = "CONCERNS"
    RESULT_CHOICES = [(FAVORABLE, "Favorable: no material concerns raised"),
                      (CONCERNS, "Concerns raised, for the HRMPSB to evaluate")]

    application = models.ForeignKey(Application, on_delete=models.PROTECT, related_name="reference_checks")
    reference_name = models.CharField("Reference name", max_length=150)
    relationship = models.CharField("Relationship to applicant", max_length=100)
    organization = models.CharField("Organization", max_length=150, blank=True)
    position = models.CharField("Position / title", max_length=150, blank=True)
    contact = models.CharField("Contact number / email", max_length=150, blank=True)
    contacted_at = models.DateTimeField("Date and time of contact")
    answers = models.JSONField(default=list)
    result = models.CharField(max_length=10, choices=RESULT_CHOICES)
    concern = models.CharField("Concerns", max_length=500, blank=True)
    resolution = models.CharField("How the HRMPSB resolved the concerns", max_length=500, blank=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="+")
    checked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    checked_at = models.DateTimeField()
    void_reason = models.CharField(max_length=300, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                  related_name="+")

    class Meta:
        ordering = ["contacted_at", "pk"]

    @property
    def voided(self):
        return bool(self.void_reason)

    def qa(self):
        a = list(self.answers or []) + [""] * len(self.QUESTIONS)
        return list(zip(self.QUESTIONS, a))


class Deliberation(models.Model):
    """The HRMPSB deliberation of one Notice of Vacancy (F13 minutes) and its ranking (F15 CAR, F06 resolution),
    as the board agreed it. Kaagapay records the board's figures; it does not compute points, the cut-off or
    the "comparatively at par" range (they wait for the recruitment manual)."""

    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    STATUS_CHOICES = [(DRAFT, "Being recorded by HR"), (SUBMITTED, "Submitted to the COH")]

    posting = models.OneToOneField(VacancyPosting, on_delete=models.PROTECT, related_name="deliberation")
    held_on = models.DateField("Date")
    start = models.TimeField("Time")
    venue = models.CharField("Venue", max_length=150)
    presiding = models.ForeignKey(PanelMember, on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                                  verbose_name="Presiding officer")
    minutes_by = models.CharField("Secretariat / minutes taker", max_length=150, blank=True)
    attendance = models.JSONField(default=dict, blank=True)  # {panel member pk: {"present": bool, "reason": str}}
    quorum = models.BooleanField("Quorum (majority of members) present", default=False)
    cut_off = models.CharField("Cut-off score applied", max_length=60, blank=True)
    at_par = models.CharField('"Comparatively at par" range applied', max_length=100, blank=True)
    other_matters = models.TextField("Other matters discussed", blank=True)
    resolution_no = models.CharField("HRMPSB Resolution No.", max_length=40, blank=True)
    resolution_on = models.DateField("Resolution approved on", null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=DRAFT)
    submitted_on = models.DateField("Date submitted to the COH", null=True, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    def present(self, m):
        return bool((self.attendance or {}).get(str(m.pk), {}).get("present"))

    def absence_reason(self, m):
        return (self.attendance or {}).get(str(m.pk), {}).get("reason", "")


class RankLine(models.Model):
    """One candidate on the final ranking (F15: top five or fewer), typed from the board's paper F16 / F19."""

    deliberation = models.ForeignKey(Deliberation, on_delete=models.CASCADE, related_name="lines")
    application = models.ForeignKey(Application, on_delete=models.PROTECT, related_name="rank_lines")
    rank = models.PositiveSmallIntegerField("Rank")
    total = models.DecimalField("Total score", max_digits=6, decimal_places=2)
    next_in_rank = models.BooleanField("Next-in-rank", default=False)
    at_par = models.BooleanField("Comparatively at par", default=False)
    remarks = models.CharField("Remarks", max_length=200, blank=True)

    class Meta:
        ordering = ["rank", "-total", "pk"]
        constraints = [models.UniqueConstraint(fields=["deliberation", "application"], name="one_rank_line_per_app")]


class Selection(models.Model):
    """The appointment recommendation (BDH-ADM-HR-01F07): HR prepares it from the submitted ranking, the AO
    recommends, the COH approves. COSP: the COH's approval is final. Plantilla (D2): the Governor appoints, so
    HR records the forwarding to the Capitol and the Governor's action."""

    PREPARED = "PREPARED"
    RECOMMENDED = "RECOMMENDED"
    APPROVED = "APPROVED"
    FORWARDED = "FORWARDED"
    APPOINTED = "APPOINTED"
    NOT_APPOINTED = "NOT_APPOINTED"
    RETURNED = "RETURNED"
    CANCELLED = "CANCELLED"
    STATUS_CHOICES = [(PREPARED, "Waiting: AO"), (RECOMMENDED, "Recommended by the AO, waiting: COH"),
                      (APPROVED, "Approved by the COH"), (FORWARDED, "Forwarded to the Capitol"),
                      (APPOINTED, "Appointed by the Governor"), (NOT_APPOINTED, "Not appointed by the Governor"),
                      (RETURNED, "Returned to HR"), (CANCELLED, "Cancelled")]
    BASIS_TOP = "TOP"
    BASIS_DEEP = "DEEP"
    BASIS_NEXT = "NEXT_IN_RANK"
    BASIS_CHOICES = [(BASIS_TOP, "Top-ranked candidate in the Comparative Assessment Result"),
                     (BASIS_DEEP, "Not top-ranked: deep selection / comparative ranking (justification)"),
                     (BASIS_NEXT, "Qualified next-in-rank employee (justification)")]
    NATURE_CHOICES = [("ORIGINAL", "Original"), ("PROMOTION", "Promotion"), ("TRANSFER", "Transfer"),
                      ("REAPPOINTMENT", "Reappointment"), ("COSP", "COSP engagement"), ("OTHER", "Other")]

    posting = models.ForeignKey(VacancyPosting, on_delete=models.PROTECT, related_name="selections")
    application = models.ForeignKey(Application, on_delete=models.PROTECT, related_name="selections")
    basis = models.CharField("Basis for recommendation", max_length=12, choices=BASIS_CHOICES)
    justification = models.TextField("Justification", blank=True)
    nature = models.CharField("Nature of appointment", max_length=13, choices=NATURE_CHOICES)
    nature_other = models.CharField("Other nature", max_length=100, blank=True)
    effective_on = models.DateField("Recommended effectivity date")
    pre_employment = models.BooleanField("Pre-employment requirements complete (F51)", default=False)
    status = models.CharField(max_length=14, choices=STATUS_CHOICES, default=PREPARED)
    prepared_by = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="+")
    prepared_at = models.DateTimeField(auto_now_add=True)
    forwarded_on = models.DateField("Date forwarded to the Capitol", null=True, blank=True)
    forward_ref = models.CharField("Transmittal reference", max_length=120, blank=True)
    capitol_on = models.DateField("Date of the Governor's action", null=True, blank=True)
    capitol_ref = models.CharField("Appointment / Capitol reference", max_length=120, blank=True)

    class Meta:
        ordering = ["-prepared_at", "-pk"]


# --- Phase 5: appointment and handoff (2027-01-02; D5: the Onboarding module does not exist yet) ------------

# BDH-ADM-AO-01F51, Pre-Employment Requirements, in the form's order.
REQUIREMENTS = [
    ("pds", "Fully accomplished updated Personal Data Sheet (CS Form No. 212)"),
    ("birth", "Birth Certificate (PSA authenticated copy)"),
    ("marriage", "Marriage Certificate, if married (PSA authenticated copy)"),
    ("clearance", "Police or NBI Clearance"),
    ("photos", "6 pcs passport size ID pictures, white background, name and signature"),
    ("tor", "Transcript of Records"),
    ("diploma", "Diploma / Certificate of Graduation"),
    ("prc_id", "PRC ID (authenticated)"),
    ("tesda", "NC II/III/IV Certificates (TESDA)"),
    ("prc_cert", "PRC Certification"),
    ("coe", "Certificate of Employment from previous employers"),
    ("training", "Certificates of training / seminar attended"),
    ("tin", "Verified TIN or Form 1902/1904/2316"),
    ("philhealth", "PhilHealth ID or MDR"),
    ("cedula", "CEDULA"),
    ("ph_accred", "PhilHealth Accreditation (medical officers and specialists)"),
    ("specialty", "Certificate from Specialty society, if board certified"),
    ("residency", "Residency Training Certificate, if board eligible"),
    ("drug", "Drug Test Result"),
]
# BDH-ADM-HR-01F18, Employee Orientation and Acknowledgement: the parts with a "Date completed" line.
ORIENTATION_PARTS = [
    ("intro", "A. Introduction to Bataraza District Hospital"),
    ("paper", "B. New Employee Paperworks"),
    ("policy", "C. Key Policy Review"),
    ("admin", "D. Administrative Procedures"),
    ("tour", "Introduction and facility tour"),
]


class Appointment(models.Model):
    """What HR records after the final selection (COSP: COH approved; plantilla: appointed by the Governor) until
    the new hire is handed over: start date, F51 requirements, the employee record, F18 orientation."""

    selection = models.OneToOneField(Selection, on_delete=models.PROTECT, related_name="appointment")
    reporting_on = models.DateField("Start date (reporting for duty)")
    reference = models.CharField("Contract / appointment reference", max_length=120, blank=True)
    requirements = models.JSONField(default=dict, blank=True)  # {key: "C" | "P" | "NA"}
    requirements_due = models.DateField("Submit the requirements by", null=True, blank=True)
    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="+")
    employee_linked = models.BooleanField(default=False)  # True = an existing record was linked, not created
    oriented_on = models.DateField("Date of orientation", null=True, blank=True)
    orientation = models.JSONField(default=dict, blank=True)  # {part: {"on": "YYYY-MM-DD", "by": name}}
    acknowledged_on = models.DateField("F18 signed by the employee on", null=True, blank=True)
    confirmed_on = models.DateField("F18 confirmed by the AO on", null=True, blank=True)
    handed_off_on = models.DateField("Handed over on", null=True, blank=True)
    handed_off_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                      related_name="+")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(auto_now_add=True)


class AppointmentAction(models.Model):
    appointment = models.ForeignKey(Appointment, on_delete=models.CASCADE, related_name="actions")
    action = models.CharField(max_length=20)
    notes = models.CharField(max_length=500, blank=True)
    acted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                 related_name="+")
    acted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["acted_at", "pk"]

    LABELS = {"record": "Appointment recorded", "edit": "Appointment details changed",
              "requirements": "Pre-employment requirements checked (F51)",
              "create_employee": "Employee record created", "link_employee": "Existing employee record linked",
              "orientation": "Orientation recorded (F18)", "handoff": "Handed over (onboarding)",
              "reopen": "Handover undone"}

    @property
    def label(self):
        return self.LABELS.get(self.action, self.action)
