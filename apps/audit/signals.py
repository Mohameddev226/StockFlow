"""Sign-ins are logged here, because they don't pass through our own views."""

from django.contrib.auth.signals import (
    user_logged_in,
    user_logged_out,
    user_login_failed,
)

from .models import FAILED_SIGN_IN, record


def connect():
    user_logged_in.connect(log_in, dispatch_uid="audit_log_in")
    user_logged_out.connect(log_out, dispatch_uid="audit_log_out")
    user_login_failed.connect(log_failure, dispatch_uid="audit_log_failure")


def log_in(sender, request, user, **kwargs):
    # Tests can sign in without a request.
    if request and request.META.get("REMOTE_ADDR"):
        record(request, "signed in", user=user)


def log_out(sender, request, user, **kwargs):
    if user and request and request.META.get("REMOTE_ADDR"):
        record(request, "signed out", user=user)


def log_failure(sender, credentials, request=None, **kwargs):
    if request:
        email = credentials.get("email") or credentials.get("username") or ""
        record(request, FAILED_SIGN_IN, f"Address {email}")
