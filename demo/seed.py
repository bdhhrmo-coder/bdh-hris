# Made-up demo data for fix-r5 screenshots and the test-PC retest list. Run: manage.py shell < seed.py
# Every name here is invented. Password for every account: Demo-pass-2026
from datetime import timedelta, datetime, time
from django.contrib.auth.models import User
from django.utils import timezone
from accounts.models import RoleAssignment as R
from employees.models import Employee
from orgstructure.models import Section, Unit
from joborders import services as js
from joborders.models import ServiceType, PriorityTarget as P
from vehicles import services as vs
from vehicles.models import Vehicle, Driver
PW = "Demo-pass-2026"
TZ = timezone.get_current_timezone()
n = [0]
def emp(user, first, last, pos, section=None, unit=None, role=None, scope_section=None, scope_unit=None):
    n[0] += 1
    u = User.objects.create_user(user, password=PW)
    e = Employee.objects.create(user=u, employee_id=f"DEMO-{n[0]:03d}", surname=last, first_name=first, position=pos)
    if section: e.sections.add(section)
    if unit: e.units.add(unit)
    if role: R.objects.create(employee=e, role=role, section=scope_section, unit=scope_unit)
    return e
lab = Section.objects.get(name="Laboratory Section")
nur = Section.objects.get(name="Nursing Service Section")
er = Unit.objects.get(section=nur, name="ER")
gsu = Section.objects.get(name="General Services Section")
hr = Section.objects.get(name="Human Resources Management Section")
E = {}
E["lab"] = emp("demo.labstaff", "Rina", "Malaya", "Medical Technologist II", lab)
E["labhead"] = emp("demo.labhead", "Carlo", "Bantay", "Chief Medical Technologist", lab, role=R.SUPERVISOR, scope_section=lab)
E["nurse"] = emp("demo.nurse", "Joy", "Dalisay", "Nurse I", nur, er)
E["erhead"] = emp("demo.erhead", "Mark", "Tibay", "Nurse III", nur, role=R.SUPERVISOR, scope_unit=er)
E["cn"] = emp("demo.chiefnurse", "Lorna", "Sinag", "Nurse II/ Chief Nurse", nur, role=R.SUPERVISOR, scope_section=nur)
E["ao"] = emp("demo.ao", "Paolo", "Hiraya", "Administrative Officer V", role=R.ADMINISTRATIVE_OFFICER)
E["coh"] = emp("demo.coh", "Grace", "Liwanag", "Chief of Hospital I", role=R.CHIEF_OF_HOSPITAL)
E["gsuhead"] = emp("demo.gsuhead", "Ramon", "Kalinga", "Administrative Officer III", gsu, role=R.SUPERVISOR, scope_section=gsu)
E["tech"] = emp("demo.tech", "Ben", "Matatag", "Maintenance Aide II", gsu)
E["ictu"] = emp("demo.ictu", "Ivy", "Bituin", "Computer Programmer I", role=R.ICTU_STAFF)
E["hradmin"] = emp("demo.hradmin", "Tess", "Mabini", "Administrative Officer IV", hr, role=R.HR_ADMINISTRATOR)
E["hrproc"] = emp("demo.hrproc", "Noel", "Agila", "Administrative Aide VI", hr, role=R.HR_PROCESSOR)
E["disp"] = emp("demo.dispatcher", "Dante", "Lakas", "Administrative Aide III", gsu, role=R.DISPATCHER)
E["driver"] = emp("demo.driver", "Arnel", "Daloy", "Driver II", gsu)
E["driver2"] = emp("demo.driver2", "Rey", "Agos", "Driver I", gsu)
# extra made-up position titles for the license editor (one in capitals on purpose)
for i, t in enumerate(["ADMINISTRATIVE SUPPORT AIDE II", "Nurse II / Chief Nurse", "Pharmacist II", "Radiologic Technologist I",
                       "Midwife II", "Nutritionist-Dietitian I", "Social Welfare Officer II", "Dentist II",
                       "Medical Officer III", "Accountant III", "Engineer II", "Nursing Attendant I"]):
    emp(f"demo.extra{i}", "Demo", f"Extra{i}", t, gsu)
Driver.objects.create(employee=E["driver"]); Driver.objects.create(employee=E["driver2"])
Vehicle.objects.create(name="Service Van 1", plate_no="DEMO 101")
Vehicle.objects.create(name="Ambulance 1", plate_no="DEMO 201", kind=Vehicle.AMBULANCE)
def at(d, h):
    return timezone.make_aware(datetime.combine(d, time(h)), TZ)
today = timezone.localdate()
def vr(who, days, dest, h=9):
    d = today + timedelta(days=days)
    return vs.file_request(who, who.user, dict(parent=None, section=who.sections.first(), unit=who.units.first(),
        purpose="Deliver made-up laboratory samples", pickup="BDH", destination=dest, depart_at=at(d, h),
        return_by=at(d, h + 3), other_passengers="Cooler box"))
v1 = vr(E["lab"], 2, "Provincial Laboratory, Puerto Princesa")
v2 = vr(E["lab"], 3, "Municipal Hall, Bataraza", 13)
vs.endorse(v2, E["labhead"], E["labhead"].user)
v3 = vr(E["nurse"], 4, "Supply depot, Brooke's Point", 8)
vs.endorse(v3, E["erhead"], E["erhead"].user)
def jo(who, name, cat, pr=P.MEDIUM, loc="Room 3"):
    return js.file_job(who, who.user, dict(section=who.sections.first(), service_type=ServiceType.objects.get(name=name, category=cat),
        priority=pr, location=loc, details="Made-up: not working since this morning."))
j1 = jo(E["lab"], "Electrical", "REPAIR", loc="Laboratory hallway")
j2 = jo(E["lab"], "Plumbing", "REPAIR", P.HIGH, loc="Laboratory sink")
js.endorse(j2, E["labhead"], E["labhead"].user)
j3 = jo(E["lab"], "Equipment", "INSTALLATION", loc="Blood bank")
js.endorse(j3, E["labhead"], E["labhead"].user); js.approve(j3, E["ao"], E["ao"].user)
j4 = jo(E["lab"], "Electrical", "REPAIR", P.HIGH, loc="Specimen room")
js.endorse(j4, E["labhead"], E["labhead"].user); js.approve(j4, E["ao"], E["ao"].user)
js.assign(j4, E["gsuhead"], E["gsuhead"].user, E["tech"]); js.start(j4, E["tech"], E["tech"].user)
print("seeded", {k: v.user.username for k, v in E.items()})
