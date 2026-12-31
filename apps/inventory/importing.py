"""Read products from an Excel file. Either every row is saved, or none."""

import zipfile
from dataclasses import dataclass, field
from decimal import Decimal
from itertools import islice

from django import forms
from django.db import transaction
from openpyxl import load_workbook

from .lines import MAX_QUANTITY
from .models import Category, Product, Unit, Warehouse
from .stock import Entry, Kind, post

COLUMNS = [
    "Name",
    "SKU",
    "Barcode",
    "Category",
    "Unit",
    "Selling price",
    "Cost price",
    "Low stock level",
    "Opening stock",
    "Warehouse",
]
REQUIRED = {"Name", "SKU", "Selling price"}
EXAMPLE = ["Laptop Dell", "LAP-001", "", "Electronics", "Piece", 850, 600, 10, 50, ""]
MAX_BYTES = 5 * 1024 * 1024
MAX_UNPACKED = 60 * 1024 * 1024
MAX_ROWS = 2000
MAX_SCANNED = 20_000  # rows looked at, empty ones included


class ImportProblem(Exception):
    """The file as a whole can't be used."""


class RowForm(forms.Form):
    """Checks one row with the same limits as the product page."""

    name = forms.CharField(max_length=150)
    sku = forms.CharField(max_length=40)
    barcode = forms.CharField(max_length=64, required=False)
    category = forms.CharField(max_length=80, required=False)
    unit = forms.CharField(max_length=40, required=False)
    selling_price = forms.DecimalField(min_value=0, max_digits=12, decimal_places=2)
    cost_price = forms.DecimalField(
        min_value=0, max_digits=14, decimal_places=4, required=False
    )
    low_stock_level = forms.IntegerField(
        min_value=0, max_value=MAX_QUANTITY, required=False
    )
    opening_stock = forms.IntegerField(
        min_value=0, max_value=MAX_QUANTITY, required=False
    )
    warehouse = forms.CharField(max_length=80, required=False)


@dataclass
class Result:
    added: int = 0
    updated: int = 0
    errors: list[str] = field(default_factory=list)


def key(column):
    return column.lower().replace(" ", "_")


def as_text(value):
    if value is None:
        return ""
    # Excel stores codes such as 6291041500213 as numbers.
    if isinstance(value, float):
        value = int(value) if value.is_integer() else Decimal(str(value))
    return str(value).strip()


def read_rows(file):
    """Yield (row number, {column: text}) for each row that isn't empty."""
    if file.size > MAX_BYTES:
        raise ImportProblem("The file is larger than 5 MB.")
    try:
        # A small file can unpack into an enormous one, so look before opening.
        with zipfile.ZipFile(file) as archive:
            if sum(item.file_size for item in archive.infolist()) > MAX_UNPACKED:
                raise ImportProblem("The file is too large to open.")
        file.seek(0)
        sheet = load_workbook(file, read_only=True, data_only=True).worksheets[0]
        # Read everything here, so that damage further down is caught as well.
        rows = list(islice(sheet.iter_rows(values_only=True), MAX_SCANNED))
    except ImportProblem:
        raise
    except Exception as error:  # openpyxl raises many kinds for a damaged file
        raise ImportProblem("This is not an Excel file (.xlsx) we can read.") from error

    header = [as_text(value).lower() for value in rows[0]] if rows else []
    places = {name: header.index(name.lower()) for name in COLUMNS if name.lower() in header}
    if missing := [name for name in COLUMNS if name in REQUIRED - set(places)]:
        raise ImportProblem(f"The first row needs these columns: {', '.join(missing)}.")

    count = 0
    for number, values in enumerate(rows[1:], start=2):
        row = {
            key(name): as_text(values[place]) if place < len(values) else ""
            for name, place in places.items()
        }
        if not any(row.values()):
            continue
        count += 1
        if count > MAX_ROWS:
            raise ImportProblem(f"Import at most {MAX_ROWS:,} products at a time.")
        yield number, row


def import_products(file, *, user):
    """Add new SKUs and update known ones. Nothing is saved if a row is wrong."""
    result = Result()
    products = {product.sku: product for product in Product.objects.all()}
    barcodes = {p.barcode: p.sku for p in products.values() if p.barcode}
    categories = {item.name.lower(): item for item in Category.objects.all()}
    units = {}
    for unit in Unit.objects.all():
        units[unit.name.lower()] = units[unit.abbreviation.lower()] = unit
    default_unit = Unit.objects.order_by("pk").first()
    warehouses = {w.name.lower(): w for w in Warehouse.objects.filter(is_active=True)}
    default_warehouse = Warehouse.default()

    seen = set()
    ready = []
    for number, values in read_rows(file):
        form = RowForm(values)
        problems = [
            f"{name.replace('_', ' ').capitalize()}: {' '.join(messages)}"
            for name, messages in form.errors.items()
        ]
        data = form.cleaned_data
        sku = data["sku"] = data.get("sku", "").upper()
        if sku and sku in seen:
            problems.append(f"SKU: {sku} is in the file twice.")
        seen.add(sku)
        if barcode := data.get("barcode"):
            if barcodes.setdefault(barcode, sku) != sku:
                problems.append("Barcode: another product already uses it.")
        unit = data.get("unit", "").lower()
        if unit and unit not in units:
            problems.append(f"Unit: {data['unit']} doesn't exist. Add it under Units.")
        warehouse = data.get("warehouse", "").lower()
        if warehouse and warehouse not in warehouses:
            problems.append(f"Warehouse: {data['warehouse']} doesn't exist or is closed.")
        if sku in products and data.get("opening_stock"):
            problems.append(
                "Opening stock: this product already exists. Use a purchase or an "
                "adjustment to change its stock."
            )
        if problems:
            result.errors.extend(f"Row {number}. {problem}" for problem in problems)
        else:
            data["unit"] = units.get(unit)
            data["warehouse"] = warehouses.get(warehouse, default_warehouse)
            data["given"] = {name for name, value in values.items() if value}
            ready.append(data)

    if not ready and not result.errors:
        raise ImportProblem("The file has no products in it.")
    if result.errors:
        return result

    with transaction.atomic():
        opening = []
        for data in ready:
            product = products.get(data["sku"])
            if product:
                result.updated += 1
            else:
                product = Product(sku=data["sku"], unit=default_unit)
                result.added += 1
            fill(product, data, categories)
            product.save()
            if data["opening_stock"]:
                opening.append(
                    Entry(product, data["warehouse"], data["opening_stock"], product.cost)
                )
        if opening:
            post(kind=Kind.OPENING, entries=opening, user=user, note="Excel import")
    return result


def fill(product, data, categories):
    """Copy a row into a product. Empty cells leave existing values alone."""
    product.name = data["name"]
    product.price = data["selling_price"]
    if "barcode" in data["given"]:
        product.barcode = data["barcode"]
    if "cost_price" in data["given"]:
        product.cost = data["cost_price"]
    if "low_stock_level" in data["given"]:
        product.reorder_level = data["low_stock_level"]
    if data["unit"]:
        product.unit = data["unit"]
    if name := data["category"]:
        if name.lower() not in categories:
            categories[name.lower()] = Category.objects.create(name=name)
        product.category = categories[name.lower()]
