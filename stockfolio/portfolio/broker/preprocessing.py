from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from collections.abc import Callable, Iterator

import pandas as pd


_observer: ContextVar[Callable[[str, pd.DataFrame, bool], None] | None] = ContextVar(
    "broker_stage_observer", default=None,
)


@contextmanager
def _observe_stages(callback: Callable[[str, pd.DataFrame, bool], None]) -> Iterator[None]:
    """Observe copies of intermediate frames without changing production results."""
    token = _observer.set(callback)
    try:
        yield
    finally:
        _observer.reset(token)


def _observe(label: str, frame: pd.DataFrame, raw: bool = False) -> None:
    callback = _observer.get()
    if callback is not None:
        callback(label, frame.copy(deep=True), raw)


def _is_present(value: object) -> bool:
    """Return whether a cell is neither None nor an empty string."""
    return value is not None and value != ""


def _metadata(sheet: pd.DataFrame, sheet_name: str, label: str) -> object:
    """Return the first nonempty cell to the right of a metadata label.

    Return None if the label has no value and raise ValueError if the label is absent.
    """
    matches = sheet.map(lambda cell: isinstance(cell, str) and cell.strip().casefold() == label.casefold())
    matching_rows = matches.any(axis=1)
    if not matching_rows.any():
        raise ValueError(f"{sheet_name}: missing {label}")
    row_index = matching_rows[matching_rows].index[0]
    matching_columns = matches.loc[row_index]
    column_index = matching_columns[matching_columns].index[0]
    values = sheet.loc[row_index].iloc[sheet.columns.get_loc(column_index) + 1:]
    values = values[values.map(_is_present)]
    return values.iloc[0] if not values.empty else None


def extract_broker_metadata(sheets: dict[str, pd.DataFrame]) -> tuple[str, object]:
    """Extract the consistent account number and raw open-position snapshot value.

    Raises:
        ValueError: An account number or snapshot label is missing, or accounts differ.
    """
    accounts = []
    for name in ("Closed Positions", "Cash Operations", "Open Positions"):
        value = _metadata(sheets[name], name, "Account number")
        if value is None or not str(value).strip():
            raise ValueError(f"{name}: missing account number")
        accounts.append(str(value).strip())
    if len(set(accounts)) != 1:
        raise ValueError("Workbook sheets have different account numbers")
    snapshot_value = _metadata(sheets["Open Positions"], "Open Positions", "Data as of report generated")
    return accounts[0], snapshot_value


def _find_header(
    sheet: pd.DataFrame, name: str, columns: tuple[str, ...], optional: tuple[str, ...],
) -> tuple[object, list[str]]:
    """Find the first matching header and reject duplicate selected columns."""
    headers = sheet.map(lambda value: str(value).strip() if value is not None else "")
    _observe(f"{name}: temporary stripped cells for header discovery", headers, raw=True)
    matching_rows = pd.Series(True, index=sheet.index)
    for column in columns:
        matching_rows &= headers.eq(column).any(axis=1)
    if not matching_rows.any():
        raise ValueError(f"{name}: missing required columns: {', '.join(columns)}")
    header_index = matching_rows[matching_rows].index[0]
    names = headers.loc[header_index].tolist()
    if any(names.count(column) > 1 for column in columns + optional):
        raise ValueError(f"{name}:{header_index + 1}: duplicate column")
    return header_index, names


def _remove_summary(
    rows: pd.DataFrame, name: str, names: list[str], summary: tuple[str, str, tuple[str, ...]] | None,
) -> pd.DataFrame:
    """Validate and remove an optional final summary without interpreting its values."""
    if summary is not None:
        marker_column, marker, allowed_columns = summary
        if marker_column in names:
            marker_values = rows.iloc[:, names.index(marker_column)]
            is_summary = marker_values.map(
                lambda value: isinstance(value, str) and value.strip().casefold() == marker.casefold()
            )
            if is_summary.any():
                summary_index = is_summary[is_summary].index[0]
                summary_columns = (marker_column, *allowed_columns)
                if any(names.count(column) != 1 for column in summary_columns):
                    raise ValueError(f"{name}:{summary_index + 1}: missing or duplicate summary column")
                summary_indexes = {names.index(column) for column in summary_columns}
                extra = rows.loc[summary_index].iloc[
                    [index for index in range(len(names)) if index not in summary_indexes]
                ]
                if extra.map(_is_present).any():
                    raise ValueError(f"{name}:{summary_index + 1}: unexpected data in summary")
                after = rows.loc[rows.index > summary_index]
                if not after.empty:
                    raise ValueError(f"{name}:{after.index[0] + 1}: data after summary")
                rows = rows.loc[rows.index < summary_index]
    _observe(f"{name}: summary validated and removed", rows, raw=True)
    return rows


def _sheet_rules(name: str) -> tuple:
    """Return the production column and summary rules for one sheet."""
    if name == "Open Positions":
        return (
            ("Instrument/Position", "Ticker", "Category", "Type", "Volume"),
            ("Instrument/Position", "Ticker", "Category", "Type"), (), None,
        )
    if name == "Closed Positions":
        return (
            ("Ticker", "Category", "Type", "Volume", "Open Price", "Open Time (UTC)", "Close Price",
             "Close Time (UTC)", "Commission", "Swap", "Rollover", "Open Conversion Rate",
             "Close Conversion Rate", "Position ID"),
            ("Ticker", "Category", "Type", "Position ID"), (),
            ("Instrument", "Profit/Loss", ("Profit/Loss", "Gross Profit")),
        )
    if name == "Cash Operations":
        return (
            ("Type", "Ticker", "Category", "Time", "Amount", "ID", "Comment", "Position ID"),
            ("Type", "Ticker", "Category", "ID", "Comment", "Position ID", "Currency"),
            ("Currency",), ("Type", "Total", ("Amount",)),
        )
    raise KeyError(name)


def discover_sheet_header(sheet: pd.DataFrame, name: str) -> tuple[object, list[str]]:
    """Find the sheet's required header, rejecting missing or duplicate columns."""
    columns, _, optional, _ = _sheet_rules(name)
    return _find_header(sheet, name, columns, optional)


def sheet_rows_below_header(sheet: pd.DataFrame, name: str, header_index: object) -> pd.DataFrame:
    """Return rows below the header, retaining zero-based Excel indices."""
    rows = sheet.loc[header_index + 1:]
    _observe(f"{name}: rows below header", rows, raw=True)
    return rows


def name_sheet_columns(rows: pd.DataFrame, name: str, names: list[str]) -> pd.DataFrame:
    """Name all columns without altering the source sheet or losing duplicate labels."""
    rows = rows.copy()
    rows.columns = names
    _observe(f"{name}: all columns named", rows, raw=True)
    return rows


def remove_empty_sheet_rows(rows: pd.DataFrame, name: str) -> pd.DataFrame:
    """Remove completely empty rows without changing their indices."""
    rows = rows.loc[rows.map(_is_present).any(axis=1)]
    _observe(f"{name}: empty rows removed", rows, raw=True)
    return rows


def remove_sheet_summary(rows: pd.DataFrame, name: str, names: list[str]) -> pd.DataFrame:
    """Validate and remove the sheet's optional summary."""
    return _remove_summary(rows, name, names, _sheet_rules(name)[3])


def select_sheet_columns(rows: pd.DataFrame, name: str, names: list[str]) -> pd.DataFrame:
    """Select the production columns by position without converting values."""
    columns, _, optional, _ = _sheet_rules(name)
    selected = [column for column in columns + optional if column in names]
    data = rows.iloc[:, [names.index(column) for column in selected]].copy()
    data.columns = selected
    _observe(f"{name}: selected and named columns", data)
    return data


def add_excel_lines(data: pd.DataFrame, name: str) -> pd.DataFrame:
    """Add one-based Excel line numbers and reset the frame index."""
    data.insert(0, "line", data.index + 1)
    data = data.reset_index(drop=True)
    _observe(f"{name}: Excel line and reset index", data)
    return data


def strip_sheet_text(data: pd.DataFrame, name: str) -> pd.DataFrame:
    """Strip the sheet's selected text columns in place."""
    _, text_columns, _, _ = _sheet_rules(name)
    if not data.empty:
        for column in text_columns:
            if column in data.columns:
                mask = data[column].map(lambda value: isinstance(value, str))
                data.loc[mask, column] = data.loc[mask, column].str.strip()
    _observe(f"{name}: selected text stripped", data)
    return data


def preprocess_broker_sheets(sheets: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Extract sheet rows and normalize text without converting financial values."""
    prepared = {}
    for name in ("Open Positions", "Closed Positions", "Cash Operations"):
        sheet = sheets[name]
        header, names = discover_sheet_header(sheet, name)
        rows = sheet_rows_below_header(sheet, name, header)
        rows = name_sheet_columns(rows, name, names)
        rows = remove_empty_sheet_rows(rows, name)
        rows = remove_sheet_summary(rows, name, names)
        data = select_sheet_columns(rows, name, names)
        data = add_excel_lines(data, name)
        prepared[name] = strip_sheet_text(data, name)
    return prepared
