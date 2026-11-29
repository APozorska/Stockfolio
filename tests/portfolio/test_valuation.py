from datetime import date
from decimal import Decimal

import pytest

from stockfolio.portfolio.csv_store import PortfolioCsvStore
from stockfolio.portfolio.records import PortfolioPosition, PortfolioState
from stockfolio.portfolio.ledger import PortfolioLedger
from stockfolio.portfolio.valuation import MissingPriceError, Valuator
from stockfolio.prices.csv_store import PriceCsvStore
from stockfolio.prices.price_book import ClosingPrice, PriceBook


@pytest.fixture
def portfolio(testdata_portfolio_dir):
    """The test data ledger as a PortfolioLedger."""
    return PortfolioLedger.from_store(PortfolioCsvStore(testdata_portfolio_dir / "transactions.csv", testdata_portfolio_dir / "cash_flows.csv"))


@pytest.fixture
def prices(testdata_portfolio_dir):
    """ABC closing prices from 2026-11-16 to 2026-11-20."""
    return PriceBook.from_store(PriceCsvStore(testdata_portfolio_dir / "prices.csv"))


def test_values_with_latest_close(portfolio, prices):
    """
    On 2026-11-20: 9 ABC × 115 = 1035.00 plus 967.00 cash = 2002.00, ABC 51.70%. Without that day's price, the
    close from 2026-11-19 (119) is used and is one day old.
    """
    as_of = date(2026, 11, 20)
    state = portfolio.get_state_at(as_of)
    valuation = Valuator(prices).value(state)
    abc = valuation.positions["ABC"]

    assert abc.price.date == as_of
    assert abc.market_value_usd == Decimal("1035.00")
    assert valuation.stocks_usd == Decimal("1035.00")
    assert valuation.total_value_usd == Decimal("2002.00")
    assert valuation.unrealized_pnl_usd == Decimal("103.80")
    assert valuation.realized_pnl_usd == Decimal("98.20")
    assert abc.weight_pct.quantize(Decimal("0.01")) == Decimal("51.70")
    assert valuation.cash_pct.quantize(Decimal("0.01")) == Decimal("48.30")

    earlier = Valuator(PriceBook(price for price in prices.get_history("ABC") if price.date < as_of)).value(state)
    assert earlier.total_value_usd == Decimal("2038.00")
    assert earlier.positions["ABC"].calculate_price_age_days(as_of) == 1
    assert earlier.find_stale_positions(0) == [earlier.positions["ABC"]]
    assert earlier.find_stale_positions(1) == []


def test_history_has_gaps_without_prices(portfolio, prices):
    """
    Points start at the first deposit and include every ledger, price and extra date. A day when ABC is held
    but has no price yet has no valuation; a history ending before the first deposit is empty.
    """
    history = Valuator(prices).get_history(portfolio, date(2026, 11, 20))
    assert [point.date.day for point in history] == [13, 16, 17, 18, 19, 20]
    assert [(point.valuation.total_value_usd, point.valuation.cash_usd) for point in history] == [
        (Decimal(total), Decimal(cash)) for total, cash in (
            ("2000.00", "2000.00"), ("2009.00", "999.00"), ("2098.00", "448.00"),
            ("2143.00", "448.00"), ("2238.00", "1167.00"), ("2002.00", "967.00"),
        )
    ]

    gapped = Valuator(PriceBook(p for p in prices.get_history("ABC") if p.date.day != 16)).get_history(portfolio, date(2026, 11, 18))
    assert [point.date.day for point in gapped] == [13, 16, 17, 18]
    assert gapped[1].valuation is None
    assert gapped[2].valuation is not None

    assert Valuator(prices).get_history(portfolio, date(2026, 11, 12)) == []
    extra = Valuator(prices).get_history(portfolio, date(2026, 11, 16), extra_dates=[date(2026, 11, 14)])
    assert [point.date.day for point in extra] == [13, 14, 16]


def test_ignores_future_prices():
    """A price after the valuation day is never used, also not in the history."""
    state = PortfolioState(date(2026, 11, 20), Decimal("100"), {"ABC": PortfolioPosition(Decimal("1"), Decimal("10"))},
                           Decimal("0"))
    prices = PriceBook([ClosingPrice(date(2026, 11, 21), "ABC", Decimal("12"))])

    with pytest.raises(MissingPriceError, match="Missing closing prices on or before 2026-11-20: ABC"):
        Valuator(prices).value(state)


def test_no_weights_without_positive_value():
    """With negative cash larger than the stock value, percentages would be meaningless, so none are given."""
    state = PortfolioState(date(2026, 11, 20), Decimal("-50"), {"ABC": PortfolioPosition(Decimal("1"), Decimal("10"))},
                           Decimal("0"))
    valuation = Valuator(PriceBook([ClosingPrice(date(2026, 11, 20), "ABC", Decimal("10"))])).value(state)

    assert not valuation.has_positive_value
    assert valuation.cash_pct is None
    assert valuation.calculate_weights() == {}
