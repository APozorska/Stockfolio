from __future__ import annotations

from decimal import Decimal

import pandas as pd

from stockfolio.portfolio.records import CashMovement, Trade


def aggregate_open_positions(positions: pd.DataFrame) -> dict[str, Decimal]:
    """Return validated open-position quantities summed by ticker."""
    if positions.empty:
        return {}
    totals = (
        positions.groupby("ticker", sort=False)["quantity"]
        .agg(lambda values: sum(values, Decimal("0")))
    )
    return dict(totals.items())


def map_cash_operations(operations: pd.DataFrame) -> tuple[tuple[Trade, ...], tuple[CashMovement, ...]]:
    """Map validated operations to typed records, preserving input order.

    Supported trades have zero fees and use USD.
    """
    trades: list[Trade] = []
    movements: list[CashMovement] = []
    for _, row in operations.iterrows():
        event_id = str(row["ID"]).strip()
        if row["Type"] in {"Stock purchase", "Stock sell"}:
            trades.append(Trade(
                event_id, row["executed_at"], row["ticker"], row["side"], row["quantity"],
                row["price_usd"], Decimal("0"),
            ))
        else:
            movements.append(CashMovement(event_id, row["event_date"], row["movement_type"], row["amount_usd"]))
    return tuple(trades), tuple(movements)
