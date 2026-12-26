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
