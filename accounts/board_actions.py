"""Act from the summary boards (fix-r5 item 3, owner 2026-12-17).

The row shows the SAME actions the request page offers this person at this step, and posts to the SAME
view (`joborders:act`, `vehicles:act`), so the checks, status change, notification and history line are the
existing ones. Nothing here decides who may act: each app's `row_actions` reads the flags its detail page uses.

Kinds of button:
  confirm  one click, then a short "Approve VR-2026-0002? ..." line on the row (Note, Approve, Confirm)
  reason   a small box opens on the row; the reason is required (Return, Disapprove, Hold)
  notes    a small box opens on the row; the note is optional or required (Mark done)
  plain    one click (Start work, Resume work)
  assign   a technician list and a button (Receive and assign / Reassign)
"""
from dataclasses import dataclass, field

# What the short message after an action says ("Approved VR-2026-0002.").
DONE_WORDS = {
    "endorse": "Noted", "approve": "Approved", "return": "Returned", "reject": "Disapproved",
    "start": "Started work on", "resume": "Resumed work on", "hold": "Put on hold", "done": "Marked done",
    "confirm": "Confirmed and closed", "assign": "Assigned",
}


@dataclass
class Act:
    key: str                 # the existing action name posted to the app's act view
    label: str               # button text (never an icon alone)
    kind: str = "plain"      # confirm | reason | notes | plain | assign
    required: bool = False   # reason / notes box must be typed
    primary: bool = False
    placeholder: str = ""
    extra: dict = field(default_factory=dict)


def acting_for(request):
    """The acting employee, worked out once per request (a board draws many rows)."""
    if not hasattr(request, "_board_acting"):
        from employees.permissions import get_acting_employee
        request._board_acting = get_acting_employee(request.user)
    return request._board_acting


def done_message(action, ref):
    return f"{DONE_WORDS.get(action, 'Saved')} {ref}."
