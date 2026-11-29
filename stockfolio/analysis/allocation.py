from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from stockfolio.portfolio.records import ZERO
from stockfolio.portfolio.valuation import ValuedPortfolioState
from stockfolio.updates.records import TrackedSnapshot

STALE_DAYS = 7


class AllocationStatus(StrEnum):
    """Where a ticker appears; the value is the label shown in the report."""

    BOTH = "Both"
    ONLY_TRACKED = "Only tracked"
    ONLY_MINE = "Only mine"


@dataclass(frozen=True)
class AllocationRow:
    """
    One ticker in the comparison.

    Attributes:
        ticker: Stock symbol in upper case.
        tracked_pct: Total weight in the update, or None when the ticker is not in the update.
        personal_pct: Weight in your portfolio, or None when you do not hold it.
    """

    ticker: str
    tracked_pct: Decimal | None
    personal_pct: Decimal | None

    @property
    def difference_pp(self) -> Decimal:
        """Personal minus tracked weight, in percentage points; a missing weight counts as 0."""
        return (self.personal_pct or ZERO) - (self.tracked_pct or ZERO)

    @property
    def status(self) -> AllocationStatus:
        """Whether the ticker is in both portfolios, only in the update or only in yours."""
        if self.tracked_pct is not None and self.personal_pct is not None:
            return AllocationStatus.BOTH
        return AllocationStatus.ONLY_TRACKED if self.tracked_pct is not None else AllocationStatus.ONLY_MINE


@dataclass(frozen=True)
class AllocationComparison:
    """
    Personal weights on `as_of` against one tracked update published on or before that day.

    Attributes:
        as_of: Day of the personal valuation.
        snapshot: The tracked update compared with.
        rows: One row per ticker from either portfolio, largest weight first.
    """

    as_of: date
    snapshot: TrackedSnapshot
    rows: tuple[AllocationRow, ...]

    @classmethod
    def compare(cls, snapshot: TrackedSnapshot, valuation: ValuedPortfolioState) -> "AllocationComparison":
        """
        Compare a valuation with an update.

        A ticker listed in several categories of the update counts with the sum of its weights.

        Raises:
            ValueError: The portfolio value is zero or negative, so weights are undefined.
        """
        if not valuation.has_positive_value:
            raise ValueError("Allocation comparison requires a positive portfolio value")

        tracked: dict[str, Decimal] = {}
        for _, position in snapshot.get_positions():
            tracked[position.ticker] = tracked.get(position.ticker, ZERO) + Decimal(str(position.weight_pct))

        personal = valuation.calculate_weights()
        rows = sorted(
            (
                AllocationRow(ticker, tracked.get(ticker), personal.get(ticker))
                for ticker in tracked.keys() | personal.keys()
            ),
            key=lambda row: (-max(row.tracked_pct or ZERO, row.personal_pct or ZERO), row.ticker),
        )
        return cls(valuation.as_of, snapshot, tuple(rows))

    @property
    def snapshot_age_days(self) -> int:
        """Days between the update date and `as_of`."""
        return (self.as_of - self.snapshot.date).days

    @property
    def is_stale(self) -> bool:
        """True when the update is more than STALE_DAYS older than `as_of`."""
        return self.snapshot_age_days > STALE_DAYS
