from django import template

from hrdocs.rules import keep_until as _keep_until

register = template.Library()


@register.filter
def keep_until(day):
    return _keep_until(day)
