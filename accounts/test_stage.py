"""fix-r3 item 2 (owner decisions 2026-12-07: 2 = A, 3 = A, 4 = A, 5 = A): one stage wording for every request
type, worked out from the routing rules. Display only: the stored status never changes. Made-up people only."""

from datetime import timedelta

from django.test import TestCase
from django.urls import reverse

from accounts.models import RoleAssignment as R
from accounts.stage import pending_stage, stage_label
from attendance.models import AttendanceCorrectionRequest as AC
from cto.models import CTOClaim
from exchange.models import DutyExchangeRequest as EX
from homepage.tests import TODAY, cto, emp, leave
from leave.models import LeaveApplication as LA, LeaveApplicationAction
from official_requests.models import OfficialRequest as OR, OfficialRequestBatch as B
from orgstructure.models import Section, Unit


class StageWordingTests(TestCase):
    def setUp(self):
        self.nursing = Section.objects.get(name="Nursing Service Section")
        self.er = Unit.objects.get(section=self.nursing, name="ER")
        self.opd = Unit.objects.get(section=self.nursing, name="OPD")
        self.lab = Section.objects.get(name="Laboratory Section")
        self.cn = emp("stgcn", self.nursing, R.SUPERVISOR)                       # section-wide: "Chief Nurse"
        self.uh = emp("stguh", self.nursing)
        R.objects.create(employee=self.uh, role=R.SUPERVISOR, unit=self.er)     # ER unit head
        self.uh.units.add(self.er)
        self.nurse = emp("stgnurse", self.nursing)
        self.nurse.units.add(self.er)
        self.nounit = emp("stgnounit", self.nursing)                           # no unit on record
        self.opdnurse = emp("stgopd", self.nursing)                            # OPD has no unit head
        self.opdnurse.units.add(self.opd)
        self.labsup = emp("stglabsup", self.lab, R.SUPERVISOR)
        self.labstaff = emp("stglab", self.lab)
        self.hr = emp("stghr", role=R.HR_PROCESSOR)
        self.ao = emp("stgao", role=R.ADMINISTRATIVE_OFFICER)
        self.coh = emp("stgcoh", role=R.CHIEF_OF_HOSPITAL)

    def test_nursing_two_level_chain(self):
        expected = {"SUBMITTED": "Waiting: Unit Head",
                    "ENDORSED_BY_UNIT_HEAD": "Endorsed by Unit Head, waiting: Chief Nurse",
                    "ENDORSED_BY_SUPERVISOR": "Waiting: HR", "PROCESSED_BY_HR": "Waiting: AO",
                    "RECOMMENDED_BY_AO": "Waiting: COH", "APPROVED": "Approved",
                    "RETURNED": "Returned to employee", "REJECTED": "Disapproved"}
        for status, label in expected.items():
            a = leave(self.nurse, "VL", status)
            self.assertEqual(stage_label(a), label, status)
            a.refresh_from_db()
            self.assertEqual(a.status, status)                    # stored value unchanged
            self.assertEqual(stage_label(cto(self.nurse, status)), label, status)

    def test_who_goes_straight_to_the_chief_nurse(self):
        for who in (self.uh, self.nounit, self.opdnurse):
            self.assertEqual(stage_label(leave(who, "VL", "SUBMITTED")), "Waiting: Chief Nurse", who)

    def test_outside_nursing_says_section_head_and_section_head_goes_to_ao(self):
        self.assertEqual(stage_label(leave(self.labstaff, "VL", "SUBMITTED")), "Waiting: Section Head")
        self.assertEqual(stage_label(leave(self.labsup, "VL", "SUBMITTED")), "Waiting: AO")
        self.assertEqual(stage_label(leave(self.cn, "VL", "SUBMITTED")), "Waiting: AO")
        self.assertEqual(stage_label(leave(self.ao, "VL", "SUBMITTED")), "Waiting: COH")
        self.assertEqual(stage_label(leave(self.ao, "VL", "PROCESSED_BY_HR")), "Waiting: COH")

    def test_regular_leave_capitol_wording_is_kept(self):
        a = leave(self.nurse, "VL", LA.FOR_CAPITOL_APPROVAL)
        a.route = LA.ROUTE_REGULAR
        a.save()
        self.assertEqual(stage_label(a), "For Capitol approval")
        for action, status, label in (("capitol_approve", LA.APPROVED, "Approved by the Capitol"),
                                      ("capitol_return", LA.RETURNED, "Returned by the Capitol for correction"),
                                      ("capitol_reject", LA.REJECTED, "Disapproved by the Capitol")):
            LeaveApplicationAction.objects.create(application=a, action=action, resulting_status=status,
                                                  acted_by=self.hr.user)
            a.status = status
            a.save()
            self.assertEqual(stage_label(a), label)
        coh = leave(self.coh, "VL", "SUBMITTED")
        coh.route = LA.ROUTE_REGULAR
        coh.save()
        self.assertEqual(stage_label(coh), "Waiting: HR")

    def test_chief_nurse_title_is_a_setting(self):
        with self.settings(SECTION_HEAD_TITLES={}):
            self.assertEqual(stage_label(leave(self.nounit, "VL", "SUBMITTED")), "Waiting: Section Head")

    def test_corrections(self):
        ictu = AC.objects.create(correction_type=AC.FORMAL, employee=self.nurse, validator=AC.VALIDATOR_ICTU,
                                 filed_by=self.nurse.user)
        self.assertEqual(stage_label(ictu), "Waiting: ICTU")
        ictu.status = AC.VALIDATED
        self.assertEqual(stage_label(ictu), "Waiting: AO")
        minor = AC.objects.create(correction_type=AC.MINOR, employee=self.nurse, filed_by=self.hr.user)
        self.assertEqual(stage_label(minor), "Waiting: HR Administrator")

    def test_exchange(self):
        x = EX.objects.create(employee_a=self.nurse, date_a=TODAY + timedelta(days=9), employee_b=self.nounit,
                              date_b=TODAY + timedelta(days=11))
        self.assertEqual(stage_label(x), "Waiting: partner's consent")
        x.status = EX.SUBMITTED
        self.assertEqual(stage_label(x), "Waiting: Unit Head")
        x.status = EX.ENDORSED_BY_ONE_UNIT_HEAD
        self.assertEqual(stage_label(x), "Endorsed by one Unit Head, waiting: the other Unit Head")

    def test_cto_claim_steps(self):
        c = CTOClaim.objects.create(employee=self.nurse, filed_by=self.nurse.user, status=CTOClaim.PENDING,
                                    current_step="SUPERVISOR")
        self.assertEqual(stage_label(c), "Waiting: Unit Head")
        c.current_step = "CHIEF_NURSE"
        self.assertEqual(stage_label(c), "Endorsed by Unit Head, waiting: Chief Nurse")
        c.current_step = "HR"
        self.assertEqual(stage_label(c), "Waiting: HR")

    def test_group_request_single_endorsement_names_both(self):
        b = B.objects.create(request_type=OR.OFFICIAL_BUSINESS, purpose="Seminar", destination="Capitol",
                             filed_by=self.hr.user, filer_role=B.FILER_HR_PROCESSOR)
        line = OR.objects.create(request_type=OR.OFFICIAL_BUSINESS, employee=self.nurse, start_date=TODAY,
                                 end_date=TODAY, destination="Capitol", purpose="Seminar", batch=b)
        self.assertEqual(stage_label(b), "Waiting: Unit Head or Chief Nurse")
        self.assertEqual(stage_label(line), "Waiting: Unit Head or Chief Nurse")
        b.status = line.status = OR.ENDORSED_BY_SUPERVISOR
        self.assertEqual(stage_label(b), "Waiting: AO")
        b.status = line.status = OR.APPROVED
        self.assertEqual(stage_label(b), "Approved by the Governor")
        b.status = line.status = OR.RETURNED
        self.assertEqual(stage_label(line), "Returned to the filer")
        ot = B.objects.create(request_type=OR.OT_RESTDAY_HOLIDAY, purpose="Surge", filed_by=self.uh.user,
                              filer_role=B.FILER_UNIT_HEAD)
        OR.objects.create(request_type=OR.OT_RESTDAY_HOLIDAY, employee=self.nurse, start_date=TODAY,
                          end_date=TODAY, purpose="Surge", hours_requested=4, batch=ot)
        self.assertEqual(stage_label(ot), "Waiting: Chief Nurse")

    def test_local_errand_and_recorded_requests(self):
        r = OR.objects.create(request_type=OR.TRAVEL, employee=self.labstaff, start_date=TODAY, end_date=TODAY,
                              destination="Bank", purpose="Papers", status=OR.ENDORSED_BY_SUPERVISOR)
        self.assertEqual(stage_label(r), "Waiting: AO")
        rec = OR.objects.create(request_type=OR.TRAVEL, employee=self.coh, start_date=TODAY, end_date=TODAY,
                                destination="Bank", purpose="Papers", recorded_only=True)
        self.assertEqual(stage_label(rec), "Waiting: HR")
        self.assertIsNone(pending_stage(leave(self.nurse, "VL", "APPROVED")))


class StageOnScreensTests(TestCase):
    """The new wording reaches the request pages, the approver queues and Home; actions are unchanged."""

    def setUp(self):
        StageWordingTests.setUp(self)

    def test_detail_queue_and_home_lists(self):
        a = leave(self.nurse, "VL", "ENDORSED_BY_UNIT_HEAD")
        self.client.force_login(self.nurse.user)
        self.assertContains(self.client.get(reverse("leave:leave_detail", args=[a.pk])),
                            "Endorsed by Unit Head, waiting: Chief Nurse")
        self.assertContains(self.client.get(reverse("leave:my_applications")),
                            "Endorsed by Unit Head, waiting: Chief Nurse")
        self.client.force_login(self.cn.user)
        r = self.client.get(reverse("leave:leave_queue"))
        self.assertContains(r, "Endorsed by Unit Head, waiting: Chief Nurse")
        b = leave(self.nurse, "SL", "SUBMITTED")
        r = self.client.get(reverse("homepage:pending_applications_list"))
        self.assertContains(r, "Waiting: Unit Head")
        # Decision 4 = A: a request still at the unit head is listed for the Chief Nurse with its stage only.
        self.assertNotContains(r, reverse("leave:leave_detail", args=[b.pk]))

    def test_disapproved_on_screen(self):
        a = leave(self.labstaff, "VL", "REJECTED")
        self.client.force_login(self.labstaff.user)
        r = self.client.get(reverse("leave:leave_detail", args=[a.pk]))
        self.assertContains(r, "Disapproved")
        self.assertNotContains(r, ">Rejected<")
