from django import forms

from apps.accounts.forms import PlainFieldsMixin
from apps.core.forms import DateFilterForm
from apps.inventory.forms import WarehouseField
from apps.inventory.lines import LineForm, amount_field, line_formset
from apps.inventory.models import Warehouse

from .models import Customer, Purchase, Sale, Supplier

CONTACT_LABELS = {
    "phone": "Phone number (optional)",
    "email": "Email address (optional)",
    "address": "Address (optional)",
    "note": "Note (optional)",
    "contact_person": "Contact person (optional)",
}


class SupplierForm(PlainFieldsMixin, forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ["name", "contact_person", "phone", "email", "address", "note"]
        labels = CONTACT_LABELS


class CustomerForm(PlainFieldsMixin, forms.ModelForm):
    class Meta:
        model = Customer
        fields = ["name", "phone", "email", "address", "note"]
        labels = CONTACT_LABELS


class PurchaseForm(PlainFieldsMixin, forms.ModelForm):
    receive_now = forms.BooleanField(
        label="The goods are here, add them to stock now", required=False
    )

    class Meta:
        model = Purchase
        fields = ["supplier", "warehouse", "reference", "note"]
        field_classes = {"warehouse": WarehouseField}
        labels = {
            "warehouse": "Deliver to",
            "reference": "Supplier's reference (optional)",
            "note": "Note (optional)",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["supplier"].required = True
        self.fields["supplier"].empty_label = "Choose a supplier"
        self.fields["warehouse"].queryset = Warehouse.objects.filter(is_active=True)


class PurchaseLineForm(LineForm):
    unit_cost = amount_field("Cost per unit")


class SaleForm(PlainFieldsMixin, forms.ModelForm):
    paid = forms.BooleanField(
        label="The customer has paid", required=False, initial=True
    )

    class Meta:
        model = Sale
        fields = ["customer", "warehouse", "payment_method", "note"]
        field_classes = {"warehouse": WarehouseField}
        labels = {
            "customer": "Customer (optional)",
            "warehouse": "Sell from",
            "note": "Note (optional)",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["customer"].empty_label = "Walk-in customer"
        self.fields["warehouse"].queryset = Warehouse.objects.filter(is_active=True)


class SaleLineForm(LineForm):
    unit_price = amount_field("Price per unit")


PurchaseLines = line_formset(PurchaseLineForm)
SaleLines = line_formset(SaleLineForm)


class PaymentForm(forms.ModelForm):
    class Meta:
        model = Sale
        fields = ["payment_method"]


class PurchaseFilterForm(DateFilterForm):
    AWAITING = "awaiting"

    status = forms.ChoiceField(
        choices=[
            ("", "All statuses"),
            (AWAITING, "Waiting for goods"),
            *Purchase.Status.choices,
        ],
        required=False,
    )
    supplier = forms.ModelChoiceField(
        queryset=Supplier.objects.all(), required=False, empty_label="All suppliers"
    )

    field_order = ["q", "status", "supplier", "start", "end"]


class SaleFilterForm(DateFilterForm):
    payment = forms.ChoiceField(
        choices=[("", "All payments"), ("paid", "Paid"), ("unpaid", "Not paid")],
        required=False,
    )
    customer = forms.ModelChoiceField(
        queryset=Customer.objects.all(), required=False, empty_label="All customers"
    )

    field_order = ["q", "payment", "customer", "start", "end"]


class ReturnStartForm(PlainFieldsMixin, forms.Form):
    """Finds the sale or purchase that goods are returned from."""

    number = forms.CharField(
        label="Sale or purchase number",
        max_length=20,
        help_text="It is on the invoice, for example SAL-00012 or PUR-00003.",
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.models = []
        if user.has_perm("accounts.process_sale_returns"):
            self.models.append(Sale)
        if user.has_perm("accounts.process_purchases"):
            self.models.append(Purchase)

    def clean_number(self):
        text = self.cleaned_data["number"].upper()
        for model in self.models:
            if text.startswith(model.prefix) and (key := model.key_from(text)):
                if document := model.objects.filter(pk=key).first():
                    self.document = document
                    return text
        kinds = " or ".join(f"{model.prefix}-" for model in self.models)
        raise forms.ValidationError(
            f"No document has that number. Include the letters, {kinds}."
        )


