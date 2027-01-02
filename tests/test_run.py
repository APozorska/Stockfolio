import io
import json
import os
import shutil
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from stockfolio.cli import import_prices, report
from stockfolio.import_status import ImportStatusStore
from stockfolio.portfolio.import_payload import PortfolioImportBatch
from stockfolio.portfolio.records import CashMovement
from stockfolio.portfolio.sqlite_store import PortfolioSqliteStore
from stockfolio.prices.csv_store import PriceCsvStore
from stockfolio.prices.price_book import ClosingPrice
from stockfolio.prices.provider import (
    NoPriceDataError,
    ProviderDataAccessError,
    UnsupportedSymbolError,
)
from stockfolio.run import main
from stockfolio.updates.records import RawUpdate
from stockfolio.updates.store import RawUpdateStore
from stockfolio.workspace import Workspace


def run(*args: str, config: Path | None = None) -> tuple[int, str, str]:
    """Run a command with `config` as stockfolio.toml and return the exit code, output and error output."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(args), config_file=config)
    return code, out.getvalue(), err.getvalue()


def config_for(tmp_path: Path, workspace_root: Path) -> Path:
    """Write a stockfolio.toml in a separate `repo` folder that points to `workspace_root` and return its path."""
    config = tmp_path / "repo" / "stockfolio.toml"
    config.parent.mkdir(exist_ok=True)
    config.write_text(f'workspace = "{workspace_root.as_posix()}"\n', encoding="utf-8")
    return config


def report_data(path) -> dict:
    """Return the data embedded in a generated report."""
    html = path.read_text(encoding="utf-8")
    return json.JSONDecoder().raw_decode(html.split("const DATA = ", 1)[1])[0]


class FakeBatchProvider:
    MAX_BATCH_SIZE = 8

    def get_daily_closes_batch(self, requests):
        for ticker, start, end in requests:
            try:
                result = self.get_daily_closes(ticker, start, end)
            except ValueError as exc:
                result = exc
            yield ticker, result


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["--help"], ["import-updates", "import-broker", "import-prices", "report"]),
        (["import-updates", "--help"], ["import-updates", "file"]),
        (["import-broker", "--help"], ["--dry-run", "imports/broker"]),
        (["import-prices", "--help"], ["import-prices", "--from-date", "--to-date"]),
        (["report", "--help"], ["--demo", "--as-of", "--output-path", "--excel", "--archive"]),
    ],
)
def test_dispatches_help_without_loading_workspace(args, expected, tmp_path):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err), pytest.raises(SystemExit) as exc:
        main(args, config_file=tmp_path / "missing.toml")

    assert exc.value.code == 0
    assert all(text in out.getvalue() for text in expected)
    assert err.getvalue() == ""


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["report", "--as-of", "not-a-date"], "--as-of"),
        (["demo", "--excel"], "invalid choice: 'demo'"),
    ],
)
def test_rejects_invalid_command_arguments(args, expected, tmp_path):
    err = io.StringIO()
    with redirect_stderr(err), pytest.raises(SystemExit) as exc:
        main(args, config_file=tmp_path / "missing.toml")

    assert exc.value.code == 2
    assert expected in err.getvalue()


def test_import_updates_and_report(tmp_path, testdata_workspace):
    """
    Importing lists unrecognized lines and skips the same file the second time; the report writes the HTML,
    the Excel file and one archived copy.
    """
    updates = tmp_path / "updates.txt"
    updates.write_text("DATE: 2026-11-20\n99:1 EQUITY:OPTIONS RATIO\n50% - $ABC\nodd line\nCASH: 50%\n", encoding="utf-8")
    config = config_for(tmp_path, testdata_workspace.root)

    assert run("import-updates", str(updates), config=config)[:2] == (
        0, f"  ? 2026-11-20: unrecognized line: odd line\nUpdates imported -> {testdata_workspace.updates_file}\n",
    )
    assert "updates" in ImportStatusStore(testdata_workspace.import_status_file).load()
    stored_updates = testdata_workspace.updates_file.read_bytes()
    assert run("import-updates", str(updates), config=config)[0] == 0
    assert testdata_workspace.updates_file.read_bytes() == stored_updates

    code, out, _ = run("report", "--as-of", "2026-11-28", "--excel", "--archive", config=config)
    output = testdata_workspace.reports_dir / "report.html"

    assert code == 0
    assert f"Report -> {output}" in out
    assert (testdata_workspace.reports_dir / "snapshots.xlsx").exists()
    assert len(list((testdata_workspace.reports_dir / "history").glob("report_*.html"))) == 1
    data = report_data(output)
    assert [p["date"] for p in data["points"]] == ["2026-11-20", "2026-11-28"]


def test_import_updates_defaults_to_the_only_workspace_txt(tmp_path, testdata_workspace):
    update_file = testdata_workspace.root / "imports" / "updates" / "weeks.txt"
    update_file.parent.mkdir(parents=True)
    update_file.write_text("DATE: 2026-11-20\n95:5 EQUITY:OPTIONS RATIO\n", encoding="utf-8")
    config = config_for(tmp_path, testdata_workspace.root)

    code, output, _ = run("import-updates", config=config)

    assert code == 0
    assert f"Updates imported -> {testdata_workspace.updates_file}" in output


def test_import_prices_fetches_personal_and_tracked_tickers(tmp_path, testdata_workspace, monkeypatch):
    class FrozenDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 11, 22)

    calls = []

    class FakePriceProvider(FakeBatchProvider):
        def __init__(self, api_key):
            assert api_key == "test-key"

        def get_daily_closes(self, ticker, start, end):
            calls.append((ticker, start, end))
            return [ClosingPrice(date(2026, 11, 21), ticker, Decimal("116.00"))]

    testdata_workspace.prices_file.write_text("date,ticker,close_usd\n", encoding="utf-8")
    provider_config = tmp_path / ".conf"
    provider_config.write_text('twelve_data_api_key = "test-key"\n', encoding="utf-8")
    monkeypatch.setattr(import_prices, "PRICE_CONFIG_PATH", provider_config)
    monkeypatch.setattr(import_prices, "date", FrozenDate)
    monkeypatch.setattr(import_prices, "PriceProvider", FakePriceProvider)
    RawUpdateStore(testdata_workspace.updates_file).add([
        RawUpdate(
            "tracked-1",
            "2026-11-20T12:00:00+00:00",
            "95:5 EQUITY:OPTIONS RATIO\n50% - $XYZ\nodd line\nCASH: 50%",
            "test",
        )
    ])
    config = config_for(tmp_path, testdata_workspace.root)

    code, output, error = run("import-prices", config=config)

    assert (code, error) == (0, "")
    assert calls == [
        ("ABC", date(2026, 11, 16), date(2026, 11, 21)),
        ("XYZ", date(2026, 11, 16), date(2026, 11, 21)),
    ]
    assert output == (
        "  ? 2026-11-20: unrecognized line: odd line\n"
        "Fetching daily prices for ABC (1/2) from 2026-11-16 through 2026-11-21...\n"
        "Fetching daily prices for XYZ (2/2) from 2026-11-16 through 2026-11-21...\n"
        "Saved 1 new row for ABC (1 daily price fetched).\n"
        "Saved 1 new row for XYZ (1 daily price fetched).\n"
        f"Price import finished: 2 new rows; destination: {testdata_workspace.prices_file}\n"
        "Symbols: 2 fetched, 0 skipped without request, 0 skipped with warnings.\n"
    )
    prices = testdata_workspace.prices_file.read_text(encoding="utf-8")
    assert "2026-11-21,ABC,116.00" in prices
    assert "2026-11-21,XYZ,116.00" in prices
    assert "prices" in ImportStatusStore(testdata_workspace.import_status_file).load()


def test_import_prices_skips_current_prices_and_fetches_only_after_latest_close(
    tmp_path, testdata_workspace, monkeypatch
):
    class FrozenDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 11, 22)

    calls = []

    class FakePriceProvider(FakeBatchProvider):
        def __init__(self, api_key):
            assert api_key == "test-key"

        def get_daily_closes(self, ticker, start, end):
            calls.append((ticker, start, end))
            return [ClosingPrice(end, ticker, Decimal("116.00"))]

    testdata_workspace.prices_file.write_text("date,ticker,close_usd\n", encoding="utf-8")
    PriceCsvStore(testdata_workspace.prices_file).add([
        ClosingPrice(date(2026, 11, 21), "ABC", Decimal("115.00")),
        ClosingPrice(date(2026, 11, 19), "DEF", Decimal("114.00")),
    ])
    provider_config = tmp_path / ".conf"
    provider_config.write_text('twelve_data_api_key = "test-key"\n', encoding="utf-8")
    monkeypatch.setattr(import_prices, "PRICE_CONFIG_PATH", provider_config)
    monkeypatch.setattr(import_prices, "date", FrozenDate)
    monkeypatch.setattr(import_prices, "PriceProvider", FakePriceProvider)
    RawUpdateStore(testdata_workspace.updates_file).add([
        RawUpdate(
            "tracked-1",
            "2026-11-20T12:00:00+00:00",
            "95:5 EQUITY:OPTIONS RATIO\n25% - $DEF\n25% - $XYZ\nCASH: 50%",
            "test",
        )
    ])
    config = config_for(tmp_path, testdata_workspace.root)

    code, output, error = run("import-prices", config=config)

    assert (code, error) == (0, "")
    assert calls == [
        ("DEF", date(2026, 11, 20), date(2026, 11, 21)),
        ("XYZ", date(2026, 11, 16), date(2026, 11, 21)),
    ]
    assert output == (
        "Skipping ABC: stored prices already reach 2026-11-21.\n"
        "Fetching daily prices for DEF (2/3) from 2026-11-20 through 2026-11-21...\n"
        "Fetching daily prices for XYZ (3/3) from 2026-11-16 through 2026-11-21...\n"
        "Saved 1 new row for DEF (1 daily price fetched).\n"
        "Saved 1 new row for XYZ (1 daily price fetched).\n"
        f"Price import finished: 2 new rows; destination: {testdata_workspace.prices_file}\n"
        "Symbols: 2 fetched, 1 skipped without request, 0 skipped with warnings.\n"
    )


def test_import_prices_accepts_explicit_date_range(tmp_path, testdata_workspace, monkeypatch):
    class FrozenDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 11, 22)

    calls = []

    class FakePriceProvider(FakeBatchProvider):
        def __init__(self, api_key):
            assert api_key == "test-key"

        def get_daily_closes(self, ticker, start, end):
            calls.append((ticker, start, end))
            return [ClosingPrice(end, ticker, Decimal("116.00"))]

    testdata_workspace.prices_file.write_text("date,ticker,close_usd\n", encoding="utf-8")
    provider_config = tmp_path / ".conf"
    provider_config.write_text('twelve_data_api_key = "test-key"\n', encoding="utf-8")
    monkeypatch.setattr(import_prices, "PRICE_CONFIG_PATH", provider_config)
    monkeypatch.setattr(import_prices, "date", FrozenDate)
    monkeypatch.setattr(import_prices, "PriceProvider", FakePriceProvider)
    config = config_for(tmp_path, testdata_workspace.root)

    code, output, error = run(
        "import-prices", "--from-date", "2026-11-18", "--to-date", "2026-11-20", config=config
    )

    assert (code, error) == (0, "")
    assert calls == [("ABC", date(2026, 11, 18), date(2026, 11, 20))]
    assert "Fetching daily prices for ABC (1/1) from 2026-11-18 through 2026-11-20...\n" in output
    assert "Price import finished: 1 new row" in output


@pytest.fixture
def cash_only_price_workspace(tmp_path, monkeypatch):
    class FrozenDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 11, 22)

    workspace = Workspace(tmp_path / "workspace")
    store = PortfolioSqliteStore(workspace.portfolio_database)
    store.initialize()
    store.merge_import(PortfolioImportBatch("synthetic-test-account", (), (
        CashMovement("deposit", date(2026, 11, 18), "DEPOSIT", Decimal("100")),
    )))
    provider_config = tmp_path / ".conf"
    provider_config.write_text('twelve_data_api_key = "test-key"\n', encoding="utf-8")
    monkeypatch.setattr(import_prices, "PRICE_CONFIG_PATH", provider_config)
    monkeypatch.setattr(import_prices, "date", FrozenDate)
    return workspace, config_for(tmp_path, workspace.root)


def test_import_prices_fetches_tracked_symbols_without_trades(cash_only_price_workspace, monkeypatch):
    workspace, config = cash_only_price_workspace
    RawUpdateStore(workspace.updates_file).add([
        RawUpdate("tracked-1", "2026-11-20T12:00:00+00:00",
                  "95:5 EQUITY:OPTIONS RATIO\n50% - $XYZ\nCASH: 50%", "test"),
    ])
    calls = []

    class FakePriceProvider(FakeBatchProvider):
        def __init__(self, api_key):
            assert api_key == "test-key"

        def get_daily_closes(self, ticker, start, end):
            calls.append((ticker, start, end))
            return [ClosingPrice(end, ticker, Decimal("116.00"))]

    monkeypatch.setattr(import_prices, "PriceProvider", FakePriceProvider)
    code, _, error = run(
        "import-prices", "--from-date", "2026-11-18", "--to-date", "2026-11-20", config=config,
    )

    assert (code, error) == (0, "")
    assert calls == [("XYZ", date(2026, 11, 18), date(2026, 11, 20))]
    assert PriceCsvStore(workspace.prices_file).load() == [
        ClosingPrice(date(2026, 11, 20), "XYZ", Decimal("116.00")),
    ]


def test_import_prices_without_trades_requires_start_date(cash_only_price_workspace):
    workspace, config = cash_only_price_workspace

    code, _, error = run("import-prices", config=config)

    assert code == 1
    assert "No portfolio trades found" in error
    assert "pass --from-date" in error
    assert not workspace.import_status_file.exists()


def test_import_prices_without_symbols_reports_error(cash_only_price_workspace):
    workspace, config = cash_only_price_workspace

    code, _, error = run(
        "import-prices", "--from-date", "2026-11-18", "--to-date", "2026-11-20", config=config,
    )

    assert code == 1
    assert "No tickers found in portfolio trades or tracked updates" in error
    assert not workspace.import_status_file.exists()
    assert not workspace.prices_file.exists()


def test_import_prices_summarizes_when_every_symbol_is_skipped(cash_only_price_workspace, monkeypatch):
    workspace, config = cash_only_price_workspace
    RawUpdateStore(workspace.updates_file).add([
        RawUpdate("tracked-1", "2026-11-20T12:00:00+00:00",
                  "95:5 EQUITY:OPTIONS RATIO\n50% - $XYZ\nCASH: 50%", "test"),
    ])

    class FakePriceProvider(FakeBatchProvider):
        def __init__(self, api_key):
            assert api_key == "test-key"

        def get_daily_closes(self, ticker, start, end):
            raise UnsupportedSymbolError("unsupported symbol")

    monkeypatch.setattr(import_prices, "PriceProvider", FakePriceProvider)
    code, output, error = run(
        "import-prices", "--from-date", "2026-11-18", "--to-date", "2026-11-20", config=config,
    )

    assert (code, error) == (0, "")
    assert "Price import finished: 0 new rows;" in output
    assert "Symbols: 0 fetched, 0 skipped without request, 1 skipped with warnings (XYZ)." in output
    assert not workspace.prices_file.exists()


def test_import_prices_rejects_end_date_after_latest_completed_close(
    tmp_path, testdata_workspace, monkeypatch
):
    class FrozenDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 11, 22)

    provider_config = tmp_path / ".conf"
    provider_config.write_text('twelve_data_api_key = "test-key"\n', encoding="utf-8")
    monkeypatch.setattr(import_prices, "PRICE_CONFIG_PATH", provider_config)
    monkeypatch.setattr(import_prices, "date", FrozenDate)
    config = config_for(tmp_path, testdata_workspace.root)

    code, output, error = run("import-prices", "--to-date", "2026-11-22", config=config)

    assert (code, output) == (1, "")
    assert "after the latest completed date 2026-11-21" in error


def test_import_prices_skips_unsupported_ticker_and_saves_other_prices(
    tmp_path, testdata_workspace, monkeypatch
):
    class FrozenDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 11, 22)

    calls = []

    class FakePriceProvider(FakeBatchProvider):
        def __init__(self, api_key):
            assert api_key == "test-key"

        def get_daily_closes(self, ticker, start, end):
            calls.append(ticker)
            if ticker == "ABC":
                raise UnsupportedSymbolError(
                    "Twelve Data does not recognize symbol ABC: symbol is invalid"
                )
            if ticker == "XYZ":
                raise NoPriceDataError(
                    "Twelve Data returned no daily prices for XYZ from 2026-11-16 through 2026-11-21"
                )
            if ticker == "FSLR":
                raise ProviderDataAccessError(
                    "Twelve Data denied access to the data feed for FSLR: "
                    "You are not authorized to access OCEA data."
                )
            return [ClosingPrice(date(2026, 11, 21), ticker, Decimal("116.00"))]

    testdata_workspace.prices_file.write_text("date,ticker,close_usd\n", encoding="utf-8")
    provider_config = tmp_path / ".conf"
    provider_config.write_text('twelve_data_api_key = "test-key"\n', encoding="utf-8")
    monkeypatch.setattr(import_prices, "PRICE_CONFIG_PATH", provider_config)
    monkeypatch.setattr(import_prices, "date", FrozenDate)
    monkeypatch.setattr(import_prices, "PriceProvider", FakePriceProvider)
    RawUpdateStore(testdata_workspace.updates_file).add([
        RawUpdate(
            "tracked-1",
            "2026-11-20T12:00:00+00:00",
            "95:5 EQUITY:OPTIONS RATIO\n25% - $XYZ\n25% - $DEF\n25% - $FSLR\nCASH: 25%",
            "test",
        )
    ])
    config = config_for(tmp_path, testdata_workspace.root)

    code, output, error = run("import-prices", config=config)

    assert (code, error) == (0, "")
    assert calls == ["ABC", "DEF", "FSLR", "XYZ"]
    assert output == (
        "Fetching daily prices for ABC (1/4) from 2026-11-16 through 2026-11-21...\n"
        "Fetching daily prices for DEF (2/4) from 2026-11-16 through 2026-11-21...\n"
        "Fetching daily prices for FSLR (3/4) from 2026-11-16 through 2026-11-21...\n"
        "Fetching daily prices for XYZ (4/4) from 2026-11-16 through 2026-11-21...\n"
        "warning: skipping unsupported ticker ABC: "
        "Twelve Data does not recognize symbol ABC: symbol is invalid\n"
        "Saved 1 new row for DEF (1 daily price fetched).\n"
        "warning: skipping ticker FSLR because its data feed is restricted: "
        "Twelve Data denied access to the data feed for FSLR: "
        "You are not authorized to access OCEA data.\n"
        "warning: skipping ticker XYZ with no returned prices: "
        "Twelve Data returned no daily prices for XYZ from 2026-11-16 through 2026-11-21\n"
        f"Price import finished: 1 new row; destination: {testdata_workspace.prices_file}\n"
        "Symbols: 1 fetched, 0 skipped without request, 3 skipped with warnings (ABC, FSLR, XYZ).\n"
    )
    imported = [
        price for price in PriceCsvStore(testdata_workspace.prices_file).load()
        if price.date == date(2026, 11, 21)
    ]
    assert imported == [ClosingPrice(date(2026, 11, 21), "DEF", Decimal("116.00"))]


def test_import_prices_keeps_prior_ticker_when_later_request_fails(
    tmp_path, testdata_workspace, monkeypatch
):
    class FrozenDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 11, 22)

    class FakePriceProvider(FakeBatchProvider):
        def __init__(self, api_key):
            assert api_key == "test-key"

        def get_daily_closes(self, ticker, start, end):
            if ticker == "XYZ":
                raise ValueError("Twelve Data request failed")
            return [ClosingPrice(date(2026, 11, 21), ticker, Decimal("116.00"))]

    testdata_workspace.prices_file.write_text("date,ticker,close_usd\n", encoding="utf-8")
    provider_config = tmp_path / ".conf"
    provider_config.write_text('twelve_data_api_key = "test-key"\n', encoding="utf-8")
    monkeypatch.setattr(import_prices, "PRICE_CONFIG_PATH", provider_config)
    monkeypatch.setattr(import_prices, "date", FrozenDate)
    monkeypatch.setattr(import_prices, "PriceProvider", FakePriceProvider)
    RawUpdateStore(testdata_workspace.updates_file).add([
        RawUpdate(
            "tracked-1",
            "2026-11-20T12:00:00+00:00",
            "95:5 EQUITY:OPTIONS RATIO\n50% - $XYZ\nCASH: 50%",
            "test",
        )
    ])
    config = config_for(tmp_path, testdata_workspace.root)

    code, output, error = run("import-prices", config=config)

    assert (code, error) == (1, "error: Twelve Data batch failed: XYZ: Twelve Data request failed\n")
    assert "Fetching daily prices for ABC (1/2) from 2026-11-16 through 2026-11-21...\n" in output
    assert "Saved 1 new row for ABC (1 daily price fetched).\n" in output
    assert "Fetching daily prices for XYZ (2/2) from 2026-11-16 through 2026-11-21...\n" in output
    assert "2026-11-21,ABC,116.00" in testdata_workspace.prices_file.read_text(encoding="utf-8")
    assert "2026-11-21,XYZ,116.00" not in testdata_workspace.prices_file.read_text(encoding="utf-8")


def test_import_prices_batches_requests_and_respects_credit_limit(tmp_path, testdata_workspace, monkeypatch):
    class FrozenDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 11, 22)

    clock = [0.0]
    batches = []

    def fake_urlopen(request, timeout):
        items = json.loads(request.data)
        batches.append((clock[0], items))
        data = {}
        for key, item in items.items():
            query = parse_qs(urlparse(item["url"]).query)
            data[key] = {"status": "success", "response": {
                "meta": {"currency": "USD", "symbol": query["symbol"][0]},
                "values": [{"datetime": "2026-11-20", "close": "10"}],
            }}
        return io.BytesIO(json.dumps({"status": "success", "data": data}).encode("utf-8"))

    testdata_workspace.prices_file.write_text("date,ticker,close_usd\n", encoding="utf-8")
    provider_config = tmp_path / ".conf"
    provider_config.write_text('twelve_data_api_key = "test-key"\n', encoding="utf-8")
    monkeypatch.setattr(import_prices, "PRICE_CONFIG_PATH", provider_config)
    monkeypatch.setattr(import_prices, "date", FrozenDate)
    monkeypatch.setattr("stockfolio.prices.provider.urlopen", fake_urlopen)
    monkeypatch.setattr("stockfolio.prices.provider.time.monotonic", lambda: clock[0])
    monkeypatch.setattr("stockfolio.prices.provider.time.sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    RawUpdateStore(testdata_workspace.updates_file).add([
        RawUpdate("tracked-1", "2026-11-20T12:00:00+00:00",
                  "95:5 EQUITY:OPTIONS RATIO\n"
                  + "".join(f"10% - ${ticker}\n" for ticker in ("DEF", "GHI", "JKL", "MNO", "PQR", "STU", "VWX", "XYZ"))
                  + "CASH: 20%", "test"),
    ])
    config = config_for(tmp_path, testdata_workspace.root)

    code, output, error = run("import-prices", config=config)

    assert (code, error) == (0, "")
    assert [len(items) for _, items in batches] == [8, 1]
    assert batches[1][0] >= 60
    assert len(PriceCsvStore(testdata_workspace.prices_file).load()) == 9
    assert "Symbols: 9 fetched, 0 skipped without request, 0 skipped with warnings." in output


def test_import_prices_saves_successes_from_a_partially_failed_batch(tmp_path, testdata_workspace, monkeypatch):
    class FrozenDate(date):
        @classmethod
        def today(cls):
            return cls(2026, 11, 22)

    payload = {"status": "success", "data": {
        "0": {"status": "error", "response": {"code": 429, "message": "Credit limit reached"}},
        "1": {"status": "success", "response": {
            "meta": {"currency": "USD", "symbol": "XYZ"},
            "values": [{"datetime": "2026-11-20", "close": "10"}],
        }},
    }}
    testdata_workspace.prices_file.write_text("date,ticker,close_usd\n", encoding="utf-8")
    provider_config = tmp_path / ".conf"
    provider_config.write_text('twelve_data_api_key = "test-key"\n', encoding="utf-8")
    monkeypatch.setattr(import_prices, "PRICE_CONFIG_PATH", provider_config)
    monkeypatch.setattr(import_prices, "date", FrozenDate)
    monkeypatch.setattr(
        "stockfolio.prices.provider.urlopen",
        lambda *_args, **_kwargs: io.BytesIO(json.dumps(payload).encode("utf-8")),
    )
    RawUpdateStore(testdata_workspace.updates_file).add([
        RawUpdate("tracked-1", "2026-11-20T12:00:00+00:00",
                  "95:5 EQUITY:OPTIONS RATIO\n50% - $XYZ\nCASH: 50%", "test"),
    ])
    config = config_for(tmp_path, testdata_workspace.root)

    code, _, error = run("import-prices", config=config)

    assert code == 1
    assert "ABC" in error and "429" in error
    assert PriceCsvStore(testdata_workspace.prices_file).load() == [
        ClosingPrice(date(2026, 11, 20), "XYZ", Decimal("10")),
    ]
    assert not testdata_workspace.import_status_file.exists()


def test_import_prices_requires_provider_config(tmp_path, testdata_workspace, monkeypatch):
    provider_config = tmp_path / ".conf"
    monkeypatch.setattr(import_prices, "PRICE_CONFIG_PATH", provider_config)
    config = config_for(tmp_path, testdata_workspace.root)

    code, output, error = run("import-prices", config=config)

    assert (code, output) == (1, "")
    assert str(provider_config) in error
    assert "copy .conf.example to .conf" in error


def test_import_prices_rejects_invalid_provider_config(tmp_path, testdata_workspace, monkeypatch):
    provider_config = tmp_path / ".conf"
    provider_config.write_text('twelve_data_api_key = "secret-token"\ninvalid = [\n', encoding="utf-8")
    monkeypatch.setattr(import_prices, "PRICE_CONFIG_PATH", provider_config)
    config = config_for(tmp_path, testdata_workspace.root)

    code, output, error = run("import-prices", config=config)

    assert (code, output) == (1, "")
    assert "Invalid price provider config file" in error
    assert "secret-token" not in error


def test_reports_errors_without_traceback(tmp_path):
    """A missing config, an empty workspace or a missing import file gives one error line and exit code 1."""
    code, out, err = run("report", config=tmp_path / "stockfolio.toml")
    assert (code, out) == (1, "")
    assert "not found: copy stockfolio.example.toml" in err

    config = config_for(tmp_path, tmp_path / "empty")
    code, out, err = run("report", config=config)
    assert (code, out) == (1, "")
    assert err.startswith("error: Nothing to report in")

    code, _, err = run("import-updates", str(tmp_path / "missing.txt"), config=config)
    assert code == 1
    assert "missing.txt" in err


def test_report_does_not_overwrite_broker_export(tmp_path, testdata_workspace):
    directory = testdata_workspace.broker_import_dir
    directory.mkdir(parents=True)
    export = directory / "statement.xlsx"
    export.write_bytes(b"synthetic workbook")
    config = config_for(tmp_path, testdata_workspace.root)

    code, _, err = run("report", "--output-path", str(export), config=config)

    assert code == 1
    assert "Refusing to overwrite input file" in err
    assert export.read_bytes() == b"synthetic workbook"


def test_reports_invalid_update_fields_without_traceback(tmp_path):
    workspace = tmp_path / "workspace"
    updates = workspace / "updates" / "raw.jsonl"
    updates.parent.mkdir(parents=True)
    updates.write_text(
        json.dumps({"id": "bad", "timestamp": "2026-11-20T12:00:00Z", "content": 123}) + "\n",
        encoding="utf-8",
    )

    code, out, err = run("report", config=config_for(tmp_path, workspace))

    assert (code, out) == (1, "")
    assert err == f"error: {updates}:1: content must be text\n"


def test_demo_builds_report(tmp_path):
    """
    The demo data from examples/demo produce six updates and a today point with no unrecognized lines, a stale
    KITE price and the expected rebalancing actions; running the demo again overwrites the report.
    """
    output = tmp_path / "demo" / "report.html"

    config = tmp_path / "stockfolio.toml"
    config.write_text("invalid TOML that demo must not read", encoding="utf-8")
    code, out, _ = run("report", "--demo", "--output-path", str(output), config=config)
    assert code == 0
    assert out == f"Report -> {output}\n"
    data = report_data(output)
    assert data["title"] == "demo"
    assert (data["has_updates"], data["has_portfolio"], data["warnings"]) == (True, True, [])
    assert [p["date"] for p in data["points"]] == [
        "2026-09-04", "2026-09-11", "2026-09-18", "2026-09-25", "2026-10-02", "2026-10-09", "2026-10-14",
    ]
    today = data["points"][-1]
    assert today["is_today"] and today["comparison"] is not None
    assert "KITE (2026-09-25, 19 days old)" in today["personal"]["warning"]
    actions = {item["ticker"]: item["action"] for item in data["points"][5]["comparison"]["share_plan"]}
    assert (actions["JOLT"], actions["FLUX"], actions["KITE"]) == ("not_calculated", "not_calculated", "sell")

    assert run("report", "--demo", "--output-path", str(output), config=config)[0] == 0


def test_missing_required_dependencies_stop_cli_startup():
    env = {**os.environ, "PYTHONPATH": ""}
    result = subprocess.run(
        [sys.executable, "-S", "-m", "stockfolio.run", "--help"],
        cwd=Path(__file__).resolve().parent.parent, env=env, capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert "ModuleNotFoundError: No module named" in result.stderr


@pytest.fixture
def demo_source(tmp_path, monkeypatch):
    demo_dir = tmp_path / "examples" / "demo"
    (demo_dir / "portfolio").mkdir(parents=True)
    repo_demo = Path(__file__).resolve().parent.parent / "examples" / "demo"
    shutil.copyfile(repo_demo / "portfolio" / "demo_export.xlsx", demo_dir / "portfolio" / "demo_export.xlsx")
    (demo_dir / "updates.txt").write_text(
        "DATE: 2026-10-09\n99:1 EQUITY:OPTIONS RATIO\nCASH: 100%\n", encoding="utf-8",
    )
    monkeypatch.setattr(report, "get_repo_root", lambda: tmp_path)
    return demo_dir


@pytest.mark.parametrize("report_fails", [False, True])
def test_demo_isolates_and_cleans_working_files(demo_source, monkeypatch, report_fails):
    demo_dir = demo_source
    existing_work_dir = demo_dir / ".work"
    existing_work_dir.mkdir()
    existing_file = existing_work_dir / "keep.txt"
    existing_file.write_text("existing work", encoding="utf-8")
    temporary_folders = []

    original_build = report.ReportBuilder.build

    def build_report(builder):
        temporary_folders.append(builder.workspace.root.parent)
        assert builder.workspace.updates_file.is_file()
        if report_fails:
            raise OSError("report could not be written")
        return original_build(builder)

    monkeypatch.setattr(report.ReportBuilder, "build", build_report)

    code, _, err = run("report", "--demo")

    assert code == (1 if report_fails else 0)
    assert err == ("error: report could not be written\n" if report_fails else "")
    assert len(temporary_folders) == 1
    assert not temporary_folders[0].exists()
    assert existing_file.read_text(encoding="utf-8") == "existing work"


def test_demo_supports_date_and_persistent_exports(demo_source):
    code, _, err = run("report", "--demo", "--as-of", "2026-10-10", "--excel", "--archive")

    assert (code, err) == (0, "")
    reports_dir = demo_source / "reports"
    output = reports_dir / "report.html"
    assert report_data(output)["as_of"] == "2026-10-10"
    assert (reports_dir / "snapshots.xlsx").is_file()
    archived = list((reports_dir / "history").glob("report_*.html"))
    assert len(archived) == 1
    assert archived[0].read_bytes() == output.read_bytes()
    assert not list(demo_source.glob(".work-*"))


def test_demo_refuses_to_overwrite_source_data(demo_source):
    updates_file = demo_source / "updates.txt"
    original_content = updates_file.read_bytes()

    code, out, err = run("report", "--demo", "--output-path", str(updates_file))

    assert (code, out) == (1, "")
    assert "Refusing to overwrite input file" in err
    assert updates_file.read_bytes() == original_content
