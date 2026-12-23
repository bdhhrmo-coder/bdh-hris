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
              "schedule": "Interview schedule recorded (F04)"}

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
              "rate": "Panel rating encoded (F05)", "rate_correct": "Panel rating corrected (F05)"}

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
