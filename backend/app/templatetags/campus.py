from django import template
from django.utils.html import format_html

register = template.Library()


@register.simple_tag
def status_badge(value, label=None):
    """<span class="status status-PENDING">Pending</span> - the value is a fixed enum, label is escaped."""
    label = label or str(value).replace("_", " ").capitalize()
    return format_html('<span class="status status-{}" data-status-badge>{}</span>', value, label)


@register.simple_tag(takes_context=True)
def url_replace(context, **kwargs):
    """Keep the current query string but change/add some parameters (used by pagination)."""
    query = context["request"].GET.copy()
    for key, value in kwargs.items():
        query[key] = value
    return query.urlencode()


@register.filter
def initials(user):
    first, last = (user.first_name or "")[:1], (user.last_name or "")[:1]
    return (first + last).upper() or user.username[:2].upper()
