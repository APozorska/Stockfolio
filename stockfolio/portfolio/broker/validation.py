from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

import pandas as pd

from stockfolio.portfolio.broker.normalization import (
    CASH_TYPES,
    TRADE_COMMENT,
    decimal_value,
    normalize_ticker,
    parse_time_utc,
)


def _reject_invalid(data: pd.DataFrame, invalid: pd.Series, sheet: str, message: str) -> None:
    """Raise a sheet- and row-specific ValueError for the first invalid row."""
    if invalid.any():
        line = data.loc[invalid, "line"].iloc[0]
        raise ValueError(f"{sheet}:{line}: {message}")


def _text_values(values: pd.Series) -> pd.Series:
    """Return stripped text values, replacing None with an empty string."""
    return values.map(lambda value: "" if value is None else str(value).strip())


class _PositionTickerRegistry:
    """Track position-to-ticker associations across the broker sheets."""

    def __init__(self) -> None:
        """Initialize an empty position-to-ticker registry."""
        self._position_tickers: dict[str, str] = {}

    def remember(self, position_id: str, ticker: str, label: str) -> None:
        """Record a position ticker or reject a conflicting association."""
        previous = self._position_tickers.get(position_id)
        if previous is not None and previous != ticker:
            raise ValueError(f"{label}: position ID refers to different tickers")
        self._position_tickers[position_id] = ticker


@dataclass(frozen=True)
class _CashOperationContext:
    label: str
    position_id: str | None
    kind: str
    when: datetime
    amount: Decimal


def validate_open_positions(data: pd.DataFrame, registry: _PositionTickerRegistry) -> pd.DataFrame:
    """Validate grouped positions and return their normalized detail rows.

    The input frame gains group and ticker columns; the registry records position IDs.
    Quantities remain Decimal, and group totals must match their detail rows.
    """
    if data.empty:
        return data
    validate_open_groups(data)
    resolve_open_tickers(data)
    return validate_open_quantities(data, registry)


def validate_open_groups(data: pd.DataFrame) -> pd.DataFrame:
    """Validate open-position eligibility and add group and position IDs."""
    if data.empty:
        return data
    sheet_name = "Open Positions"
    category = _text_values(data["Category"]).str.upper()
    _reject_invalid(data, category.ne("") & category.ne("STOCK"), sheet_name, "unsupported instrument category")
    is_group = _text_values(data["Type"]).eq("")
    has_ticker = data["Ticker"].map(bool)
    _reject_invalid(data, is_group & (~data["Instrument/Position"].map(bool) | ~has_ticker),
                    sheet_name, "unrecognized position group")
    _reject_invalid(data, is_group & category.ne("STOCK"), sheet_name, "position group must identify a stock")
    _reject_invalid(data, ~is_group & _text_values(data["Type"]).str.upper().ne("BUY"),
                    sheet_name, "unsupported position type")

    data["group"] = is_group.cumsum()
    data["position_id"] = data["Instrument/Position"].map(lambda value: str(value or "").strip())
    position_ids = data.loc[~is_group, "position_id"]
    duplicates = position_ids.duplicated().reindex(data.index, fill_value=False)
    _reject_invalid(data, ~is_group & (data["position_id"].eq("") | duplicates),
                    sheet_name, "missing or duplicate position ID")
    return data


def resolve_open_tickers(data: pd.DataFrame) -> pd.DataFrame:
    """Normalize open tickers and inherit the enclosing group ticker."""
    if data.empty:
        return data
    sheet_name = "Open Positions"
    category = _text_values(data["Category"]).str.upper()
    is_group = _text_values(data["Type"]).eq("")
    has_ticker = data["Ticker"].map(bool)
    data["ticker"] = None
    data.loc[has_ticker, "ticker"] = data.loc[has_ticker].apply(
        lambda row: normalize_ticker(row["Ticker"], f"{sheet_name}:{row['line']}"), axis=1,
    )
    group_ticker = data["ticker"].where(is_group).ffill()
    missing_ticker = ~has_ticker & group_ticker.isna()
    mismatched_ticker = has_ticker & group_ticker.notna() & data["ticker"].ne(group_ticker)
    _reject_invalid(data, ~is_group & (missing_ticker | mismatched_ticker),
                    sheet_name, "position ticker does not match its group")
    _reject_invalid(data, ~is_group & data["group"].eq(0) & category.ne("STOCK"),
                    sheet_name, "position must identify a stock")
    data["ticker"] = data["ticker"].where(has_ticker, group_ticker)
    return data


def validate_open_quantities(data: pd.DataFrame, registry: _PositionTickerRegistry) -> pd.DataFrame:
    """Validate Decimal quantities and group totals, recording detail position IDs."""
    if data.empty:
        return data
    sheet_name = "Open Positions"
    is_group = _text_values(data["Type"]).eq("")
    positions = data.loc[~is_group].copy()
    if not positions.empty:
        positions["quantity"] = positions.apply(
            lambda row: decimal_value(row["Volume"], f"{sheet_name}:{row['line']} volume"), axis=1,
        )
        _reject_invalid(positions, positions["quantity"].le(Decimal("0")), sheet_name, "volume must be positive")
        positions.apply(
            lambda row: registry.remember(row["position_id"], row["ticker"], f"{sheet_name}:{row['line']}"),
            axis=1,
        )
    groups = data.loc[is_group].copy()
    if not groups.empty:
        totals = (
            positions.groupby("group", sort=False)["quantity"].agg(lambda values: sum(values, Decimal("0")))
            if not positions.empty else {}
        )
        groups["total"] = groups["group"].map(totals)
        has_expected = ~groups["Volume"].isin([None, ""])
        groups["expected"] = None
        if has_expected.any():
            groups.loc[has_expected, "expected"] = groups.loc[has_expected].apply(
                lambda row: decimal_value(row["Volume"], f"{sheet_name}:{row['line']}"), axis=1,
            )
        _reject_invalid(groups, groups["total"].isna() | (has_expected & groups["total"].ne(groups["expected"])),
                        sheet_name, "position group does not match its detail rows")
    return positions


def validate_closed_positions(
    data: pd.DataFrame, snapshot_at: datetime, registry: _PositionTickerRegistry,
) -> None:
    """Validate closed stock positions and record their position IDs.

    Reject unsupported fees or conversions and closing times after the snapshot.
    The input frame gains a normalized ticker column.
    """
    if data.empty:
        return
    validate_closed_eligibility(data)
    validate_closed_numbers(data)
    validate_closed_times_and_registry(data, snapshot_at, registry)


def validate_closed_eligibility(data: pd.DataFrame) -> pd.DataFrame:
    """Validate closed-position eligibility and normalize tickers."""
    if data.empty:
        return data
    sheet_name = "Closed Positions"
    invalid = (
        _text_values(data["Type"]).str.upper().ne("BUY")
        | _text_values(data["Category"]).str.upper().ne("STOCK")
        | _text_values(data["Position ID"]).eq("")
    )
    _reject_invalid(data, invalid, sheet_name, "unsupported or incomplete closed position")
    data["ticker"] = data.apply(
        lambda row: normalize_ticker(row["Ticker"], f"{sheet_name}:{row['line']}"), axis=1,
    )
    return data


def validate_closed_numbers(data: pd.DataFrame) -> pd.DataFrame:
    """Validate closed-position fees, conversions, quantities and prices."""
    if data.empty:
        return data
    sheet_name = "Closed Positions"
    for name in ("Commission", "Swap", "Rollover", "Open Conversion Rate", "Close Conversion Rate"):
        present = ~data[name].isin([None, ""])
        if not present.any():
            continue
        values = data.loc[present].apply(
            lambda row: decimal_value(row[name], f"{sheet_name}:{row['line']} {name}"), axis=1,
        )
        expected = 0 if name in {"Commission", "Swap", "Rollover"} else 1
        message = f"nonzero {name} is not supported" if expected == 0 else "currency conversion is not supported"
        _reject_invalid(data.loc[present], values.ne(expected), sheet_name, message)
    for name in ("Volume", "Open Price", "Close Price"):
        values = data.apply(lambda row: decimal_value(row[name], f"{sheet_name}:{row['line']} {name}"), axis=1)
        _reject_invalid(data, values.le(Decimal("0")), sheet_name, f"{name} must be positive")
    return data


def validate_closed_times_and_registry(
    data: pd.DataFrame, snapshot_at: datetime, registry: _PositionTickerRegistry,
) -> pd.DataFrame:
    """Validate closed UTC time ordering and record position IDs."""
    if data.empty:
        return data
    sheet_name = "Closed Positions"

    def valid_times(row: pd.Series) -> bool:
        """Return whether the position's UTC times are ordered within the snapshot."""
        label = f"{sheet_name}:{row['line']}"
        opened = parse_time_utc(row["Open Time (UTC)"], f"{label} open time")
        closed = parse_time_utc(row["Close Time (UTC)"], f"{label} close time")
        return opened <= closed <= snapshot_at

    invalid_times = ~data.apply(valid_times, axis=1)
    _reject_invalid(data, invalid_times, sheet_name, "invalid closed position times")
    data.apply(
        lambda row: registry.remember(str(row["Position ID"]).strip(), row["ticker"], f"{sheet_name}:{row['line']}"),
        axis=1,
    )
    return data


def validate_cash_operations(
    data: pd.DataFrame, snapshot_at: datetime, registry: _PositionTickerRegistry,
) -> pd.DataFrame:
    """Validate cash operations and add parsed values without losing precision.

    Events after the snapshot are rejected, and position IDs are checked against the registry.
    Monetary amounts, execution quantities and prices remain Decimal values in USD.
    """
    if data.empty:
        return data
    validate_cash_structure(data)
    return parse_cash_operations(data, snapshot_at, registry)


def validate_cash_structure(data: pd.DataFrame) -> pd.DataFrame:
    """Validate operation IDs, kinds, currency and structural position constraints."""
    if data.empty:
        return data
    sheet_name = "Cash Operations"
    ids = _text_values(data["ID"])
    _reject_invalid(data, ids.eq(""), sheet_name, "missing ID")
    _reject_invalid(data, ids.duplicated(), sheet_name, "duplicate ID")
    kinds = _text_values(data["Type"])
    unsupported = ~kinds.isin({"Stock purchase", "Stock sell", "Transfer", *CASH_TYPES})
    if unsupported.any():
        _reject_invalid(data, unsupported, sheet_name, f"unsupported operation {kinds[unsupported].iloc[0]!r}")
    if "Currency" in data.columns:
        currency = _text_values(data["Currency"]).str.upper()
        _reject_invalid(data, currency.ne("") & currency.ne("USD"), sheet_name, "currency is not USD")
    non_position = kinds.isin({"Transfer", "Free funds interest", "Free funds interest tax"})
    invalid = non_position & _text_values(data["Position ID"]).ne("")
    if invalid.any():
        kind = kinds[invalid].iloc[0]
        _reject_invalid(data, invalid, sheet_name, f"{kind} must not have a position ID")
    return data


def parse_cash_operations(
    data: pd.DataFrame, snapshot_at: datetime, registry: _PositionTickerRegistry,
) -> pd.DataFrame:
    """Parse operations in row order, preserving registry side effects."""
    if data.empty:
        return data
    parsed = data.apply(lambda row: _validate_cash_operation(row, snapshot_at, registry), axis=1)
    parsed_columns = pd.DataFrame(parsed.tolist(), index=data.index, dtype=object)
    return pd.concat([data, parsed_columns], axis=1)


def _validate_cash_operation(
    row: pd.Series, snapshot_at: datetime, registry: _PositionTickerRegistry,
) -> dict[str, object]:
    """Validate one operation and return fields needed for mapping."""
    context = _cash_operation_context(row, snapshot_at, registry)
    parsed = {
        "executed_at": context.when,
        "amount_usd": context.amount,
        "event_date": context.when.date(),
        "ticker": None,
        "side": None,
        "quantity": None,
        "price_usd": None,
        "movement_type": None,
    }
    parsed.update(_cash_operation_details(row, context, registry))
    return parsed


def _cash_operation_context(
    row: pd.Series, snapshot_at: datetime, registry: _PositionTickerRegistry,
) -> _CashOperationContext:
    """Extract and validate the fields shared by every cash-operation kind."""
    label = f"Cash Operations:{row['line']}"
    position_id = row["Position ID"]
    position_id = None if position_id is None or not str(position_id).strip() else str(position_id).strip()
    kind = str(row["Type"]).strip()
    if position_id is not None and row["Ticker"] not in (None, ""):
        registry.remember(position_id, normalize_ticker(row["Ticker"], label), label)
    when = parse_time_utc(row["Time"], f"{label} time")
    if when > snapshot_at:
        raise ValueError(f"{label}: event is later than the open-position snapshot")
    amount = decimal_value(row["Amount"], f"{label} amount")
    if not amount:
        raise ValueError(f"{label}: amount must be nonzero")
    return _CashOperationContext(label, position_id, kind, when, amount)


def _cash_operation_details(
    row: pd.Series, context: _CashOperationContext, registry: _PositionTickerRegistry,
) -> dict[str, object]:
    """Parse fields specific to a trade, transfer or cash event."""
    if context.kind in {"Stock purchase", "Stock sell"}:
        return _parse_trade(row, context.label, context.kind, context.amount)
    if context.kind == "Transfer":
        return {"movement_type": "DEPOSIT" if context.amount > 0 else "WITHDRAWAL"}

    event_date = context.when.date()
    if context.kind == "SEC fee":
        event_date = _parse_sec_fee(row, context.label, context.position_id, context.when, registry)
    if context.kind in {"Dividend", "Withholding tax"}:
        _check_income_comment(row, context.label, context.position_id, registry)
    return {"event_date": event_date, "movement_type": CASH_TYPES[context.kind]}


def _parse_trade(row: pd.Series, label: str, kind: str, amount: Decimal) -> dict[str, object]:
    """Return the ticker, side, quantity and price of a stock purchase or sale.

    The comment must match the operation's direction, and the cash amount must equal
    the signed quantity times price exactly, so fees or conversions are rejected. The
    optional ticker in the comment must match the Ticker column. For a partial fill,
    the traded quantity before `/` must not exceed the positive order volume after it.
    """
    comment = str(row["Comment"]).strip().upper()
    match = TRADE_COMMENT.fullmatch(comment)
    direction = "OPEN" if kind == "Stock purchase" else "CLOSE"
    if not match or match["direction"] != direction or str(row["Category"]).strip().upper() != "STOCK":
        raise ValueError(f"{label}: unsupported trade comment or category")
    if row["Ticker"] is None or not str(row["Ticker"]).strip():
        raise ValueError(f"{label}: trade ticker is missing")
    ticker = normalize_ticker(row["Ticker"], label)
    if match["ticker"] is not None and ticker != normalize_ticker(match["ticker"], label):
        raise ValueError(f"{label}: ticker does not match comment")
    quantity, price = Decimal(match["quantity"]), Decimal(match["price"])
    if quantity <= 0:
        raise ValueError(f"{label}: trade quantity must be positive")
    if price <= 0:
        raise ValueError(f"{label}: trade price must be positive")
    if match["volume"] is not None:
        order_volume = Decimal(match["volume"])
        if order_volume <= 0:
            raise ValueError(f"{label}: order volume must be positive")
        if quantity > order_volume:
            raise ValueError(f"{label}: quantity exceeds order volume")
    gross = quantity * price
    if amount != (-gross if direction == "OPEN" else gross):
        raise ValueError(f"{label}: cash amount does not match trade; fees or conversion may be present")
    return {"ticker": ticker, "side": "BUY" if direction == "OPEN" else "SELL",
            "quantity": quantity, "price_usd": price}


def _parse_sec_fee(
    row: pd.Series, label: str, position_id: str | None, when: datetime, registry: _PositionTickerRegistry,
) -> date:
    """Return the sale date from an SEC fee comment, not after the fee's posting time.

    The comment ticker is recorded for the position ID and must match the Ticker column.
    """
    match = re.fullmatch(r"Sec Fee adj ([A-Z][A-Z.]*\.US) (\d{8})", str(row["Comment"]).strip())
    if not match:
        raise ValueError(f"{label}: unsupported SEC fee comment")
    fee_ticker = normalize_ticker(match[1], label)
    if position_id is not None:
        registry.remember(position_id, fee_ticker, label)
    if row["Ticker"] not in (None, "") and normalize_ticker(row["Ticker"], label) != fee_ticker:
        raise ValueError(f"{label}: SEC fee ticker does not match comment")
    try:
        event_date = datetime.strptime(match[2], "%Y%m%d").date()
    except ValueError as exc:
        raise ValueError(f"{label}: invalid SEC fee sale date") from exc
    if event_date > when.date():
        raise ValueError(f"{label}: SEC fee sale date is after its posting")
    return event_date


def _check_income_comment(
    row: pd.Series, label: str, position_id: str | None, registry: _PositionTickerRegistry,
) -> None:
    """Require a dividend or withholding comment confirming a USD ticker that matches the row.

    The comment ticker is recorded for the position ID.
    """
    match = re.match(r"^([A-Z][A-Z.]*\.US) USD ", str(row["Comment"]).strip())
    if not match:
        raise ValueError(f"{label}: currency or ticker is not confirmed in comment")
    comment_ticker = normalize_ticker(match[1], label)
    if position_id is not None:
        registry.remember(position_id, comment_ticker, label)
    if row["Ticker"] not in (None, "") and normalize_ticker(row["Ticker"], label) != comment_ticker:
        raise ValueError(f"{label}: ticker does not match comment")


def validate_broker_sheets(
    sheets: dict[str, pd.DataFrame], snapshot_at: datetime,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Validate the sheets and shared position IDs through the UTC snapshot.

    Returns:
        Validated open-position detail rows and parsed cash operations.
    """
    registry = _PositionTickerRegistry()
    positions = validate_open_positions(sheets["Open Positions"], registry)
    validate_closed_positions(sheets["Closed Positions"], snapshot_at, registry)
    operations = validate_cash_operations(sheets["Cash Operations"], snapshot_at, registry)
    return positions, operations
