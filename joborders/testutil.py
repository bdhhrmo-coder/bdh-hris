"""Made-up people for the Job Order tests (never real names)."""

from accounts.models import RoleAssignment as R
from leave.tests import make_employee
from orgstructure.models import Section, Unit

from .models import ServiceType


def service(name, category=None):
    qs = ServiceType.objects.filter(name=name)
    if category:
        qs = qs.filter(category=category)
    return qs.get()


class Cast:
    """Laboratory staff and head; an ER nurse, ER unit head and Chief Nurse; AO, COH; GSU head and two
    technicians; two ICTU staff; an HR Administrator."""

    def __init__(self):
        self.lab = Section.objects.get(name="Laboratory Section")
        self.nursing = Section.objects.get(name="Nursing Service Section")
        self.er = Unit.objects.get(section=self.nursing, name="ER")
        self.gsu = Section.objects.get(name="General Services Section")
        self.labstaff = self.emp("jolab", self.lab)
        self.labhead = self.emp("jolabhead", self.lab)
        R.objects.create(employee=self.labhead, role=R.SUPERVISOR, section=self.lab)
        self.nurse = self.emp("jonurse", self.nursing)
        self.nurse.units.add(self.er)
        self.unithead = self.emp("jouh", self.nursing)
        R.objects.create(employee=self.unithead, role=R.SUPERVISOR, unit=self.er)
        self.cn = self.emp("jocn", self.nursing)
        R.objects.create(employee=self.cn, role=R.SUPERVISOR, section=self.nursing)
        self.ao = self.emp("joao", role=R.ADMINISTRATIVE_OFFICER)
        self.coh = self.emp("jocoh", role=R.CHIEF_OF_HOSPITAL)
        self.gsuhead = self.emp("jogsuh", self.gsu)
        R.objects.create(employee=self.gsuhead, role=R.SUPERVISOR, section=self.gsu)
        self.tech = self.emp("jotech", self.gsu)
        self.tech2 = self.emp("jotech2", self.gsu)
        self.ictu = self.emp("joictu", role=R.ICTU_STAFF)
        self.ictu2 = self.emp("joictu2", role=R.ICTU_STAFF)
        self.hradmin = self.emp("johra", role=R.HR_ADMINISTRATOR)

    _n = 0

    def emp(self, username, section=None, role=None):
        Cast._n += 1
        e = make_employee(username, f"JO-{Cast._n:04d}", role=role)
        if section is not None:
            e.sections.add(section)
        return e
