"""View-level role checks. They duplicate the middleware on purpose (defence in depth)."""
from functools import wraps

from django.core.exceptions import PermissionDenied


def _require(check):
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated or not check(request.user):
                raise PermissionDenied
            return view(request, *args, **kwargs)
        return wrapper
    return decorator


manager_required = _require(lambda u: u.is_manager)
admin_required = _require(lambda u: u.is_facility_admin)
requester_required = _require(lambda u: u.is_requester)
