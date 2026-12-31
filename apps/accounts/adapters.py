import logging
import ssl
from smtplib import SMTPException

from allauth.account.adapter import DefaultAccountAdapter
from allauth.core.exceptions import ImmediateHttpResponse
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from allauth.socialaccount.models import SocialApp
from allauth.socialaccount.providers.base import AuthError, AuthProcess
from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, resolve_url
from django.utils import timezone
from requests.adapters import HTTPAdapter

from .models import User

logger = logging.getLogger(__name__)

ACCESS_BLOCK_SESSION_KEY = "accounts_access_block"
GOOGLE_LINK_SESSION_KEY = "accounts_google_link"


class AccountAdapter(DefaultAccountAdapter):
    error_messages = {
        **DefaultAccountAdapter.error_messages,
        "email_password_mismatch": "Incorrect email address or password.",
        "email_taken": "An account with this email address already exists.",
        "too_many_login_attempts": (
            "Too many failed sign-in attempts. Wait a few minutes and try again."
        ),
    }

    def pre_login(self, request, user, **kwargs):
        """Refuse suspended accounts on every route in: password and Google."""
        if user.access_block is None:
            return super().pre_login(request, user, **kwargs)
        request.session.flush()
        request.session[ACCESS_BLOCK_SESSION_KEY] = user.access_block
        return redirect("account_inactive")

    def get_login_redirect_url(self, request):
        return resolve_url("dashboard")

    def save_user(self, request, user, form, commit=True):
        # The role stays at the model default (Staff). Nothing submitted by the
        # visitor can influence it.
        user.full_name = form.cleaned_data["full_name"]
        user.phone = form.cleaned_data["phone"]
        user.terms_accepted_at = timezone.now()
        return super().save_user(request, user, form, commit)

    def send_password_reset_mail(self, user, email, context):
        # An error page here would appear only for registered addresses, and so
        # reveal which ones exist.
        try:
            super().send_password_reset_mail(user, email, context)
        except (SMTPException, OSError):
            logger.exception("Could not send password reset email to user %s", user.pk)

    def add_message(self, request, level, message_template=None, *args, **kwargs):
        # The pages state their own outcome; only signing out needs a notice.
        if message_template == "account/messages/logged_out.txt":
            messages.success(request, "You have signed out.")


class SystemTrustAdapter(HTTPAdapter):
    """Verify HTTPS against the operating system's certificates too.

    Requests only knows its bundled list, so calls to Google fail behind an
    antivirus or company proxy that scans HTTPS with its own trusted root.
    """

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = ssl.create_default_context()
        super().init_poolmanager(*args, **kwargs)


class SocialAccountAdapter(DefaultSocialAccountAdapter):
    def get_requests_session(self):
        session = super().get_requests_session()
        session.mount("https://", SystemTrustAdapter())
        return session

    def get_app(self, request, provider, client_id=None):
        try:
            return super().get_app(request, provider, client_id)
        except SocialApp.DoesNotExist:
            raise Http404("Google sign-in is not configured.") from None

    def pre_social_login(self, request, sociallogin):
        if (
            sociallogin.is_existing
            or sociallogin.state.get("process") != AuthProcess.LOGIN
        ):
            return

        email = next((e.email for e in sociallogin.email_addresses if e.verified), None)
        if email is None:
            messages.error(
                request,
                "Google has not verified the email address on that account. "
                "Verify it with Google, or sign in with your email and password.",
            )
            raise ImmediateHttpResponse(redirect("account_login"))

        # The address belongs to an existing account. Ask for that account's
        # password before linking, rather than trusting the matching address.
        if User.objects.filter(email=email.lower()).exists():
            request.session[GOOGLE_LINK_SESSION_KEY] = sociallogin.serialize()
            raise ImmediateHttpResponse(redirect("account_link_google"))

    def populate_user(self, request, sociallogin, data):
        user = super().populate_user(request, sociallogin, data)
        name = sociallogin.account.extra_data.get("name") or " ".join(
            filter(None, [data.get("first_name"), data.get("last_name")])
        )
        user.full_name = (name or user.email.partition("@")[0])[:150]
        user.terms_accepted_at = timezone.now()
        return user

    def get_connect_redirect_url(self, request, socialaccount):
        return resolve_url("dashboard")

    def on_authentication_error(
        self, request, provider, error=None, exception=None, extra_context=None
    ):
        if error == AuthError.CANCELLED:
            messages.info(request, "Google sign-in was cancelled.")
        else:
            logger.warning("Google sign-in failed: %s", exception or error)
            messages.error(
                request, "Google sign-in could not be completed. Please try again."
            )
        raise ImmediateHttpResponse(redirect("account_login"))
