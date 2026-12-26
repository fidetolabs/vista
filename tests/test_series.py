from pathlib import Path

import pytest

from vista.series import Series, read_csv

NILE = Path(__file__).resolve().parent.parent / "data" / "nile.csv"


def test_the_shipped_series_is_the_real_recorded_one():
    series = read_csv(NILE, value="value", label="time")
    assert len(series) == 100
    assert series.labels[0] == "1871" and series.labels[-1] == "1970"
    assert series.values[0] == 1120.0


def test_a_missing_column_names_the_columns_that_exist():
    with pytest.raises(ValueError, match="has no column"):
        read_csv(NILE, value="close")


def test_labels_and_values_must_agree():
    with pytest.raises(ValueError, match="2 labels against 1 values"):
        Series(name="x", labels=["a", "b"], values=[1.0])
