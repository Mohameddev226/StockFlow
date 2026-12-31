from decimal import Decimal
from io import BytesIO

from django.http import HttpResponse
from django.utils import timezone
from django.utils.text import slugify
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
NUMBER_FORMATS = {
    "number": "#,##0",
    "signed": "#,##0",
    "money": "#,##0.00",
    "percent": '0.0"%"',
    "date": "yyyy-mm-dd",
    "datetime": "yyyy-mm-dd hh:mm",
}


def make_cell(sheet, value, kind="text", bold=False):
    if hasattr(value, "tzinfo") and value.tzinfo:
        # Excel has no time zones, so times are written in local time.
        value = timezone.localtime(value).replace(tzinfo=None)
    elif not isinstance(value, (int, float, Decimal)) and not hasattr(value, "year"):
        value = "" if value is None else str(value)
    cell = WriteOnlyCell(sheet, value)
    if isinstance(value, str):
        # Without this, a name that starts with "=" would run as a formula.
        cell.data_type = "s"
    else:
        cell.number_format = NUMBER_FORMATS.get(kind, "General")
    if bold:
        cell.font = Font(bold=True)
    return cell


def workbook_response(title, table):
    """The table as an .xlsx download."""
    columns = [column for column in table.columns if column.kind != "actions"]
    book = Workbook(write_only=True)
    sheet = book.create_sheet(title[:31])
    sheet.freeze_panes = "A2"

    header = []
    for column in columns:
        header.append(column.label)
        if column.sub_label:
            header.append(column.sub_label)
    for index, label in enumerate(header, start=1):
        letter = get_column_letter(index)
        sheet.column_dimensions[letter].width = 30 if index == 1 else max(16, len(label) + 4)

    cells = []
    for label in header:
        cell = make_cell(sheet, label, bold=True)
        cell.fill = PatternFill("solid", fgColor="EEF4FF")
        cell.alignment = Alignment(vertical="center")
        cells.append(cell)
    sheet.append(cells)

    rows = table.rows
    if hasattr(rows, "iterator"):
        rows = rows.iterator(chunk_size=1000)
    for row in rows:
        cells = []
        for column in columns:
            cells.append(make_cell(sheet, column.get(row), column.kind))
            if column.sub_label:
                cells.append(make_cell(sheet, column.get_sub(row)))
        sheet.append(cells)

    if table.totals:
        cells = []
        for index, column in enumerate(columns):
            value = table.total_label if index == 0 else table.totals.get(column.label)
            cells.append(make_cell(sheet, value, column.kind, bold=True))
            if column.sub_label:
                cells.append(make_cell(sheet, ""))
        sheet.append(cells)

    file = BytesIO()
    book.save(file)
    name = f"stockflow-{slugify(title)}-{timezone.localdate():%Y-%m-%d}.xlsx"
    return HttpResponse(
        file.getvalue(),
        content_type=XLSX,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
