from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Count, DecimalField, F, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.urls import reverse
from django.utils import timezone

from apps.core.numbers import Numbered
from apps.inventory.models import Product, Warehouse

MONEY = DecimalField(max_digits=20, decimal_places=4)


def total(expression, **options):
    return Coalesce(
        Sum(expression, output_field=MONEY, **options), Value(0), output_field=MONEY
    )


class Contact(models.Model):
    name = models.CharField(max_length=150)
    phone = models.CharField("phone number", max_length=40, blank=True)
    email = models.EmailField("email address", blank=True)
    address = models.CharField(max_length=250, blank=True)
    note = models.CharField(max_length=250, blank=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    class Meta:
        abstract = True
        ordering = ["name", "pk"]

    def __str__(self):
        return self.name


class Supplier(Contact):
    contact_person = models.CharField(max_length=150, blank=True)


class Customer(Contact):
    pass


class Document(Numbered, models.Model):
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        abstract = True
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return self.number


# Purchases


class PurchaseQuerySet(models.QuerySet):
    def with_totals(self):
        """``ordered``: the whole order. ``value``: received and kept."""
        return self.annotate(
            ordered=total(F("lines__quantity") * F("lines__unit_cost")),
            value=total(
                (F("lines__received") - F("lines__returned")) * F("lines__unit_cost")
            ),
        ).order_by("-created_at", "-pk")

    def awaiting(self):
        return self.filter(status__in=Purchase.AWAITING)


class Purchase(Document):
    class Status(models.TextChoices):
        ORDERED = "ordered", "Ordered"
        PARTIAL = "partial", "Partly received"
        RECEIVED = "received", "Received"
        CLOSED = "closed", "Closed early"
        CANCELLED = "cancelled", "Cancelled"

        @property
        def colour(self):
            return {"received": "green", "ordered": "amber", "partial": "amber"}.get(
                self.value, "grey"
            )

    AWAITING = [Status.ORDERED, Status.PARTIAL]
    prefix = "PUR"

    # Only purchases from before suppliers existed have none.
    supplier = models.ForeignKey(
        Supplier, null=True, on_delete=models.PROTECT, related_name="purchases"
    )
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.ORDERED, db_index=True
    )
    reference = models.CharField(
        "supplier's reference",
        max_length=60,
        blank=True,
        help_text="For example the supplier's invoice number.",
    )
    note = models.CharField(max_length=200, blank=True)

    objects = PurchaseQuerySet.as_manager()

    def get_absolute_url(self):
        return reverse("purchase_detail", args=[self.pk])

    @property
    def supplier_name(self):
        return self.supplier.name if self.supplier else "Not recorded"

    @property
    def status_colour(self):
        return self.Status(self.status).colour

    @property
    def is_awaiting(self):
        return self.status in self.AWAITING


class PurchaseLine(models.Model):
    # What was received and kept.
    VALUE = total((F("received") - F("returned")) * F("unit_cost"))

    purchase = models.ForeignKey(Purchase, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="purchase_lines"
    )
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    unit_cost = models.DecimalField(
        max_digits=12, decimal_places=2, validators=[MinValueValidator(0)]
    )
    received = models.PositiveIntegerField(default=0)
    returned = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0)
                & Q(unit_cost__gte=0)
                & Q(received__lte=F("quantity"))
                & Q(returned__lte=F("received")),
                name="purchase_line_quantities",
            )
        ]

    def __str__(self):
        return f"{self.quantity} x {self.product}"

    @property
    def total(self):
        return self.quantity * self.unit_cost

    @property
    def outstanding(self):
        return self.quantity - self.received

    @property
    def returnable(self):
        return self.received - self.returned


# Sales

SOLD = F("lines__quantity") - F("lines__returned")


class SaleQuerySet(models.QuerySet):
    def with_totals(self):
        """``billed``: the invoice. ``revenue``: what remains after returns."""
        return self.annotate(
            items=Count("lines"),
            billed=total(F("lines__quantity") * F("lines__unit_price")),
            revenue=total(SOLD * F("lines__unit_price")),
            cost=total(SOLD * F("lines__unit_cost")),
        ).order_by("-created_at", "-pk")

    def visible_to(self, user):
        """Without access to reports, people only see the sales they recorded."""
        if user.has_perm("accounts.view_reports"):
            return self
        return self.filter(created_by=user)


class Sale(Document):
    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        MOBILE = "mobile", "Mobile money"
        CARD = "card", "Card"
        BANK = "bank", "Bank transfer"

    prefix = "SAL"

    customer = models.ForeignKey(
        Customer,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="sales",
    )
    warehouse = models.ForeignKey(Warehouse, on_delete=models.PROTECT, related_name="+")
    payment_method = models.CharField(
        max_length=20, choices=Method.choices, default=Method.CASH
    )
    # Empty while the customer still has to pay.
    paid_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)

    objects = SaleQuerySet.as_manager()

    def get_absolute_url(self):
        return reverse("sale_detail", args=[self.pk])

    @property
    def customer_name(self):
        return self.customer.name if self.customer else "Walk-in customer"

    @property
    def payment_status(self):
        return "Paid" if self.paid_at else "Not paid"

    @property
    def payment_colour(self):
        return "green" if self.paid_at else "amber"


class SaleLineQuerySet(models.QuerySet):
    def visible_to(self, user):
        return self.filter(sale__in=Sale.objects.visible_to(user))

    def in_period(self, start, end):
        return self.filter(sale__created_at__gte=start, sale__created_at__lte=end)


class SaleLine(models.Model):
    # What was kept after returns. Returned goods count for neither sales nor
    # cost, on the day of the original sale.
    REVENUE = total((F("quantity") - F("returned")) * F("unit_price"))
    COST = total((F("quantity") - F("returned")) * F("unit_cost"))

    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="sale_lines"
    )
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    unit_price = models.DecimalField(
        max_digits=12, decimal_places=2, validators=[MinValueValidator(0)]
    )
    # The product's average cost at the moment of sale. Later price changes
    # leave the profit on this sale as it was.
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4)
    returned = models.PositiveIntegerField(default=0)

    objects = SaleLineQuerySet.as_manager()

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0)
                & Q(unit_price__gte=0)
                & Q(unit_cost__gte=0)
                & Q(returned__lte=F("quantity")),
                name="sale_line_quantities",
            )
        ]

    def __str__(self):
        return f"{self.quantity} x {self.product}"

    @property
    def total(self):
        return self.quantity * self.unit_price

    @property
    def returnable(self):
        return self.quantity - self.returned


# Returns


class Return(Document):
    reason = models.CharField(max_length=200)

    class Meta(Document.Meta):
        abstract = True


class SaleReturn(Return):
    """Goods a customer brought back."""

    prefix = "SRT"
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name="returns")

    def get_absolute_url(self):
        return self.sale.get_absolute_url()


class SaleReturnLine(models.Model):
    document = models.ForeignKey(
        SaleReturn, on_delete=models.CASCADE, related_name="lines"
    )
    line = models.ForeignKey(SaleLine, on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return f"{self.quantity} x {self.line.product}"


class PurchaseReturn(Return):
    """Goods sent back to a supplier."""

    prefix = "PRT"
    purchase = models.ForeignKey(
        Purchase, on_delete=models.PROTECT, related_name="returns"
    )

    def get_absolute_url(self):
        return self.purchase.get_absolute_url()


class PurchaseReturnLine(models.Model):
    document = models.ForeignKey(
        PurchaseReturn, on_delete=models.CASCADE, related_name="lines"
    )
    line = models.ForeignKey(PurchaseLine, on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return f"{self.quantity} x {self.line.product}"
