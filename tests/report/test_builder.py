from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from stockfolio.portfolio.import_payload import PortfolioImportBatch
from stockfolio.report.builder import ReportBuilder
from stockfolio.import_status import ImportStatusStore
from stockfolio.portfolio.records import CashMovement, Trade
from stockfolio.portfolio.sqlite_store import PortfolioSqliteStore
from stockfolio.updates.importer import UpdateTextImporter
from stockfolio.updates.records import RawUpdate
from stockfolio.updates.store import RawUpdateStore
from stockfolio.workspace import Workspace

GENERATED = datetime(2026, 11, 28, 9, 30)


def update(day: str, weight: int, extra: str = "") -> str:
    """Return an import-file update with `weight`% in ABC, the rest in cash, and optional extra lines."""
    return f"DATE: {day}\n99:1 EQUITY:OPTIONS RATIO\nCORE - {weight}%\n{weight}% - $ABC* @ $90\n{extra}CASH: {100 - weight}%\n"


def add_updates(workspace: Workspace, *updates: str) -> None:
    """Import the given updates into the workspace."""
    RawUpdateStore(workspace.updates_file).add(UpdateTextImporter().parse("".join(updates)))


def build(workspace: Workspace, as_of: date) -> dict:
    """Return the report payload with a fixed generation time."""
    return ReportBuilder(workspace, as_of, generated_at=GENERATED).build().payload


def test_updates_only(tmp_path):
    """Only updates up to `as_of` are points; there is no today point and no personal data."""
    workspace = Workspace(tmp_path)
    add_updates(workspace, update("2026-11-13", 40), update("2026-11-20", 50), update("2026-11-27", 60))

    payload = build(workspace, date(2026, 11, 20))

    assert (payload["has_updates"], payload["has_portfolio"]) == (True, False)
    assert [p["date"] for p in payload["points"]] == ["2026-11-13", "2026-11-20"]
    assert [p["is_today"] for p in payload["points"]] == [False, False]
    assert payload["points"][1]["tracked"]["categories"][0]["positions"][0]["ticker"] == "ABC"
    assert payload["points"][1]["personal"] is None
    assert payload["ledger"] is None
    assert payload["generated_at"] == "2026-11-28 09:30"


def test_source_freshness_separates_data_dates_from_import_times(tmp_path):
    workspace = Workspace(tmp_path)
    add_updates(workspace, update("2026-11-13", 40), update("2026-11-27", 60))
    portfolio = PortfolioSqliteStore(workspace.portfolio_database)
    portfolio.initialize()
    portfolio.merge_import(PortfolioImportBatch("synthetic-test-account", (), (
        CashMovement("deposit", date(2026, 11, 18), "DEPOSIT", Decimal("100")),
    )))
    workspace.prices_file.parent.mkdir(parents=True, exist_ok=True)
    workspace.prices_file.write_text(
        "date,ticker,close_usd\n2026-11-23,ABC,90.00\n", encoding="utf-8",
    )
    status = ImportStatusStore(workspace.import_status_file)
    status.record_completed("broker", datetime(2026, 11, 28, 8, 15, tzinfo=timezone.utc))
    status.record_completed("prices", datetime(2026, 11, 28, 9, 15, tzinfo=timezone.utc))
    status.record_completed("updates", datetime(2026, 11, 28, 10, 15, tzinfo=timezone.utc))

    freshness = build(workspace, date(2026, 11, 20))["source_freshness"]

    assert freshness == {
        "broker": {"data_through": "2026-11-18", "last_import_at": "2026-11-28T08:15:00+00:00"},
        "prices": {"data_through": "2026-11-23", "last_import_at": "2026-11-28T09:15:00+00:00"},
        "updates": {"data_through": "2026-11-27", "last_import_at": "2026-11-28T10:15:00+00:00"},
    }


def test_portfolio_only(testdata_workspace):
    """Without updates the report has one today point with the test data portfolio values, ledger and history."""
    payload = build(testdata_workspace, date(2026, 11, 20))
    (point,) = payload["points"]
    me = point["personal"]

    assert (payload["has_updates"], payload["has_portfolio"]) == (False, True)
    assert (point["date"], point["is_today"], point["tracked"], point["comparison"]) == ("2026-11-20", True, None, None)
    assert me["available"]
    assert (me["total_value"], me["cash_usd"], me["realized_pnl"]) == (2002.0, 967.0, 118.4)
    assert me["unrealized_pnl"] == pytest.approx(83.6)
    assert me["weights"]["ABC"] == pytest.approx(51.698, abs=0.001)
    assert me["positions"][0] == {
        "ticker": "ABC", "shares": "9", "cost_basis": 951.4, "average_cost": pytest.approx(105.7111, abs=0.0001),
        "close": "115.00", "price_date": "2026-11-20", "value": 1035.0, "weight": pytest.approx(51.698, abs=0.001),
        "pnl": pytest.approx(83.6),
    }
    assert payload["ledger"]["trades"][-1] == {
        "id": "T003", "date": "2026-11-19", "time": "2026-11-19 11:30", "ticker": "ABC", "side": "SELL",
        "quantity": "6", "price": "120.00", "fee": 1.0, "amount": 719.0, "realized_pnl": pytest.approx(118.4),
    }
    assert payload["ledger"]["trades"][0]["realized_pnl"] is None
    assert [flow["type"] for flow in payload["ledger"]["cash_flows"]] == ["DEPOSIT", "WITHDRAWAL"]
    assert [p["date"][-2:] for p in payload["value_history"]] == ["13", "16", "17", "18", "19", "20"]
    assert len(payload["prices"]) == 5


def test_updates_and_portfolio(testdata_workspace):
    """
    On an update day that update is the last point; later, a today point is compared with the latest update and
    warns about the 8-day-old ABC price.
    """
    add_updates(testdata_workspace, update("2026-11-16", 40), update("2026-11-20", 50), update("2026-11-21", 70))

    on_update_day = build(testdata_workspace, date(2026, 11, 20))
    later = build(testdata_workspace, date(2026, 11, 28))

    assert [p["date"] for p in on_update_day["points"]] == ["2026-11-16", "2026-11-20"]
    comparison = on_update_day["points"][1]["comparison"]
    assert comparison["rows"]["ABC"]["status"] == "Both"
    assert comparison["rows"]["ABC"]["difference"] == pytest.approx(1.698, abs=0.001)
    assert "overlap" not in comparison
    assert comparison["share_plan"][0]["action"] == "hold"

    today = later["points"][-1]
    assert [p["date"] for p in later["points"]][-2:] == ["2026-11-21", "2026-11-28"]
    assert today["is_today"]
    assert today["tracked"]["date"] == "2026-11-21"
    assert today["comparison"]["update_age_days"] == 7
    assert not today["comparison"]["stale"]
    assert "ABC (2026-11-20, 8 days old)" in today["personal"]["warning"]


def test_missing_prices(testdata_workspace):
    """Without an ABC price on the first update day, that point keeps cash but has no value or comparison."""
    testdata_workspace.prices_file.write_text("date,ticker,close_usd\n2026-11-17,ABC,110\n", encoding="utf-8")
    add_updates(testdata_workspace, update("2026-11-16", 40), update("2026-11-17", 40))

    payload = build(testdata_workspace, date(2026, 11, 17))
    first = payload["points"][0]

    assert first["comparison"] is None
    assert not first["personal"]["available"]
    assert first["personal"]["total_value"] is None
    assert first["personal"]["cash_usd"] == 999.0
    assert "Missing closing prices on or before 2026-11-16: ABC" in first["personal"]["warning"]
    assert {"date": "2026-11-16", "missing": True} in payload["value_history"]
    assert payload["points"][1]["comparison"] is not None


def test_reports_unrecognized_lines(tmp_path):
    """An unknown line in an update becomes a warning prefixed with the update date."""
    workspace = Workspace(tmp_path)
    add_updates(workspace, update("2026-11-20", 50, "mystery </script> line\n"))

    data = ReportBuilder(workspace, date(2026, 11, 20)).build()

    assert data.warnings == ("2026-11-20: mystery </script> line",)
    assert len(data.snapshots) == 1


def test_rejects_empty_workspace(tmp_path):
    """An empty workspace cannot produce a report."""
    workspace = Workspace(tmp_path)
    workspace.portfolio_dir.mkdir()
    with pytest.raises(ValueError, match="Nothing to report"):
        build(workspace, date(2026, 11, 20))


def test_requires_update_without_portfolio(tmp_path):
    """With updates only and no update up to `as_of`, there is nothing to show."""
    workspace = Workspace(tmp_path)
    add_updates(workspace, update("2026-11-20", 50))
    with pytest.raises(ValueError, match="No tracked update on or before 2026-11-19"):
        build(workspace, date(2026, 11, 19))


def test_latest_same_day_update_is_used_for_the_end_date(testdata_workspace):
    early = RawUpdate("z-early", "2026-11-20T09:00:00Z", "99:1 EQUITY:OPTIONS RATIO\n10% - $ABC\nCASH: 90%")
    late = RawUpdate("a-late", "2026-11-20T16:00:00Z", "99:1 EQUITY:OPTIONS RATIO\n20% - $ABC\nCASH: 80%")
    RawUpdateStore(testdata_workspace.updates_file).add([late, early])

    payload = build(testdata_workspace, date(2026, 11, 21))

    assert [point["tracked"]["update_id"] for point in payload["points"]] == ["z-early", "a-late", "a-late"]


@pytest.mark.parametrize("quantity", ["0.6", "0.000001"])
def test_share_plan_shows_the_fraction_remaining_after_a_whole_share_action(tmp_path, quantity):
    workspace = Workspace(tmp_path)
    workspace.portfolio_dir.mkdir()
    store = PortfolioSqliteStore(workspace.portfolio_database)
    store.initialize()
    store.merge_import(PortfolioImportBatch(
        "synthetic-test-account",
        (Trade("T1", datetime.fromisoformat("2026-11-20T10:00:00+00:00"), "ABC", "BUY",
               Decimal(quantity), Decimal("100"), Decimal("0")),),
        (CashMovement("C1", date(2026, 11, 20), "DEPOSIT", Decimal("100")),),
    ))
    workspace.prices_file.write_text("date,ticker,close_usd\n2026-11-20,ABC,100\n", encoding="utf-8")
    add_updates(workspace, update("2026-11-20", 0))

    payload = build(workspace, date(2026, 11, 20))
    (item,) = payload["points"][0]["comparison"]["share_plan"]

    assert item["action"] == "hold"
    assert item["current_shares"] == item["resulting_shares"] == quantity
    assert item["target_shares"] == "0"
