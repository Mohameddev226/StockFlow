from django import forms
from django.db import transaction

from apps.accounts.forms import PlainFieldsMixin
from apps.core.forms import DateFilterForm, FilterForm

from .lines import MAX_QUANTITY, LineForm, ProductChoiceField, line_formset
from .models import (
    Category,
    Product,
    StockMovement,
    StockStatus,
    Transfer,
    Unit,
    Warehouse,
)
from .stock import Entry, Kind, post


INACTIVE = "inactive"


class CategoryForm(PlainFieldsMixin, forms.ModelForm):
    class Meta:
        model = Category
        fields = ["name", "description"]
        labels = {"description": "Description (optional)"}


class UnitForm(PlainFieldsMixin, forms.ModelForm):
    class Meta:
        model = Unit
        fields = ["name", "abbreviation"]


class WarehouseForm(PlainFieldsMixin, forms.ModelForm):
    class Meta:
        model = Warehouse
        fields = ["name", "address", "is_active"]
        labels = {"address": "Address (optional)"}

    def clean_is_active(self):
        is_active = self.cleaned_data["is_active"]
        if not is_active and self.instance.pk:
            if self.instance.levels.filter(quantity__gt=0).exists():
                raise forms.ValidationError(
                    "This warehouse still has stock. Transfer it first."
                )
            if not Warehouse.objects.filter(is_active=True).exclude(
                pk=self.instance.pk
            ):
                raise forms.ValidationError("At least one warehouse has to stay open.")
        return is_active


class WarehouseField(forms.ModelChoiceField):
    """Open warehouses, with the first one chosen."""

    def __init__(self, **kwargs):
        kwargs.setdefault("queryset", Warehouse.objects.filter(is_active=True))
        kwargs.setdefault("empty_label", None)
        kwargs.setdefault("initial", Warehouse.default)
        super().__init__(**kwargs)


class ProductForm(PlainFieldsMixin, forms.ModelForm):
    class Meta:
        model = Product
        fields = [
            "name",
            "sku",
            "barcode",
            "category",
            "unit",
            "price",
            "cost",
            "reorder_level",
            "is_active",
        ]
        labels = {"barcode": "Barcode (optional)", "category": "Category (optional)"}
        widgets = {
            "price": forms.NumberInput(attrs={"inputmode": "decimal"}),
            "cost": forms.NumberInput(attrs={"inputmode": "decimal"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].empty_label = "No category"
        self.fields["unit"].empty_label = None
        if not self.instance.pk:
            self.fields["unit"].initial = Unit.objects.order_by("pk").first()
        elif self.initial.get("cost") is not None:
            # Show 600 or 12.35, not 600.0000, but keep decimals that matter.
            cost = self.initial["cost"]
            if cost == round(cost, 2):
                self.initial["cost"] = round(cost, 2)

    def clean_sku(self):
        return self.cleaned_data["sku"].upper()

    def clean_barcode(self):
        barcode = self.cleaned_data["barcode"]
        others = Product.objects.filter(barcode=barcode).exclude(pk=self.instance.pk)
        if barcode and others.exists():
            raise forms.ValidationError("Another product already uses this barcode.")
        return barcode


class NewProductForm(ProductForm):
    opening_stock = forms.IntegerField(
        min_value=0,
        max_value=MAX_QUANTITY,
        initial=0,
        help_text="How many you have now. Later changes come from purchases and sales.",
    )
    warehouse = WarehouseField(label="In warehouse")

    field_order = [
        *ProductForm.Meta.fields[:-1],
        "opening_stock",
        "warehouse",
    ]

    class Meta(ProductForm.Meta):
        fields = ProductForm.Meta.fields[:-1]

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    @transaction.atomic
    def save(self, commit=True):
        product = super().save(commit)
        if quantity := self.cleaned_data["opening_stock"]:
            entry = Entry(product, self.cleaned_data["warehouse"], quantity, product.cost)
            post(kind=Kind.OPENING, entries=[entry], user=self.user)
        return product


class ProductFilterForm(FilterForm):
    category = forms.ModelChoiceField(
        queryset=Category.objects.all(), required=False, empty_label="All categories"
    )
    stock = forms.ChoiceField(
        choices=[("", ""), *StockStatus.choices, (INACTIVE, "")],
        required=False,
        widget=forms.HiddenInput,
    )


class StockFilterForm(ProductFilterForm):
    warehouse = forms.ModelChoiceField(
        queryset=Warehouse.objects.all(), required=False, empty_label="All warehouses"
    )

    field_order = ["q", "warehouse", "category", "stock"]


class MovementFilterForm(DateFilterForm):
    kind = forms.ChoiceField(
        label="Type",
        choices=[("", "All types"), *StockMovement.Kind.choices],
        required=False,
    )
    warehouse = forms.ModelChoiceField(
        queryset=Warehouse.objects.all(), required=False, empty_label="All warehouses"
    )

    field_order = ["q", "kind", "warehouse", "start", "end"]


class TransferForm(PlainFieldsMixin, forms.ModelForm):
    class Meta:
        model = Transfer
        fields = ["source", "destination", "note"]
        field_classes = {"source": WarehouseField, "destination": WarehouseField}
        labels = {
            "source": "From warehouse",
            "destination": "To warehouse",
            "note": "Note (optional)",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        open_warehouses = Warehouse.objects.filter(is_active=True)
        for name in ("source", "destination"):
            self.fields[name].queryset = open_warehouses
            self.fields[name].empty_label = "Choose a warehouse"
            self.fields[name].initial = None
        if default := Warehouse.default():
            self.fields["source"].initial = default.pk
            others = list(open_warehouses.exclude(pk=default.pk)[:2])
            if len(others) == 1:
                self.fields["destination"].initial = others[0].pk

    def clean(self):
        data = super().clean()
        if data.get("source") and data.get("source") == data.get("destination"):
            self.add_error("destination", "Choose a different warehouse.")
        return data

    def validate_constraints(self):
        """clean() already covers this with a message on the right field."""


TransferLines = line_formset(LineForm)


class AdjustmentForm(PlainFieldsMixin, forms.Form):
    REASONS = ["Counting correction", "Damaged", "Lost or stolen", "Found", "Own use", "Other"]

    product = ProductChoiceField(
        queryset=Product.objects.all(), empty_label="Choose a product"
    )
    warehouse = WarehouseField()
    direction = forms.ChoiceField(
        label="Change", choices=[("remove", "Remove from stock"), ("add", "Add to stock")]
    )
    quantity = forms.IntegerField(min_value=1, max_value=MAX_QUANTITY)
    reason = forms.ChoiceField(choices=[(reason, reason) for reason in REASONS])
    note = forms.CharField(label="Note (optional)", max_length=150, required=False)

    @property
    def signed_quantity(self):
        quantity = self.cleaned_data["quantity"]
        return quantity if self.cleaned_data["direction"] == "add" else -quantity

    @property
    def full_note(self):
        parts = (self.cleaned_data["reason"], self.cleaned_data["note"])
        return ": ".join(part for part in parts if part)


class ImportForm(PlainFieldsMixin, forms.Form):
    file = forms.FileField(
        label="Excel file",
        help_text="An .xlsx file of up to 5 MB and 2,000 products.",
        widget=forms.ClearableFileInput(attrs={"accept": ".xlsx"}),
    )
