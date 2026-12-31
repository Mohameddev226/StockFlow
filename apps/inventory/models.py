from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import (
    Case,
    Count,
    DecimalField,
    F,
    IntegerField,
    OuterRef,
    Q,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Coalesce, Lower
from django.urls import reverse
from django.utils import timezone

from apps.core.numbers import Numbered

MONEY = DecimalField(max_digits=20, decimal_places=4)


def unique_name(model):
    return models.UniqueConstraint(
        Lower("name"),
        name=f"{model}_name_unique",
        violation_error_message="That name is already in use.",
    )


class Category(models.Model):
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "categories"
        constraints = [unique_name("category")]

    def __str__(self):
        return self.name


class Unit(models.Model):
    name = models.CharField(max_length=40, help_text="For example Piece or Box.")
    abbreviation = models.CharField(
        max_length=10, help_text="Shown after quantities, for example pcs or box."
    )

    class Meta:
        ordering = ["name"]
        constraints = [unique_name("unit")]

    def __str__(self):
        return self.name


class Warehouse(models.Model):
    name = models.CharField(max_length=80)
    address = models.CharField(max_length=250, blank=True)
    is_active = models.BooleanField(
        "open",
        default=True,
        help_text="A closed warehouse can't receive, sell or transfer stock.",
    )

    class Meta:
        ordering = ["name"]
        constraints = [unique_name("warehouse")]

    def __str__(self):
        return self.name

    @classmethod
    def default(cls):
        """The warehouse to preselect: the oldest one that is open."""
        return cls.objects.filter(is_active=True).order_by("pk").first()


class StockStatus(models.TextChoices):
    IN = "in", "In stock"
    LOW = "low", "Low stock"
    OUT = "out", "Out of stock"

    @property
    def colour(self):
        return {"in": "green", "low": "amber", "out": "red"}[self.value]


class ProductQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_active=True)

    def with_stock(self, warehouse=None):
        """Add ``stock`` and ``stock_status``. Every page uses this definition."""
        levels = StockLevel.objects.filter(product=OuterRef("pk"))
        if warehouse:
            levels = levels.filter(warehouse=warehouse)
        total = levels.order_by().values("product").annotate(n=Sum("quantity"))
        return self.annotate(
            stock=Coalesce(
                Subquery(total.values("n"), output_field=IntegerField()), Value(0)
            )
        ).annotate(
            stock_status=Case(
                When(stock__lte=0, then=Value(StockStatus.OUT.value)),
                When(stock__lte=F("reorder_level"), then=Value(StockStatus.LOW.value)),
                default=Value(StockStatus.IN.value),
            )
        )

    def with_value(self):
        """Add ``stock_value``: what the stock cost to buy. Needs with_stock()."""
        return self.annotate(
            stock_value=models.ExpressionWrapper(
                F("stock") * F("cost"), output_field=MONEY
            )
        )

    def stock_counts(self, warehouse=None):
        """Products per stock status, plus ``total``, ``units`` and ``value``."""
        return (
            self.with_stock(warehouse)
            .with_value()
            .aggregate(
                total=Count("pk"),
                units=Coalesce(Sum("stock"), 0),
                value=Coalesce(Sum("stock_value"), Value(0), output_field=MONEY),
                **{
                    status.value: Count("pk", filter=Q(stock_status=status.value))
                    for status in StockStatus
                },
            )
        )

    def search(self, text):
        return self.filter(
            Q(name__icontains=text)
            | Q(sku__icontains=text)
            | Q(barcode=text)
            | Q(category__name__icontains=text)
        )


class Product(models.Model):
    name = models.CharField(max_length=150)
    sku = models.CharField(
        "SKU",
        max_length=40,
        unique=True,
        help_text="Your own code for this product, for example LAP-001.",
        error_messages={"unique": "Another product already uses this SKU."},
    )
    barcode = models.CharField(
        max_length=64,
        blank=True,
        help_text="The number under the barcode. Leave empty if there is none.",
    )
    category = models.ForeignKey(
        Category, null=True, blank=True, on_delete=models.PROTECT, related_name="products"
    )
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="products")
    price = models.DecimalField(
        "selling price",
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    # The average paid for the units now in stock. stock.py keeps it up to date.
    # Four decimals, so that averages don't drift through rounding.
    cost = models.DecimalField(
        "cost price",
        max_digits=14,
        decimal_places=4,
        default=0,
        validators=[MinValueValidator(0)],
        help_text="What one unit costs you. Receiving a purchase updates the average.",
    )
    reorder_level = models.PositiveIntegerField(
        "low stock level",
        default=10,
        help_text="The product is marked low when stock reaches this number.",
    )
    is_active = models.BooleanField(
        "active",
        default=True,
        help_text="Inactive products keep their history but can't be bought or sold.",
    )
    created_at = models.DateTimeField(default=timezone.now, editable=False)

    objects = ProductQuerySet.as_manager()

    class Meta:
        ordering = ["name", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(price__gte=0) & Q(cost__gte=0),
                name="product_price_not_negative",
            ),
            models.UniqueConstraint(
                fields=["barcode"],
                condition=~Q(barcode=""),
                name="product_barcode_unique",
                violation_error_message="Another product already uses this barcode.",
            ),
        ]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("product_detail", args=[self.pk])

    @property
    def stock_status_label(self):
        return StockStatus(self.stock_status).label


class StockLevel(models.Model):
    """How many units of a product are in one warehouse right now.

    Only stock.post() changes this. The database itself refuses a quantity
    below zero, whatever the code does.
    """

    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="levels")
    warehouse = models.ForeignKey(
        Warehouse, on_delete=models.PROTECT, related_name="levels"
    )
    quantity = models.IntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["product", "warehouse"], name="stock_level_unique"
            ),
            models.CheckConstraint(
                condition=Q(quantity__gte=0), name="stock_level_not_negative"
            ),
        ]

    def __str__(self):
        return f"{self.product} in {self.warehouse}: {self.quantity}"


class StockMovement(models.Model):
    """One change in stock. Written once by stock.post(), never edited."""

    class Kind(models.TextChoices):
        OPENING = "opening", "Opening stock"
        PURCHASE = "purchase", "Purchase"
        SALE = "sale", "Sale"
        SALE_RETURN = "sale_return", "Customer return"
        PURCHASE_RETURN = "purchase_return", "Supplier return"
        TRANSFER = "transfer", "Transfer"
        ADJUSTMENT = "adjustment", "Adjustment"

    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, related_name="movements"
    )
    warehouse = models.ForeignKey(
        Warehouse, on_delete=models.PROTECT, related_name="movements"
    )
    kind = models.CharField(max_length=20, choices=Kind.choices)
    # Above zero adds to stock, below zero takes from it.
    quantity = models.IntegerField()
    # Units in this warehouse right after the movement.
    balance = models.IntegerField()
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4)
    # Number of the document behind it, such as SAL-00012.
    reference = models.CharField(max_length=20, blank=True, db_index=True)
    note = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="stock_movements",
        editable=False,
    )
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(kind__in=["sale", "purchase_return"], quantity__lt=0)
                    | Q(kind__in=["opening", "purchase", "sale_return"], quantity__gt=0)
                    | (Q(kind__in=["transfer", "adjustment"]) & ~Q(quantity=0))
                ),
                name="movement_quantity_matches_kind",
            ),
            models.CheckConstraint(
                condition=Q(balance__gte=0) & Q(unit_cost__gte=0),
                name="movement_values_not_negative",
            ),
        ]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.product} ({self.quantity:+})"


class Transfer(Numbered, models.Model):
    """Stock moved from one warehouse to another."""

    prefix = "TRF"

    source = models.ForeignKey(
        Warehouse, on_delete=models.PROTECT, related_name="transfers_out"
    )
    destination = models.ForeignKey(
        Warehouse, on_delete=models.PROTECT, related_name="transfers_in"
    )
    note = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(source=F("destination")), name="transfer_between_two"
            )
        ]

    def __str__(self):
        return self.number

    def get_absolute_url(self):
        return reverse("transfer_detail", args=[self.pk])


class TransferLine(models.Model):
    transfer = models.ForeignKey(Transfer, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0), name="transfer_line_quantity_positive"
            )
        ]

    def __str__(self):
        return f"{self.quantity} x {self.product}"
