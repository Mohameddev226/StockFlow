"""Pages with several product lines: sales, purchases and transfers."""

from collections import defaultdict

from django import forms
from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db import transaction
from django.forms import BaseFormSet, formset_factory
from django.shortcuts import redirect
from django.views.generic import TemplateView

from apps.accounts.forms import PlainFieldsMixin
from apps.audit.models import record
from apps.company.models import Company

from .models import Product, StockLevel
from .stock import NotEnoughStock, StockError

MAX_QUANTITY = 1_000_000
MAX_LINES = 200


class ProductChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, product):
        return f"{product.name} ({product.sku})"


class LineForm(PlainFieldsMixin, forms.Form):
    product = ProductChoiceField(queryset=None, empty_label="Choose a product")
    quantity = forms.IntegerField(min_value=1, max_value=MAX_QUANTITY, initial=1)

    def __init__(self, *args, products, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = products
        self.fields["product"].widget.attrs["data-product"] = ""
        self.fields["quantity"].widget.attrs["data-quantity"] = ""


def amount_field(label):
    return forms.DecimalField(
        label=label,
        min_value=0,
        max_digits=12,
        decimal_places=2,
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "data-amount": ""}),
    )


class BaseLineFormSet(BaseFormSet):
    def __init__(self, *args, products, **kwargs):
        self.products = products
        super().__init__(*args, **kwargs)

    def get_form_kwargs(self, index):
        return {"products": self.products}

    def add_fields(self, form, index):
        super().add_fields(form, index)
        form.fields["DELETE"].widget = forms.HiddenInput(attrs={"data-delete": ""})

    @property
    def filled(self):
        return [
            form
            for form in self.forms
            if form not in self.deleted_forms and form.cleaned_data.get("product")
        ]

    @property
    def lines(self):
        return [
            {name: value for name, value in form.cleaned_data.items() if name != "DELETE"}
            for form in self.filled
        ]

    def clean(self):
        if any(self.errors):
            return
        seen = set()
        for form in self.filled:
            product = form.cleaned_data["product"]
            if product in seen:
                form.add_error("product", "This product is already in the list.")
            seen.add(product)
        if not seen:
            raise forms.ValidationError("Add at least one product.")


def line_formset(form):
    return formset_factory(
        form,
        formset=BaseLineFormSet,
        extra=0,
        min_num=1,
        max_num=MAX_LINES,
        validate_max=True,
        can_delete=True,
    )


class DocumentPage(PermissionRequiredMixin, TemplateView):
    """A form for the document itself, plus a list of product lines."""

    template_name = "core/document_form.html"
    form_class = None
    lines_class = None
    title = ""
    intro = ""
    submit_label = ""
    cancel_url = ""
    # Field on the product that fills in the amount: price, cost or none.
    amount = ""
    # Form field with the warehouse that goods leave from, to show what is there.
    stock_field = ""
    success_message = "{document} was saved."

    def get_initial(self):
        return {}

    def get_forms(self, data=None):
        # A link such as ?product=5 starts the list with that product.
        chosen = self.request.GET.get("product", "")
        first = [{"product": chosen, "quantity": 1}] if chosen.isdigit() else None
        return (
            self.form_class(data, initial=self.get_initial()),
            self.lines_class(
                data,
                products=Product.objects.active(),
                prefix="lines",
                initial=None if data else first,
            ),
        )

    def save(self, form, lines):
        raise NotImplementedError

    def get(self, request, *args, **kwargs):
        form, lines = self.get_forms()
        return self.render_to_response(self.get_context_data(form=form, lines=lines))

    def post(self, request, *args, **kwargs):
        form, lines = self.get_forms(request.POST)
        # Check both, so that all mistakes show at once.
        if all([form.is_valid(), lines.is_valid()]):
            try:
                with transaction.atomic():
                    document = self.save(form, lines.lines)
                    record(request, "added", document, self.describe(lines.lines))
            except NotEnoughStock as error:
                self.show_stock_error(lines, error)
            except StockError as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, self.success_message.format(document=document))
                return redirect(document)
        return self.render_to_response(self.get_context_data(form=form, lines=lines))

    def show_stock_error(self, lines, error):
        for line in lines.filled:
            if line.cleaned_data["product"] == error.product:
                line.add_error(
                    "quantity", f"Only {error.available:,} in {error.warehouse}."
                )

    def describe(self, lines):
        return "; ".join(f"{line['quantity']:,} x {line['product']}" for line in lines)

    def product_data(self):
        """What the page needs to fill in prices and show stock, per product."""
        stock = defaultdict(dict)
        if self.stock_field:
            for product, warehouse, quantity in StockLevel.objects.values_list(
                "product", "warehouse", "quantity"
            ):
                stock[product][warehouse] = quantity
        return {
            product.pk: {
                "codes": [code for code in (product.sku, product.barcode) if code],
                "unit": product.unit.abbreviation,
                "stock": stock[product.pk],
                "amount": f"{getattr(product, self.amount):.2f}" if self.amount else "",
            }
            for product in Product.objects.active().select_related("unit")
        }

    def get_context_data(self, **kwargs):
        lines_form = self.lines_class.form
        amount = next((n for n in lines_form.base_fields if n.startswith("unit_")), "")
        return super().get_context_data(
            title=self.title,
            intro=self.intro,
            submit_label=self.submit_label,
            cancel_url=self.cancel_url,
            stock_field=self.stock_field,
            product_data=self.product_data(),
            amount_name=amount,
            amount_label=lines_form.base_fields[amount].label if amount else "",
            currency=Company.current().currency_symbol,
            **kwargs,
        )


class QuantitiesForm(PlainFieldsMixin, forms.Form):
    """A quantity for each line of an existing document."""

    def __init__(self, *args, lines, limit, prefill=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.lines = [line for line in lines if getattr(line, limit)]
        self.limit = limit
        for line in self.lines:
            most = getattr(line, limit)
            self.fields[f"line_{line.pk}"] = forms.IntegerField(
                label=f"Quantity of {line.product}",
                min_value=0,
                max_value=most,
                required=False,
                initial=most if prefill else 0,
                widget=forms.NumberInput(attrs={"class": "form-control"}),
            )

    @property
    def quantities(self):
        return {
            line.pk: self.cleaned_data[f"line_{line.pk}"]
            for line in self.lines
            if self.cleaned_data.get(f"line_{line.pk}")
        }

    @property
    def rows(self):
        return [
            (line, getattr(line, self.limit), self[f"line_{line.pk}"])
            for line in self.lines
        ]


class ReturnForm(QuantitiesForm):
    reason = forms.CharField(max_length=200)


class QuantitiesPage(PermissionRequiredMixin, TemplateView):
    """Process some or all lines of a document: receive, or return."""

    template_name = "core/quantities_form.html"
    form_class = QuantitiesForm
    limit = ""
    prefill = False
    title = ""
    intro = ""
    submit_label = ""
    limit_label = ""

    def get_document(self):
        raise NotImplementedError

    def process(self, document, form):
        """Do the work. Returns (audit action, details, message)."""
        raise NotImplementedError

    def get_form(self, data=None):
        lines = self.document.lines.select_related("product__unit")
        return self.form_class(data, lines=lines, limit=self.limit, prefill=self.prefill)

    def get(self, request, *args, **kwargs):
        self.document = self.get_document()
        form = self.get_form()
        if not form.lines:
            messages.info(request, f"There is nothing left to process on {self.document}.")
            return redirect(self.document)
        return self.render_to_response(self.get_context_data(form=form))

    def post(self, request, *args, **kwargs):
        self.document = self.get_document()
        form = self.get_form(request.POST)
        if form.is_valid():
            try:
                with transaction.atomic():
                    action, details, message = self.process(self.document, form)
                    record(request, action, self.document, details)
            except StockError as error:
                form.add_error(None, str(error))
            else:
                messages.success(request, message)
                return redirect(self.document)
        return self.render_to_response(self.get_context_data(form=form))

    def describe(self, form):
        chosen = form.quantities
        return "; ".join(
            f"{chosen[line.pk]:,} x {line.product}"
            for line in form.lines
            if line.pk in chosen
        )

    def get_context_data(self, **kwargs):
        return super().get_context_data(
            document=self.document,
            title=self.title,
            intro=self.intro,
            submit_label=self.submit_label,
            limit_label=self.limit_label,
            **kwargs,
        )
