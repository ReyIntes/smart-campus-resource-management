import json
from datetime import datetime

from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone


def fmt_time(dt):
    return timezone.localtime(dt).strftime("%I:%M %p").lstrip("0")


def fmt_date(dt):
    return timezone.localtime(dt).strftime("%a, %b %d, %Y")


def time_range_label(start, end):
    return f"{fmt_time(start)} - {fmt_time(end)}"


def parse_local_datetime(value):
    """Parses 'YYYY-MM-DDTHH:MM' (what <input type=datetime-local> sends) into an aware datetime."""
    try:
        naive = datetime.strptime(value or "", "%Y-%m-%dT%H:%M")
    except (TypeError, ValueError):
        return None
    return timezone.make_aware(naive)


def parse_date(value):
    try:
        return datetime.strptime(value or "", "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def to_input_value(dt):
    return timezone.localtime(dt).strftime("%Y-%m-%dT%H:%M")


def json_error(message, status=400, **extra):
    return JsonResponse({"ok": False, "error": message, **extra}, status=status)


def read_json(request):
    try:
        data = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def wants_json(request):
    return (
        request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in request.headers.get("Accept", "")
    )


def form_errors(form):
    """{'field': ['message', ...], '__all__': [...]} as plain strings."""
    return {field: [str(e) for e in errs] for field, errs in form.errors.items()}


# ---------------------------------------------------------------------------
# Serialisers (plain dicts; the browser inserts them with textContent only)
# ---------------------------------------------------------------------------
def resource_dict(resource):
    return {
        "id": resource.pk,
        "name": resource.name,
        "category": resource.category.name,
        "kind": resource.category.kind,
        "building": resource.building.name,
        "location": resource.location_detail,
        "capacity": resource.capacity,
        "status": resource.status,
        "status_label": resource.get_status_display(),
        "description": (resource.description or "")[:140],
        "url": reverse("resource_detail", args=[resource.pk]),
    }


def reservation_dict(res, manager_view=False):
    data = {
        "id": res.pk,
        "resource": res.resource.name,
        "resource_url": reverse("resource_detail", args=[res.resource_id]),
        "building": res.resource.building.name,
        "date": fmt_date(res.start_time),
        "time": time_range_label(res.start_time, res.end_time),
        "start": to_input_value(res.start_time),
        "purpose": res.purpose,
        "attendees": res.attendees,
        "status": res.status,
        "status_label": res.get_status_display(),
        "remarks": res.review_remarks,
        "cancellable": res.is_cancellable,
    }
    if manager_view:
        data["requester"] = res.requester.display_name
        data["requester_role"] = res.requester.get_role_display()
    return data
