from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from stockfolio.utils.csvfile import parse_date, parse_decimal, read_rows

COLUMNS = ("id", "name", "amount")


def write_csv(tmp_path: Path, text: str) -> Path:
    """Write `text` to data.csv in `tmp_path` and return its path."""
    path = tmp_path / "data.csv"
    path.write_text(text, encoding="utf-8")
    return path


def test_reads_rows(tmp_path):
    """Values are trimmed, blank lines skipped, and each row keeps its real line number in the file."""
    path = write_csv(tmp_path, "amount,id,name\n 1.5 ,a,x\n\n2,b,y\n")

    assert list(read_rows(path, COLUMNS)) == [
        (2, {"amount": "1.5", "id": "a", "name": "x"}),
        (4, {"amount": "2", "id": "b", "name": "y"}),
    ]


def test_reads_empty_file_with_bom(tmp_path):
    """A file saved by Excel with a byte order mark and no rows is valid and empty."""
    path = tmp_path / "data.csv"
    path.write_text("id,name,amount\n", encoding="utf-8-sig")
    assert list(read_rows(path, COLUMNS)) == []


@pytest.mark.parametrize("text, error", [
    ("id,name\n", "expected columns: id, name, amount"),
    ("id,name,amount\na,x,1\nb,,2\n", ":3: expected a value for every column"),
    ("id,name,amount\na,x,1\na,y,2\n", ":3: duplicate id"),
    ('id,name,amount\na,"x,1\n', "invalid CSV"),
])
def test_rejects_invalid_files(tmp_path, text, error):
    """Wrong columns, an empty cell, a duplicate key and a broken quote are reported with the line number."""
    with pytest.raises(ValueError, match=error):
        list(read_rows(write_csv(tmp_path, text), COLUMNS))


def test_multi_column_key(tmp_path):
    """With a two-column key, only a row repeating both values is a duplicate."""
    path = write_csv(tmp_path, "id,name,amount\na,x,1\na,y,2\na,x,3\n")
    with pytest.raises(ValueError, match=r":4: duplicate id \+ name"):
        list(read_rows(path, COLUMNS, key_columns=("id", "name")))


@pytest.mark.parametrize("value, allow_zero, expected", [
    ("12.50", False, Decimal("12.50")),
    ("0", True, Decimal("0")),
])
def test_parse_decimal_accepts_valid_numbers(value, allow_zero, expected):
    """A positive amount is kept exact; zero is accepted only when allowed."""
    assert parse_decimal({"amount": value}, "amount", allow_zero=allow_zero) == expected


@pytest.mark.parametrize("value, error", [
    ("12,50", "use a decimal point"),
    ("0", "finite and positive"),
    ("-1", "finite and positive"),
    ("Infinity", "finite and positive"),
])
def test_parse_decimal_rejects_invalid_numbers(value, error):
    """A decimal comma, zero, a negative value and infinity are rejected with the column name."""
    with pytest.raises(ValueError, match=f"amount must be .*{error}"):
        parse_decimal({"amount": value}, "amount")


def test_parse_date():
    """Only real dates written as YYYY-MM-DD are accepted."""
    assert parse_date("2026-11-20") == date(2026, 11, 20)
    for value in ("2026-02-30", "20.11.2026", "20261120"):
        with pytest.raises(ValueError, match="date must be YYYY-MM-DD"):
            parse_date(value)
