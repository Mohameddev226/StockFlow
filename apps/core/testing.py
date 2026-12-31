"""Records and form data that several test modules need."""

from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from django.utils import timezone
from openpyxl import load_workbook

from apps.inventory.models import Product, StockLevel, Unit, Warehouse
from apps.inventory.stock import Entry, Kind, post
from apps.trading import services
from apps.trading.models import Purchase, Sale, Supplier


def main_warehouse():
    # Migrations create it, but tests with real transactions start empty.
    return Warehouse.default() or Warehouse.objects.create(name="Main warehouse")


def make_product(user, name="Laptop Dell", stock=50, *, warehouse=None, **fields):
    fields.setdefault("sku", name.upper().replace(" ", "-")[:40])
    fields.setdefault("price", Decimal("850"))
    fields.setdefault("cost", Decimal("600"))
    if "unit" not in fields:
        fields["unit"], _ = Unit.objects.get_or_create(
            name="Piece", defaults={"abbreviation": "pcs"}
        )
    product = Product.objects.create(name=name, **fields)
    if stock:
        entry = Entry(product, warehouse or main_warehouse(), stock, product.cost)
        post(kind=Kind.OPENING, entries=[entry], user=user)
    return product


def sell(user, *lines, paid=True, days_ago=0, **fields):
    """Record a sale. Each line is (product, quantity, price)."""
    fields.setdefault("warehouse", main_warehouse())
    fields.setdefault("created_at", timezone.now() - timedelta(days=days_ago))
    return services.create_sale(
        Sale(**fields),
        [
            {"product": product, "quantity": quantity, "unit_price": Decimal(price)}
            for product, quantity, price in lines
        ],
        user=user,
        paid=paid,
    )


def order(user, *lines, receive=False, days_ago=0, **fields):
    """Record a purchase. Each line is (product, quantity, cost)."""
    fields.setdefault("warehouse", main_warehouse())
    fields.setdefault("supplier", Supplier.objects.get_or_create(name="Dell")[0])
    fields.setdefault("created_at", timezone.now() - timedelta(days=days_ago))
    return services.create_purchase(
        Purchase(**fields),
        [
            {"product": product, "quantity": quantity, "unit_cost": Decimal(cost)}
            for product, quantity, cost in lines
        ],
        user=user,
        receive=receive,
    )


def stock_of(product, warehouse=None):
    return Product.objects.with_stock(warehouse).get(pk=product.pk).stock


def levels():
    """{(product name, warehouse name): quantity} for everything in stock."""
    return {
        (level.product.name, level.warehouse.name): level.quantity
        for level in StockLevel.objects.select_related("product", "warehouse")
        if level.quantity
    }


def line_data(*lines):
    """Form data for product lines, each a dict of field values."""
    data = {"lines-TOTAL_FORMS": len(lines), "lines-INITIAL_FORMS": 0}
    for number, line in enumerate(lines):
        for name, value in line.items():
            data[f"lines-{number}-{name}"] = getattr(value, "pk", value)
    return data


def read_xlsx(response):
    """The rows of a downloaded Excel file."""
    sheet = load_workbook(BytesIO(response.content)).worksheets[0]
    return [list(row) for row in sheet.iter_rows(values_only=True)]
