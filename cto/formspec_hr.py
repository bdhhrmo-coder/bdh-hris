"""CTO HR forms on the Kaagapay form framework (embedded short forms; Part B #21, owner approval 2026-12-13).
Layout only: the same OpeningLineForm and SeparationForm, POST and rules. Key in settings.FORMKIT_FORMS:
"cto_hr". The CTO reduction form is left as it is: it has no Django form (its checks run in cto/corrections.py
and come back as a message), so moving it would change how it is checked."""

from formkit.spec import fields_spec

OPENING_SPEC = fields_spec("cto_hr", "Add an opening line", ("days", "date_earned", "reason"),
                           labels={"days": "Days", "date_earned": "Date earned"})
SEPARATION_SPEC = fields_spec("cto_hr", "Set a separation status",
                              ("employee", "separation_status", "last_day_of_service", "reason"))
SEPARATION_DATE_SPEC = fields_spec("cto_hr", "Record the separation date", ("employee", "separation_date", "reason"))
