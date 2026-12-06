from datetime import datetime
from pathlib import Path

from stockfolio.portfolio.broker.mapping import aggregate_open_positions, map_cash_operations
from stockfolio.portfolio.broker.normalization import parse_time_utc
from stockfolio.portfolio.broker.preprocessing import extract_broker_metadata, preprocess_broker_sheets
from stockfolio.portfolio.broker.validation import validate_broker_sheets
from stockfolio.portfolio.broker.workbook import load_broker_sheets
from stockfolio.portfolio.import_payload import PortfolioImportBatch, PositionSnapshot


def parse_broker_export(path: Path) -> PortfolioImportBatch:
    """Parse a broker workbook into normalized import records."""
    sheets = load_broker_sheets(path)
    account, snapshot_value = extract_broker_metadata(sheets)
    snapshot_at = parse_time_utc(snapshot_value, "Open Positions snapshot")
    prepared = preprocess_broker_sheets(sheets)
    positions, operations = validate_broker_sheets(prepared, snapshot_at)
    open_quantities_by_ticker = aggregate_open_positions(positions)
    trades, cash_movements = map_cash_operations(operations)
    return PortfolioImportBatch(
        account_id=account,
        trades=trades,
        cash_movements=cash_movements,
        snapshot=PositionSnapshot(snapshot_at, open_quantities_by_ticker),
    )
