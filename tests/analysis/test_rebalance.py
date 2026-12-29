from datetime import date, datetime
from decimal import Decimal

import pytest

from stockfolio.analysis.allocation import AllocationComparison
from stockfolio.analysis.rebalance import RebalancePlan, ShareAction
from stockfolio.portfolio.ledger import PortfolioLedger
from stockfolio.portfolio.records import CashMovement, Trade
from stockfolio.portfolio.valuation import Valuator
from stockfolio.prices.price_book import ClosingPrice, PriceBook
from stockfolio.updates.records import TrackedCategory, TrackedPosition, TrackedSnapshot

DAY = date(2026, 11, 20)


def buy(ticker: str, quantity: str, price: str) -> Trade:
    """Return a purchase without a fee on 2026-11-18."""
    return Trade(f"buy-{ticker}", datetime.fromisoformat("2026-11-18T10:00:00-05:00"), ticker, "BUY",
                 Decimal(quantity), Decimal(price), Decimal("0"))


def test_estimates_trades():
    """
    In a 1000 USD portfolio: ABC 40% at 100 → buy 2 more; NEW 9% at 50 → buy 2; CUT 5% at 50 → sell 1;
    OPT and MIX with option legs are treated as shares; OLD is not in the update → sell whole shares; NOP has no price.
    A price after the valuation day is ignored.
    """
    portfolio = PortfolioLedger(
        [buy("ABC", "2", "100"), buy("OLD", "2.6", "100"), buy("CUT", "2", "50")],
        [CashMovement("deposit", DAY, "DEPOSIT", Decimal("1000"))],
    )
    prices = PriceBook([
        ClosingPrice(DAY, ticker, Decimal(close))
        for ticker, close in (("ABC", "100"), ("OLD", "100"), ("CUT", "50"), ("NEW", "50"), ("OPT", "20"),
                              ("MIX", "25"))
    ] + [ClosingPrice(date(2026, 11, 21), "ABC", Decimal("200"))])
    snapshot = TrackedSnapshot(DAY, "update", 95, 5, cash_pct=40, categories=(TrackedCategory("Basket", None, (
        TrackedPosition("ABC", 40),
        TrackedPosition("NEW", 9),
        TrackedPosition("CUT", 5),
        TrackedPosition("OPT", 5, options=("Dec '26 $10C",), options_only=True),
        TrackedPosition("MIX", 5, options=("Dec '26 $20C",)),
        TrackedPosition("NOP", 1),
    )),))
    valuation = Valuator(prices).value(portfolio.get_state_at(DAY))
    plan = {item.ticker: item for item in RebalancePlan.build(
        AllocationComparison.compare(snapshot, valuation), valuation, prices,
    )}

    abc = plan["ABC"]
    assert valuation.total_value_usd == Decimal("1000")
    assert (abc.action, abc.current_shares, abc.target_shares, abc.change_shares) == (ShareAction.BUY, 2, 4, 2)
    assert (abc.current_value_usd, abc.target_value_usd) == (Decimal("200"), Decimal("400"))
    assert abc.price == ClosingPrice(DAY, "ABC", Decimal("100"))

    new = plan["NEW"]
    assert (new.action, new.target_shares, new.current_value_usd, new.target_value_usd) == (ShareAction.BUY, 2, 0, 90)
    cut = plan["CUT"]
    assert (cut.action, cut.target_shares, cut.change_shares) == (ShareAction.SELL, 1, -1)
    old = plan["OLD"]
    assert (old.action, old.current_shares, old.target_value_usd, old.target_shares, old.change_shares) == (
        ShareAction.SELL, Decimal("2.6"), Decimal("0"), Decimal("0"), Decimal("-2"),
    )
    assert old.current_shares + old.change_shares == Decimal("0.6")
    assert (plan["OPT"].action, plan["OPT"].target_shares) == (ShareAction.BUY, 3)
    assert (plan["MIX"].action, plan["MIX"].target_shares) == (ShareAction.BUY, 2)
    assert plan["NOP"].action == ShareAction.NOT_CALCULATED
    assert plan["NOP"].target_value_usd == Decimal("10")
    assert len(plan) == 7


def test_holds_matching_position():
    """5 ABC at 100 in a 1000 USD portfolio already match a 50% weight, so the action is "hold"."""
    portfolio = PortfolioLedger([buy("ABC", "5", "100")], [CashMovement("deposit", DAY, "DEPOSIT", Decimal("1000"))])
    prices = PriceBook([ClosingPrice(DAY, "ABC", Decimal("100"))])
    snapshot = TrackedSnapshot(DAY, "update", 100, 0, cash_pct=50,
                               categories=(TrackedCategory(None, None, (TrackedPosition("ABC", 50),)),))
    valuation = Valuator(prices).value(portfolio.get_state_at(DAY))

    plan = RebalancePlan.build(AllocationComparison.compare(snapshot, valuation), valuation, prices)

    assert [(item.ticker, item.action, item.change_shares) for item in plan] == [("ABC", ShareAction.HOLD, 0)]


@pytest.mark.parametrize("quantity, weight, change, action", [
    ("0.6", 0, "0", ShareAction.HOLD),
    ("2.6", 0, "-2", ShareAction.SELL),
    ("2.6", 10, "-2", ShareAction.SELL),
    ("0.4", 40, "4", ShareAction.BUY),
])
def test_whole_share_actions_keep_fractional_holdings(quantity, weight, change, action):
    portfolio = PortfolioLedger(
        [buy("ABC", quantity, "100")], [CashMovement("deposit", DAY, "DEPOSIT", Decimal("1000"))],
    )
    prices = PriceBook([ClosingPrice(DAY, "ABC", Decimal("100"))])
    snapshot = TrackedSnapshot(DAY, "update", 100, 0, cash_pct=100 - weight,
                               categories=(TrackedCategory(None, None, (TrackedPosition("ABC", weight),)),))
    valuation = Valuator(prices).value(portfolio.get_state_at(DAY))

    (item,) = RebalancePlan.build(AllocationComparison.compare(snapshot, valuation), valuation, prices)

    assert (item.action, item.change_shares) == (action, Decimal(change))
    after = item.current_shares + item.change_shares
    assert after >= 0
    assert after % 1 == Decimal(quantity) % 1
