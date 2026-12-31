import logging
from smtplib import SMTPException

from allauth.core import ratelimit
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.core.mail import EmailMessage
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_GET

from .forms import ContactForm

logger = logging.getLogger(__name__)


@login_not_required
@require_GET
def home(request):
    return render(request, "public/home.html", {"form": ContactForm()})


@login_not_required
@require_GET
def terms(request):
    return render(request, "public/terms.html")


@login_not_required
def contact(request):
    contact_section = HttpResponseRedirect(reverse("home") + "#contact")
    if request.method != "POST":
        return contact_section

    form = ContactForm(request.POST)
    if form.is_valid():
        if form.is_spam:
            return contact_section
        if ratelimit.consume(request, action="contact"):
            _notify(form.save())
            messages.success(
                request, "Thank you. Your message has been sent.", extra_tags="contact"
            )
            return contact_section
        form.add_error(None, "Too many messages sent. Please try again later.")
    return render(request, "public/home.html", {"form": form}, status=422)


def _notify(message):
    """Email the enquiry. It is already stored, so a mail failure loses nothing."""
    if not settings.CONTACT_RECIPIENT_EMAIL:
        return
    try:
        EmailMessage(
            subject=f"StockFlow enquiry: {message.subject}",
            body=f"From: {message.name} <{message.email}>\n\n{message.message}",
            to=[settings.CONTACT_RECIPIENT_EMAIL],
            reply_to=[message.email],
        ).send()
    except (SMTPException, OSError):
        logger.exception("Could not email contact message %s", message.pk)
