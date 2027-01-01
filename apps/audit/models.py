from allauth.account.adapter import get_adapter
from django import forms
from django.conf import settings
from django.db import models
from django.utils import timezone

FAILED_SIGN_IN = "failed to sign in"


class AuditLog(models.Model):
    """Who did what, and when. Entries are written once and never changed."""

    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    # Kept as text too, so the entry still makes sense if the account is deleted.
    user_name = models.CharField(max_length=254)
    action = models.CharField(max_length=40, db_index=True)
    subject = models.CharField(max_length=254, blank=True)
    details = models.TextField(blank=True)
    ip_address = models.GenericIPAddressField(null=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return f"{self.user_name} {self.action} {self.subject}".strip()

    def save(self, *args, **kwargs):
        if self.pk:
            raise TypeError("Audit entries can't be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise TypeError("Audit entries can't be deleted.")


def record(request, action, subject="", details="", user=None):
    """Add an entry for something the signed-in user just did."""
    user = user or (request.user if request.user.is_authenticated else None)
    if isinstance(subject, models.Model):
        subject = f"{subject._meta.verbose_name.capitalize()} {subject}"
    return AuditLog.objects.create(
        user=user,
        user_name=str(user or "Visitor")[:254],
        action=action,
        subject=str(subject)[:254],
        details=details,
        ip_address=get_adapter(request).get_client_ip(request),
    )


def describe_changes(form):
    """The edited fields of a form as "Price: 850 to 800; Name: ..."."""
    changes = []
    for name in form.changed_data:
        field = form.fields[name]
        old = form.initial.get(name, field.initial)
        if isinstance(field, forms.ModelChoiceField):
            old = field.queryset.model.objects.filter(pk=old).first() if old else None
        new = form.cleaned_data.get(name)
        if isinstance(field, forms.TypedChoiceField):
            labels = dict(field.choices)
            old, new = labels.get(old, old), labels.get(new, new)
        if str(old or "") != str(new or ""):
            changes.append(f"{field.label or name}: {old or 'empty'} to {new or 'empty'}")
    return "; ".join(changes)
