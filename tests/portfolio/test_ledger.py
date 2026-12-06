from datetime import date, datetime
from decimal import Decimal, localcontext

import pytest

from stockfolio.portfolio.records import CashMovement, PortfolioPosition, Trade
from stockfolio.portfolio.ledger import PortfolioLedger
from stockfolio.portfolio.sqlite_store import PortfolioSqliteStore


@pytest.fixture
def ledger(testdata_portfolio_dir):
    """Trades and cash flows from `testdata_portfolio_dir`."""
    portfolio = PortfolioSqliteStore(testdata_portfolio_dir / "portfolio.sqlite3").load()
    return portfolio.get_trades_through(date.max), portfolio.get_cash_flows_through(date.max)


def sale(quantity: str, price: str, fee: str, at: str = "2026-11-20T20:00:00-05:00") -> Trade:
    """Return an extra sale of ABC with ID T004, added on top of the test data ledger."""
    return Trade("T004", datetime.fromisoformat(at), "ABC", "SELL", Decimal(quantity), Decimal(price), Decimal(fee))


def test_state_before_and_after_sale(ledger):
    """
    Before the sale: 15 ABC cost 1552.00 (1001 + 551) and 448.00 cash. After selling 6 at 120 with a 1.00 fee
    and withdrawing 200: 9 ABC cost 931.20, 967.00 cash and 98.20 realized (719.00 proceeds − 620.80 cost).
    The order of the input does not matter.
    """
    trades, flows = ledger

    before = PortfolioLedger(trades, flows).get_state_at(date(2026, 11, 18))
    assert before.positions == {"ABC": PortfolioPosition(Decimal("15"), Decimal("1552.00"))}
    assert before.cash_usd == Decimal("448.00")
    assert before.realized_pnl_usd == Decimal("0")

    after = PortfolioLedger(reversed(trades), flows).get_state_at(date(2026, 11, 20))
    assert after.positions == {"ABC": PortfolioPosition(Decimal("9"), Decimal("931.20"))}
    assert after.positions["ABC"].average_cost_usd.quantize(Decimal("0.01")) == Decimal("103.47")
    assert after.cash_usd == Decimal("967.00")
    assert after.realized_pnl_usd == Decimal("98.20")


def test_full_sale_closes_position(ledger):
    """
    Selling the remaining 9 ABC at 100 removes the position; its whole cost counts against the proceeds. That sale
    loses 32.20 (899.00 − 931.20), so with the first sale's 98.20 the realized P&L is 66.00.
    """
    trades, flows = ledger
    portfolio = PortfolioLedger([*trades, sale("9", "100", "1")], flows)
    state = portfolio.get_state_at(date(2026, 11, 20))

    assert state.positions == {}
    assert state.cash_usd == Decimal("1866.00")
    assert state.realized_pnl_usd == Decimal("66.00")
    assert portfolio.get_realized_pnl_by_sale(date(2026, 11, 20)) == {
        "T003": Decimal("98.20"), "T004": Decimal("-32.20"),
    }


def test_rejects_overselling(ledger):
    """Selling 10 ABC while 9 are held is an error that names the trade."""
    trades, _ = ledger
    portfolio = PortfolioLedger([*trades, sale("10", "100", "0", "2026-11-20T10:00:00-05:00")], [])
    with pytest.raises(ValueError, match="T004: cannot sell 10 ABC; only 9 held"):
        portfolio.get_state_at(date(2026, 11, 20))


def test_incremental_states_match_replay_and_preserve_earlier_positions(monkeypatch):
    trades = [
        Trade("buy", datetime.fromisoformat("2026-01-02T10:00:00+00:00"),
              "ABC", "BUY", Decimal("3"), Decimal("10"), Decimal("1")),
        Trade("sell", datetime.fromisoformat("2026-01-03T10:00:00+00:00"),
              "ABC", "SELL", Decimal("1"), Decimal("12"), Decimal("1")),
    ]
    portfolio = PortfolioLedger(trades, [
        CashMovement("deposit", date(2026, 1, 1), "DEPOSIT", Decimal("100")),
        CashMovement("dividend", date(2026, 1, 3), "DIVIDEND", Decimal("0.5")),
    ])
    days = [date(2026, 1, 3), date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 3)]
    expected = [portfolio.get_state_at(day) for day in sorted(set(days))]
    monkeypatch.setattr(portfolio, "_replay", lambda day: pytest.fail("unexpected full replay"))
    states = list(portfolio.iter_states_at(days))
    assert states == expected
    assert states[1].positions["ABC"].quantity == Decimal("3")
    assert states[2].positions["ABC"].quantity == Decimal("2")


def test_incremental_states_fall_back_for_crossing_utc_offsets():
    portfolio = PortfolioLedger([
        Trade("buy", datetime.fromisoformat("2026-01-02T00:30:00+14:00"),
              "ABC", "BUY", Decimal("1"), Decimal("10"), Decimal("0")),
        Trade("sell", datetime.fromisoformat("2026-01-01T23:30:00-12:00"),
              "ABC", "SELL", Decimal("1"), Decimal("12"), Decimal("0")),
    ], [])
    days = [date(2026, 1, 1), date(2026, 1, 2)]
    with pytest.raises(ValueError, match="cannot sell"):
        list(portfolio.iter_states_at(days))
    assert list(portfolio.iter_states_at(days[1:])) == [portfolio.get_state_at(days[1])]


def test_incremental_states_preserve_decimal_rounding():
    portfolio = PortfolioLedger(
        [Trade("buy", datetime.fromisoformat("2026-01-01T10:00:00+00:00"),
               "ABC", "BUY", Decimal("1"), Decimal("1"), Decimal("0"))],
        [CashMovement("deposit", date(2026, 1, 2), "DEPOSIT", Decimal("100000")),
         CashMovement("small", date(2026, 1, 2), "DEPOSIT", Decimal("1"))],
    )
    days = [date(2026, 1, 1), date(2026, 1, 2)]
    with localcontext() as context:
        context.prec = 5
        assert list(portfolio.iter_states_at(days)) == [portfolio.get_state_at(day) for day in days]


def test_withdrawal_preserves_legacy_decimal_rounding():
    day = date(2026, 1, 1)
    ledger = PortfolioLedger([], [
        CashMovement("deposit", day, "DEPOSIT", Decimal("10")),
        CashMovement("withdrawal", day, "WITHDRAWAL", Decimal("-10.456")),
    ])
    with localcontext() as context:
        context.prec = 3
        assert ledger.get_state_at(day).cash_usd == Decimal("-0.5")
        assert list(ledger.iter_states_at([day]))[0].cash_usd == Decimal("-0.5")
