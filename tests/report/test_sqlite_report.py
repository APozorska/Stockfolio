from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from stockfolio.portfolio.records import CashMovement, Trade
from stockfolio.portfolio.sqlite_store import PortfolioSqliteStore
from stockfolio.report.builder import ReportBuilder
from stockfolio.report.renderer import HtmlReportRenderer
from stockfolio.workspace import Workspace


def test_report_uses_database_cash_events_and_protects_database(tmp_path):
    workspace = Workspace(tmp_path / "workspace")
    store = PortfolioSqliteStore(workspace.portfolio_database)
    store.initialize()
    store.add([], [CashMovement("deposit", date(2026, 1, 1), "DEPOSIT", Decimal("100")),
                   CashMovement("dividend", date(2026, 1, 2), "DIVIDEND", Decimal("2.50"))])

    data = ReportBuilder(workspace, date(2026, 1, 3)).build()
    assert data.payload["points"][0]["personal"]["cash_usd"] == 102.5
    assert data.payload["ledger"]["cash_events"] == [
        {"id": "dividend", "date": "2026-01-02", "type": "DIVIDEND", "amount": 2.5}
    ]
    with pytest.raises(ValueError, match="Refusing to overwrite input file"):
        HtmlReportRenderer().write(data.payload, workspace.portfolio_database, protected=workspace.get_input_files())


def test_legacy_csv_is_not_read_when_database_exists(tmp_path):
    workspace = Workspace(tmp_path / "workspace")
    store = PortfolioSqliteStore(workspace.portfolio_database)
    store.initialize()
    store.add([], [CashMovement("deposit", date(2026, 1, 1), "DEPOSIT", Decimal("10"))])
    workspace.transactions_file.write_text("legacy,not,read", encoding="utf-8")
    workspace.cash_flows_file.write_text("legacy,not,read", encoding="utf-8")
    data = ReportBuilder(workspace, date(2026, 11, 20)).build()
    assert data.payload["points"][0]["personal"]["cash_usd"] == 10
    assert data.payload["ledger"]["trades"] == []


def test_withdrawal_remains_positive_in_report_but_reduces_balance(tmp_path):
    workspace = Workspace(tmp_path / "workspace")
    store = PortfolioSqliteStore(workspace.portfolio_database)
    store.initialize()
    store.add([], [
        CashMovement("deposit", date(2026, 1, 1), "DEPOSIT", Decimal("100")),
        CashMovement("withdrawal", date(2026, 1, 2), "WITHDRAWAL", Decimal("-25")),
    ])
    payload = ReportBuilder(workspace, date(2026, 1, 2)).build().payload
    assert payload["points"][0]["personal"]["cash_usd"] == 75
    assert payload["ledger"]["cash_flows"][1]["amount"] == 25


def test_sec_fee_affects_cash_but_not_realized_pnl(tmp_path):
    workspace = Workspace(tmp_path / "workspace")
    store = PortfolioSqliteStore(workspace.portfolio_database)
    store.initialize()
    store.add([
        Trade("buy", datetime(2026, 1, 2, 10, tzinfo=timezone.utc), "ABC", "BUY",
              Decimal("2"), Decimal("10"), Decimal("0")),
        Trade("sell", datetime(2026, 1, 2, 11, tzinfo=timezone.utc), "ABC", "SELL",
              Decimal("2"), Decimal("12"), Decimal("0")),
    ], [CashMovement("deposit", date(2026, 1, 1), "DEPOSIT", Decimal("100")),
        CashMovement("fee", date(2026, 1, 2), "SEC_FEE", Decimal("-0.12")),
    ])
    before = ReportBuilder(workspace, date(2026, 1, 1)).build().payload["points"][0]["personal"]
    after = ReportBuilder(workspace, date(2026, 1, 2)).build().payload["points"][0]["personal"]
    assert before["cash_usd"] == 100
    assert before["sec_fees"] == 0
    assert after["cash_usd"] == 103.88
    assert after["sec_fees"] == 0.12
    assert after["realized_pnl"] == 4
