"""
Business logic for reservations, condition logs and maintenance.

Everything that changes booking state goes through this module so the same rules
apply to HTML forms, the JSON API and the management commands.

Time-overlap protection works in three layers:
  1. CheckConstraint end_time > start_time on the table.
  2. An ORM overlap query executed inside transaction.atomic() while the
     resource row is locked with SELECT ... FOR UPDATE, so two simultaneous
     requests for the same resource are processed one after the other.
  3. On PostgreSQL, an EXCLUDE USING gist constraint (migration 0002) makes the
     database itself reject overlapping active reservations.
"""
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count, DurationField, ExpressionWrapper, F, Sum
from django.utils import timezone

from .models import (
    EquipmentConditionLog,
    MaintenanceRequest,
    Reservation,
    Resource,
)
from . import notifications

MIN_BOOKING_MINUTES = 15


class BookingError(Exception):
    """Raised when a reservation request breaks a rule. `errors` is a list of messages."""

    def __init__(self, errors, conflicts=None):
        if isinstance(errors, str):
            errors = [errors]
        self.errors = list(errors)
        self.conflicts = list(conflicts or [])
        super().__init__("; ".join(self.errors))


# ---------------------------------------------------------------------------
# Rules that do not need the database (shared by form + availability API)
# ---------------------------------------------------------------------------
def rule_errors(resource, start, end, attendees=1):
    errors = []
    if resource.status != Resource.Status.AVAILABLE:
        errors.append(f"{resource.name} cannot be booked right now ({resource.get_status_display().lower()}).")

    if start is None or end is None:
        return errors + ["Choose both a start and an end time."]
    if end <= start:
        return errors + ["The end time must be after the start time."]

    now = timezone.now()
    local_start, local_end = timezone.localtime(start), timezone.localtime(end)

    if start < now:
        errors.append("The start time must be in the future.")
    if start > now + timedelta(days=settings.BOOKING_MAX_ADVANCE_DAYS):
        errors.append(f"Bookings can be made up to {settings.BOOKING_MAX_ADVANCE_DAYS} days ahead.")
    if local_start.date() != local_end.date():
        errors.append("A reservation must start and end on the same day.")
    else:
        opens = local_start.replace(hour=settings.BOOKING_OPEN_HOUR, minute=0, second=0, microsecond=0)
        closes = local_start.replace(hour=settings.BOOKING_CLOSE_HOUR, minute=0, second=0, microsecond=0)
        if local_start < opens or local_end > closes:
            errors.append(
                f"Bookings are only allowed between {settings.BOOKING_OPEN_HOUR:02d}:00 "
                f"and {settings.BOOKING_CLOSE_HOUR:02d}:00."
            )
    length = end - start
    if length < timedelta(minutes=MIN_BOOKING_MINUTES):
        errors.append(f"The shortest reservation is {MIN_BOOKING_MINUTES} minutes.")
    if length > timedelta(hours=settings.BOOKING_MAX_HOURS):
        errors.append(f"A single reservation can last at most {settings.BOOKING_MAX_HOURS} hours.")
    if not resource.is_equipment and attendees and attendees > resource.capacity:
        errors.append(f"{resource.name} holds {resource.capacity} people; you entered {attendees}.")
    return errors


def conflicts_for(resource, start, end, exclude_pk=None):
    return list(Reservation.objects.overlapping(resource, start, end, exclude_pk=exclude_pk).order_by("start_time"))


def next_free_slot(resource, start, end):
    """Suggest the first start time (same day, same duration) after `start` that is free."""
    length = end - start
    local = timezone.localtime(start)
    day_close = local.replace(hour=settings.BOOKING_CLOSE_HOUR, minute=0, second=0, microsecond=0)
    candidate = start
    for _ in range(40):
        clash = Reservation.objects.overlapping(resource, candidate, candidate + length).order_by("end_time").first()
        if clash is None:
            return candidate if candidate + length <= day_close and candidate >= timezone.now() else None
        candidate = clash.end_time
        if candidate + length > day_close:
            return None
    return None


# ---------------------------------------------------------------------------
# Reservations
# ---------------------------------------------------------------------------
@transaction.atomic
def create_reservation(*, requester, resource, start, end, purpose, attendees=1):
    locked = Resource.objects.select_for_update().select_related("category").get(pk=resource.pk)

    errors = rule_errors(locked, start, end, attendees)
    if errors:
        raise BookingError(errors)

    conflicts = conflicts_for(locked, start, end)
    if conflicts:
        raise BookingError("That time slot is already taken. Pick a different time.", conflicts)

    try:
        with transaction.atomic():  # savepoint so a DB-level rejection can be reported cleanly
            reservation = Reservation.objects.create(
                resource=locked,
                requester=requester,
                start_time=start,
                end_time=end,
                purpose=purpose.strip(),
                attendees=attendees or 1,
            )
            notifications.reservation_submitted(reservation)
            return reservation
    except IntegrityError:
        raise BookingError("Someone just booked that slot. Pick a different time.")


@transaction.atomic
def review_reservation(*, reservation_id, reviewer, action, remarks=""):
    """Approve or reject a pending reservation."""
    try:
        reservation = Reservation.objects.select_for_update().get(pk=reservation_id)
    except Reservation.DoesNotExist:
        raise BookingError("That reservation no longer exists.")
    remarks = (remarks or "").strip()

    if reservation.status != Reservation.Status.PENDING:
        raise BookingError(f"This request was already {reservation.get_status_display().lower()}.")

    if action == "approve":
        resource = Resource.objects.select_for_update().get(pk=reservation.resource_id)
        if resource.status != Resource.Status.AVAILABLE:
            raise BookingError(f"{resource.name} is {resource.get_status_display().lower()}, so it cannot be approved.")
        clash = Reservation.objects.overlapping(
            resource, reservation.start_time, reservation.end_time,
            exclude_pk=reservation.pk, statuses=[Reservation.Status.APPROVED],
        )
        if clash.exists():
            raise BookingError("This slot overlaps an approved reservation.", list(clash))
        reservation.status = Reservation.Status.APPROVED
    elif action == "reject":
        if len(remarks) < 5:
            raise BookingError("Give a reason of at least 5 characters so the requester knows why.")
        reservation.status = Reservation.Status.REJECTED
    else:
        raise BookingError("Unknown action.")

    reservation.reviewed_by = reviewer
    reservation.reviewed_at = timezone.now()
    reservation.review_remarks = remarks[:255]
    reservation.save(update_fields=["status", "reviewed_by", "reviewed_at", "review_remarks", "updated_at"])
    reservation = Reservation.objects.select_related("resource", "requester").get(pk=reservation.pk)
    notifications.reservation_reviewed(reservation)
    return reservation


@transaction.atomic
def cancel_reservation(*, reservation_id, user):
    try:
        reservation = Reservation.objects.select_for_update().get(pk=reservation_id)
    except Reservation.DoesNotExist:
        raise BookingError("That reservation no longer exists.")
    if reservation.requester_id != user.id and not user.is_manager:
        raise PermissionError("You can only cancel your own reservations.")
    if not reservation.is_cancellable:
        raise BookingError("Only upcoming pending or approved reservations can be cancelled.")
    reservation.status = Reservation.Status.CANCELLED
    reservation.save(update_fields=["status", "updated_at"])
    if user.is_requester:
        reservation = Reservation.objects.select_related("resource", "requester").get(pk=reservation.pk)
        notifications.reservation_cancelled(reservation)
    return reservation


# ---------------------------------------------------------------------------
# Condition logs and maintenance
# ---------------------------------------------------------------------------
@transaction.atomic
def log_condition(*, resource, logged_by, condition, notes="", reservation=None):
    log = EquipmentConditionLog.objects.create(
        resource=resource, reservation=reservation, logged_by=logged_by, condition=condition, notes=notes.strip()
    )
    if reservation and reservation.status == Reservation.Status.APPROVED:
        reservation.status = Reservation.Status.COMPLETED
        reservation.save(update_fields=["status", "updated_at"])

    if condition in EquipmentConditionLog.NEEDS_ATTENTION:
        if resource.status == Resource.Status.AVAILABLE:
            resource.status = Resource.Status.MAINTENANCE
            resource.save(update_fields=["status", "updated_at"])
        maintenance_request = MaintenanceRequest.objects.create(
            resource=resource,
            reported_by=logged_by,
            title=f"{log.get_condition_display()} after use",
            description=notes.strip() or "Reported from the post-use condition log.",
            priority=MaintenanceRequest.Priority.HIGH,
        )
        maintenance_request = MaintenanceRequest.objects.select_related("resource").get(pk=maintenance_request.pk)
        notifications.maintenance_reported(maintenance_request)
    return log


@transaction.atomic
def set_maintenance_status(*, request_id, new_status, user):
    if new_status not in MaintenanceRequest.Status.values:
        raise BookingError("Unknown maintenance status.")
    req = MaintenanceRequest.objects.select_for_update().get(pk=request_id)
    previous_status = req.status
    resource = Resource.objects.select_for_update().get(pk=req.resource_id)
    req.status = new_status

    if new_status == MaintenanceRequest.Status.IN_PROGRESS:
        req.assigned_to = req.assigned_to or user
        req.resolved_at = None
        if resource.status == Resource.Status.AVAILABLE:
            resource.status = Resource.Status.MAINTENANCE
            resource.save(update_fields=["status", "updated_at"])
    elif new_status == MaintenanceRequest.Status.RESOLVED:
        req.resolved_at = timezone.now()
    else:
        req.resolved_at = None
    req.save()

    if previous_status != req.status:
        req = MaintenanceRequest.objects.select_related("resource", "reported_by").get(pk=req.pk)
        notifications.maintenance_updated(req)

    if new_status == MaintenanceRequest.Status.RESOLVED and resource.status == Resource.Status.MAINTENANCE:
        still_open = resource.maintenance_requests.exclude(status=MaintenanceRequest.Status.RESOLVED).exists()
        if not still_open:
            resource.status = Resource.Status.AVAILABLE
            resource.save(update_fields=["status", "updated_at"])
    return req


# ---------------------------------------------------------------------------
# Dashboard statistics (JSON for Chart.js and for the PDF report)
# ---------------------------------------------------------------------------
def utilization_stats(days=30, limit=8):
    """
    hours_by_resource : approved/completed hours that already took place in the window
    status_counts     : requests submitted in the window, grouped by status
    daily             : requests submitted per day (empty days included)
    """
    days = max(1, min(int(days), 365))
    now = timezone.now()
    since = now - timedelta(days=days)

    used = Reservation.objects.filter(
        start_time__gte=since,
        start_time__lte=now,
        status__in=[Reservation.Status.APPROVED, Reservation.Status.COMPLETED],
    )
    rows = (
        used.values("resource__name")
        .annotate(total=Sum(ExpressionWrapper(F("end_time") - F("start_time"), output_field=DurationField())))
        .order_by("-total")[:limit]
    )
    hours_by_resource = [
        {"name": r["resource__name"], "hours": round(r["total"].total_seconds() / 3600, 1)}
        for r in rows if r["total"]
    ]

    submitted = Reservation.objects.filter(created_at__gte=since)
    status_counts = {value: 0 for value, _ in Reservation.Status.choices}
    for row in submitted.values("status").order_by().annotate(n=Count("id")):
        status_counts[row["status"]] = row["n"]

    per_day = {}
    for created in submitted.values_list("created_at", flat=True):
        key = timezone.localtime(created).date()
        per_day[key] = per_day.get(key, 0) + 1
    today = timezone.localdate()
    daily = []
    for offset in range(days - 1, -1, -1):
        day = today - timedelta(days=offset)
        daily.append({"date": day.isoformat(), "count": per_day.get(day, 0)})

    return {
        "days": days,
        "hours_by_resource": hours_by_resource,
        "status_counts": status_counts,
        "daily": daily,
        "total_hours": round(sum(r["hours"] for r in hours_by_resource), 1),
    }
