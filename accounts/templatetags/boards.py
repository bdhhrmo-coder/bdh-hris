"""{% row_actions obj as ra %} for the summary boards (fix-r5 item 3). See accounts/board_actions.py."""
from django import template
from django.urls import reverse

from accounts.board_actions import acting_for

register = template.Library()


def board_actions_for(request, obj):
    """The row's buttons for this person: the same actions as the object's detail page."""
    from joborders.models import JobOrder
    from vehicles.models import VehicleRequest

    acting = acting_for(request) if request is not None else None
    if acting is None:
        return {"acts": []}
    if isinstance(obj, JobOrder):
        from joborders import board
        return {"acts": board.row_actions(acting, obj), "facts": board.facts(obj), "ref": obj.reference,
                "url": reverse("joborders:act", args=[obj.pk]), "detail": reverse("joborders:detail", args=[obj.pk])}
    if isinstance(obj, VehicleRequest):
        from vehicles import board
        return {"acts": board.row_actions(acting, obj), "facts": board.facts(obj), "ref": obj.reference,
                "url": reverse("vehicles:act", args=[obj.pk]), "detail": reverse("vehicles:detail", args=[obj.pk])}
    return {"acts": []}


@register.simple_tag(takes_context=True)
def row_actions(context, obj):
    return board_actions_for(context.get("request"), obj)
