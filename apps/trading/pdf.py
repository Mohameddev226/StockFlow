"""PDF invoices (A4) and till receipts (80 mm wide)."""

from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from django.utils import timezone
from django.utils.formats import date_format
from reportlab.lib.colors import HexColor
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table

from apps.company.models import Company
from apps.public.templatetags.ui import money

FONTS = Path(__file__).parent / "fonts"
for name in ("Inter-Regular", "Inter-SemiBold"):
    pdfmetrics.registerFont(TTFont(name, FONTS / f"{name}.ttf"))

INK = HexColor("#0b1b3f")
TEXT = HexColor("#43516d")
LINE = HexColor("#e2e8f2")
BLUE = HexColor("#2563eb")


def style(size=9.5, bold=False, colour=TEXT, align=0):
    return ParagraphStyle(
        "text",
        fontName="Inter-SemiBold" if bold else "Inter-Regular",
        fontSize=size,
        leading=size * 1.45,
        textColor=colour,
        alignment=align,
    )


def text(value, *args, **kwargs):
    # Paragraph reads markup, so names such as "Ali & Sons" need escaping.
    return Paragraph(escape(str(value)).replace("\n", "<br/>"), style(*args, **kwargs))


def lines_of(*parts):
    return "\n".join(part for part in parts if part)


def day(moment):
    return date_format(timezone.localtime(moment), "M j, Y")


def build(story, size, margin, title, **frame):
    file = BytesIO()
    SimpleDocTemplate(
        file,
        pagesize=size,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=margin,
        bottomMargin=margin,
        title=title,
        author=Company.current().name,
    ).build(story, **frame)
    return file.getvalue()


def amounts(sale, lines):
    """The totals at the bottom, as (label, amount) pairs."""
    billed = sum(line.total for line in lines)
    returned = sum(line.returned * line.unit_price for line in lines)
    rows = [("Total", billed)]
    if returned:
        rows += [("Returned", -returned), ("Total after returns", billed - returned)]
    return rows


def signed_money(value):
    return f"\N{MINUS SIGN}{money(-value)}" if value < 0 else money(value)


def invoice(sale):
    company = Company.current()
    lines = list(sale.lines.select_related("product__unit"))
    width = A4[0] - 40 * mm

    top = Table(
        [
            [
                [
                    text(company.name, 15, bold=True, colour=INK),
                    text(lines_of(company.address, company.phone, company.email)),
                ],
                [
                    text("Invoice", 20, bold=True, colour=BLUE, align=TA_RIGHT),
                    text(sale.number, 11, bold=True, colour=INK, align=TA_RIGHT),
                    text(day(sale.created_at), align=TA_RIGHT),
                ],
            ]
        ],
        colWidths=[width * 0.6, width * 0.4],
        style=[
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (0, -1), 0),
            ("RIGHTPADDING", (-1, 0), (-1, -1), 0),
        ],
    )

    customer = sale.customer
    paid = (
        f"Paid on {day(sale.paid_at)}, {sale.get_payment_method_display().lower()}"
        if sale.paid_at
        else "Not paid yet"
    )
    people = Table(
        [
            [text("Bill to", 8.5), text("Payment", 8.5)],
            [
                [
                    text(sale.customer_name, 10.5, bold=True, colour=INK),
                    text(
                        lines_of(customer.address, customer.phone, customer.email)
                        if customer
                        else ""
                    ),
                ],
                text(paid, 10.5, bold=True, colour=INK),
            ],
        ],
        colWidths=[width * 0.6, width * 0.4],
        style=[
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (0, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, 0), 1),
        ],
    )

    def number(value, **kwargs):
        return text(value, align=TA_RIGHT, **kwargs)

    head = [
        text("Product", 8.5, bold=True, colour=INK),
        number("Quantity", bold=True, colour=INK, size=8.5),
        number("Price", bold=True, colour=INK, size=8.5),
        number("Amount", bold=True, colour=INK, size=8.5),
    ]
    rows = [
        [
            [text(line.product.name, colour=INK), text(line.product.sku, 8)],
            number(f"{line.quantity:,} {line.product.unit.abbreviation}"),
            number(money(line.unit_price)),
            number(money(line.total), colour=INK),
        ]
        for line in lines
    ]
    items = Table(
        [head, *rows],
        colWidths=[width * part for part in (0.46, 0.18, 0.17, 0.19)],
        repeatRows=1,
        style=[
            ("BACKGROUND", (0, 0), (-1, 0), HexColor("#f6f8fc")),
            ("LINEBELOW", (0, 0), (-1, -1), 0.6, LINE),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 6),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ],
    )

    sums = amounts(sale, lines)
    totals = Table(
        [
            [
                number(label, bold=last, colour=INK if last else TEXT),
                number(signed_money(value), bold=last, colour=INK, size=12 if last else 9.5),
            ]
            for index, (label, value) in enumerate(sums, start=1)
            for last in [index == len(sums)]
        ],
        colWidths=[width * 0.76, width * 0.24],
    )

    story = [top, Spacer(1, 9 * mm), people, Spacer(1, 8 * mm), items, Spacer(1, 4 * mm), totals]
    if sale.note:
        story += [Spacer(1, 6 * mm), text(f"Note: {sale.note}")]
    if company.invoice_note:
        story += [Spacer(1, 10 * mm), text(company.invoice_note)]

    def page_number(canvas, document):
        canvas.setFont("Inter-Regular", 8)
        canvas.setFillColor(TEXT)
        canvas.drawRightString(
            A4[0] - 20 * mm, 11 * mm, f"{sale.number}, page {document.page}"
        )

    return build(
        story,
        A4,
        20 * mm,
        f"Invoice {sale.number}",
        onFirstPage=page_number,
        onLaterPages=page_number,
    )


def receipt(sale):
    company = Company.current()
    lines = list(sale.lines.select_related("product"))
    width = 80 * mm
    inner = width - 10 * mm

    def pair(left, right, **kwargs):
        return [text(left, **kwargs), text(right, align=TA_RIGHT, **kwargs)]

    def table(rows, line_above=False):
        rules = [
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]
        if line_above:
            rules.append(("LINEABOVE", (0, 0), (-1, 0), 0.6, INK))
        return Table(rows, colWidths=[inner * 0.66, inner * 0.34], style=rules)

    sums = amounts(sale, lines)
    story = [
        text(company.name, 12, bold=True, colour=INK, align=TA_CENTER),
        text(lines_of(company.address, company.phone), 8, align=TA_CENTER),
        Spacer(1, 3 * mm),
        table(
            [
                pair("Receipt", sale.number, size=8.5, colour=INK),
                pair(
                    "Paid",
                    date_format(timezone.localtime(sale.paid_at), "M j, Y, g:i A"),
                    size=8.5,
                ),
                pair("Served by", sale.created_by, size=8.5),
                pair("Customer", sale.customer_name, size=8.5),
            ]
        ),
        Spacer(1, 2 * mm),
        table(
            [
                pair(
                    f"{line.product.name}\n{line.quantity:,} x {money(line.unit_price)}",
                    money(line.total),
                    size=8.5,
                    colour=INK,
                )
                for line in lines
            ],
            line_above=True,
        ),
        Spacer(1, 1 * mm),
        table(
            [
                pair(label, signed_money(value), size=10, bold=True, colour=INK)
                for label, value in sums
            ]
            + [pair("Paid with", sale.get_payment_method_display(), size=8.5)],
            line_above=True,
        ),
    ]
    if company.invoice_note:
        story += [Spacer(1, 4 * mm), text(company.invoice_note, 8, align=TA_CENTER)]

    # The roll is as long as the receipt needs.
    height = sum(part.wrap(inner, 5000)[1] for part in story) + 26 * mm
    return build(story, (width, max(height, 80 * mm)), 5 * mm, f"Receipt {sale.number}")
