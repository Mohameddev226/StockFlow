"""Tables described once, then used for the page and for the Excel file."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


def resolve(source, row):
    """``source`` is a function of the row, or a path such as "product.name"."""
    if callable(source):
        return source(row)
    value = row
    for part in source.split("."):
        value = value[part] if isinstance(value, dict) else getattr(value, part, None)
        if callable(value):
            value = value()
    return value


@dataclass(frozen=True)
class Column:
    label: str
    value: str | Callable
    # text, number, signed, money, percent, date, datetime, tag or actions
    kind: str = "text"
    link: Callable | None = None
    # Smaller second line. ``sub_label`` makes it a column of its own in Excel.
    sub: str | Callable | None = None
    sub_label: str = ""
    # For tags: a function of the row that returns green, amber, red or grey.
    colour: Callable | None = None

    @property
    def is_number(self):
        return self.kind in {"number", "signed", "money", "percent"}

    def get(self, row):
        return resolve(self.value, row)

    def get_sub(self, row):
        return resolve(self.sub, row) if self.sub else ""


def Actions(*links):
    """A last column of buttons. Each link is a function: row -> (label, url)."""
    return Column(
        "Actions",
        lambda row: [link for link in (make(row) for make in links) if link],
        kind="actions",
    )


@dataclass
class Table:
    columns: list[Column]
    rows: Any
    totals: dict[str, Any] = field(default_factory=dict)
    total_label: str = "Total"

    def __post_init__(self):
        self.columns = [column for column in self.columns if column]

    @property
    def total_cells(self):
        """One cell per column, the first of them with the label."""
        if not self.totals:
            return []
        return [
            (column, self.total_label if index == 0 else self.totals.get(column.label))
            for index, column in enumerate(self.columns)
        ]
