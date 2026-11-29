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
from .notifications import maintenance_reported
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


POLICY_PAGES = {
    "terms": {
        "title": "Terms and Conditions",
        "intro": "These draft terms describe expected use of the Smart Campus Resource Management System. They must be reviewed and approved by the university before being treated as official terms.",
        "sections": [
            {"heading": "Using your account", "paragraphs": ["Use only an account assigned or registered for you, keep your sign-in details secure, and provide accurate information. Your access and available actions depend on your assigned campus role."]},
            {"heading": "Reservations and resources", "paragraphs": ["A reservation request is subject to review and is not approved until its status says Approved. Resource availability and schedules may change; follow any instructions provided by the facility administrator or custodian.", "Use rooms and equipment responsibly, only for the stated purpose, and report damage or maintenance issues through the system."]},
            {"heading": "Acceptable use", "paragraphs": ["Do not attempt to access another person's account or information, bypass access controls, interfere with service operation, or submit false or abusive content."]},
            {"heading": "Review before publication", "paragraphs": ["The university should add its official contact information, governing policies, dispute process, and any applicable legal terms before publishing this draft."]},
        ],
    },
    "cookies": {
        "title": "Cookie Policy",
        "intro": "This draft explains the browser storage currently used by this application. Confirm the final wording with the university before publication.",
        "sections": [
            {"heading": "Essential cookies", "paragraphs": ["Django uses a session cookie to keep you signed in and a CSRF cookie to protect form submissions. These support core application functions. The session cookie is configured to expire after eight hours."]},
            {"heading": "Appearance preference", "paragraphs": ["The light or dark appearance choice is saved in your browser's local storage under smart-campus-theme. This is browser storage, not a cookie, and is used to remember your display preference."]},
            {"heading": "Managing browser storage", "paragraphs": ["You can clear cookies and local storage through your browser settings. Clearing the session cookie signs you out; clearing the appearance preference resets the theme choice."]},
            {"heading": "Review before publication", "paragraphs": ["This description reflects the application code at the time it was written. Review it if analytics, embedded services, or other browser storage are added."]},
        ],
    },
    "privacy": {
        "title": "Privacy Policy",
        "intro": "This draft summarizes information the application is designed to process. It is not an official university privacy notice and requires review by the university's privacy officer before publication.",
        "sections": [
            {"heading": "Information in the system", "paragraphs": ["Account records may include your name, username, email address, campus role, department, and student or employee ID. Reservation and maintenance records may include the resource, schedule, purpose, attendance count, request status, and review remarks.", "Administrative audit records may include a username, IP address, request path and method, result, and recorded action details."]},
            {"heading": "How information is used", "paragraphs": ["The application uses account and request information to manage access, facility reservations, resource condition, maintenance workflows, operational reports, and security auditing."]},
            {"heading": "Access and retention", "paragraphs": ["Access to information is controlled by application roles. The application does not define a complete retention schedule or privacy-request process; the university must set and publish those requirements."]},
            {"heading": "Questions and requests", "paragraphs": ["Before publication, provide the university office and contact details for privacy questions, access or correction requests, retention questions, and complaints."]},
        ],
    },
}


def policy_page(request, policy_key):
    policy = POLICY_PAGES.get(policy_key)
    if policy is None:
        from django.http import Http404

        raise Http404("Policy page not found.")
    return render(request, "policies/page.html", {"policy": policy})


def terms_and_conditions(request):
    return policy_page(request, "terms")


def cookie_policy(request):
    return policy_page(request, "cookies")


def privacy_policy(request):
    return policy_page(request, "privacy")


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
        req = MaintenanceRequest.objects.select_related("resource").get(pk=req.pk)
        maintenance_reported(req)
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
