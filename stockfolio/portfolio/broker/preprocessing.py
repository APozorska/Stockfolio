from __future__ import annotations

import pandas as pd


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


def _preprocess_sheet(
    sheet: pd.DataFrame,
    name: str,
    columns: tuple[str, ...],
    text_columns: tuple[str, ...],
    optional: tuple[str, ...] = (),
    *,
    summary: tuple[str, str, tuple[str, ...]] | None = None,
) -> pd.DataFrame:
    """Extract and clean a sheet's data rows while retaining Excel row numbers.

    Args:
        sheet: Raw worksheet with zero-based row indices matching the Excel row order.
        name: Worksheet name used in errors.
        columns: Required headers.
        text_columns: Columns whose text values are stripped.
        optional: Additional headers to include when present.
        summary: Optional marker column, marker text and permitted value columns.

    Returns:
        Selected data with a one-based Excel row number in the `line` column.

    Raises:
        ValueError: Required or summary columns are missing or duplicated, or a summary is malformed.
    """
    headers = sheet.map(lambda value: str(value).strip() if value is not None else "")
    matching_rows = pd.Series(True, index=sheet.index)
    for column in columns:
        matching_rows &= headers.eq(column).any(axis=1)
    if not matching_rows.any():
        raise ValueError(f"{name}: missing required columns: {', '.join(columns)}")
    header_index = matching_rows[matching_rows].index[0]
    names = headers.loc[header_index].tolist()
    if any(names.count(column) > 1 for column in columns + optional):
        raise ValueError(f"{name}:{header_index + 1}: duplicate column")

    rows = sheet.loc[header_index + 1:]
    rows = rows.loc[rows.map(_is_present).any(axis=1)]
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

    selected = [column for column in columns + optional if column in names]
    data = rows.iloc[:, [names.index(column) for column in selected]].copy()
    data.columns = selected
    data.insert(0, "line", data.index + 1)
    data = data.reset_index(drop=True)
    if not data.empty:
        for column in text_columns:
            if column in data.columns:
                mask = data[column].map(lambda value: isinstance(value, str))
                data.loc[mask, column] = data.loc[mask, column].str.strip()
    return data


def preprocess_broker_sheets(sheets: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """Extract sheet rows and normalize text without converting financial values."""
    return {
        "Open Positions": _preprocess_sheet(
            sheets["Open Positions"], "Open Positions",
            ("Instrument/Position", "Ticker", "Category", "Type", "Volume"),
            ("Instrument/Position", "Ticker", "Category", "Type"),
        ),
        "Closed Positions": _preprocess_sheet(
            sheets["Closed Positions"], "Closed Positions",
            ("Ticker", "Category", "Type", "Volume", "Open Price", "Open Time (UTC)", "Close Price",
             "Close Time (UTC)", "Commission", "Swap", "Rollover", "Open Conversion Rate",
             "Close Conversion Rate", "Position ID"),
            ("Ticker", "Category", "Type", "Position ID"),
            summary=("Instrument", "Profit/Loss", ("Profit/Loss", "Gross Profit")),
        ),
        "Cash Operations": _preprocess_sheet(
            sheets["Cash Operations"], "Cash Operations",
            ("Type", "Ticker", "Category", "Time", "Amount", "ID", "Comment", "Position ID"),
            ("Type", "Ticker", "Category", "ID", "Comment", "Position ID", "Currency"),
            ("Currency",), summary=("Type", "Total", ("Amount",)),
        ),
    }
