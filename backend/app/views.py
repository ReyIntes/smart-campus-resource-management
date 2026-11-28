"""HTML page views. State-changing logic lives in services.py; JSON endpoints live in api.py."""
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.views import LoginView, LogoutView
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from . import services
from .decorators import admin_required, manager_required, requester_required
from .forms import (
    ConditionLogForm,
    LoginForm,
    MaintenanceRequestForm,
    RegisterForm,
    ReservationForm,
    ResourceForm,
)
from .models import (
    AuditLog,
    Building,
    EquipmentConditionLog,
    MaintenanceRequest,
    Reservation,
    Resource,
    ResourceCategory,
)
from .services import BookingError
from .utils import form_errors, reservation_dict, to_input_value, wants_json


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
class SignInView(LoginView):
    template_name = "registration/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True


class SignOutView(LogoutView):
    """Sign out only via POST (a GET link could be triggered by any other website)."""
    http_method_names = ["post", "options"]


@require_http_methods(["GET", "POST"])
def register(request):
    if request.user.is_authenticated:
        return redirect("home")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, f"Welcome, {user.first_name}. Your account is ready.")
        return redirect("home")
    return render(request, "registration/register.html", {"form": form})


# ---------------------------------------------------------------------------
# Requester pages (students and faculty)
# ---------------------------------------------------------------------------
def home(request):
    if request.user.is_manager:
        return redirect("manage_dashboard")
    now = timezone.now()
    mine = Reservation.objects.filter(requester=request.user).select_related("resource__building")
    counts = {row["status"]: row["n"] for row in mine.values("status").order_by().annotate(n=Count("id"))}
    upcoming = mine.filter(status__in=Reservation.ACTIVE_STATUSES, end_time__gt=now).order_by("start_time")[:5]
    decided = mine.filter(status__in=[Reservation.Status.APPROVED, Reservation.Status.REJECTED], reviewed_at__isnull=False).order_by("-reviewed_at")[:3]
    return render(request, "home.html", {
        "upcoming": upcoming,
        "decided": decided,
        "count_pending": counts.get(Reservation.Status.PENDING, 0),
        "count_approved": mine.filter(status=Reservation.Status.APPROVED, end_time__gt=now).count(),
        "count_done": counts.get(Reservation.Status.COMPLETED, 0) + mine.filter(status=Reservation.Status.APPROVED, end_time__lte=now).count(),
        "open_resources": Resource.objects.filter(status=Resource.Status.AVAILABLE).count(),
    })


def resource_list(request):
    return render(request, "resources/list.html", {
        "categories": ResourceCategory.objects.all(),
        "buildings": Building.objects.all(),
        "resources": Resource.objects.select_related("category", "building").exclude(status=Resource.Status.RETIRED)[:60],
    })


def resource_detail(request, pk):
    resource = get_object_or_404(Resource.objects.select_related("category", "building"), pk=pk)
    form = ReservationForm(initial={"resource": resource, "attendees": 1})
    latest_log = resource.condition_logs.select_related("logged_by").first() if resource.is_equipment else None
    return render(request, "resources/detail.html", {
        "resource": resource,
        "form": form,
        "latest_log": latest_log,
        "can_book": request.user.is_requester and resource.is_bookable,
        "open_hour": settings.BOOKING_OPEN_HOUR,
        "close_hour": settings.BOOKING_CLOSE_HOUR,
        "max_hours": settings.BOOKING_MAX_HOURS,
    })


@require_POST
@requester_required
def reservation_create(request):
    """Works with fetch() (returns JSON) and as a plain form post (redirects)."""
    form = ReservationForm(request.POST)
    ajax = wants_json(request)
    if form.is_valid():
        data = form.cleaned_data
        try:
            res = services.create_reservation(
                requester=request.user, resource=data["resource"], start=data["start_time"],
                end=data["end_time"], purpose=data["purpose"], attendees=data["attendees"],
            )
        except BookingError as exc:
            if ajax:
                return JsonResponse({"ok": False, "error": exc.errors[0], "errors": {"__all__": exc.errors}}, status=409)
            for message in exc.errors:
                messages.error(request, message)
            return redirect("resource_detail", pk=data["resource"].pk)
        if ajax:
            res = Reservation.objects.select_related("resource__building").get(pk=res.pk)
            return JsonResponse({
                "ok": True, "message": "Request sent. You will see the decision here as soon as it is reviewed.",
                "reservation": reservation_dict(res),
            }, status=201)
        messages.success(request, "Request sent. A facility admin will review it soon.")
        return redirect("my_reservations")

    if ajax:
        return JsonResponse({"ok": False, "error": "Fix the highlighted fields and try again.", "errors": form_errors(form)}, status=400)
    for field, errs in form_errors(form).items():
        for err in errs:
            messages.error(request, err)
    resource_id = request.POST.get("resource")
    return redirect("resource_detail", pk=int(resource_id)) if resource_id and resource_id.isdigit() and Resource.objects.filter(pk=resource_id).exists() else redirect("resource_list")


@requester_required
def my_reservations(request):
    now = timezone.now()
    qs = Reservation.objects.filter(requester=request.user).select_related("resource__building")
    tab = request.GET.get("tab", "upcoming")
    if tab == "pending":
        qs = qs.filter(status=Reservation.Status.PENDING)
    elif tab == "past":
        qs = qs.filter(Q(end_time__lte=now) | Q(status__in=[Reservation.Status.CANCELLED, Reservation.Status.REJECTED, Reservation.Status.COMPLETED]))
    elif tab == "all":
        pass
    else:
        tab = "upcoming"
        qs = qs.filter(status__in=Reservation.ACTIVE_STATUSES, end_time__gt=now)
    qs = qs.order_by("start_time" if tab in ("upcoming", "pending") else "-start_time")
    page = Paginator(qs, 12).get_page(request.GET.get("page"))
    return render(request, "reservations/my_list.html", {"page": page, "tab": tab})


@requester_required
@require_http_methods(["GET", "POST"])
def maintenance_list(request):
    form = MaintenanceRequestForm(request.POST or None, initial={"resource": request.GET.get("resource")})
    if request.method == "POST" and form.is_valid():
        req = form.save(commit=False)
        req.reported_by = request.user
        req.save()
        messages.success(request, "Report sent. The facilities team can now see it.")
        return redirect("maintenance_list")
    mine = MaintenanceRequest.objects.filter(reported_by=request.user).select_related("resource__building")
    return render(request, "maintenance/my_list.html", {"form": form, "requests": mine[:50]})


# ---------------------------------------------------------------------------
# Manager pages (facility admin and custodian)
# ---------------------------------------------------------------------------
@manager_required
def manage_dashboard(request):
    now = timezone.now()
    today = timezone.localdate()
    day_start = timezone.make_aware(datetime(today.year, today.month, today.day))
    context = {
        "pending": Reservation.objects.filter(status=Reservation.Status.PENDING).select_related("resource__building", "requester").order_by("start_time")[:6],
        "pending_total": Reservation.objects.filter(status=Reservation.Status.PENDING).count(),
        "today_total": Reservation.objects.filter(status=Reservation.Status.APPROVED, start_time__gte=day_start, start_time__lt=day_start + timedelta(days=1)).count(),
        "needs_log": Reservation.objects.filter(status=Reservation.Status.APPROVED, end_time__lte=now).select_related("resource", "requester").order_by("-end_time")[:5],
        "open_maintenance": MaintenanceRequest.objects.exclude(status=MaintenanceRequest.Status.RESOLVED).count(),
        "resources_total": Resource.objects.exclude(status=Resource.Status.RETIRED).count(),
        "resources_down": Resource.objects.filter(status=Resource.Status.MAINTENANCE).count(),
    }
    return render(request, "manage/dashboard.html", context)


@manager_required
def manage_reservations(request):
    status = request.GET.get("status", "PENDING")
    q = (request.GET.get("q") or "").strip()[:80]
    qs = Reservation.objects.select_related("resource__building", "requester", "reviewed_by")
    if status in Reservation.Status.values:
        qs = qs.filter(status=status)
    else:
        status = "ALL"
    if q:
        qs = qs.filter(Q(resource__name__icontains=q) | Q(requester__username__icontains=q)
                       | Q(requester__first_name__icontains=q) | Q(requester__last_name__icontains=q) | Q(purpose__icontains=q))
    qs = qs.order_by("start_time" if status == "PENDING" else "-start_time")
    page = Paginator(qs, 15).get_page(request.GET.get("page"))
    return render(request, "manage/reservations.html", {
        "page": page, "status": status, "q": q, "statuses": Reservation.Status.choices,
    })


@manager_required
def manage_resources(request):
    q = (request.GET.get("q") or "").strip()[:80]
    qs = Resource.objects.select_related("category", "building")
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(building__name__icontains=q) | Q(category__name__icontains=q))
    page = Paginator(qs, 20).get_page(request.GET.get("page"))
    return render(request, "manage/resources.html", {"page": page, "q": q})


@admin_required
@require_http_methods(["GET", "POST"])
def resource_create(request):
    form = ResourceForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        resource = form.save()
        request.audit_action, request.audit_details = "RESOURCE_CREATED", f"resource #{resource.pk} {resource.name}"
        messages.success(request, f"{resource.name} was added.")
        return redirect("manage_resources")
    return render(request, "manage/resource_form.html", {"form": form, "title": "Add a resource"})


@admin_required
@require_http_methods(["GET", "POST"])
def resource_edit(request, pk):
    resource = get_object_or_404(Resource, pk=pk)
    form = ResourceForm(request.POST or None, instance=resource)
    if request.method == "POST" and form.is_valid():
        form.save()
        request.audit_action, request.audit_details = "RESOURCE_UPDATED", f"resource #{pk}"
        messages.success(request, f"{resource.name} was updated.")
        return redirect("manage_resources")
    return render(request, "manage/resource_form.html", {"form": form, "title": f"Edit {resource.name}", "resource": resource})


@manager_required
def manage_conditions(request):
    logs = EquipmentConditionLog.objects.select_related("resource__building", "logged_by", "reservation")
    page = Paginator(logs, 15).get_page(request.GET.get("page"))
    waiting = Reservation.objects.filter(
        status=Reservation.Status.APPROVED, end_time__lte=timezone.now()
    ).select_related("resource", "requester").order_by("-end_time")[:10]
    return render(request, "manage/conditions.html", {"page": page, "waiting": waiting})


@manager_required
@require_http_methods(["GET", "POST"])
def condition_create(request):
    initial = {}
    reservation_id = request.GET.get("reservation")
    if reservation_id and reservation_id.isdigit():
        linked = Reservation.objects.filter(pk=int(reservation_id), status=Reservation.Status.APPROVED).first()
        if linked:
            initial = {"resource": linked.resource_id, "reservation": linked.pk}
    elif request.GET.get("resource", "").isdigit():
        initial = {"resource": int(request.GET["resource"])}
    form = ConditionLogForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        services.log_condition(
            resource=data["resource"], logged_by=request.user, condition=data["condition"],
            notes=data["notes"], reservation=data["reservation"],
        )
        request.audit_action, request.audit_details = "CONDITION_LOGGED", f"resource #{data['resource'].pk} {data['condition']}"
        messages.success(request, "Condition saved.")
        return redirect("manage_conditions")
    return render(request, "manage/condition_form.html", {"form": form})


@manager_required
def manage_maintenance(request):
    status = request.GET.get("status", "OPEN_ALL")
    qs = MaintenanceRequest.objects.select_related("resource__building", "reported_by", "assigned_to")
    if status in MaintenanceRequest.Status.values:
        qs = qs.filter(status=status)
    else:
        status = "OPEN_ALL"
        qs = qs.exclude(status=MaintenanceRequest.Status.RESOLVED)
    page = Paginator(qs, 15).get_page(request.GET.get("page"))
    return render(request, "manage/maintenance.html", {
        "page": page, "status": status, "statuses": MaintenanceRequest.Status.choices,
    })


@manager_required
def manage_reports(request):
    return render(request, "manage/reports.html", {"statuses": Reservation.Status.choices})


@admin_required
def manage_audit(request):
    qs = AuditLog.objects.select_related("user")
    action = (request.GET.get("action") or "").strip()[:80]
    q = (request.GET.get("q") or "").strip()[:80]
    if action:
        qs = qs.filter(action=action)
    if q:
        qs = qs.filter(Q(username__icontains=q) | Q(ip_address__icontains=q) | Q(details__icontains=q))
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    actions = AuditLog.objects.order_by().values_list("action", flat=True).distinct()
    return render(request, "manage/audit.html", {"page": page, "actions": sorted(set(actions)), "action": action, "q": q})


# ---------------------------------------------------------------------------
# Error pages
# ---------------------------------------------------------------------------
def error_403(request, exception=None):
    return render(request, "403.html", {"message": "Your role does not have permission to use this page."}, status=403)


def error_404(request, exception=None):
    return render(request, "404.html", status=404)


def error_500(request):
    return render(request, "500.html", status=500)
