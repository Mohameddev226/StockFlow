"""The only code that changes stock.

Purchases, sales, returns, transfers and adjustments all call post(). It writes
the movement, updates the warehouse level and the average cost together, or
does nothing at all.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Sum

from .models import (
    Product,
    StockLevel,
    StockMovement,
    Transfer,
    TransferLine,
    Warehouse,
)

Kind = StockMovement.Kind
FOUR_PLACES = Decimal("0.0001")


@dataclass
class Entry:
    product: Product
    warehouse: Warehouse
    quantity: int  # above zero comes in, below zero goes out
    unit_cost: Decimal | None = None  # None: the product's current average


class StockError(Exception):
    """A change that isn't possible. The message is written for the user."""


class NotEnoughStock(StockError):
    def __init__(self, product, warehouse, available):
        self.product = product
        self.warehouse = warehouse
        self.available = available
        super().__init__(f"Only {available:,} of {product} in {warehouse}.")


def average_cost(stock, cost, quantity, unit_cost):
    """The new average after ``quantity`` units arrive at ``unit_cost`` each."""
    if stock <= 0 or not cost:
        # Zero means the cost was never filled in. Averaging with it would make
        # the stock look cheaper, and the profit higher, than it is.
        return unit_cost
    total = stock * cost + quantity * unit_cost
    return (total / (stock + quantity)).quantize(FOUR_PLACES, ROUND_HALF_UP)


@transaction.atomic
def post(*, kind, entries, user, reference="", note=""):
    """Apply stock changes. Returns one movement per entry, in the same order."""
    # Locking the products makes simultaneous changes wait for each other, so
    # the last item can't be sold twice. The fixed order prevents deadlocks.
    products = {
        product.pk: product
        for product in Product.objects.select_for_update()
        .filter(pk__in={entry.product.pk for entry in entries})
        .order_by("pk")
    }
    movements = []
    for entry in entries:
        product = products[entry.product.pk]
        if not entry.warehouse.is_active:
            raise StockError(f"{entry.warehouse} is closed.")
        level, _ = StockLevel.objects.get_or_create(
            product=product, warehouse=entry.warehouse
        )
        if level.quantity + entry.quantity < 0:
            raise NotEnoughStock(product, entry.warehouse, level.quantity)

        if entry.quantity > 0 and entry.unit_cost is not None:
            stock = product.levels.aggregate(total=Sum("quantity"))["total"]
            product.cost = average_cost(
                stock, product.cost, entry.quantity, entry.unit_cost
            )
            product.save(update_fields=["cost"])

        level.quantity += entry.quantity
        level.save(update_fields=["quantity"])
        movements.append(
            StockMovement.objects.create(
                product=product,
                warehouse=entry.warehouse,
                kind=kind,
                quantity=entry.quantity,
                balance=level.quantity,
                unit_cost=product.cost if entry.unit_cost is None else entry.unit_cost,
                reference=reference,
                note=note,
                created_by=user,
            )
        )
    return movements


@transaction.atomic
def transfer(*, source, destination, lines, user, note=""):
    """Move stock between warehouses. ``lines`` are dicts of product, quantity."""
    document = Transfer.objects.create(
        source=source, destination=destination, note=note, created_by=user
    )
    TransferLine.objects.bulk_create(
        TransferLine(transfer=document, **line) for line in lines
    )
    entries = []
    for line in lines:
        entries.append(Entry(line["product"], source, -line["quantity"]))
        entries.append(Entry(line["product"], destination, line["quantity"]))
    post(kind=Kind.TRANSFER, entries=entries, user=user, reference=document.number)
    return document
