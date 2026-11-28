"""Helpers that write rows to the security audit log table."""
import logging

from .models import AuditLog

logger = logging.getLogger(__name__)


def client_ip(request):
    """IP of the direct client. X-Forwarded-For is deliberately NOT trusted (it can be spoofed)."""
    if request is None:
        return None
    return request.META.get("REMOTE_ADDR") or None


def record(request, action, details="", status_code=None, user=None, username=""):
    try:
        user = user if user is not None else getattr(request, "user", None)
        if user is not None and not getattr(user, "is_authenticated", False):
            user = None
        AuditLog.objects.create(
            user=user,
            username=(user.get_username() if user else username)[:150],
            ip_address=client_ip(request),
            action=action[:80],
            method=((request.method if request is not None else "") or "")[:8],
            path=((request.path if request is not None else "") or "")[:255],
            status_code=status_code,
            details=str(details)[:500],
        )
    except Exception:  # auditing must never break a request
        logger.exception("Could not write audit log entry %s", action)
