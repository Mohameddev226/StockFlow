from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.formats import date_format

from apps.public.templatetags.ui import money
from apps.trading.models import total


class ExpenseQuerySet(models.QuerySet):
    def in_period(self, first, last):
        return self.filter(date__gte=first, date__lte=last)

    def total(self):
        return self.aggregate(total=total("amount"))["total"]


class Expense(models.Model):
    """What it costs to run the business. Goods for sale are purchases instead."""

    class Category(models.TextChoices):
        RENT = "rent", "Rent"
        SALARIES = "salaries", "Salaries"
        ELECTRICITY = "electricity", "Electricity"
        WATER = "water", "Water"
        INTERNET = "internet", "Internet and phone"
        TRANSPORT = "transport", "Transport"
        REPAIRS = "repairs", "Repairs"
        MARKETING = "marketing", "Marketing"
        TAXES = "taxes", "Taxes and fees"
        OTHER = "other", "Other"

    date = models.DateField(default=timezone.localdate, db_index=True)
    category = models.CharField(max_length=20, choices=Category.choices, db_index=True)
    amount = models.DecimalField(
        max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )
    description = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    objects = ExpenseQuerySet.as_manager()

    class Meta:
        ordering = ["-date", "-pk"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="expense_amount")
        ]

    def __str__(self):
        day = date_format(self.date, "M j, Y")
        return f"{self.get_category_display()}, {money(self.amount)} ({day})"
