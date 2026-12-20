"""Out-on-Pass Setup on the Kaagapay form framework (embedded short forms; Part B, owner approval 2026-12-13).
Layout only: the same ContractForm and OpeningForm, POST and rules. Key in settings.FORMKIT_FORMS: "oop_setup"."""

from formkit.spec import fields_spec

CONTRACT_SPEC = fields_spec("oop_setup", "Add a contract period", ("employee", "start_date", "end_date"))
OPENING_SPEC = fields_spec("oop_setup", "Hours already used",
                           ("employee", "year", "hours", "minutes", "passes_used_in_month", "reason"))
