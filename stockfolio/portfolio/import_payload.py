from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from stockfolio.portfolio.records import CashMovement, Trade


@dataclass(frozen=True)
class PositionSnapshot:
    """Open-position quantities reported by a source at a specific time.

    Attributes:
        as_of: Offset-aware timestamp used to select the ledger state to compare.
        quantities_by_ticker: Exact open share counts at that time.
    """

    as_of: datetime
    quantities_by_ticker: dict[str, Decimal]


@dataclass(frozen=True)
class PortfolioImportBatch:
    """Normalized portfolio operations accepted by the shared import path.

    Attributes:
        account_id: Stable normalized account identity; the store hashes it before persistence.
        trades: Typed operations whose IDs remain stable across overlapping exports from a source.
        cash_movements: Typed cash operations with stable IDs across overlapping exports.
        snapshot: Optional open-position snapshot; when present, its quantities are reconciled.
    """

    account_id: str
    trades: tuple[Trade, ...]
    cash_movements: tuple[CashMovement, ...]
    snapshot: PositionSnapshot | None = None
