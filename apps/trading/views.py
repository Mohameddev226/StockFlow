from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.views.generic import DetailView, FormView, View

from apps.audit.models import record
from apps.core.forms import DateFilterForm, in_period
from apps.core.tables import Actions, Column, Table
from apps.core.views import AddPage, DeletePage, EditPage, ListPage
from apps.inventory.lines import DocumentPage, QuantitiesPage, ReturnForm
from apps.inventory.stock import StockError
from apps.public.templatetags.ui import money

from . import pdf, services
from .forms import (
    CustomerForm,
    PaymentForm,
    PurchaseFilterForm,
    PurchaseForm,
    PurchaseLines,
    ReturnStartForm,
    SaleFilterForm,
    SaleForm,
    SaleLines,
    SupplierForm,
)
from .models import (
    MONEY,
    Customer,
    Purchase,
    PurchaseReturn,
    Sale,
    SaleReturn,
    Supplier,
)


def product_column():
    return Column(
        "Product",
        "product.name",
        link=lambda line: line.product.get_absolute_url(),
        sub="product.sku",
        sub_label="SKU",
    )


# Suppliers and customers


class ContactListPage(ListPage):
    search_fields = ("name", "phone", "email", "address")
    search_help = "Name, phone, email or address"
    export = True

    def contact_columns(self, edit):
        return [
            Column(
                self.model._meta.verbose_name.capitalize(),
                "name",
                link=lambda contact: reverse(edit, args=[contact.pk]),
                sub="address",
                sub_label="Address",
            ),
            Column("Phone", "phone"),
            Column("Email", "email"),
        ]


class SupplierMixin:
    permission_required = "accounts.manage_suppliers"
    model = Supplier
    noun = "supplier"
    list_url = "supplier_list"


class SupplierListPage(SupplierMixin, ContactListPage):
    title = "Suppliers"
    intro = "The companies you buy from."
    empty = "No suppliers yet."

    def get_rows(self):
        return Supplier.objects.annotate(
            count=Count(
                "purchases", filter=~Q(purchases__status=Purchase.Status.CANCELLED)
            )
        ).order_by("name", "pk")

    def get_buttons(self):
        return [("Add supplier", reverse("supplier_add"), "plus")]

    def get_columns(self):
        return [
            *self.contact_columns("supplier_edit"),
            Column("Contact person", "contact_person"),
            Column(
                "Purchases",
                "count",
                "number",
                link=lambda s: f"{reverse('purchase_list')}?supplier={s.pk}",
            ),
            Actions(lambda s: ("Edit", reverse("supplier_edit", args=[s.pk]))),
        ]


class SupplierAddPage(SupplierMixin, AddPage):
    form_class = SupplierForm


class SupplierEditPage(SupplierMixin, EditPage):
    form_class = SupplierForm
    delete_url = "supplier_delete"


class SupplierDeletePage(SupplierMixin, DeletePage):
    pass


class CustomerMixin:
    permission_required = "accounts.manage_customers"
    model = Customer
    noun = "customer"
    list_url = "customer_list"


class CustomerListPage(CustomerMixin, ContactListPage):
    title = "Customers"
    intro = "The people and companies you sell to."
    empty = "No customers yet."

    def get_rows(self):
        # The count opens the sales list, so it covers the same sales.
        user = self.request.user
        own = Q() if user.has_perm("accounts.view_reports") else Q(sales__created_by=user)
        return Customer.objects.annotate(count=Count("sales", filter=own)).order_by(
            "name", "pk"
        )

    def get_buttons(self):
        return [("Add customer", reverse("customer_add"), "plus")]

    def get_columns(self):
        return [
            *self.contact_columns("customer_edit"),
            Column(
                "Sales",
                "count",
                "number",
                link=lambda c: f"{reverse('sale_list')}?customer={c.pk}",
            ),
            Actions(lambda c: ("Edit", reverse("customer_edit", args=[c.pk]))),
        ]


class CustomerAddPage(CustomerMixin, AddPage):
    form_class = CustomerForm


class CustomerEditPage(CustomerMixin, EditPage):
    form_class = CustomerForm
    delete_url = "customer_delete"


class CustomerDeletePage(CustomerMixin, DeletePage):
    pass


# Purchases


class PurchaseListPage(ListPage):
    permission_required = "accounts.process_purchases"
    model = Purchase
    title = "Purchases"
    intro = "Orders to suppliers, and the goods received from them."
    empty = "No purchases yet."
    filter_form = PurchaseFilterForm
    search_fields = ("supplier__name", "reference", "note")
    search_help = "Number, supplier or reference"
    export = True

    def get_rows(self):
        return Purchase.objects.with_totals().select_related("supplier", "warehouse")

    def apply_filters(self, rows, values):
        status = values.get("status")
        if status == PurchaseFilterForm.AWAITING:
            rows = rows.awaiting()
        elif status:
            rows = rows.filter(status=status)
        if supplier := values.get("supplier"):
            rows = rows.filter(supplier=supplier)
        return in_period(rows, values)

    def get_totals(self, rows):
        sums = rows.aggregate(all_ordered=Sum("ordered"), all_received=Sum("value"))
        return {"Order total": sums["all_ordered"], "Received": sums["all_received"]}

    def get_buttons(self):
        return [
            ("Add purchase", reverse("purchase_add"), "plus"),
            (
                "Receive stock",
                f"{reverse('purchase_list')}?status={PurchaseFilterForm.AWAITING}",
                "package-check",
            ),
        ]

    def get_columns(self):
        return [
            Column("Purchase", "number", link=Purchase.get_absolute_url),
            Column("Date", "created_at", "date"),
            Column(
                "Supplier", "supplier_name", sub="reference", sub_label="Supplier reference"
            ),
            Column("Warehouse", "warehouse.name"),
            Column("Order total", "ordered", "money"),
            Column("Received", "value", "money"),
            Column(
                "Status", "get_status_display", "tag", colour=lambda p: p.status_colour
            ),
            Actions(
                lambda p: p.is_awaiting
                and ("Receive", reverse("purchase_receive", args=[p.pk]))
            ),
        ]


class PurchaseAddPage(DocumentPage):
    permission_required = "accounts.process_purchases"
    form_class = PurchaseForm
    lines_class = PurchaseLines
    title = "Add purchase"
    intro = "Record an order now, and receive the goods when they arrive."
    submit_label = "Save purchase"
    cancel_url = reverse_lazy("purchase_list")
    amount = "cost"

    def save(self, form, lines):
        return services.create_purchase(
            form.save(commit=False),
            lines,
            user=self.request.user,
            receive=form.cleaned_data["receive_now"],
        )

    def get_context_data(self, **kwargs):
        if not Supplier.objects.exists():
            kwargs["blocked"] = "Add a supplier first, so you can say who you buy from."
            kwargs["blocked_url"] = reverse("supplier_add")
            kwargs["blocked_label"] = "Add supplier"
        return super().get_context_data(**kwargs)


class PurchaseDetailPage(PermissionRequiredMixin, DetailView):
    permission_required = "accounts.process_purchases"
    template_name = "trading/purchase_detail.html"

    def get_queryset(self):
        return Purchase.objects.with_totals().select_related(
            "supplier", "warehouse", "created_by"
        )

    def get_context_data(self, **kwargs):
        lines = self.object.lines.select_related("product")
        return super().get_context_data(
            table=Table(
                [
                    product_column(),
                    Column("Ordered", "quantity", "number"),
                    Column("Received", "received", "number"),
                    Column("Returned", "returned", "number"),
                    Column("Cost per unit", "unit_cost", "money"),
                    Column("Total", "total", "money"),
                ],
                lines,
                {"Total": self.object.ordered},
            ),
            returns=self.object.returns.select_related("created_by").annotate(
                units=Sum("lines__quantity")
            ),
            can_return=any(line.returnable for line in lines),
            **kwargs,
        )


class PurchaseReceivePage(QuantitiesPage):
    permission_required = "accounts.process_purchases"
    limit = "outstanding"
    limit_label = "Still to come"
    prefill = True
    title = "Receive stock"
    intro = "Enter what arrived. It is added to stock as soon as you save."
    submit_label = "Add to stock"

    def get_document(self):
        purchase = get_object_or_404(Purchase, pk=self.kwargs["pk"])
        if self.request.method == "GET" and not purchase.is_awaiting:
            raise Http404
        return purchase

    def process(self, document, form):
        purchase = services.receive_purchase(
            document, form.quantities, user=self.request.user
        )
        units = sum(form.quantities.values())
        return (
            "received stock",
            self.describe(form),
            f"{units:,} units were added to {purchase.warehouse}.",
        )


class PurchaseCloseView(PermissionRequiredMixin, View):
    """Cancel an order, or stop waiting for the rest of it."""

    permission_required = "accounts.process_purchases"
    http_method_names = ["post"]

    def post(self, request, pk):
        purchase = get_object_or_404(Purchase, pk=pk)
        try:
            with transaction.atomic():
                purchase = services.close_purchase(purchase)
                outcome = purchase.get_status_display().lower()
                record(request, outcome, purchase)
        except StockError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"{purchase} is now {outcome}.")
        return redirect(purchase)


class PurchaseReturnPage(QuantitiesPage):
    permission_required = "accounts.process_purchases"
    form_class = ReturnForm
    limit = "returnable"
    limit_label = "Received"
    title = "Return to supplier"
    intro = "The goods leave your stock as soon as you save."
    submit_label = "Record return"

    def get_document(self):
        return get_object_or_404(Purchase, pk=self.kwargs["pk"])

    def process(self, document, form):
        returned = services.return_purchase(
            document,
            form.quantities,
            user=self.request.user,
            reason=form.cleaned_data["reason"],
        )
        return (
            "returned to supplier",
            f"{returned.number}. {self.describe(form)}. {returned.reason}",
            f"{returned.number} was saved, and stock is up to date.",
        )


# Sales


class SaleListPage(ListPage):
    permission_required = "accounts.record_sales"
    model = Sale
    title = "Sales"
    empty = "No sales yet."
    filter_form = SaleFilterForm
    search_fields = ("customer__name", "customer__phone", "note")
    search_help = "Number, customer or note"
    export = True

    @property
    def intro(self):
        if self.request.user.has_perm("accounts.view_reports"):
            return "Everything sold. Amounts are after returns."
        return "The sales you recorded. Amounts are after returns."

    def get_rows(self):
        return (
            Sale.objects.visible_to(self.request.user)
            .with_totals()
            .select_related("customer", "warehouse", "created_by")
        )

    def apply_filters(self, rows, values):
        if payment := values.get("payment"):
            rows = rows.filter(paid_at__isnull=payment == "unpaid")
        if customer := values.get("customer"):
            rows = rows.filter(customer=customer)
        return in_period(rows, values)

    def get_totals(self, rows):
        return {"Amount": rows.aggregate(amount=Sum("revenue"))["amount"]}

    def get_buttons(self):
        return [("Record sale", reverse("sale_add"), "plus")]

    def get_columns(self):
        return [
            Column("Sale", "number", link=Sale.get_absolute_url),
            Column("Date", "created_at", "datetime"),
            Column("Customer", "customer_name"),
            Column("Products", "items", "number"),
            Column("Person", "created_by"),
            Column("Amount", "revenue", "money"),
            Column(
                "Payment", "payment_status", "tag", colour=lambda s: s.payment_colour
            ),
        ]


class SaleAddPage(DocumentPage):
    permission_required = "accounts.record_sales"
    form_class = SaleForm
    lines_class = SaleLines
    title = "Record sale"
    intro = "Stock is reduced as soon as you save."
    submit_label = "Record sale"
    cancel_url = reverse_lazy("sale_list")
    amount = "price"
    stock_field = "warehouse"

    def save(self, form, lines):
        return services.create_sale(
            form.save(commit=False),
            lines,
            user=self.request.user,
            paid=form.cleaned_data["paid"],
        )

    def describe(self, lines):
        total = sum(line["quantity"] * line["unit_price"] for line in lines)
        return f"{super().describe(lines)}. Total {money(total)}"


class SaleAccessMixin(PermissionRequiredMixin):
    """Sales this user may open. Others look as if they don't exist."""

    permission_required = "accounts.record_sales"

    def get_queryset(self):
        return (
            Sale.objects.visible_to(self.request.user)
            .with_totals()
            .select_related("customer", "warehouse", "created_by")
        )

    def get_sale(self):
        return get_object_or_404(self.get_queryset(), pk=self.kwargs["pk"])


class SaleDetailPage(SaleAccessMixin, DetailView):
    template_name = "trading/sale_detail.html"

    def get_context_data(self, **kwargs):
        sale = self.object
        lines = sale.lines.select_related("product")
        can_return = self.request.user.has_perm("accounts.process_sale_returns")
        return super().get_context_data(
            table=Table(
                [
                    product_column(),
                    Column("Quantity", "quantity", "number"),
                    Column("Returned", "returned", "number"),
                    Column("Price", "unit_price", "money"),
                    Column("Total", "total", "money"),
                ],
                lines,
                {"Total": sale.billed},
            ),
            refunded=sale.billed - sale.revenue,
            returns=sale.returns.select_related("created_by").annotate(
                units=Sum("lines__quantity")
            ),
            can_return=can_return and any(line.returnable for line in lines),
            methods=Sale.Method.choices,
            **kwargs,
        )


class SalePayView(SaleAccessMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        sale = self.get_sale()
        form = PaymentForm(request.POST, instance=Sale())
        if not form.is_valid():
            messages.error(request, "Choose how the customer paid.")
            return redirect(sale)
        method = form.cleaned_data["payment_method"]
        try:
            with transaction.atomic():
                paid = services.mark_paid(sale, method=method)
                record(
                    request,
                    "received payment",
                    sale,
                    f"{money(sale.revenue)}, {paid.get_payment_method_display()}",
                )
        except StockError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"{sale} is marked as paid.")
        return redirect(sale)


class SalePdfView(SaleAccessMixin, View):
    kind = "invoice"

    def get(self, request, pk):
        sale = self.get_sale()
        if self.kind == "receipt" and not sale.paid_at:
            raise Http404("A receipt needs a payment.")
        content = getattr(pdf, self.kind)(sale)
        return HttpResponse(
            content,
            content_type="application/pdf",
            headers={
                "Content-Disposition": f'inline; filename="{self.kind}-{sale.number}.pdf"'
            },
        )


class SaleReturnPage(QuantitiesPage):
    permission_required = "accounts.process_sale_returns"
    form_class = ReturnForm
    limit = "returnable"
    limit_label = "Sold"
    title = "Customer return"
    intro = "The goods go back into stock as soon as you save."
    submit_label = "Record return"

    def get_document(self):
        sales = Sale.objects.visible_to(self.request.user)
        return get_object_or_404(sales, pk=self.kwargs["pk"])

    def process(self, document, form):
        returned = services.return_sale(
            document,
            form.quantities,
            user=self.request.user,
            reason=form.cleaned_data["reason"],
        )
        refund = sum(
            line.unit_price * form.quantities.get(line.pk, 0) for line in form.lines
        )
        return (
            "returned by customer",
            f"{returned.number}. {self.describe(form)}. {returned.reason}",
            f"{returned.number} was saved. The value of the goods is {money(refund)}.",
        )


# Returns


class ReturnListPage(ListPage):
    filter_form = DateFilterForm
    export = True
    document = ""
    price = ""

    def get_rows(self):
        return (
            self.model.objects.select_related(self.document, "created_by")
            .annotate(
                units=Sum("lines__quantity"),
                value=Sum(
                    F("lines__quantity") * F(f"lines__line__{self.price}"),
                    output_field=MONEY,
                ),
            )
            .order_by("-created_at", "-pk")
        )

    def apply_filters(self, rows, values):
        return in_period(rows, values)

    def get_tabs(self):
        user = self.request.user
        tabs = []
        if user.has_perm("accounts.process_sale_returns"):
            tabs.append(("From customers", "return_list", SaleReturn))
        if user.has_perm("accounts.process_purchases"):
            tabs.append(("To suppliers", "return_supplier_list", PurchaseReturn))
        return [
            (label, reverse(name), model.objects.count(), model is self.model)
            for label, name, model in tabs
        ]

    def get_buttons(self):
        return [("Record return", reverse("return_add"), "undo-2")]

    def return_columns(self, document, contact):
        return [
            Column("Return", "number", link=lambda r: r.get_absolute_url()),
            Column("Date", "created_at", "datetime"),
            Column(document, f"{self.document}.number"),
            contact,
            Column("Reason", "reason"),
            Column("Units", "units", "number"),
            Column("Value", "value", "money"),
            Column("Person", "created_by"),
        ]


class SaleReturnListPage(ReturnListPage):
    permission_required = "accounts.process_sale_returns"
    model = SaleReturn
    title = "Customer returns"
    intro = "Goods customers brought back. They are in stock again."
    empty = "No customer returns yet."
    search_fields = ("reason", "sale__customer__name")
    search_help = "Number, customer or reason"
    document = "sale"
    price = "unit_price"

    def get_rows(self):
        return super().get_rows().select_related("sale__customer", "created_by")

    def get_columns(self):
        return self.return_columns("Sale", Column("Customer", "sale.customer_name"))


class PurchaseReturnListPage(ReturnListPage):
    permission_required = "accounts.process_purchases"
    model = PurchaseReturn
    title = "Supplier returns"
    intro = "Goods you sent back. They have left your stock."
    empty = "No supplier returns yet."
    search_fields = ("reason", "purchase__supplier__name")
    search_help = "Number, supplier or reason"
    document = "purchase"
    price = "unit_cost"

    def get_rows(self):
        return super().get_rows().select_related("purchase__supplier", "created_by")

    def get_columns(self):
        return self.return_columns("Purchase", Column("Supplier", "purchase.supplier_name"))


class ReturnAddPage(PermissionRequiredMixin, FormView):
    form_class = ReturnStartForm
    template_name = "core/form.html"
    extra_context = {
        "title": "Record return",
        "intro": "Start with the sale or purchase the goods belong to.",
        "submit_label": "Continue",
        "cancel_url": reverse_lazy("returns"),
    }

    def has_permission(self):
        return can_return(self.request.user)

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}

    def form_valid(self, form):
        kind = "sale" if isinstance(form.document, Sale) else "purchase"
        return redirect(f"{kind}_return", pk=form.document.pk)


def can_return(user):
    return user.has_perm("accounts.process_sale_returns") or user.has_perm(
        "accounts.process_purchases"
    )


class ReturnsView(PermissionRequiredMixin, View):
    """The menu item: opens the first returns list this person may see."""

    def has_permission(self):
        return can_return(self.request.user)

    def get(self, request):
        customers = request.user.has_perm("accounts.process_sale_returns")
        return redirect("return_list" if customers else "return_supplier_list")
