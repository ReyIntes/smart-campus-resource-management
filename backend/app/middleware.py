"""
Custom middleware

RateLimitMiddleware        throttles every client and slows down password guessing (extra credit)
RoleBasedAccessMiddleware  Role-Based Access Control:
                             - anonymous users are redirected to the login page
                             - logged-in users without the right role get HTTP 403 Forbidden
AuditLogMiddleware         records sensitive administrative requests with IP, time and action (extra credit)
"""
import re
import time

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.core.cache import cache
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render

from . import audit

STATIC_PREFIXES = ("/static/",)
OPEN_PREFIXES = ("/static/", "/django-admin/")     # Django admin enforces its own login
PUBLIC_PATHS = (
    "/login/",
    "/register/",
    "/terms-and-conditions/",
    "/cookie-policy/",
    "/privacy-policy/",
)
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# Order matters: the first matching rule wins.
ACCESS_RULES = [
    (re.compile(r"^/manage/audit/"), "FACILITY_ADMIN"),
    (re.compile(r"^/manage/resources/(new|\d+/edit)/$"), "FACILITY_ADMIN"),
    (re.compile(r"^/api/manage/resources/\d+/delete/$"), "FACILITY_ADMIN"),
    (re.compile(r"^/(manage|api/manage)/"), "MANAGER"),
    (re.compile(r"^/(reservations|maintenance|api/reservations|api/my-reservations)/"), "REQUESTER"),
]
ADMIN_ACTION_PATH = re.compile(r"^/(manage|api/manage)/")


def is_api(request):
    return request.path.startswith("/api/") or "application/json" in request.headers.get("Accept", "")


def user_has_access(user, requirement):
    if requirement == "FACILITY_ADMIN":
        return user.is_facility_admin
    if requirement == "MANAGER":
        return user.is_manager
    if requirement == "REQUESTER":
        return user.is_requester
    return True


def required_role_for(path):
    for pattern, requirement in ACCESS_RULES:
        if pattern.match(path):
            return requirement
    return None


# ---------------------------------------------------------------------------
# Rate limiting
# ---------------------------------------------------------------------------
def _client_ident(request):
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return f"u{user.pk}"
    return f"ip{audit.client_ip(request)}"


def _login_key(request):
    return f"login-fail:{audit.client_ip(request)}"


def register_failed_login(request):
    key = _login_key(request)
    window = settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS
    if cache.add(key, 1, timeout=window):
        return 1
    try:
        return cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=window)
        return 1


def _too_many(request, retry_after, message):
    if is_api(request):
        response = JsonResponse({"error": message}, status=429)
    else:
        response = render(request, "429.html", {"message": message, "retry_after": retry_after}, status=429)
    response["Retry-After"] = str(retry_after)
    return response


class RateLimitMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith(STATIC_PREFIXES):
            return self.get_response(request)

        window = settings.RATE_LIMIT_WINDOW_SECONDS
        bucket = int(time.time() // window)
        key = f"rate:{_client_ident(request)}:{bucket}"
        cache.add(key, 0, timeout=window)
        try:
            count = cache.incr(key)
        except ValueError:
            cache.set(key, 1, timeout=window)
            count = 1
        if count > settings.RATE_LIMIT_REQUESTS:
            if count == settings.RATE_LIMIT_REQUESTS + 1:   # log once per window, not per request
                audit.record(request, "RATE_LIMITED", details=f"more than {settings.RATE_LIMIT_REQUESTS} requests in {window}s", status_code=429)
            retry = window - int(time.time() % window)
            return _too_many(request, retry, "You are sending requests too quickly. Please wait a moment and try again.")

        if request.method == "POST" and request.path == "/login/":
            failures = cache.get(_login_key(request), 0)
            if failures >= settings.LOGIN_RATE_LIMIT_ATTEMPTS:
                return _too_many(
                    request, settings.LOGIN_RATE_LIMIT_WINDOW_SECONDS,
                    "Too many failed sign-in attempts. Try again in a few minutes.",
                )
        return self.get_response(request)


# ---------------------------------------------------------------------------
# Role-based access control
# ---------------------------------------------------------------------------
class RoleBasedAccessMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path
        if path.startswith(OPEN_PREFIXES) or path in PUBLIC_PATHS:
            return self.get_response(request)

        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), settings.LOGIN_URL)

        requirement = required_role_for(path)
        if requirement and not user_has_access(request.user, requirement):
            request._audit_logged = True
            audit.record(request, "ACCESS_DENIED", details=f"needs {requirement}; role={request.user.role}", status_code=403)
            message = "Your role does not have permission to use this page."
            if is_api(request):
                return JsonResponse({"error": message}, status=403)
            return render(request, "403.html", {"message": message}, status=403)
        return self.get_response(request)


# ---------------------------------------------------------------------------
# Audit logging
# ---------------------------------------------------------------------------
class AuditLogMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated or not user.is_manager:
            return response
        if getattr(request, "_audit_logged", False):
            return response
        explicit = getattr(request, "audit_action", None)
        is_admin_write = request.method in WRITE_METHODS and ADMIN_ACTION_PATH.match(request.path)
        if explicit or is_admin_write:
            audit.record(request, explicit or f"{request.method} {request.path}",
                         details=getattr(request, "audit_details", ""), status_code=response.status_code)
        return response
