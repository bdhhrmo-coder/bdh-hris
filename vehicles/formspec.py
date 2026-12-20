"""Service vehicle request on the Kaagapay form framework (formkit, one-column layout; Part B, owner approval
2026-12-13). Layout only: the same VehicleRequestForm and POST; the link to an approved errand / Travel Order,
the route and every dispatch rule are unchanged. Key in settings.FORMKIT_FORMS: "vehicle"."""

from formkit.spec import FormSpec, Section

VEHICLE_SPEC = FormSpec(
    key="vehicle",
    title="New Vehicle Request",
    description="One vehicle per request. Need two vehicles? File two requests for the same errand.",
    request_type="Vehicle request",
    sections=(
        Section("for", "What the trip is for", fields=("parent", "office", "destination", "purpose"),
                template="vehicles/fk/_trip_for.html"),
        Section("when", "When and where", fields=("pickup", "depart_at", "return_by", "other_passengers"),
                template="vehicles/fk/_when.html"),
    ),
)

# Record Ambulance Trip (step veh-2): one column, owner exception 2026-12-13 (recorded right after the phone call).
# No draft. No patient field exists; the page keeps the warning.
AMBULANCE_SPEC = FormSpec(
    key="ambulance",
    title="Record Ambulance Trip",
    description="Phone the ambulance driver first, then record the trip right after. The AO notes it; there is no approval step.",
    request_type="Ambulance trip",
    sections=(
        Section("request", "The request", fields=("unit", "received_at", "destination", "medical_purpose", "purpose",
                                                  "available"), template="vehicles/fk/_amb_request.html"),
        Section("trip", "The trip", fields=("unavailable_handling", "vehicle", "driver", "actual_out", "odometer_out",
                                            "actual_back", "odometer_in", "fuel_litres", "fuel_ref", "incident",
                                            "incident_text", "incident_ref"),
                template="vehicles/fk/_amb_trip_fk.html"),
    ),
)
AMBULANCE_ROUTE = ("Unit staff, Dispatcher or driver records", "AO notes it")

# Vehicles and Drivers set-up page (key "vehicle_setup"): the add-a-vehicle and out-of-service forms, embedded in
# the page with its lists. The one-field "Add driver" box stays as it is (one-field forms are left alone).
from formkit.spec import fields_spec  # noqa: E402

VEHICLE_ADD_SPEC = fields_spec("vehicle_setup", "Add a vehicle", ("name", "plate_no", "kind", "seats"))
DOWNTIME_SPEC = fields_spec("vehicle_setup", "Add an out-of-service period",
                            ("vehicle", "start_date", "end_date", "reason", "job_order_ref"))
