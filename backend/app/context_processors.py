from django.urls import reverse

from .models import Reservation


def navigation(request):
    """Builds the navbar for the signed-in user's role."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}

    path = request.path
    items = []

    def add(label, url_name, prefix=None, badge=None, icon=None):
        url = reverse(url_name)
        match = prefix or url
        active = path == "/" if match == "/" else path.startswith(match)
        items.append({"label": label, "url": url, "active": active, "badge": badge, "icon": icon})

    if user.is_manager:
        pending = Reservation.objects.filter(status=Reservation.Status.PENDING).count()
        add("Dashboard", "manage_dashboard", "/manage/dashboard/", icon="dashboard")
        add("Requests", "manage_reservations", "/manage/reservations/", pending or None, icon="requests")
        add("Resources", "manage_resources", "/manage/resources/", icon="resources")
        add("Condition logs", "manage_conditions", "/manage/conditions/", icon="conditions")
        add("Maintenance", "manage_maintenance", "/manage/maintenance/", icon="maintenance")
        add("Reports", "manage_reports", "/manage/reports/", icon="reports")
        if user.is_facility_admin:
            add("Audit log", "manage_audit", "/manage/audit/", icon="audit")
    else:
        add("Home", "home", "/", icon="dashboard")
        add("Browse", "resource_list", "/resources/", icon="resources")
        add("My reservations", "my_reservations", "/reservations/", icon="requests")
        add("Report a problem", "maintenance_list", "/maintenance/", icon="maintenance")
    active_item = next((item for item in items if item["active"]), None)
    return {
        "nav_items": items,
        "active_nav_label": active_item["label"] if active_item else None,
    }
