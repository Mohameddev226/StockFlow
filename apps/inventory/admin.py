"""A read-only view of the records. Changes go through the site, which keeps
stock levels, costs and the audit log in step."""

from django.contrib import admin

from .models import Product, StockMovement


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Product)
class ProductAdmin(ReadOnlyAdmin):
    list_display = ["name", "sku", "category", "price", "cost", "reorder_level"]
    list_filter = ["category"]
    search_fields = ["name", "sku", "barcode"]


@admin.register(StockMovement)
class StockMovementAdmin(ReadOnlyAdmin):
    list_display = ["created_at", "kind", "product", "warehouse", "quantity", "created_by"]
    list_filter = ["kind", "warehouse", "created_at"]
    list_select_related = ["product", "warehouse", "created_by"]
    search_fields = ["product__name", "product__sku", "reference", "note"]
