"""Buying, selling and returning goods.

Each function saves the document and its stock changes together, or neither.
``quantities`` always maps a line's key to a number of units.
"""

from django.db import transaction
from django.utils import timezone

from apps.inventory.models import StockMovement
from apps.inventory.stock import Entry, StockError, post

from .models import (
    Purchase,
    PurchaseLine,
    PurchaseReturn,
    PurchaseReturnLine,
    Sale,
    SaleLine,
    SaleReturn,
    SaleReturnLine,
)

Kind = StockMovement.Kind


class NotAllowed(StockError):
    """The document has changed in the meantime, or the quantity is too high."""


def pick_lines(document, quantities, limit):
    """The locked document's lines to process, with their quantities."""
    chosen = [
        (line, quantities[line.pk])
        for line in document.lines.select_related("product")
        if quantities.get(line.pk)
    ]
    if not chosen:
        raise NotAllowed("Enter a quantity for at least one product.")
    for line, quantity in chosen:
        allowed = getattr(line, limit)
        if not 0 < quantity <= allowed:
            raise NotAllowed(f"{line.product}: the most you can enter is {allowed:,}.")
    return chosen


@transaction.atomic
def create_sale(sale, lines, *, user, paid=True):
    """Save a new sale and take its goods out of stock."""
    sale.created_by = user
    sale.paid_at = timezone.now() if paid else None
    sale.save()
    movements = post(
        kind=Kind.SALE,
        entries=[
            Entry(line["product"], sale.warehouse, -line["quantity"]) for line in lines
        ],
        user=user,
        reference=sale.number,
    )
    SaleLine.objects.bulk_create(
        SaleLine(sale=sale, unit_cost=movement.unit_cost, **line)
        for line, movement in zip(lines, movements, strict=True)
    )
    return sale


@transaction.atomic
def mark_paid(sale, *, method):
    sale = Sale.objects.select_for_update().get(pk=sale.pk)
    if sale.paid_at:
        raise NotAllowed(f"{sale} is already paid.")
    sale.payment_method = method
    sale.paid_at = timezone.now()
    sale.save(update_fields=["payment_method", "paid_at"])
    return sale


@transaction.atomic
def return_sale(sale, quantities, *, user, reason):
    """Take goods back from a customer, into the warehouse they left."""
    sale = Sale.objects.select_for_update().get(pk=sale.pk)
    chosen = pick_lines(sale, quantities, "returnable")
    document = SaleReturn.objects.create(sale=sale, reason=reason, created_by=user)
    for line, quantity in chosen:
        line.returned += quantity
        line.save(update_fields=["returned"])
        SaleReturnLine.objects.create(document=document, line=line, quantity=quantity)
    post(
        kind=Kind.SALE_RETURN,
        entries=[
            # Zero means the cost wasn't known yet when the sale was made.
            Entry(line.product, sale.warehouse, quantity, line.unit_cost or None)
            for line, quantity in chosen
        ],
        user=user,
        reference=document.number,
        note=reason,
    )
    return document


@transaction.atomic
def create_purchase(purchase, lines, *, user, receive=False):
    """Save a new order. With ``receive``, its goods go straight into stock."""
    purchase.created_by = user
    purchase.save()
    PurchaseLine.objects.bulk_create(
        PurchaseLine(purchase=purchase, **line) for line in lines
    )
    if receive:
        everything = {line.pk: line.quantity for line in purchase.lines.all()}
        purchase = receive_purchase(purchase, everything, user=user)
    return purchase


@transaction.atomic
def receive_purchase(purchase, quantities, *, user):
    """Put goods that arrived into the order's warehouse."""
    purchase = Purchase.objects.select_for_update().get(pk=purchase.pk)
    if not purchase.is_awaiting:
        raise NotAllowed(f"{purchase} is {purchase.get_status_display().lower()}.")
    chosen = pick_lines(purchase, quantities, "outstanding")
    for line, quantity in chosen:
        line.received += quantity
        line.save(update_fields=["received"])
    post(
        kind=Kind.PURCHASE,
        entries=[
            Entry(line.product, purchase.warehouse, quantity, line.unit_cost)
            for line, quantity in chosen
        ],
        user=user,
        reference=purchase.number,
    )
    waiting = any(line.outstanding for line in purchase.lines.all())
    purchase.status = (
        Purchase.Status.PARTIAL if waiting else Purchase.Status.RECEIVED
    )
    purchase.save(update_fields=["status"])
    return purchase


@transaction.atomic
def close_purchase(purchase):
    """Stop waiting for goods. What was received stays in stock."""
    purchase = Purchase.objects.select_for_update().get(pk=purchase.pk)
    if not purchase.is_awaiting:
        raise NotAllowed(f"{purchase} is {purchase.get_status_display().lower()}.")
    purchase.status = (
        Purchase.Status.CLOSED
        if purchase.status == Purchase.Status.PARTIAL
        else Purchase.Status.CANCELLED
    )
    purchase.save(update_fields=["status"])
    return purchase


@transaction.atomic
def return_purchase(purchase, quantities, *, user, reason):
    """Send goods back to the supplier, out of the order's warehouse."""
    purchase = Purchase.objects.select_for_update().get(pk=purchase.pk)
    chosen = pick_lines(purchase, quantities, "returnable")
    document = PurchaseReturn.objects.create(
        purchase=purchase, reason=reason, created_by=user
    )
    for line, quantity in chosen:
        line.returned += quantity
        line.save(update_fields=["returned"])
        PurchaseReturnLine.objects.create(
            document=document, line=line, quantity=quantity
        )
    post(
        kind=Kind.PURCHASE_RETURN,
        entries=[
            Entry(line.product, purchase.warehouse, -quantity)
            for line, quantity in chosen
        ],
        user=user,
        reference=document.number,
        note=reason,
    )
    return document
