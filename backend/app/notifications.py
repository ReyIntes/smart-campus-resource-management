from django.db.models import Q
from django.urls import reverse

from .models import Notification, User


def notify_user(*, recipient, kind, title, message, url):
    if recipient is None or not recipient.is_active:
        return None
    return Notification.objects.create(
        recipient=recipient,
        kind=kind,
        title=title[:120],
        message=message[:500],
        url=url,
    )


def notify_managers(*, kind, title, message, url):
    managers = User.objects.filter(is_active=True).filter(
        Q(role__in=User.MANAGER_ROLES) | Q(is_superuser=True)
    )
    notifications = [
        Notification(
            recipient=manager,
            kind=kind,
            title=title[:120],
            message=message[:500],
            url=url,
        )
        for manager in managers.iterator()
    ]
    return Notification.objects.bulk_create(notifications)


def reservation_submitted(reservation):
    return notify_managers(
        kind="reservation",
        title="New reservation request",
        message=f"{reservation.requester.display_name} requested {reservation.resource.name}.",
        url=reverse("manage_reservations"),
    )


def reservation_reviewed(reservation):
    message = f"Your request for {reservation.resource.name} was {reservation.get_status_display().lower()}."
    if reservation.review_remarks:
        message += f" Note: {reservation.review_remarks}"
    return notify_user(
        recipient=reservation.requester,
        kind="reservation",
        title=f"Reservation {reservation.get_status_display().lower()}",
        message=message,
        url=reverse("my_reservations"),
    )


def reservation_cancelled(reservation):
    return notify_managers(
        kind="reservation",
        title="Reservation cancelled",
        message=f"{reservation.requester.display_name} cancelled their request for {reservation.resource.name}.",
        url=reverse("manage_reservations"),
    )


def maintenance_reported(maintenance_request):
    return notify_managers(
        kind="maintenance",
        title="New maintenance report",
        message=f"{maintenance_request.title} — {maintenance_request.resource.name}.",
        url=reverse("manage_maintenance"),
    )


def maintenance_updated(maintenance_request):
    return notify_user(
        recipient=maintenance_request.reported_by,
        kind="maintenance",
        title="Maintenance report updated",
        message=f"{maintenance_request.title} is now {maintenance_request.get_status_display().lower()}.",
        url=reverse("maintenance_list"),
    )
