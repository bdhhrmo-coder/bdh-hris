"""Mode of transport for a Local Official Errand (F59).

Rev 0 (owner request 2026-11-03) offered Ambulance / Service Vehicle.
Rev 1 (BDH-ADM-AO-01F59 Rev 1, DICR approved Dec 2026) lists Hospital service
vehicle (file a Vehicle Request), Own / private vehicle, Public transport and
Air; the ambulance is no longer on the F59 (patient transport only, recorded
in the Ambulance Log). "Ambulance" stays readable for errands filed before.

Kept apart from f59.py so the request forms do not need the Word library
(python-docx) that only the F59 printout uses (fix 2026-11-24).
"""

AMBULANCE = "Ambulance"            # Rev 0 only; old errands print it as a hospital vehicle
SERVICE_VEHICLE = "Service Vehicle"
OWN_VEHICLE = "Own / private vehicle"
PUBLIC_TRANSPORT = "Public transport"
AIR = "Air"
HOSPITAL_VEHICLES = (SERVICE_VEHICLE, AMBULANCE)
VEHICLE_CHOICES = [
    ("", "None (on foot)"),
    (SERVICE_VEHICLE, "Hospital service vehicle (also file a Vehicle Request)"),
    (OWN_VEHICLE, OWN_VEHICLE),
    (PUBLIC_TRANSPORT, PUBLIC_TRANSPORT),
    (AIR, AIR),
]


def with_current(value):
    """The choices, plus an older stored value (e.g. Rev 0 "Ambulance") so an edit keeps it."""
    if value and value not in dict(VEHICLE_CHOICES):
        return VEHICLE_CHOICES + [(value, value)]
    return VEHICLE_CHOICES
