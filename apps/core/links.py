from django.urls import reverse


# prefix: (page, permission). Returns have no page of their own, so they open
# as a search on the returns list.
PAGES = {
    "SAL": ("sale_detail", "accounts.record_sales"),
    "PUR": ("purchase_detail", "accounts.process_purchases"),
    "TRF": ("transfer_detail", "accounts.monitor_inventory"),
    "SRT": ("return_list", "accounts.process_sale_returns"),
    "PRT": ("return_supplier_list", "accounts.process_purchases"),
}


def reference_url(reference, user):
    """The page behind "SAL-00012", or nothing if this user may not open it."""
    prefix, _, digits = reference.partition("-")
    if prefix not in PAGES or not digits.isdigit():
        return ""
    page, permission = PAGES[prefix]
    if not user.has_perm(permission):
        return ""
    if page.endswith("_list"):
        return f"{reverse(page)}?q={reference}"
    return reverse(page, args=[int(digits)])
