from asgiref.local import Local
from django.conf import settings
from django.core.signals import request_started
from django.db import models

_current = Local()


class Company(models.Model):
    """Details for invoices and receipts. There is only ever one row."""

    name = models.CharField("company name", max_length=120, default="StockFlow")
    address = models.CharField(max_length=250, blank=True)
    phone = models.CharField("phone number", max_length=40, blank=True)
    email = models.EmailField("email address", blank=True)
    currency_symbol = models.CharField(
        max_length=5, help_text="Shown in front of every amount."
    )
    invoice_note = models.CharField(
        max_length=300,
        blank=True,
        help_text="Printed at the bottom of invoices and receipts.",
    )

    class Meta:
        verbose_name = "settings"
        verbose_name_plural = "settings"
        constraints = [
            models.CheckConstraint(condition=models.Q(pk=1), name="company_single_row")
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)
        forget_company()

    @classmethod
    def current(cls):
        """The saved details, read from the database once per request."""
        if not hasattr(_current, "company"):
            _current.company = cls.objects.first() or cls(
                currency_symbol=settings.CURRENCY_SYMBOL
            )
        return _current.company


def forget_company(**kwargs):
    if hasattr(_current, "company"):
        del _current.company


request_started.connect(forget_company, dispatch_uid="forget_company")
