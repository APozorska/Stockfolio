from __future__ import annotations

from decimal import Decimal

import pandas as pd

TRADE_COLUMNS = ("execution_id", "executed_at", "ticker", "side", "quantity", "price_usd", "fee_usd")
CASH_COLUMNS = ("event_id", "date", "type", "amount_usd")


def aggregate_open_positions(positions: pd.DataFrame) -> pd.DataFrame:
    """Sum validated open-position quantities by ticker."""
    if positions.empty:
        return pd.DataFrame(columns=("ticker", "quantity"), dtype=object)
    return (
        positions.groupby("ticker", sort=False)["quantity"]
        .agg(lambda values: sum(values, Decimal("0")))
        .reset_index()
    )


def map_cash_operations(operations: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Map validated operations into trade and cash movement tables.

    Preserve input order within each table. Supported trades have zero fees and use USD.
    """
    if operations.empty:
        return pd.DataFrame(columns=TRADE_COLUMNS, dtype=object), pd.DataFrame(columns=CASH_COLUMNS, dtype=object)

    ids = operations["ID"].map(lambda value: str(value).strip())
    is_trade = operations["Type"].isin(("Stock purchase", "Stock sell"))

    trades = operations.loc[is_trade, ["executed_at", "ticker", "side", "quantity", "price_usd"]].copy()
    trades.insert(0, "execution_id", ids.loc[is_trade])
    trades["fee_usd"] = Decimal("0")

    movements = operations.loc[~is_trade, ["event_date", "movement_type", "amount_usd"]].copy()
    movements.columns = ["date", "type", "amount_usd"]
    movements.insert(0, "event_id", ids.loc[~is_trade])
    return trades, movements
