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
