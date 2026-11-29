from datetime import timedelta
from decimal import Decimal

import pytest

from stockfolio.portfolio.csv_store import PortfolioCsvStore

TRADE_HEADER = "execution_id,executed_at,ticker,side,quantity,price_usd,fee_usd\n"
CASH_FLOW_HEADER = "event_id,date,type,amount_usd\n"


def test_reads_trades_and_cash_flows(testdata_portfolio_dir):
    """The test data ledger loads in file order; amounts include fees and a withdrawal is negative."""
    store = PortfolioCsvStore(testdata_portfolio_dir / "transactions.csv", testdata_portfolio_dir / "cash_flows.csv")
    trades = store.load_trades()
    flows = store.load_cash_flows()

    assert [trade.side for trade in trades] == ["BUY", "BUY", "SELL"]
    assert trades[-1].quantity == Decimal("6")
    assert trades[-1].executed_at.utcoffset() == timedelta(hours=-5)
    assert trades[0].amount_usd == Decimal("1001.00")
    assert trades[-1].amount_usd == Decimal("719.00")
    assert [(flow.type, flow.signed_amount_usd) for flow in flows] == [
        ("DEPOSIT", Decimal("2000.00")), ("WITHDRAWAL", Decimal("-200.00")),
    ]


def test_tickers_are_upper_case(tmp_path):
    """A ticker written as "abc" is stored as "ABC", so it matches the updates."""
    path = tmp_path / "transactions.csv"
    path.write_text(TRADE_HEADER + "T1,2026-11-16T15:40:00-05:00,abc,BUY,1,100,0\n", encoding="utf-8")
    store = PortfolioCsvStore(path, tmp_path / "cash_flows.csv")
    assert store.load_trades()[0].ticker == "ABC"


@pytest.mark.parametrize("row, field", [
    ("T1,2026-11-16T15:40:00-05:00,ABC,HOLD,1,100,0", "side must be BUY or SELL"),
    ("T1,2026-11-16T15:40:00,ABC,BUY,1,100,0", "executed_at must include a UTC offset"),
    ("T1,16.11.2026 15:40,ABC,BUY,1,100,0", "executed_at must be an ISO 8601 timestamp"),
    ("T1,2026-11-16T15:40:00-05:00,ABC,BUY,1,100,-1", "fee_usd must be finite and non-negative"),
])
def test_rejects_invalid_trade(tmp_path, row, field):
    """An unknown side, a time without a UTC offset or ISO format, or a negative fee names the file and line."""
    path = tmp_path / "transactions.csv"
    path.write_text(TRADE_HEADER + row + "\n", encoding="utf-8")
    store = PortfolioCsvStore(path, tmp_path / "cash_flows.csv")
    with pytest.raises(ValueError, match=rf"transactions\.csv:2: {field}"):
        store.load_trades()


def test_rejects_invalid_cash_flow_type(tmp_path):
    """Any other cash flow type, e.g. SELL, is rejected."""
    path = tmp_path / "cash_flows.csv"
    path.write_text(CASH_FLOW_HEADER + "C1,2026-11-16,SELL,12\n", encoding="utf-8")
    store = PortfolioCsvStore(tmp_path / "transactions.csv", path)
    with pytest.raises(ValueError, match=r"cash_flows\.csv:2: type must be DEPOSIT or WITHDRAWAL"):
        store.load_cash_flows()
