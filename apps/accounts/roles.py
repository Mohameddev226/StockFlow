"""Roles and what they may do.

The limits below only count when ROLE_LIMITS is on. Without it, every account can
use the whole system, and only administrators manage the accounts themselves.

Each role maps to a Django group of the same name. Groups are kept in step with
this file by signals.py, so change permissions here and run ``migrate``.

Check permissions in views, never only in templates::

    class ProductCreateView(PermissionRequiredMixin, CreateView):
        permission_required = "accounts.manage_products"
"""

from django.conf import settings
from django.db import models


class Role(models.TextChoices):
    ADMINISTRATOR = "administrator", "Administrator"
    MANAGER = "manager", "Inventory Manager"
    STAFF = "staff", "Staff / Salesperson"


PERMISSIONS = {
    "manage_employees": "Manage employees",
    "manage_system_settings": "Manage system settings",
    "manage_products": "Manage products",
    "manage_warehouses": "Manage warehouses",
    "process_purchases": "Process purchases",
    "monitor_inventory": "Monitor inventory",
    "view_reports": "View reports",
    "record_sales": "Record sales",
    "view_products": "View product information",
    "check_stock": "Check available stock",
    "transfer_stock": "Transfer stock between warehouses",
    "adjust_stock": "Adjust stock",
    "manage_suppliers": "Manage suppliers",
    "manage_customers": "Manage customers",
    "process_sale_returns": "Process customer returns",
    "view_audit_logs": "View audit logs",
    "manage_expenses": "Manage expenses and view net profit",
}

ROLE_PERMISSIONS = {
    Role.ADMINISTRATOR: list(PERMISSIONS),
    Role.MANAGER: [
        "manage_products",
        "manage_warehouses",
        "process_purchases",
        "monitor_inventory",
        "view_reports",
        "view_products",
        "check_stock",
        "transfer_stock",
        "adjust_stock",
        "manage_suppliers",
    ],
    Role.STAFF: [
        "record_sales",
        "view_products",
        "check_stock",
        "manage_customers",
    ],
}


def permissions_for(role):
    if settings.ROLE_LIMITS or role == Role.ADMINISTRATOR:
        return ROLE_PERMISSIONS[role]
    # Whoever manages accounts could make themselves an administrator.
    return [codename for codename in PERMISSIONS if codename != "manage_employees"]
