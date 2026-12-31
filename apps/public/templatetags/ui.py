from django import template
from django.contrib.humanize.templatetags.humanize import intcomma
from django.templatetags.static import static
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import format_html, format_html_join

register = template.Library()


@register.simple_tag
def icon(name, size=20):
    """A Lucide icon from the sprite. Decorative: pair it with visible text."""
    return format_html(
        '<svg class="icon" width="{0}" height="{0}" aria-hidden="true">'
        '<use href="{1}#{2}"></use></svg>',
        size,
        static("vendor/lucide/sprite.svg"),
        name,
    )


@register.filter
def money(value):
    """An amount in the shop's currency: $850, $12.50."""
    from apps.company.models import Company

    text = f"{abs(value):,.2f}".removesuffix(".00")
    sign = "\N{MINUS SIGN}" if value < 0 and text != "0" else ""
    return f"{sign}{Company.current().currency_symbol}{text}"


@register.filter
def when(value, style="time"):
    """A recent moment in words: "Today, 3:20 PM", "Yesterday", "Dec 27".

    "day" leaves the time out, and "sentence" is for use after other words.
    """
    moment = timezone.localtime(value)
    today = timezone.localdate()
    days = (today - moment.date()).days
    if days not in (0, 1):
        return date_format(moment, "M j" if moment.year == today.year else "M j, Y")
    name = "Yesterday" if days else "Today"
    clock = "" if days or style == "day" else date_format(moment, "g:i A")
    if style == "sentence":
        return f"{name.lower()} {clock}".strip()
    return f"{name}, {clock}" if clock else name


def signed(value):
    return f"{value:+,}".replace("-", "\N{MINUS SIGN}")


FORMATS = {
    "number": intcomma,
    "signed": signed,
    "money": money,
    "percent": lambda value: f"{value}%",
    "date": lambda value: date_format(value, "M j, Y"),
    "datetime": lambda value: date_format(timezone.localtime(value), "M j, Y, g:i A"),
}


@register.simple_tag
def cell(column, row):
    """One table cell for a Column from apps.core.tables."""
    value = column.get(row)
    if column.kind == "actions":
        links = format_html_join(
            " ",
            '<a class="btn btn-outline btn-sm" href="{}" aria-label="{} {}">{}</a>',
            ((url, label, row, label) for label, url in value),
        )
        return format_html('<td class="row-actions">{}</td>', links)
    if hasattr(value, "hour") and column.kind == "date":
        value = timezone.localtime(value)
    empty = value is None or value == ""
    content = "" if empty else FORMATS.get(column.kind, str)(value)
    if column.kind == "tag":
        content = format_html(
            '<span class="tag tag-{}">{}</span>', column.colour(row), content
        )
    if column.link and not empty and (url := column.link(row)):
        content = format_html('<a href="{}">{}</a>', url, content)
    if sub := column.get_sub(row):
        content = format_html('{}<span class="sub">{}</span>', content, sub)
    return format_html(
        '<td data-label="{}"{}><span>{}</span></td>',
        column.label,
        format_html(' class="num"') if column.is_number else "",
        content,
    )


@register.simple_tag
def total_cell(column, value):
    if value is None:
        return format_html("<td></td>")
    if isinstance(value, str):
        return format_html("<td><strong>{}</strong></td>", value)
    return format_html(
        '<td data-label="{}" class="num"><strong>{}</strong></td>',
        column.label,
        FORMATS[column.kind](value),
    )


@register.filter
def field_named(form, name):
    return form[name]
