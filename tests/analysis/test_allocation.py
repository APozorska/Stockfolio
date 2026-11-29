from datetime import date
from decimal import Decimal

import pytest

from stockfolio.analysis.allocation import AllocationComparison, AllocationStatus
from stockfolio.portfolio.csv_store import PortfolioCsvStore
from stockfolio.portfolio.ledger import PortfolioLedger
from stockfolio.portfolio.valuation import Valuator
from stockfolio.prices.csv_store import PriceCsvStore
from stockfolio.prices.price_book import PriceBook
from stockfolio.updates.records import TrackedCategory, TrackedPosition, TrackedSnapshot

CENT = Decimal("0.01")


def snapshot(day: str, cash: float, categories: dict[str, list[TrackedPosition]] | None = None) -> TrackedSnapshot:
    """Return an update dated `day` with the given cash weight and positions grouped by category name."""
    return TrackedSnapshot(
        date=date.fromisoformat(day), update_id=f"m-{day}", equity_pct=99, options_pct=1, cash_pct=cash,
        categories=tuple(TrackedCategory(name, None, tuple(items)) for name, items in (categories or {}).items()),
    )


SNAPSHOTS = [
    snapshot("2026-11-06", 100),
    snapshot("2026-11-13", 50, {
        "Core": [TrackedPosition("ABC", 20), TrackedPosition("XYZ", 15)],
        "Growth": [TrackedPosition("ABC", 10), TrackedPosition("DEF", 5)],
    }),
]


@pytest.fixture
def valuation(testdata_portfolio_dir):
    """ABC 51.70% and cash 48.30% on 2026-11-20."""
    portfolio = PortfolioLedger.from_store(PortfolioCsvStore(testdata_portfolio_dir / "transactions.csv", testdata_portfolio_dir / "cash_flows.csv"))
    prices = PriceBook.from_store(PriceCsvStore(testdata_portfolio_dir / "prices.csv"))
    return Valuator(prices).value(portfolio.get_state_at(date(2026, 11, 20)))


def test_compares_with_update(valuation):
    """Against the 2026-11-13 update, ABC from two categories counts as 30%; XYZ and DEF are only tracked."""
    comparison = AllocationComparison.compare(SNAPSHOTS[1], valuation)
    rows = {row.ticker: row for row in comparison.rows}

    assert comparison.snapshot_age_days == 7
    assert not comparison.is_stale
    assert list(rows) == ["ABC", "XYZ", "DEF"]
    assert rows["ABC"].tracked_pct == Decimal("30")
    assert rows["ABC"].personal_pct.quantize(CENT) == Decimal("51.70")
    assert rows["ABC"].status == AllocationStatus.BOTH
    assert rows["XYZ"].status == AllocationStatus.ONLY_TRACKED
    assert rows["XYZ"].difference_pp == Decimal("-15")


def test_only_mine_and_stale_update(valuation):
    """Against an all-cash update 14 days old, ABC is "Only mine" and the update is stale."""
    comparison = AllocationComparison.compare(SNAPSHOTS[0], valuation)

    assert comparison.is_stale
    assert [(row.ticker, row.status) for row in comparison.rows] == [("ABC", AllocationStatus.ONLY_MINE)]
