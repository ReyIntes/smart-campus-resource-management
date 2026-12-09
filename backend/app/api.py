"""JSON endpoints used by the fetch() calls in static/js. Each one validates input server-side."""
import calendar as pycalendar
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db.models import ProtectedError, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from . import services
from .decorators import admin_required, manager_required, requester_required
from .models import MaintenanceRequest, Notification, Reservation, Resource
from .services import BookingError
from .utils import (
    fmt_date,
    json_error,
    parse_date,
    parse_local_datetime,
    read_json,
    reservation_dict,
    resource_dict,
    time_range_label,
    to_input_value,
)


# ---------------------------------------------------------------------------
# Browsing (any signed-in user)
# ---------------------------------------------------------------------------
@require_GET
@login_required
def api_notifications(request):
    """Return the signed-in user's recent notifications and unread count."""
    notifications = Notification.objects.filter(recipient=request.user)
    items = notifications[:25]
    return JsonResponse({
        "ok": True,
        "unread_count": notifications.filter(read_at__isnull=True).count(),
        "notifications": [
            {
                "id": item.pk,
                "kind": item.kind,
                "title": item.title,
                "message": item.message,
                "url": item.url,
                "created_at": item.created_at.isoformat(),
                "read": item.read_at is not None,
            }
            for item in items
        ],
    })


@require_POST
@login_required
def api_notification_read(request):
    """Mark one notification or all of the current user's notifications as read."""
    data = read_json(request)
    if data is None:
        return json_error("Send valid JSON.")

    notifications = Notification.objects.filter(recipient=request.user, read_at__isnull=True)
    if data.get("all") is True:
        notifications.update(read_at=timezone.now())
    else:
        notification_id = data.get("id")
        if type(notification_id) is not int or notification_id < 1:
            return json_error("Choose a valid notification.")
        notifications.filter(pk=notification_id).update(read_at=timezone.now())

    unread_count = Notification.objects.filter(recipient=request.user, read_at__isnull=True).count()
    return JsonResponse({"ok": True, "unread_count": unread_count})
@require_GET
def api_resources(request):
    """Live search + filters for the resource catalogue."""
    qs = Resource.objects.select_related("category", "building").exclude(status=Resource.Status.RETIRED)
    q = (request.GET.get("q") or "").strip()[:80]
    if q:
        qs = qs.filter(
            Q(name__icontains=q) | Q(description__icontains=q)
            | Q(building__name__icontains=q) | Q(category__name__icontains=q)
        )
    kind = request.GET.get("kind")
    if kind in ("ROOM", "EQUIPMENT"):
        qs = qs.filter(category__kind=kind)
    for param, field in (("category", "category_id"), ("building", "building_id")):
        value = request.GET.get(param)
        if value and value.isdigit():
            qs = qs.filter(**{field: int(value)})
    if request.GET.get("available") == "1":
        qs = qs.filter(status=Resource.Status.AVAILABLE)
    results = [resource_dict(r) for r in qs[:60]]
    return JsonResponse({"ok": True, "count": len(results), "results": results})


def _get_resource_or_error(request):
    value = request.GET.get("resource", "")
    if not value.isdigit():
        return None, json_error("Choose a resource first.")
    resource = Resource.objects.select_related("category", "building").filter(pk=int(value)).first()
    if resource is None:
        return None, json_error("That resource does not exist.", status=404)
    return resource, None


@require_GET
def api_availability(request):
    """Slot checker: can this resource be booked between start and end?"""
    resource, error = _get_resource_or_error(request)
    if error:
        return error
    start = parse_local_datetime(request.GET.get("start"))
    end = parse_local_datetime(request.GET.get("end"))
    attendees = request.GET.get("attendees", "1")
    attendees = int(attendees) if attendees.isdigit() else 1

    messages = services.rule_errors(resource, start, end, attendees)
    conflicts = []
    suggestion = None
    if start and end and end > start:
        conflicts = services.conflicts_for(resource, start, end)
        if conflicts and not [m for m in messages if "cannot be booked" in m]:
            free = services.next_free_slot(resource, start, end)
            if free:
                suggestion = {"start": to_input_value(free), "end": to_input_value(free + (end - start)),
                              "label": time_range_label(free, free + (end - start))}
    if conflicts:
        messages.append("That time overlaps an existing reservation.")
    return JsonResponse({
        "ok": not messages,
        "messages": messages,
        "conflicts": [
            {"time": time_range_label(c.start_time, c.end_time), "status": c.status, "status_label": c.get_status_display()}
            for c in conflicts
        ],
        "suggestion": suggestion,
    })


@require_GET
def api_calendar(request):
    """Month grid data: how many active reservations fall on each day."""
    resource, error = _get_resource_or_error(request)
    if error:
        return error
    today = timezone.localdate()
    year, month = request.GET.get("year", ""), request.GET.get("month", "")
    year = int(year) if year.isdigit() else today.year
    month = int(month) if month.isdigit() else today.month
    if not (2000 <= year <= 2100 and 1 <= month <= 12):
        return json_error("Choose a valid month.")

    first = timezone.make_aware(datetime(year, month, 1))
    last_day = pycalendar.monthrange(year, month)[1]
    after = timezone.make_aware(datetime(year, month, last_day)) + timedelta(days=1)

    days = {}
    rows = Reservation.objects.active().filter(resource=resource, start_time__gte=first, start_time__lt=after)
    for res in rows.only("start_time", "end_time"):
        key = timezone.localtime(res.start_time).date().isoformat()
        entry = days.setdefault(key, {"count": 0, "hours": 0})
        entry["count"] += 1
        entry["hours"] = round(entry["hours"] + res.duration_hours, 2)
    return JsonResponse({
        "ok": True, "year": year, "month": month, "today": today.isoformat(),
        "first_weekday": (datetime(year, month, 1).weekday() + 1) % 7,   # Sunday = 0
        "days_in_month": last_day, "days": days,
        "month_label": datetime(year, month, 1).strftime("%B %Y"),
    })


@require_GET
def api_day_schedule(request):
    """Timeline blocks for one day, used to draw the schedule strip."""
    resource, error = _get_resource_or_error(request)
    if error:
        return error
    day = parse_date(request.GET.get("date"))
    if day is None:
        return json_error("Choose a valid date.")
    start = timezone.make_aware(datetime(day.year, day.month, day.day))
    end = start + timedelta(days=1)
    blocks = []
    qs = Reservation.objects.active().filter(resource=resource, start_time__lt=end, end_time__gt=start).select_related("requester")
    for res in qs.order_by("start_time"):
        ls, le = timezone.localtime(res.start_time), timezone.localtime(res.end_time)
        block = {
            "start": round(ls.hour + ls.minute / 60, 2),
            "end": round(le.hour + le.minute / 60, 2),
            "status": res.status,
            "status_label": res.get_status_display(),
            "time": time_range_label(res.start_time, res.end_time),
            "mine": res.requester_id == request.user.id,
        }
        if request.user.is_manager:
            block["who"] = res.requester.display_name   # privacy: only managers see names
        blocks.append(block)
    return JsonResponse({
        "ok": True, "date": day.isoformat(), "date_label": fmt_date(start),
        "open": settings.BOOKING_OPEN_HOUR, "close": settings.BOOKING_CLOSE_HOUR, "blocks": blocks,
    })


# ---------------------------------------------------------------------------
# Requester actions
# ---------------------------------------------------------------------------
@require_GET
@requester_required
def api_my_reservations(request):
    """Polled every few seconds so approval status updates without a refresh."""
    qs = Reservation.objects.filter(requester=request.user).select_related("resource__building").order_by("-start_time")[:100]
    return JsonResponse({"ok": True, "results": [reservation_dict(r) for r in qs]})


@require_POST
@requester_required
def api_reservation_cancel(request, pk):
    try:
        res = services.cancel_reservation(reservation_id=pk, user=request.user)
    except PermissionError as exc:
        return json_error(str(exc), status=403)
    except BookingError as exc:
        return json_error(exc.errors[0], status=409)
    return JsonResponse({"ok": True, "message": "Reservation cancelled.", "reservation": {"id": res.pk, "status": res.status}})


# ---------------------------------------------------------------------------
# Manager actions
# ---------------------------------------------------------------------------
@require_POST
@manager_required
def api_review(request, pk):
    data = read_json(request)
    if data is None:
        return json_error("Send valid JSON.")
    action = str(data.get("action", "")).lower()
    remarks = str(data.get("remarks", ""))[:255]
    request.audit_action = f"RESERVATION_{action.upper()}"[:80]
    request.audit_details = f"reservation #{pk}"
    try:
        res = services.review_reservation(reservation_id=pk, reviewer=request.user, action=action, remarks=remarks)
    except BookingError as exc:
        return json_error(exc.errors[0], status=409 if "already" in exc.errors[0] or "overlaps" in exc.errors[0] else 400)
    res = Reservation.objects.select_related("resource__building", "requester").get(pk=res.pk)
    return JsonResponse({
        "ok": True,
        "message": "Request approved." if action == "approve" else "Request rejected.",
        "reservation": reservation_dict(res, manager_view=True),
        "pending_count": Reservation.objects.filter(status=Reservation.Status.PENDING).count(),
    })


@require_POST
@manager_required
def api_resource_status(request, pk):
    """Toggle a resource between Available and Under maintenance."""
    data = read_json(request)
    status = (data or {}).get("status")
    if status not in (Resource.Status.AVAILABLE, Resource.Status.MAINTENANCE):
        return json_error("Status must be AVAILABLE or MAINTENANCE.")
    resource = get_object_or_404(Resource, pk=pk)
    if resource.status == Resource.Status.RETIRED:
        return json_error("Retired resources cannot be toggled. Edit the resource to bring it back.", status=409)
    resource.status = status
    resource.save(update_fields=["status", "updated_at"])
    request.audit_action = "RESOURCE_STATUS_CHANGED"
    request.audit_details = f"resource #{pk} -> {status}"
    return JsonResponse({"ok": True, "status": resource.status, "status_label": resource.get_status_display(),
                         "message": f"{resource.name} is now {resource.get_status_display().lower()}."})


@require_http_methods(["POST", "DELETE"])
@admin_required
def api_resource_delete(request, pk):
    resource = get_object_or_404(Resource, pk=pk)
    name = resource.name
    request.audit_action = "RESOURCE_DELETED"
    request.audit_details = f"resource #{pk} {name}"
    try:
        resource.delete()
    except ProtectedError:
        return json_error(
            f"{name} has reservation history and cannot be deleted. Mark it as retired instead.", status=409
        )
    return JsonResponse({"ok": True, "message": f"{name} was deleted."})


@require_POST
@manager_required
def api_maintenance_status(request, pk):
    data = read_json(request)
    status = (data or {}).get("status")
    get_object_or_404(MaintenanceRequest, pk=pk)
    request.audit_action = "MAINTENANCE_STATUS_CHANGED"
    request.audit_details = f"request #{pk} -> {status}"
    try:
        req = services.set_maintenance_status(request_id=pk, new_status=status, user=request.user)
    except BookingError as exc:
        return json_error(exc.errors[0])
    req.refresh_from_db()
    return JsonResponse({
        "ok": True, "status": req.status, "status_label": req.get_status_display(),
        "assigned_to": req.assigned_to.display_name if req.assigned_to else "",
        "resource_status": req.resource.get_status_display(),
        "message": f"Marked as {req.get_status_display().lower()}.",
    })


@require_GET
@manager_required
def api_stats(request):
    days = request.GET.get("days", "30")
    days = int(days) if days.isdigit() else 30
    return JsonResponse({"ok": True, **services.utilization_stats(days)})
