"""Reading a real recorded series off disk.

A generated series may be used in a test. It is never the default: a number
Vista invented cannot teach anything about a method on real data.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Series:
    """Labelled observations in the order they were recorded."""

    name: str
    labels: list[str]
    values: list[float]

    def __post_init__(self) -> None:
        if len(self.labels) != len(self.values):
            raise ValueError(
                f"{len(self.labels)} labels against {len(self.values)} values"
            )
        if not self.values:
            raise ValueError("a series needs at least one observation")

    def __len__(self) -> int:
        return len(self.values)


@dataclass(frozen=True)
class Table:
    """Several recorded columns, in the file's own order.

    A cloud is not a series: PCA and a fitted line are about how columns move
    together, so the reader hands over the columns rather than one of them.
    """

    name: str
    labels: list[str]
    columns: dict[str, list[float]]

    def __post_init__(self) -> None:
        if not self.columns:
            raise ValueError("a table needs at least one numeric column")
        lengths = {len(column) for column in self.columns.values()}
        if lengths != {len(self.labels)}:
            raise ValueError("every column must have one value per label")

    def __len__(self) -> int:
        return len(self.labels)

    def rows(self) -> list[list[float]]:
        """One list per record, in the column order given."""
        return [list(row) for row in zip(*self.columns.values())]


def read_table(
    path: str | Path, *, columns: list[str] | None = None, label: str | None = None
) -> Table:
    """Read several numeric columns of a CSV, keeping the file's own order.

    With no columns named, every column whose first row parses as a number is
    taken -- a text column (a species, a ticker) becomes the label instead of
    being silently dropped.
    """
    path = Path(path)
    with path.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise ValueError(f"{path} has no rows")
    if columns is None:
        columns = [name for name in rows[0] if _is_number(rows[0][name])]
        if not columns:
            raise ValueError(f"{path} has no numeric column; it has {', '.join(rows[0])}")
    missing = [name for name in columns if name not in rows[0]]
    if missing:
        raise ValueError(
            f"{path} has no column(s) {', '.join(missing)}; it has {', '.join(rows[0])}"
        )
    labels = [str(row[label]) for row in rows] if label else [str(i + 1) for i in range(len(rows))]
    return Table(
        name=path.stem,
        labels=labels,
        columns={name: [float(row[name]) for row in rows] for name in columns},
    )


def _is_number(text: str) -> bool:
    try:
        float(text)
    except (TypeError, ValueError):
        return False
    return True


def read_csv(path: str | Path, *, value: str, label: str | None = None) -> Series:
    """Read one column of a CSV as a series, keeping the file's own order."""
    path = Path(path)
    with path.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise ValueError(f"{path} has no rows")
    missing = {name for name in (value, label) if name and name not in rows[0]}
    if missing:
        raise ValueError(
            f"{path} has no column(s) {', '.join(sorted(missing))}; "
            f"it has {', '.join(rows[0])}"
        )
    labels = [str(row[label]) for row in rows] if label else [str(i + 1) for i in range(len(rows))]
    return Series(name=path.stem, labels=labels, values=[float(row[value]) for row in rows])
