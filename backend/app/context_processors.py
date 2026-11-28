from django.urls import reverse

from .models import Reservation


def navigation(request):
    """Builds the navbar for the signed-in user's role."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}

    path = request.path
    items = []

    def add(label, url_name, prefix=None, badge=None):
        url = reverse(url_name)
        match = prefix or url
        active = path == "/" if match == "/" else path.startswith(match)
        items.append({"label": label, "url": url, "active": active, "badge": badge})

    if user.is_manager:
        pending = Reservation.objects.filter(status=Reservation.Status.PENDING).count()
        add("Dashboard", "manage_dashboard", "/manage/dashboard/")
        add("Requests", "manage_reservations", "/manage/reservations/", pending or None)
        add("Resources", "manage_resources", "/manage/resources/")
        add("Condition logs", "manage_conditions", "/manage/conditions/")
        add("Maintenance", "manage_maintenance", "/manage/maintenance/")
        add("Reports", "manage_reports", "/manage/reports/")
        if user.is_facility_admin:
            add("Audit log", "manage_audit", "/manage/audit/")
    else:
        add("Home", "home", "/")
        add("Browse", "resource_list", "/resources/")
        add("My reservations", "my_reservations", "/reservations/")
        add("Report a problem", "maintenance_list", "/maintenance/")
    return {"nav_items": items}
