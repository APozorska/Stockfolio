from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from stockfolio.portfolio.broker.mapping import aggregate_open_positions, map_cash_operations
from stockfolio.portfolio.broker.normalization import parse_time_utc
from stockfolio.portfolio.broker.preprocessing import extract_broker_metadata, preprocess_broker_sheets
from stockfolio.portfolio.broker.validation import validate_broker_sheets
from stockfolio.portfolio.broker.workbook import load_broker_sheets
from stockfolio.portfolio.records import CashMovement, Trade


@dataclass(frozen=True)
class BrokerExport:
    """Validated broker operations and open quantities by ticker."""

    account: str
    snapshot_at: datetime
    open_quantities_by_ticker: dict[str, Decimal]
    trades: tuple[Trade, ...]
    cash_movements: tuple[CashMovement, ...]


def read_broker_export(path: Path) -> BrokerExport:
    """Parse a broker workbook; reject unsupported or ambiguous records."""
    sheets = load_broker_sheets(path)
    account, snapshot_value = extract_broker_metadata(sheets)
    snapshot_at = parse_time_utc(snapshot_value, "Open Positions snapshot")
    prepared = preprocess_broker_sheets(sheets)
    positions, operations = validate_broker_sheets(prepared, snapshot_at)
    open_positions = aggregate_open_positions(positions)
    trade_table, cash_table = map_cash_operations(operations)
    return BrokerExport(
        account=account,
        snapshot_at=snapshot_at,
        open_quantities_by_ticker=dict(open_positions.itertuples(index=False, name=None)),
        trades=tuple(map(lambda row: Trade(*row), trade_table.itertuples(index=False, name=None))),
        cash_movements=tuple(map(lambda row: CashMovement(*row), cash_table.itertuples(index=False, name=None))),
    )
