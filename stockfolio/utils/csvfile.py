import csv
from collections.abc import Iterator
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path


def read_rows(
    path: Path, columns: tuple[str, ...], *, key_columns: tuple[str, ...] | None = None
) -> Iterator[tuple[int, dict[str, str]]]:
    """
    Read a CSV file and check it row by row.
    Blank lines are skipped. The header may list the columns in any order.

    Args:
        path: CSV file in UTF-8, with or without a byte order mark.
        columns: Exact set of expected column names.
        key_columns: Columns that must be unique together; defaults to the first of `columns`.
            An empty tuple leaves duplicate checking to the caller.

    Yields:
        (line number, row) pairs, where row maps column names to values without surrounding spaces.

    Raises:
        ValueError: Wrong columns, an empty cell, a duplicate key or broken CSV; the message names the file and line.
    """
    keys = columns[:1] if key_columns is None else key_columns
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.reader(file, strict=True)
        try:
            header = next(reader, [])
            if len(header) != len(columns) or set(header) != set(columns):
                raise ValueError(f"{path}: expected columns: {', '.join(columns)}")

            seen = set()
            for values in reader:
                if not values:
                    continue
                line = reader.line_num
                if len(values) != len(columns) or any(not value.strip() for value in values):
                    raise ValueError(f"{path}:{line}: expected a value for every column")
                row = dict(zip(header, (value.strip() for value in values)))
                if keys:
                    key = tuple(row[column] for column in keys)
                    if key in seen:
                        raise ValueError(f"{path}:{line}: duplicate {' + '.join(keys)}")
                    seen.add(key)
                yield line, row
        except csv.Error as exc:
            raise ValueError(f"{path}:{reader.line_num}: invalid CSV: {exc}") from exc


def parse_decimal(row: dict[str, str], column: str, *, allow_zero: bool = False) -> Decimal:
    """
    Parse an amount from a CSV row.

    Args:
        row: Row returned by `read_rows`.
        column: Name of the column to parse.
        allow_zero: Accept 0 as well as positive values.

    Returns:
        The exact decimal value.

    Raises:
        ValueError: The value is not a number with a decimal point, or is negative, infinite or not allowed zero.
    """
    try:
        value = Decimal(row[column])
    except InvalidOperation as exc:
        raise ValueError(f"{column} must be a decimal number (use a decimal point)") from exc
    if not value.is_finite() or value < 0 or (not allow_zero and value == 0):
        bound = "non-negative" if allow_zero else "positive"
        raise ValueError(f"{column} must be finite and {bound}")
    return value


def parse_date(value: str) -> date:
    """
    Parse a date written exactly as YYYY-MM-DD.

    Raises:
        ValueError: Another format or a date that does not exist, e.g. 2026-02-30.
    """
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("date must be YYYY-MM-DD") from exc
    if parsed.isoformat() != value:
        raise ValueError("date must be YYYY-MM-DD")
    return parsed
