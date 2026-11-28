from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver

from . import audit
from .middleware import register_failed_login


@receiver(user_logged_in)
def on_login(sender, request, user, **kwargs):
    audit.record(request, "LOGIN_SUCCESS", user=user)


@receiver(user_logged_out)
def on_logout(sender, request, user, **kwargs):
    if user is not None:
        audit.record(request, "LOGOUT", user=user)


@receiver(user_login_failed)
def on_login_failed(sender, credentials, request=None, **kwargs):
    register_failed_login(request)
    attempted = str(credentials.get("username", ""))[:80]
    audit.record(request, "LOGIN_FAILED", details=f"username={attempted}", username=attempted)
