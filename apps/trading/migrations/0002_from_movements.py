"""Give every sale and purchase recorded so far a document of its own.

Until now these were single stock movements. Their dates, prices, quantities and
the person who recorded them are carried over.
"""

from django.db import migrations


def create_documents(apps, schema_editor):
    StockMovement = apps.get_model("inventory", "StockMovement")
    Sale = apps.get_model("trading", "Sale")
    SaleLine = apps.get_model("trading", "SaleLine")
    Purchase = apps.get_model("trading", "Purchase")
    PurchaseLine = apps.get_model("trading", "PurchaseLine")

    movements = StockMovement.objects.filter(kind__in=["sale", "purchase"], reference="")
    for movement in movements.order_by("created_at", "pk").iterator():
        common = {
            "warehouse_id": movement.warehouse_id,
            "note": movement.note,
            "created_by_id": movement.created_by_id,
            "created_at": movement.created_at,
        }
        if movement.kind == "sale":
            document = Sale.objects.create(paid_at=movement.created_at, **common)
            SaleLine.objects.create(
                sale=document,
                product_id=movement.product_id,
                quantity=-movement.quantity,
                unit_price=movement.unit_price,
                unit_cost=movement.unit_cost,
            )
            movement.reference = f"SAL-{document.pk:05}"
        else:
            document = Purchase.objects.create(status="received", **common)
            PurchaseLine.objects.create(
                purchase=document,
                product_id=movement.product_id,
                quantity=movement.quantity,
                received=movement.quantity,
                unit_cost=movement.unit_price or 0,
            )
            movement.reference = f"PUR-{document.pk:05}"
        movement.save(update_fields=["reference"])


class Migration(migrations.Migration):
    dependencies = [("trading", "0001_initial")]
    operations = [migrations.RunPython(create_documents, migrations.RunPython.noop)]
