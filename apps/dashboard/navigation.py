"""The sidebar. Each person only gets the items their permissions allow.

This is for convenience. The pages check the same permissions themselves.
"""

from dataclasses import dataclass

from django.urls import reverse

from .icons import ICONS


@dataclass(frozen=True)
class Group:
    key: str
    label: str
    open: bool = True


@dataclass(frozen=True)
class Item:
    label: str
    url_name: str
    icon: str
    # Any one of these permissions is enough. None means everyone.
    permissions: tuple[str, ...] = ()
    # Pages whose URL name starts with one of these belong to this item.
    pages: tuple[str, ...] = ()
    # The part of the menu it is under. The dashboard stands on its own.
    group: Group | None = None


STOCK = Group("stock", "Stock")
TRADE = Group("trade", "Buy and sell")
MANAGE = Group("manage", "Manage", open=False)

ITEMS = [
    Item("Dashboard", "dashboard", "dashboard", (), ("dashboard",)),
    Item("Products", "products", "product", ("view_products",), ("product",), STOCK),
    Item(
        "Categories", "category_list", "category", ("manage_products",), ("category",), STOCK
    ),
    Item("Units", "unit_list", "unit", ("manage_products",), ("unit",), STOCK),
    Item(
        "Inventory Management",
        "stock_list",
        "stock",
        ("monitor_inventory",),
        ("stock", "transfer", "adjustment"),
        STOCK,
    ),
    Item(
        "Warehouses",
        "warehouse_list",
        "warehouse",
        ("manage_warehouses",),
        ("warehouse",),
        STOCK,
    ),
    Item(
        "Suppliers", "supplier_list", "supplier", ("manage_suppliers",), ("supplier",), TRADE
    ),
    Item("Purchases", "purchase_list", "in", ("process_purchases",), ("purchase",), TRADE),
    Item(
        "Customers", "customer_list", "customer", ("manage_customers",), ("customer",), TRADE
    ),
    Item("Sales", "sale_list", "out", ("record_sales",), ("sale",), TRADE),
    Item(
        "Returns",
        "returns",
        "return",
        ("process_sale_returns", "process_purchases"),
        ("return",),
        TRADE,
    ),
    Item("Expenses", "expense_list", "expense", ("manage_expenses",), ("expense",), TRADE),
    Item(
        "Reports & Analytics",
        "report_index",
        "report",
        ("view_reports",),
        ("report",),
        MANAGE,
    ),
    Item("User Management", "user_access", "users", ("manage_employees",), ("user",), MANAGE),
    Item("Audit Logs", "audit_list", "audit", ("view_audit_logs",), ("audit",), MANAGE),
    Item(
        "Settings",
        "settings",
        "settings",
        ("manage_system_settings",),
        ("settings",),
        MANAGE,
    ),
]


def allowed(user, permissions):
    return not permissions or any(user.has_perm(f"accounts.{p}") for p in permissions)


def navigation(request):
    """Context processor."""
    if not getattr(request, "user", None) or not request.user.is_authenticated:
        return {}
    page = (request.resolver_match and request.resolver_match.url_name) or ""
    return {
        "navigation": [
            {
                "label": item.label,
                "url": reverse(item.url_name),
                "icon": ICONS[item.icon],
                "group": item.group,
                "current": page.startswith(item.pages),
            }
            for item in ITEMS
            if allowed(request.user, item.permissions)
        ]
    }
