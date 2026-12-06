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
    and withdrawing 200: FIFO leaves 9 ABC costing 951.40, 967.00 cash and 118.40 realized
    (719.00 proceeds − 600.60 cost). The order of the input does not matter.
    """
    trades, flows = ledger

    before = PortfolioLedger(trades, flows).get_state_at(date(2026, 11, 18))
    assert before.positions == {"ABC": PortfolioPosition(Decimal("15"), Decimal("1552.00"))}
    assert before.cash_usd == Decimal("448.00")
    assert before.realized_pnl_usd == Decimal("0")

    after = PortfolioLedger(reversed(trades), flows).get_state_at(date(2026, 11, 20))
    assert after.positions == {"ABC": PortfolioPosition(Decimal("9"), Decimal("951.40"))}
    assert after.positions["ABC"].average_cost_usd.quantize(Decimal("0.01")) == Decimal("105.71")
    assert after.cash_usd == Decimal("967.00")
    assert after.realized_pnl_usd == Decimal("118.40")


def test_full_sale_closes_position(ledger):
    """Selling the remaining FIFO lots at 100 closes the position and realizes the remaining loss."""
    trades, flows = ledger
    portfolio = PortfolioLedger([*trades, sale("9", "100", "1")], flows)
    state = portfolio.get_state_at(date(2026, 11, 20))

    assert state.positions == {}
    assert state.cash_usd == Decimal("1866.00")
    assert state.realized_pnl_usd == Decimal("66.00")
    assert portfolio.get_realized_pnl_by_sale(date(2026, 11, 20)) == {
        "T003": Decimal("118.40"), "T004": Decimal("-52.40"),
    }


def test_rejects_overselling(ledger):
    """Selling 10 ABC while 9 are held is an error that names the trade."""
    trades, _ = ledger
    portfolio = PortfolioLedger([*trades, sale("10", "100", "0", "2026-11-20T10:00:00-05:00")], [])
    with pytest.raises(ValueError, match="T004: cannot sell 10 ABC; only 9 held"):
        portfolio.get_state_at(date(2026, 11, 20))
    with pytest.raises(ValueError, match="T004: cannot sell 10 ABC; only 9 held"):
        portfolio.get_realized_pnl_by_sale(date(2026, 11, 20))


def test_fifo_sale_results_follow_purchase_order_and_determine_open_cost_basis():
    trades = [
        Trade(str(i), datetime.fromisoformat(f"2026-01-0{i}T10:00:00+00:00"),
              "ABC", side, Decimal("10"), Decimal(price), Decimal("0"))
        for i, (side, price) in enumerate([
            ("BUY", "100"), ("BUY", "170"), ("BUY", "120"),
            ("SELL", "125"), ("SELL", "125"), ("SELL", "125"),
        ], start=1)
    ]
    portfolio = PortfolioLedger(trades, [])

    assert portfolio.get_realized_pnl_by_sale(date(2026, 1, 5)) == {
        "4": Decimal("250"), "5": Decimal("-450"),
    }
    assert portfolio.get_realized_pnl_by_sale(date(2026, 1, 6)) == {
        "4": Decimal("250"), "5": Decimal("-450"), "6": Decimal("50"),
    }
    state = portfolio.get_state_at(date(2026, 1, 4))
    assert state.realized_pnl_usd == Decimal("250")
    assert state.positions["ABC"] == PortfolioPosition(Decimal("20"), Decimal("2900"))


def test_fifo_partial_lots_fees_tickers_and_repurchase():
    def trade(id_, day, ticker, side, quantity, price, fee):
        return Trade(id_, datetime.fromisoformat(f"2026-01-{day:02}T10:00:00+00:00"), ticker, side,
                     Decimal(quantity), Decimal(price), Decimal(fee))

    portfolio = PortfolioLedger([
        trade("a", 1, "ABC", "BUY", "2", "10", "2"),
        trade("b", 2, "XYZ", "BUY", "1", "3", "0"),
        trade("c", 3, "ABC", "BUY", "2", "20", "4"),
        trade("d", 4, "ABC", "SELL", "2.5", "30", "1"),
        trade("e", 5, "ABC", "SELL", "1.5", "30", "0"),
        trade("f", 6, "ABC", "BUY", "1", "50", "1"),
        trade("g", 7, "ABC", "SELL", "1", "60", "1"),
        trade("h", 7, "XYZ", "SELL", "1", "4", "0"),
    ], [])

    assert portfolio.get_realized_pnl_by_sale(date(2026, 1, 7)) == {
        "d": Decimal("41"), "e": Decimal("12"), "g": Decimal("8"), "h": Decimal("1"),
    }
    assert portfolio.get_state_at(date(2026, 1, 7)).positions == {}


def test_fifo_preserves_equal_timestamp_order_and_recorded_local_date():
    portfolio = PortfolioLedger([
        Trade("first", datetime.fromisoformat("2026-01-01T23:00:00+00:00"),
              "ABC", "BUY", Decimal("1"), Decimal("10"), Decimal("0")),
        Trade("second", datetime.fromisoformat("2026-01-02T00:00:00+01:00"),
              "ABC", "BUY", Decimal("1"), Decimal("20"), Decimal("0")),
        Trade("sell", datetime.fromisoformat("2026-01-02T01:00:00+01:00"),
              "ABC", "SELL", Decimal("1"), Decimal("30"), Decimal("0")),
    ], [])

    assert portfolio.get_realized_pnl_by_sale(date(2026, 1, 1)) == {}
    assert portfolio.get_realized_pnl_by_sale(date(2026, 1, 2)) == {"sell": Decimal("20")}


def test_iter_states_match_replay_and_preserve_earlier_positions():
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
    states = list(portfolio.iter_states_at(days))
    assert states == [portfolio.get_state_at(day) for day in sorted(set(days))]
    assert states[1].positions["ABC"].quantity == Decimal("3")
    assert states[2].positions["ABC"].quantity == Decimal("2")


def test_iter_states_preserve_local_date_and_execution_order():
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


def test_iter_states_preserve_decimal_rounding():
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


def test_iter_states_replay_when_a_later_local_day_adds_an_earlier_execution():
    """FIFO follows execution order even when an earlier execution is recorded on a later local day."""
    def buy(id_, at, price):
        return Trade(id_, datetime.fromisoformat(at), "ABC", "BUY", Decimal("1"), Decimal(price), Decimal("0"))

    portfolio = PortfolioLedger([
        buy("early", "2026-01-02T00:30:00+14:00", "10"),
        buy("late", "2026-01-01T23:30:00-12:00", "20"),
        Trade("sell", datetime.fromisoformat("2026-01-02T12:00:00+00:00"),
              "ABC", "SELL", Decimal("1"), Decimal("30"), Decimal("0")),
    ], [])
    days = [date(2026, 1, 1), date(2026, 1, 2)]

    states = list(portfolio.iter_states_at(days))

    assert states == [portfolio.get_state_at(day) for day in days]
    assert states[0].positions == {"ABC": PortfolioPosition(Decimal("1"), Decimal("20"))}
    assert states[1].positions == {"ABC": PortfolioPosition(Decimal("1"), Decimal("20"))}
    assert states[1].realized_pnl_usd == Decimal("20")
