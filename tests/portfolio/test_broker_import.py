from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, Inexact, localcontext
from pathlib import Path
import sqlite3
from contextlib import closing
from dataclasses import replace
import re
from zipfile import ZipFile

import pytest
import pandas as pd
from openpyxl import Workbook, load_workbook

from stockfolio.cli import import_broker
from stockfolio.portfolio.broker.mapping import aggregate_open_positions, map_cash_operations
from stockfolio.portfolio.broker.normalization import parse_time_utc
from stockfolio.portfolio.broker.preprocessing import (
    discover_sheet_header, extract_broker_metadata, name_sheet_columns, preprocess_broker_sheets,
    sheet_rows_below_header, remove_empty_sheet_rows, remove_sheet_summary, select_sheet_columns,
    add_excel_lines, strip_sheet_text,
)
from stockfolio.portfolio.broker.validation import (
    _PositionTickerRegistry, validate_broker_sheets, validate_cash_operations, validate_closed_positions,
    validate_open_positions, validate_open_groups, resolve_open_tickers, validate_open_quantities,
    validate_closed_eligibility, validate_closed_numbers, validate_closed_times_and_registry,
    validate_cash_structure, parse_cash_operations,
)
from stockfolio.portfolio.broker.workbook import load_broker_sheets
from stockfolio.portfolio.broker_pipeline import BrokerExport, read_broker_export
from stockfolio.portfolio.ledger import PortfolioLedger
from stockfolio.portfolio.records import Trade
from stockfolio.portfolio.sqlite_store import PortfolioSqliteStore
from stockfolio.report.builder import ReportBuilder
from stockfolio.run import main
from stockfolio.workspace import Workspace


def workbook(path, *, operations=None, position=1, snapshot="2026-01-05 12:00:00", commission=0):
    """Create a synthetic workbook for the explicitly supported layout."""
    book = Workbook()
    closed = book.active
    closed.title = "Closed Positions"
    closed.append(["Account number", "synthetic-account"])
    closed.append([
        "Instrument", "Ticker", "Category", "Type", "Volume", "Open Price", "Open Time (UTC)", "Close Price",
        "Close Time (UTC)", "Product", "Profit/Loss", "Gross Profit", "Purchase Value", "Sale Value", "Stop Loss",
        "Take Profit", "Commission", "Margin", "Swap", "Rollover", "Open Conversion Rate", "Close Conversion Rate",
        "Close Origin", "Position ID", "Comment",
    ])
    closed.append(["Synthetic", "ABC.US", "STOCK", "BUY", 1, 10, "2026-01-02 09:00:00", 12,
                   "2026-01-03 09:00:00", "My Trades", 2, 2, 10, 12, None, None, commission, None, None, None,
                   None, None, "synthetic", "position-1", None])
    cash = book.create_sheet("Cash Operations")
    cash.append(["Account number", "synthetic-account"])
    cash.append(["Type", "Instrument", "Ticker", "Category", "Time", "Amount", "ID", "Comment", "Product",
                 "Position ID"])
    rows = operations if operations is not None else [
        ["Transfer", None, None, None, "2026-01-01 09:00:00", 100, "1", None, None, None],
        ["Stock purchase", "Synthetic", "ABC.US", "STOCK", "2026-01-02 09:00:00", -20, "2",
         "OPEN BUY ABC.US 2 @ 10", "My Trades", "position-1"],
        ["Stock sell", "Synthetic", "ABC.US", "STOCK", "2026-01-03 09:00:00", 12, "3",
         "CLOSE BUY ABC.US 1 @ 12", "My Trades", "position-1"],
        ["SEC fee", None, None, None, "2026-01-04 09:00:00", -0.02, "4",
         "Sec Fee adj ABC.US 20260103", None, None],
        ["Dividend", None, "ABC.US", None, "2026-01-04 10:00:00", 1, "5", "ABC.US USD 1/ SHR", None, "position-1"],
        ["Withholding tax", None, "ABC.US", None, "2026-01-04 10:01:00", -0.1, "6",
         "ABC.US USD WHT 10%", None, None],
        ["Free funds interest", None, None, None, "2026-01-04 10:02:00", 0.5, "7",
         "Free-funds Interest 2026-01", None, None],
        ["Free funds interest tax", None, None, None, "2026-01-04 10:03:00", -0.05, "8",
         "Free-funds Interest Tax 2026-01", None, None],
    ]
    for row in rows:
        cash.append(row)
    opened = book.create_sheet("Open Positions")
    opened.append(["Account number", "synthetic-account"])
    opened.append(["Data as of report generated", snapshot])
    opened.append(["Instrument/Position", "Ticker", "Category", "Type", "Volume"])
    if position is not None:
        opened.append(["Synthetic", "ABC.US", "STOCK", None, position])
        opened.append(["position-1", None, None, "BUY", position])
    book.save(path)


@pytest.fixture
def paths(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    config_dir = tmp_path / "repository"
    config_dir.mkdir()
    config = config_dir / "config.toml"
    config.write_text(f'workspace = "{root.as_posix()}"', encoding="utf-8")
    return tmp_path / "export.xlsx", root / "portfolio" / "portfolio.sqlite3", config


def command(path, config, *extra):
    return main(["import-broker", str(path), *extra], config_file=config)


def test_synthetic_demo_realistic_headers_split_fills_and_reconciliation(tmp_path):
    source = Path(__file__).resolve().parents[2] / "examples/demo/portfolio/demo_export.xlsx"
    book = load_workbook(source, data_only=True)
    closed, cash, opened = (book[name] for name in ("Closed Positions", "Cash Operations", "Open Positions"))
    assert [sheet["B1"].value for sheet in (closed, cash, opened)] == ["demo-account"] * 3
    for sheet in (closed, cash):
        assert sheet["A2"].value == sheet.title
        assert (sheet["A3"].value, sheet["A4"].value) == ("Date from (UTC)", "Date to (UTC)")
        assert sheet["B3"].value < sheet["B4"].value == opened["B3"].value
    assert opened["A2"].value == "Open Positions"
    assert opened["A3"].value == "Data as of report generated"
    assert [opened.cell(4, col).value for col in range(1, 5)] == ["Product", "Metric", "Amount", "Currency"]
    assert [opened.cell(row, 2).value for row in (5, 6)] == ["Open position value", "Open position profit"]
    assert opened["A7"].value is None
    assert opened["A8"].value == "Note"
    assert opened["B8"].value == "Summary values and open positions are shown as of the report generation time"
    assert (closed["A5"].value, cash["A5"].value, opened["A9"].value) == (
        "Instrument", "Type", "Instrument/Position",
    )
    book.close()

    sheets = load_broker_sheets(source)
    account, raw_snapshot = extract_broker_metadata(sheets)
    assert account == "demo-account"
    prepared = preprocess_broker_sheets(sheets)
    assert [prepared[name]["line"].iloc[0] for name in ("Closed Positions", "Cash Operations", "Open Positions")] == [
        6, 6, 10,
    ]
    snapshot = parse_time_utc(raw_snapshot, "snapshot")
    _, operations = validate_broker_sheets(prepared, snapshot)
    fills = operations.set_index("ID")
    expected = {
        "1015": ("OPEN BUY ACME.US 3/4 @ 48.00", Decimal("3"), Decimal("-144")),
        "1017": ("OPEN BUY 1/4 @ 48.00", Decimal("1"), Decimal("-48")),
        "1016": ("CLOSE BUY DYNE.US 3/4 @ 15.40", Decimal("3"), Decimal("46.2")),
        "1018": ("CLOSE BUY 1/4 @ 15.40", Decimal("1"), Decimal("15.4")),
    }
    for operation_id, (comment, quantity, amount) in expected.items():
        row = fills.loc[operation_id]
        assert (row["Comment"], row["quantity"], row["amount_usd"]) == (comment, quantity, amount)
        assert type(row["quantity"]) is type(row["amount_usd"]) is Decimal
    for first, last in (("1015", "1017"), ("1016", "1018")):
        assert fills.loc[first, "Position ID"] == fills.loc[last, "Position ID"]
        assert fills.loc[first, "executed_at"] <= fills.loc[last, "executed_at"]

    batch = read_broker_export(source)
    history = PortfolioLedger(batch.trades, batch.cash_movements)
    state = history.get_state_at(date.max)
    assert {ticker: position.quantity for ticker, position in state.positions.items()} == batch.open_quantities_by_ticker
    assert (state.cash_usd, state.realized_pnl_usd) == (Decimal("2412"), Decimal("114"))
    assert "DYNE" not in history.get_state_at(date(2026, 9, 3)).positions
    assert history.get_state_at(date(2026, 9, 4)).positions["DYNE"].quantity == Decimal("100")
    assert history.get_state_at(date(2026, 9, 20)).positions["DYNE"].quantity == Decimal("100")
    assert "DYNE" not in history.get_state_at(date(2026, 9, 21)).positions
    store = PortfolioSqliteStore(tmp_path / "demo.sqlite3")
    store.initialize()
    _, duplicates = store.merge_broker(batch, dry_run=True)
    assert duplicates == 0


def test_demo_summary_totals_and_complete_records(tmp_path):
    source = Path(__file__).resolve().parents[2] / "examples/demo/portfolio/demo_export.xlsx"
    book = load_workbook(source, data_only=True)
    closed, cash, opened = (book[name] for name in ("Closed Positions", "Cash Operations", "Open Positions"))
    assert (closed.max_row, cash.max_row, opened.max_row) == (8, 24, 24)
    for sheet, marker, amount_columns in (
        (cash, "Total", (6,)), (closed, "Profit/Loss", (11, 12)),
    ):
        final = sheet.max_row
        assert sheet.cell(final, 1).value == marker
        for col in amount_columns:
            total = sum((Decimal(str(sheet.cell(row, col).value)) for row in range(6, final)), Decimal(0))
            assert Decimal(str(sheet.cell(final, col).value)) == total
        assert all(sheet.cell(final, col).value is None
                   for col in range(2, sheet.max_column + 1) if col not in amount_columns)
    assert opened.cell(opened.max_row, 1).value == "2005"
    book.close()

    book = load_workbook(source)
    for name in ("Closed Positions", "Cash Operations"):
        book[name].delete_rows(book[name].max_row)
    without_summaries = tmp_path / "without-summaries.xlsx"
    book.save(without_summaries)
    book.close()
    assert read_broker_export(source) == read_broker_export(without_summaries)
    prepared = preprocess_broker_sheets(load_broker_sheets(source))
    assert prepared["Closed Positions"]["line"].tolist() == [6, 7]
    assert prepared["Cash Operations"]["line"].tolist() == list(range(6, 24))


@pytest.mark.parametrize("variant", ["valid", "extra", "duplicate_summary"])
def test_named_frames_keep_unselected_duplicate_and_blank_columns_for_summary(paths, variant):
    path, _, _ = paths
    workbook(path)
    book = load_workbook(path)
    cash = book["Cash Operations"]
    cash["L2"], cash["M2"] = "unused", "unused"
    cash["N2"] = None
    cash["N3"] = "unselected value"
    cash.append(["Total", None, None, None, None, 93.33])
    if variant == "extra":
        cash["N11"] = "unexpected"
        cash.append(["later"])
    elif variant == "duplicate_summary":
        cash["L2"] = "Amount"
    book.save(path)
    book.close()
    sheets = load_broker_sheets(path)
    if variant == "valid":
        frames = preprocess_broker_sheets(sheets)
        assert frames["Cash Operations"]["line"].tolist() == list(range(3, 11))
    else:
        expected = "Cash Operations:11: " + (
            "unexpected data in summary" if variant == "extra" else "duplicate column"
        )
        if variant == "duplicate_summary":
            expected = "Cash Operations:2: duplicate column"
        with pytest.raises(ValueError, match=re.escape(expected)):
            preprocess_broker_sheets(sheets)
    if variant != "duplicate_summary":
        header, names = discover_sheet_header(sheets["Cash Operations"], "Cash Operations")
        named = name_sheet_columns(sheet_rows_below_header(sheets["Cash Operations"], "Cash Operations", header),
                                   "Cash Operations", names)
        assert named.columns.tolist()[-3:] == ["unused", "unused", ""]
        assert named.index.tolist() == list(range(2, len(named) + 2))


@pytest.mark.parametrize("duplicate", ["Instrument", "Gross Profit"])
def test_closed_duplicate_summary_column_fails_before_extra_data_and_later_row(paths, duplicate):
    path, _, _ = paths
    workbook(path)
    book = load_workbook(path)
    closed = book["Closed Positions"]
    closed["Z2"] = duplicate
    closed.append(["Profit/Loss", "unexpected"] + [None] * 8 + [2, 2])
    closed.append(["later"])
    book.save(path)
    book.close()
    with pytest.raises(ValueError, match=r"Closed Positions:4: missing or duplicate summary column"):
        preprocess_broker_sheets(load_broker_sheets(path))


def test_demo_preheader_context_is_ignored_but_accounts_and_lines_are_checked(tmp_path):
    source = Path(__file__).resolve().parents[2] / "examples/demo/portfolio/demo_export.xlsx"
    path = tmp_path / "demo.xlsx"
    book = load_workbook(source)
    book["Cash Operations"]["B3"] = "context only"
    book["Open Positions"]["C5"] = "context only"
    book.save(path)
    assert read_broker_export(path) == read_broker_export(source)
    book["Cash Operations"]["B1"] = "another-synthetic-account"
    book.save(path)
    with pytest.raises(ValueError, match="Workbook sheets have different account numbers"):
        read_broker_export(path)
    book["Cash Operations"]["B1"] = "demo-account"
    book["Cash Operations"]["G6"] = None
    book.save(path)
    book.close()
    with pytest.raises(ValueError, match="Cash Operations:6: missing ID"):
        read_broker_export(path)


def rewrite_worksheet_dimensions(path, dimension):
    """Rewrite worksheet dimension metadata in a synthetic XLSX."""
    modified = path.with_name("modified.xlsx")
    with ZipFile(path) as source, ZipFile(modified, "w") as target:
        for item in source.infolist():
            contents = source.read(item.filename)
            if re.fullmatch(r"xl/worksheets/sheet[123]\.xml", item.filename):
                contents, count = re.subn(rb'<dimension ref="[^"]+"\s*/>', dimension, contents)
                assert count == 1
            target.writestr(item, contents)
    return modified


@pytest.mark.parametrize("dimension", [b"", b'<dimension ref="A1:A1"/>'])
def test_sparse_rows_and_inaccurate_dimensions_import_complete_workbook(paths, dimension):
    path, database, config = paths
    workbook(path)
    book = load_workbook(path)
    closed = book["Closed Positions"]
    closed["AD2"] = closed["S2"].value
    closed["S2"] = None
    book.save(path)
    book.close()
    source = rewrite_worksheet_dimensions(path, dimension)

    assert command(source, config, "--dry-run") == 0
    assert not database.exists()
    assert command(source, config) == 0
    state = PortfolioSqliteStore(database).load().get_state_at(date.max)
    assert state.positions["ABC"].quantity == Decimal("1")
    assert state.cash_usd == Decimal("93.33")
    assert state.realized_pnl_usd == Decimal("2")


def test_sparse_row_with_missing_required_value_reports_error(paths, capsys):
    path, database, config = paths
    workbook(path)
    book = load_workbook(path)
    closed = book["Closed Positions"]
    closed["AD2"] = closed["X2"].value
    closed["X2"] = None
    closed["X3"] = None
    book.save(path)
    book.close()
    source = rewrite_worksheet_dimensions(path, b"")
    assert command(source, config) == 1
    assert "Closed Positions:3: unsupported or incomplete closed position" in capsys.readouterr().err
    assert not database.exists()


@pytest.mark.parametrize(("account", "error"), [
    (None, "Cash Operations: missing account number"),
    ("other-synthetic-account", "Workbook sheets have different account numbers"),
])
def test_sheet_loading_preserves_raw_data_before_metadata_validation(paths, account, error):
    path, database, config = paths
    workbook(path)
    book = load_workbook(path)
    cash = book["Cash Operations"]
    cash["B1"] = account
    cash["G3"] = "  synthetic-id  "
    book.save(path)
    book.close()

    sheets = load_broker_sheets(path)
    assert sheets["Cash Operations"].iat[2, 6] == "  synthetic-id  "
    assert command(path, config) == 1
    assert not database.exists()
    with pytest.raises(ValueError, match=error):
        read_broker_export(path)


def test_sheet_loading_pads_rows_omitted_from_worksheet_xml(tmp_path):
    path = tmp_path / "gap.xlsx"
    book = Workbook()
    book.active.title = "Closed Positions"
    for name in ("Closed Positions", "Cash Operations", "Open Positions"):
        sheet = book[name] if name in book.sheetnames else book.create_sheet(name)
        sheet["A1"], sheet["B1"] = "Account number", "synthetic-account"
    gap = book["Cash Operations"]
    gap["A3"], gap["C3"] = "Transfer", 100
    book.save(path)
    book.close()

    sheets = load_broker_sheets(path)
    cash = sheets["Cash Operations"]
    assert cash.shape == (3, 3)
    assert cash.iloc[1].tolist() == [None, None, None]
    assert cash.iloc[2].tolist() == ["Transfer", None, 100]


def test_currency_outside_reported_dimensions_is_not_ignored(paths, capsys):
    path, database, config = paths
    workbook(path)
    book = load_workbook(path)
    book["Cash Operations"]["K2"] = "Currency"
    book["Cash Operations"]["K3"] = "EUR"
    book.save(path)
    book.close()
    source = rewrite_worksheet_dimensions(path, b'<dimension ref="A1:A1"/>')

    assert command(source, config) == 1
    assert "Cash Operations:3: currency is not USD" in capsys.readouterr().err
    assert not database.exists()


def test_import_preserves_literal_na_and_numeric_ids(paths):
    path, database, config = paths
    workbook(path)
    book = load_workbook(path)
    cash = book["Cash Operations"]
    cash["G3"] = "NA"
    cash["G4"] = 123456789012345
    book.save(path)
    book.close()

    assert command(path, config) == 0
    with closing(sqlite3.connect(database)) as connection:
        ids = {row[0] for row in connection.execute("SELECT id FROM ledger_operations")}
    assert {"NA", "123456789012345"} <= ids


def test_formula_amount_is_rejected_without_writing_database(paths, capsys):
    path, database, config = paths
    workbook(path)
    book = load_workbook(path)
    book["Cash Operations"]["F3"] = "=50+50"
    book.save(path)
    book.close()

    assert command(path, config) == 1
    assert "expected a decimal number" in capsys.readouterr().err
    assert not database.exists()


def test_import_parses_decimal_and_mixed_timestamp_formats_without_pandas_coercion(paths):
    path, _, _ = paths
    workbook(path, position=None, operations=[
        ["Transfer", None, None, None, "2026-01-01 09:00:00", "1e309", "1", None, None, None],
        ["Transfer", None, None, None, "2026-01-01T10:00:00+00:00", "0.00000000000000000001",
         "2", None, None, None],
    ])

    batch = read_broker_export(path)

    assert [item.amount_usd for item in batch.cash_movements] == [Decimal("1e309"), Decimal("1e-20")]


@pytest.mark.parametrize("value", ["NaN", "Infinity", "=50+50"])
def test_invalid_decimal_reports_sheet_and_row(paths, capsys, value):
    path, database, config = paths
    workbook(path, position=None, operations=[
        ["Transfer", None, None, None, "2026-01-01 09:00:00", value, "1", None, None, None],
    ])

    assert command(path, config) == 1
    assert "Cash Operations:3 amount: expected" in capsys.readouterr().err
    assert not database.exists()


def test_malformed_xlsx_reports_error_without_traceback(paths, capsys):
    path, database, config = paths
    with ZipFile(path, "w"):
        pass

    assert command(path, config) == 1
    assert "Invalid XLSX workbook" in capsys.readouterr().err
    assert not database.exists()


def test_invalid_worksheet_xml_reports_error_without_creating_database(paths, capsys):
    path, database, config = paths
    workbook(path)
    broken = path.with_name("broken.xlsx")
    with ZipFile(path) as source, ZipFile(broken, "w") as target:
        for item in source.infolist():
            contents = b"<worksheet" if item.filename == "xl/worksheets/sheet1.xml" else source.read(item.filename)
            target.writestr(item, contents)

    assert command(broken, config) == 1
    assert "Invalid XLSX workbook" in capsys.readouterr().err
    assert not database.exists()


def test_final_broker_summaries_do_not_create_portfolio_operations(paths):
    path, database, config = paths
    workbook(path)
    book = load_workbook(path)
    book["Closed Positions"].append(["Profit/Loss"] + [None] * 9 + [123, 123])
    book["Cash Operations"].append(["Total", None, None, None, None, 456])
    book.save(path)
    book.close()

    assert command(path, config, "--dry-run") == 0
    assert not database.exists()
    assert command(path, config) == 0
    state = PortfolioSqliteStore(database).load().get_state_at(date.max)
    assert state.positions["ABC"].quantity == Decimal("1")
    assert state.cash_usd == Decimal("93.33")
    assert state.realized_pnl_usd == Decimal("2")


def test_explicit_stages_preserve_frames_and_expose_real_transformations(paths):
    path, _, _ = paths
    workbook(path)
    book = load_workbook(path)
    cash = book["Cash Operations"]
    cash.insert_rows(3)
    cash["G4"] = "  1  "
    cash.append(["Total", None, None, None, None, 456])
    book["Closed Positions"].append(["Profit/Loss"] + [None] * 9 + [123, 123])
    book.save(path)
    book.close()
    sheets = load_broker_sheets(path)
    _, raw_snapshot = extract_broker_metadata(sheets)
    snapshot = parse_time_utc(raw_snapshot, "snapshot")
    observed = {}
    for name in ("Open Positions", "Closed Positions", "Cash Operations"):
        header, names = discover_sheet_header(sheets[name], name)
        rows = sheet_rows_below_header(sheets[name], name, header)
        rows = name_sheet_columns(rows, name, names)
        if name == "Cash Operations":
            assert len(rows) == 10
        rows = remove_empty_sheet_rows(rows, name)
        if name == "Cash Operations":
            assert len(rows) == 9
        rows = remove_sheet_summary(rows, name, names)
        if name == "Cash Operations":
            assert len(rows) == 8
        data = select_sheet_columns(rows, name, names)
        if name == "Cash Operations":
            assert data.iloc[0]["ID"] == "  1  "
        data = add_excel_lines(data, name)
        if name == "Cash Operations":
            assert data.iloc[0]["line"] == 4
        observed[name] = strip_sheet_text(data, name)
    registry = _PositionTickerRegistry()
    opened = validate_open_groups(observed["Open Positions"].copy())
    opened = resolve_open_tickers(opened)
    positions = validate_open_quantities(opened, registry)
    closed = validate_closed_eligibility(observed["Closed Positions"].copy())
    closed = validate_closed_numbers(closed)
    closed = validate_closed_times_and_registry(closed, snapshot, registry)
    cash = validate_cash_structure(observed["Cash Operations"].copy())
    operations = parse_cash_operations(cash, snapshot, registry)
    plain = preprocess_broker_sheets(sheets)
    plain_positions, plain_operations = validate_broker_sheets(
        {name: frame.copy() for name, frame in plain.items()}, snapshot,
    )
    assert all(observed[name].equals(plain[name]) for name in plain)
    assert positions.equals(plain_positions) and operations.equals(plain_operations)
    assert observed["Cash Operations"].iloc[0]["ID"] == "1"
    assert positions.iloc[0]["ticker"] == "ABC"
    assert type(positions.iloc[0]["quantity"]) is Decimal
    assert type(operations.iloc[0]["amount_usd"]) is Decimal
    assert operations.iloc[0]["executed_at"].utcoffset() == timedelta(0)
    assert "total" not in positions.columns
    assert "opened" not in plain["Closed Positions"].columns


@pytest.mark.parametrize(("variant", "expected"), [
    ("duplicate_position", "Open Positions:6: missing or duplicate position ID"),
    ("conflict", "Cash Operations:4: position ID refers to different tickers"),
    ("duplicate_id_and_type", "Cash Operations:4: duplicate ID"),
    ("unsupported", "Cash Operations:3: unsupported operation 'Unsupported'"),
    ("currency", "Cash Operations:3: currency is not USD"),
])
def test_phases_preserve_first_error_mutations_and_registry(paths, variant, expected):
    path, _, _ = paths
    workbook(path)
    book = load_workbook(path)
    if variant == "duplicate_position":
        book["Open Positions"].append(["position-1", None, None, "BUY", 1])
    elif variant == "conflict":
        book["Cash Operations"]["C4"] = "DEF.US"
    elif variant == "duplicate_id_and_type":
        book["Cash Operations"]["G4"] = "1"
        book["Cash Operations"]["A3"] = "Unsupported"
    elif variant == "unsupported":
        book["Cash Operations"]["A3"] = "Unsupported"
    else:
        book["Cash Operations"]["K2"] = "Currency"
        book["Cash Operations"]["K3"] = "EUR"
    book.save(path)
    book.close()
    sheets = load_broker_sheets(path)
    _, raw_snapshot = extract_broker_metadata(sheets)
    snapshot = parse_time_utc(raw_snapshot, "snapshot")
    outcomes = []
    for phased in (False, True):
        frames = preprocess_broker_sheets(sheets)
        registry = _PositionTickerRegistry()
        with pytest.raises(ValueError) as error:
            if phased:
                opened = validate_open_groups(frames["Open Positions"])
                opened = resolve_open_tickers(opened)
                validate_open_quantities(opened, registry)
                closed = validate_closed_eligibility(frames["Closed Positions"])
                closed = validate_closed_numbers(closed)
                validate_closed_times_and_registry(closed, snapshot, registry)
                cash = validate_cash_structure(frames["Cash Operations"])
                parse_cash_operations(cash, snapshot, registry)
            else:
                validate_open_positions(frames["Open Positions"], registry)
                validate_closed_positions(frames["Closed Positions"], snapshot, registry)
                validate_cash_operations(frames["Cash Operations"], snapshot, registry)
        outcomes.append((str(error.value), frames, dict(registry._position_tickers)))
    assert outcomes[0][0] == expected
    assert outcomes[0][0] == outcomes[1][0]
    assert outcomes[0][2] == outcomes[1][2]
    assert outcomes[0][2] == ({} if variant == "duplicate_position" else {"position-1": "ABC"})
    assert all(outcomes[0][1][name].equals(outcomes[1][1][name]) for name in frames)


@pytest.mark.parametrize("failure", ["group_total", "cash_time"])
def test_phase_failure_preserves_registry_side_effect_order(paths, failure):
    path, _, _ = paths
    workbook(path)
    book = load_workbook(path)
    if failure == "group_total":
        book["Open Positions"]["E4"] = 2
    else:
        book["Cash Operations"]["C4"] = "DEF.US"
        book["Cash Operations"]["J4"] = "position-2"
        book["Cash Operations"]["E4"] = "invalid"
    book.save(path)
    book.close()
    sheets = load_broker_sheets(path)
    _, raw_snapshot = extract_broker_metadata(sheets)
    snapshot = parse_time_utc(raw_snapshot, "snapshot")
    outcomes = []
    for phased in (False, True):
        frames = preprocess_broker_sheets(sheets)
        registry = _PositionTickerRegistry()
        with pytest.raises(ValueError) as error:
            if phased:
                opened = validate_open_groups(frames["Open Positions"])
                opened = resolve_open_tickers(opened)
                validate_open_quantities(opened, registry)
                closed = validate_closed_eligibility(frames["Closed Positions"])
                closed = validate_closed_numbers(closed)
                validate_closed_times_and_registry(closed, snapshot, registry)
                cash = validate_cash_structure(frames["Cash Operations"])
                parse_cash_operations(cash, snapshot, registry)
            else:
                validate_open_positions(frames["Open Positions"], registry)
                validate_closed_positions(frames["Closed Positions"], snapshot, registry)
                validate_cash_operations(frames["Cash Operations"], snapshot, registry)
        outcomes.append((str(error.value), dict(registry._position_tickers), frames))
    assert outcomes[0][:2] == outcomes[1][:2]
    if failure == "group_total":
        assert outcomes[0][:2] == ("Open Positions:4: position group does not match its detail rows",
                                   {"position-1": "ABC"})
    else:
        assert outcomes[0][0] == "Cash Operations:4 time: expected a UTC date and time"
        assert outcomes[0][1] == {"position-1": "ABC", "position-2": "DEF"}
    assert all(outcomes[0][2][name].equals(outcomes[1][2][name]) for name in frames)


def test_empty_validation_phases_preserve_frames_and_registry():
    empty = pd.DataFrame()
    registry = _PositionTickerRegistry()
    snapshot = datetime(2026, 1, 5, tzinfo=timezone.utc)
    for phase in (validate_open_groups, resolve_open_tickers, validate_closed_eligibility,
                  validate_closed_numbers, validate_cash_structure):
        assert phase(empty) is empty
    assert validate_open_quantities(empty, registry) is empty
    assert validate_closed_times_and_registry(empty, snapshot, registry) is empty
    assert parse_cash_operations(empty, snapshot, registry) is empty
    assert validate_open_positions(empty, registry) is empty
    assert validate_closed_positions(empty, snapshot, registry) is None
    assert validate_cash_operations(empty, snapshot, registry) is empty
    assert registry._position_tickers == {}


def test_preprocessing_blank_predicate_preserves_whitespace_and_nan():
    rows = pd.DataFrame([[None, ""], [" ", None], [float("nan"), None]], dtype=object)
    assert remove_empty_sheet_rows(rows, "Cash Operations").index.tolist() == [1, 2]
    for value in (" ", float("nan")):
        summary = pd.DataFrame([["Total", None, value]], columns=["Type", "Amount", "Other"], dtype=object)
        with pytest.raises(ValueError, match="^Cash Operations:1: unexpected data in summary$"):
            remove_sheet_summary(summary, "Cash Operations", list(summary.columns))
    summary = pd.DataFrame([["Total", None, ""]], columns=["Type", "Amount", "Other"], dtype=object)
    assert remove_sheet_summary(summary, "Cash Operations", list(summary.columns)).empty


@pytest.mark.parametrize("sheet_name", ["Closed Positions", "Cash Operations"])
@pytest.mark.parametrize("variant", ["extra_data", "not_last"])
def test_rejects_ambiguous_or_malformed_broker_summaries(paths, capsys, sheet_name, variant):
    path, database, config = paths
    workbook(path)
    book = load_workbook(path)
    sheet = book[sheet_name]
    if sheet_name == "Closed Positions":
        row = ["Profit/Loss"] + [None] * 9 + [123, 123]
    else:
        row = ["Total", None, None, None, None, 123]
    if variant == "extra_data":
        row.extend([None] * 30 + ["unexpected"])
    sheet.append(row)
    if variant == "not_last":
        sheet.append(["unexpected data"])
    book.save(path)
    book.close()

    assert command(path, config) == 1
    error = capsys.readouterr().err
    assert sheet_name in error
    expected = {
        "extra_data": "unexpected data in summary",
        "not_last": "data after summary",
    }
    assert expected[variant] in error
    assert not database.exists()


@pytest.mark.parametrize("sheet_name", ["Closed Positions", "Cash Operations"])
@pytest.mark.parametrize("amount_value", [None, "not a number"])
def test_summary_amounts_are_ignored(paths, sheet_name, amount_value):
    path, database, config = paths
    workbook(path)
    book = load_workbook(path)
    sheet = book[sheet_name]
    if sheet_name == "Closed Positions":
        row = ["Profit/Loss"] + [None] * 9 + [amount_value, amount_value]
    else:
        row = ["Total", None, None, None, None, amount_value]
    sheet.append(row)
    book.save(path)
    book.close()

    assert command(path, config, "--dry-run") == 0
    assert not database.exists()


def test_preview_initial_import_and_repeat_are_idempotent(paths):
    path, database, config = paths
    workbook(path)
    assert command(path, config, "--dry-run") == 0
    assert not database.exists()
    assert command(path, config) == 0
    state = PortfolioSqliteStore(database).load().get_state_at(date.max)
    assert state.positions["ABC"].quantity == Decimal("1")
    assert state.cash_usd == Decimal("93.33")
    assert state.realized_pnl_usd == Decimal("2")
    assert PortfolioSqliteStore(database).load().get_state_at(date(2026, 1, 3)).cash_usd == Decimal("91.98")
    before = database.read_bytes()
    assert command(path, config, "--dry-run") == 0
    assert database.read_bytes() == before
    assert command(path, config) == 0
    assert PortfolioSqliteStore(database).load().get_state_at(date.max) == state


def test_defaults_to_workspace_broker_export(paths, capsys):
    _, database, config = paths
    workspace = Workspace(database.parent.parent)
    workspace.broker_import_dir.mkdir(parents=True)
    workbook(workspace.broker_import_dir / "broker statement.XLSX")
    (workspace.broker_import_dir / "notes.txt").write_text("not an export", encoding="utf-8")
    (workspace.broker_import_dir / "folder.xlsx").mkdir()

    assert main(["import-broker", "--dry-run"], config_file=config) == 0
    assert "Preview: 8 new operations" in capsys.readouterr().out
    assert not database.exists()

    assert main(["import-broker"], config_file=config) == 0
    assert database.is_file()


@pytest.mark.parametrize("create_folder", [False, True])
def test_missing_default_broker_export_reports_expected_path(paths, capsys, create_folder):
    _, database, config = paths
    directory = Workspace(database.parent.parent).broker_import_dir
    if create_folder:
        directory.mkdir(parents=True)

    assert main(["import-broker"], config_file=config) == 1
    error = capsys.readouterr().err
    assert str(directory) in error
    assert "No XLSX export found" in error
    assert "pass a file path" in error
    assert not database.exists()


def test_multiple_default_exports_require_explicit_path(paths, capsys):
    explicit, database, config = paths
    directory = Workspace(database.parent.parent).broker_import_dir
    directory.mkdir(parents=True)
    workbook(directory / "first.xlsx")
    workbook(directory / "second.XLSX")
    workbook(explicit)

    assert main(["import-broker", "--dry-run"], config_file=config) == 1
    error = capsys.readouterr().err
    assert "Multiple XLSX exports" in error
    assert str(directory) in error
    assert "pass a file path" in error
    assert not database.exists()

    assert command(explicit, config, "--dry-run") == 0
    assert not database.exists()
    assert command(explicit, config) == 0
    assert database.exists()


def test_preview_temporary_database_stays_in_workspace_and_is_removed(paths, monkeypatch):
    path, database, config = paths
    workbook(path)
    original = import_broker.TemporaryDirectory
    created = []

    def temporary_directory(*, prefix, dir):
        if dir == database.parent:
            return original(prefix=prefix, dir=dir)
        assert dir == database.parent.parent
        directory = original(prefix=prefix, dir=dir)
        created.append(directory.name)
        return directory

    monkeypatch.setattr(import_broker, "TemporaryDirectory", temporary_directory)
    assert command(path, config, "--dry-run") == 0
    assert not database.exists()
    assert command(path, config) == 0
    before = database.read_bytes()
    assert command(path, config, "--dry-run") == 0
    workbook(path, position=2)
    assert command(path, config, "--dry-run") == 1
    assert len(created) == 3 and all(not Path(name).exists() for name in created)
    assert database.read_bytes() == before


def test_preview_requires_existing_workspace(paths, capsys):
    path, database, config = paths
    workbook(path)
    database.parent.parent.rmdir()
    assert command(path, config, "--dry-run") == 1
    assert "create it before preview" in capsys.readouterr().err
    assert not database.parent.parent.exists()


def test_execution_prices_drive_cost_and_pnl_not_market_close(paths):
    path, database, config = paths
    workbook(path)
    assert command(path, config) == 0
    workspace = Workspace(database.parent.parent)
    without_price = ReportBuilder(workspace, date(2026, 1, 5)).build().payload
    assert without_price["points"][0]["personal"]["total_value"] is None
    assert without_price["points"][0]["personal"]["realized_pnl"] == 2
    assert [trade["price"] for trade in without_price["ledger"]["trades"]] == ["10", "12"]
    assert without_price["points"][0]["personal"]["positions"][0]["cost_basis"] == 10

    workspace.prices_file.write_text("date,ticker,close_usd\n2026-01-05,ABC,15\n", encoding="utf-8")
    personal = ReportBuilder(workspace, date(2026, 1, 5)).build().payload["points"][0]["personal"]
    assert personal["positions"][0]["cost_basis"] == 10
    assert personal["positions"][0]["value"] == 15
    assert personal["realized_pnl"] == 2
    assert personal["unrealized_pnl"] == 5


def test_operations_are_registered_in_ledger_operations(paths):
    path, database, config = paths
    workbook(path)
    assert command(path, config) == 0
    store = PortfolioSqliteStore(database)
    with closing(store._connect()) as connection:
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        operation_count = connection.execute("SELECT COUNT(*) FROM ledger_operations").fetchone()[0]
        stored = connection.execute(
            "SELECT (SELECT COUNT(*) FROM trades) + (SELECT COUNT(*) FROM cash_movements)"
        ).fetchone()[0]
        assert operation_count == stored == 8
        imported = {row[0] for row in connection.execute("SELECT imported_at FROM ledger_operations")}
        assert len(imported) == 1
        assert datetime.fromisoformat(imported.pop()).utcoffset() == timedelta(0)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        with pytest.raises(sqlite3.IntegrityError, match="FOREIGN KEY"):
            connection.execute(
                "INSERT INTO trades (id, executed_at, trade_date, executed_at_utc, ticker, side, quantity, price, fee) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("missing-operation", "2026-01-01T00:00:00+00:00", "2026-01-01", 0, "ABC", "BUY", "1", "1", "0"),
            )


def test_same_snapshot_time_allows_different_position_ids_when_totals_match(paths):
    path, database, config = paths
    workbook(path)
    assert command(path, config) == 0
    book = load_workbook(path)
    book["Open Positions"]["A5"] = "position-2"
    book.save(path)
    book.close()
    assert command(path, config) == 0


def test_open_positions_aggregate_ungrouped_and_grouped_decimal_quantities(paths):
    path, _, _ = paths
    workbook(path, position=None)
    book = load_workbook(path)
    sheet = book["Open Positions"]
    for row in [
        ["position-1", "ABC.US", "STOCK", "BUY", "0.1"],
        ["ABC group", "ABC.US", "STOCK", None, "0.3"],
        ["position-2", None, None, "BUY", "0.1"],
        ["position-3", "ABC.US", None, "BUY", "0.2"],
        ["BBB group", "BBB.US", "STOCK", None, None],
        ["position-4", None, None, "BUY", "2.5"],
        ["ABC group again", "ABC.US", "STOCK", None, "0.2"],
        ["position-5", None, None, "BUY", "0.2"],
    ]:
        sheet.append(row)
    book.save(path)
    book.close()

    batch = read_broker_export(path)

    assert batch.open_quantities_by_ticker == {"ABC": Decimal("0.6"), "BBB": Decimal("2.5")}


@pytest.mark.parametrize(("rows", "error"), [
    ([["ABC", "ABC.US", "STOCK", None, 1]], "position group does not match"),
    ([["ABC", "ABC.US", "STOCK", None, 1], ["BBB", "BBB.US", "STOCK", None, 1],
      ["p1", None, None, "BUY", 1]], "position group does not match"),
    ([["ABC", "ABC.US", "STOCK", None, 2], ["p1", None, None, "BUY", 1]],
     "position group does not match"),
    ([["ABC", "ABC.US", "STOCK", None, 1], ["p1", "BBB.US", None, "BUY", 1]],
     "position ticker does not match"),
    ([["p1", "ABC.US", "STOCK", "BUY", 1], ["p1", "ABC.US", "STOCK", "BUY", 1]],
     "duplicate position ID"),
    ([["p1", None, "STOCK", "BUY", 1]], "position ticker does not match"),
    ([["p1", "ABC.US", "STOCK", "BUY", "NaN"]], "expected a finite decimal"),
])
def test_open_position_frame_rejects_invalid_groups_and_details(paths, rows, error):
    path, database, config = paths
    workbook(path, position=None)
    book = load_workbook(path)
    for row in rows:
        book["Open Positions"].append(row)
    book.save(path)
    book.close()

    assert command(path, config) == 1
    assert not database.exists()
    with pytest.raises(ValueError, match=error):
        read_broker_export(path)


@pytest.mark.parametrize(("cell", "value", "error"), [
    ("S3", "0.01", "nonzero Swap"),
    ("U3", "1.01", "currency conversion"),
    ("E3", "0", "Volume must be positive"),
    ("G3", "2026-01-03T10:00:00+00:00", "invalid closed position times"),
    ("I3", "2026-01-03T09:00:00+02:00", "expected UTC"),
])
def test_closed_position_frame_reports_invalid_values(paths, cell, value, error):
    path, database, config = paths
    workbook(path)
    book = load_workbook(path)
    book["Closed Positions"][cell] = value
    book.save(path)
    book.close()

    assert command(path, config) == 1
    assert not database.exists()
    with pytest.raises(ValueError, match=f"Closed Positions:3.*{error}"):
        read_broker_export(path)


def test_cash_frame_preserves_operation_order_and_precise_values(paths):
    path, _, _ = paths
    workbook(path, position=None, operations=[
        ["Stock purchase", None, "ABC.US", "STOCK", "2026-01-02 09:00:00", "-0.03", "first",
         "OPEN BUY ABC.US 0.1 @ 0.3", None, "position-1"],
        ["Transfer", None, None, None, "2026-01-02 09:00:00", "0.00000000000000000001", "cash", None, None, None],
        ["Stock purchase", None, "ABC.US", "STOCK", "2026-01-02 09:00:00", "-0.06", "second",
         "OPEN BUY ABC.US 0.2 @ 0.3", None, "position-1"],
    ])

    batch = read_broker_export(path)

    assert [trade.execution_id for trade in batch.trades] == ["first", "second"]
    assert [trade.quantity for trade in batch.trades] == [Decimal("0.1"), Decimal("0.2")]
    assert batch.cash_movements[0].amount_usd == Decimal("1e-20")


@pytest.mark.parametrize("empty", [False, True])
def test_mapping_produces_typed_portfolio_tables(paths, empty):
    path, _, _ = paths
    workbook(path, position=None if empty else 1, operations=[] if empty else None)
    sheets = load_broker_sheets(path)
    _, snapshot_value = extract_broker_metadata(sheets)
    snapshot = parse_time_utc(snapshot_value, "snapshot")
    positions, operations = validate_broker_sheets(preprocess_broker_sheets(sheets), snapshot)

    position_table = aggregate_open_positions(positions)
    trade_table, cash_table = map_cash_operations(operations)

    assert list(position_table.columns) == ["ticker", "quantity"]
    assert list(trade_table.columns) == [
        "execution_id", "executed_at", "ticker", "side", "quantity", "price_usd", "fee_usd",
    ]
    assert list(cash_table.columns) == ["event_id", "date", "type", "amount_usd"]
    if empty:
        assert position_table.empty and trade_table.empty and cash_table.empty
    else:
        assert position_table.iloc[0]["quantity"] == Decimal("1")
        assert trade_table["execution_id"].tolist() == ["2", "3"]
        assert all(isinstance(value, Decimal) for value in trade_table["quantity"])
        assert all(isinstance(value, Decimal) for value in trade_table["price_usd"])
        assert all(isinstance(value, Decimal) for value in cash_table["amount_usd"])
        assert type(trade_table.iloc[0]["executed_at"]) is datetime
        assert trade_table.iloc[0]["executed_at"].utcoffset() == timedelta(0)
        assert cash_table.loc[cash_table["type"] == "SEC_FEE", "date"].iloc[0] == date(2026, 1, 3)


def test_preprocessing_does_not_discard_a_nonfinite_only_row(paths):
    path, _, _ = paths
    workbook(path)
    sheets = load_broker_sheets(path)
    cash = sheets["Cash Operations"]
    cash.loc[len(cash)] = [None] * len(cash.columns)
    cash.iat[-1, 5] = float("nan")
    _, snapshot_value = extract_broker_metadata(sheets)

    with pytest.raises(ValueError, match=f"Cash Operations:{len(cash)}: missing ID"):
        validate_broker_sheets(
            preprocess_broker_sheets(sheets), parse_time_utc(snapshot_value, "snapshot"),
        )


def test_incremental_import_records_its_own_import_time(paths, monkeypatch):
    path, database, config = paths
    clock = iter(["2026-02-01T10:00:00+00:00", "2026-02-02T10:00:00+00:00"])

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(next(clock))

    monkeypatch.setattr("stockfolio.portfolio.sqlite_store.datetime", FixedDatetime)
    workbook(path)
    assert command(path, config) == 0
    workbook(path, operations=[
        ["Dividend", None, "ABC.US", None, "2026-01-05 09:00:00", 3, "new",
         "ABC.US USD 1/ SHR", None, "position-2"]
    ], snapshot="2026-01-05 13:00:00")
    assert command(path, config) == 0
    with closing(PortfolioSqliteStore(database)._connect(read_only=True)) as connection:
        assert dict(connection.execute(
            "SELECT id, imported_at FROM ledger_operations WHERE id IN ('1', 'new')"
        )) == {"1": "2026-02-01T10:00:00+00:00", "new": "2026-02-02T10:00:00+00:00"}


def test_shared_sec_fee_stays_separate_from_multiple_sales(paths):
    path, database, config = paths
    workbook(path, position=None, operations=[
        ["Transfer", None, None, None, "2026-01-01 09:00:00", 100, "1", None, None, None],
        ["Stock purchase", "Synthetic", "ABC.US", "STOCK", "2026-01-02 09:00:00", -20, "2",
         "OPEN BUY ABC.US 2 @ 10", "My Trades", "position-1"],
        ["Stock sell", "Synthetic", "ABC.US", "STOCK", "2026-01-03 09:00:00", 12, "3",
         "CLOSE BUY ABC.US 1 @ 12", "My Trades", "position-1"],
        ["Stock sell", "Synthetic", "ABC.US", "STOCK", "2026-01-03 10:00:00", 13, "4",
         "CLOSE BUY ABC.US 1 @ 13", "My Trades", "position-1"],
        ["SEC fee", None, None, None, "2026-01-04 09:00:00", -0.02, "5",
         "Sec Fee adj ABC.US 20260103", None, None],
    ])
    assert command(path, config) == 0
    ledger = PortfolioSqliteStore(database).load()
    assert ledger.get_state_at(date.max).cash_usd == Decimal("104.98")
    assert ledger.get_realized_pnl_by_sale(date.max) == {"3": Decimal("2"), "4": Decimal("3")}


def test_partial_closures_of_same_position_import_as_distinct_trades(paths):
    path, database, config = paths
    workbook(path, position=None, operations=[
        ["Transfer", None, None, None, "2026-01-01 09:00:00", 100, "1", None, None, None],
        ["Stock purchase", "Synthetic", "ABC.US", "STOCK", "2026-01-02 09:00:00", -40, "2",
         "OPEN BUY ABC.US 4 @ 10", "My Trades", "position-1"],
        ["Stock sell", "Synthetic", "ABC.US", "STOCK", "2026-01-03 09:00:00", 12, "3",
         "CLOSE BUY ABC.US 1 @ 12", "My Trades", "position-1"],
        ["Stock sell", "Synthetic", "ABC.US", "STOCK", "2026-01-04 09:00:00", 42, "4",
         "CLOSE BUY ABC.US 3 @ 14", "My Trades", "position-1"],
    ])
    book = load_workbook(path)
    closed = book["Closed Positions"]
    row = [cell.value for cell in closed[3]]
    row[4], row[7], row[8] = 3, 14, "2026-01-04 09:00:00"
    closed.append(row)
    book.save(path)
    book.close()

    assert command(path, config, "--dry-run") == 0
    assert not database.exists()
    assert command(path, config) == 0
    ledger = PortfolioSqliteStore(database).load()
    assert ledger.get_realized_pnl_by_sale(date.max) == {"3": Decimal("2"), "4": Decimal("12")}
    assert ledger.get_state_at(date.max).cash_usd == Decimal("114")
    assert not ledger.get_state_at(date.max).positions
    assert command(path, config) == 0
    assert PortfolioSqliteStore(database).load().get_state_at(date.max).cash_usd == Decimal("114")


def partial_close_operations(purchase_comment, sale_comment, purchase_amount=-40):
    return [
        ["Transfer", None, None, None, "2026-01-01 09:00:00", 100, "1", None, None, None],
        ["Stock purchase", "Synthetic", "ABC.US", "STOCK", "2026-01-02 09:00:00", purchase_amount, "2",
         purchase_comment, "My Trades", "position-1"],
        ["Stock sell", "Synthetic", "ABC.US", "STOCK", "2026-01-03 09:00:00", 36, "3",
         sale_comment, "My Trades", "position-1"],
    ]


@pytest.mark.parametrize(("purchase", "sale"), [
    ("OPEN BUY ABC.US 4 @ 10", "CLOSE BUY ABC.US 3/4 @ 12"),
    ("OPEN BUY 4 @ 10", "CLOSE BUY 3/4 @ 12"),
])
def test_partial_close_comment_imports_traded_quantity(paths, purchase, sale):
    path, database, config = paths
    workbook(path, operations=partial_close_operations(purchase, sale))
    book = load_workbook(path)
    book["Closed Positions"]["E3"] = 3
    book.save(path)
    book.close()

    assert command(path, config) == 0
    ledger = PortfolioSqliteStore(database).load()
    assert ledger.get_realized_pnl_by_sale(date.max) == {"3": Decimal("6")}
    state = ledger.get_state_at(date.max)
    assert state.cash_usd == Decimal("96")
    assert state.positions["ABC"].quantity == Decimal("1")


def test_partial_fill_purchases_with_distinct_position_ids_import_traded_quantities(paths):
    path, database, config = paths
    workbook(path, position=None, operations=[
        ["Transfer", None, None, None, "2026-01-01 09:00:00", 100, "1", None, None, None],
        ["Stock purchase", "Synthetic", "ABC.US", "STOCK", "2026-01-02 09:00:00", -40, "2",
         "OPEN BUY 4/9 @ 10", "My Trades", "position-1"],
        ["Stock purchase", "Synthetic", "ABC.US", "STOCK", "2026-01-02 09:01:00", -50, "3",
         "OPEN BUY ABC.US 5/9 @ 10", "My Trades", "position-2"],
    ])
    book = load_workbook(path)
    book["Closed Positions"].delete_rows(3)
    for row in [["Synthetic", "ABC.US", "STOCK", None, 9], ["position-1", None, None, "BUY", 4],
                ["position-2", None, None, "BUY", 5]]:
        book["Open Positions"].append(row)
    book.save(path)
    book.close()

    assert command(path, config) == 0
    state = PortfolioSqliteStore(database).load().get_state_at(date.max)
    assert state.positions["ABC"].quantity == Decimal("9")
    assert state.cash_usd == Decimal("10")


@pytest.mark.parametrize(("purchase", "sale", "error", "purchase_amount"), [
    ("OPEN BUY ABC.US 4 @ 10", "CLOSE BUY ABC.US 3/2 @ 12", "quantity exceeds order volume", -40),
    ("OPEN BUY ABC.US 4 @ 10", "CLOSE BUY ABC.US 3/0 @ 12", "order volume must be positive", -40),
    ("OPEN BUY 10/9 @ 10", "CLOSE BUY ABC.US 3/4 @ 12", "quantity exceeds order volume", -100),
    ("OPEN BUY ABC.US 4 @ 10", "CLOSE BUY ABC.US 0/4 @ 12", "trade quantity must be positive", -40),
    ("OPEN BUY 0 @ 10", "CLOSE BUY 3/4 @ 12", "trade quantity must be positive", -40),
    ("OPEN BUY ABC.US 4 @ 0", "CLOSE BUY ABC.US 3/4 @ 12", "trade price must be positive", -40),
    ("OPEN BUY XYZ.US 4 @ 10", "CLOSE BUY ABC.US 3/4 @ 12", "ticker does not match comment", -40),
])
def test_invalid_partial_close_comment_is_rejected(paths, capsys, purchase, sale, error, purchase_amount):
    path, database, config = paths
    workbook(path, operations=partial_close_operations(purchase, sale, purchase_amount))
    assert command(path, config) == 1
    assert error in capsys.readouterr().err
    assert not database.exists()


@pytest.mark.parametrize("purchase", ["OPEN BUY 4 @ 10", "OPEN BUY ABC.US 4 @ 10"])
def test_trade_without_ticker_column_is_rejected(paths, capsys, purchase):
    path, database, config = paths
    operations = partial_close_operations(purchase, "CLOSE BUY 3/4 @ 12")
    operations[1][2] = None
    workbook(path, operations=operations)
    assert command(path, config) == 1
    assert "Cash Operations:4: trade ticker is missing" in capsys.readouterr().err
    assert not database.exists()


def test_closed_position_id_cannot_identify_different_tickers(paths, capsys):
    path, database, config = paths
    workbook(path)
    book = load_workbook(path)
    closed = book["Closed Positions"]
    row = [cell.value for cell in closed[3]]
    row[1] = "XYZ.US"
    closed.append(row)
    book.save(path)
    book.close()

    assert command(path, config) == 1
    assert "position ID refers to different tickers" in capsys.readouterr().err
    assert not database.exists()


def test_incremental_overlap_and_conflict_roll_back(paths):
    path, database, config = paths
    workbook(path)
    assert command(path, config) == 0
    later = [
        ["Stock sell", "Synthetic", "ABC.US", "STOCK", "2026-01-03 09:00:00", 12, "3",
         "CLOSE BUY ABC.US 1 @ 12", "My Trades", "position-1"],
        ["Transfer", None, None, None, "2026-01-05 09:00:00", -5, "9", None, None, None],
    ]
    workbook(path, operations=later)
    assert command(path, config) == 0
    store = PortfolioSqliteStore(database)
    assert store.load().get_state_at(date.max).cash_usd == Decimal("88.33")
    later[0][7] = "CLOSE BUY ABC.US 1 @ 13"
    later.append(["Transfer", None, None, None, "2026-01-05 10:00:00", 5, "10", None, None, None])
    workbook(path, operations=later)
    assert command(path, config) == 1
    assert store.load().get_state_at(date.max).cash_usd == Decimal("88.33")


def test_same_day_cash_time_change_is_ignored_when_stored_fields_match(paths):
    path, database, config = paths
    workbook(path)
    assert command(path, config) == 0
    changed = [
        ["Transfer", None, None, None, "2026-01-05 09:00:00", 5, "new", None, None, None],
        ["Transfer", None, None, None, "2026-01-01 09:01:00", 100, "1", None, None, None],
    ]
    workbook(path, operations=changed)
    assert command(path, config) == 0
    assert PortfolioSqliteStore(database).load().get_state_at(date.max).cash_usd == Decimal("98.33")


def test_existing_database_is_unchanged_when_snapshot_does_not_match(paths):
    path, database, config = paths
    workbook(path)
    assert command(path, config) == 0
    workbook(path, operations=[["Transfer", None, None, None, "2026-01-05 09:00:00", 5, "9", None, None, None]],
             position=2)
    assert command(path, config) == 1
    assert PortfolioSqliteStore(database).load().get_state_at(date.max).cash_usd == Decimal("93.33")


def test_changed_closed_position_is_validated_but_not_compared_with_previous_import(paths):
    path, database, config = paths
    workbook(path)
    assert command(path, config) == 0
    book = load_workbook(path)
    book["Closed Positions"]["H3"] = 13
    book.save(path)
    book.close()
    assert command(path, config) == 0
    assert PortfolioSqliteStore(database).load().get_state_at(date.max).cash_usd == Decimal("93.33")


def test_closed_positions_do_not_require_unused_source_columns(paths):
    path, database, config = paths
    workbook(path)
    book = load_workbook(path)
    book["Closed Positions"].delete_cols(11)
    book.save(path)
    book.close()
    assert command(path, config) == 0
    assert PortfolioSqliteStore(database).load().get_state_at(date.max).positions["ABC"].quantity == Decimal("1")


def test_cash_operations_do_not_require_unused_source_columns(paths):
    path, database, config = paths
    workbook(path)
    book = load_workbook(path)
    book["Cash Operations"].delete_cols(9)
    book["Cash Operations"].delete_cols(2)
    book["Cash Operations"]["B1"] = "synthetic-account"
    book.save(path)
    book.close()
    assert command(path, config) == 0
    assert PortfolioSqliteStore(database).load().get_state_at(date.max).cash_usd == Decimal("93.33")


@pytest.mark.parametrize("reason", ["snapshot", "commission", "unknown", "bad_snapshot"])
def test_invalid_workbook_never_creates_database(paths, reason):
    path, database, config = paths
    if reason == "snapshot":
        workbook(path, position=2)
    elif reason == "commission":
        workbook(path, commission=1)
    elif reason == "bad_snapshot":
        workbook(path, snapshot=None)
    else:
        workbook(path, operations=[["Unknown", None, None, None, "2026-01-01 09:00:00", 1, "1", None, None, None]],
                 position=None)
    assert command(path, config) == 1
    assert not database.exists()


def test_snapshot_date_without_time_is_rejected(paths, capsys):
    path, database, config = paths
    workbook(path, snapshot="2026-01-05")
    assert command(path, config) == 1
    assert "expected a UTC date and time" in capsys.readouterr().err
    assert not database.exists()


@pytest.mark.parametrize("kind, amount", [
    ("Transfer", 5), ("Free funds interest", 1), ("Free funds interest tax", -1),
])
def test_non_position_cash_operation_with_position_id_is_rejected(paths, capsys, kind, amount):
    path, database, config = paths
    workbook(path, operations=[
        [kind, None, None, None, "2026-01-04 10:00:00", amount, "1", None, None, "position-1"]
    ])
    assert command(path, config) == 1
    assert "must not have a position ID" in capsys.readouterr().err
    assert not database.exists()


@pytest.mark.parametrize("row", [
    ["Stock sell", "Synthetic", "ABC.US", "STOCK", "2026-01-03 09:00:00", 12, "3",
     "CLOSE BUY ABC.US 1 @ 12", "My Trades", "position-1"],
    ["Dividend", None, "ABC.US", None, "2026-01-04 10:00:00", 1, "5", "ABC.US EUR 1/ SHR", None, None],
    ["Stock purchase", "Synthetic", "ABC.US", "STOCK", "2026-01-02 09:00:00", -21, "2",
     "OPEN BUY ABC.US 2 @ 10", "My Trades", "position-1"],
])
def test_unsupported_or_invalid_operations_never_create_database(paths, row):
    path, database, config = paths
    workbook(path, operations=[row], position=None)
    assert command(path, config) == 1
    assert not database.exists()


def test_trade_at_existing_same_time_is_rejected(paths, capsys):
    path, database, config = paths
    workbook(path)
    assert command(path, config) == 0
    operations = [["Stock purchase", "Synthetic", "ABC.US", "STOCK", "2026-01-02 09:00:00", -10, "new",
                   "OPEN BUY ABC.US 1 @ 10", "My Trades", "position-2"]]
    workbook(path, operations=operations, position=2, snapshot="2026-01-05 13:00:00")
    assert command(path, config) == 1
    assert "Cannot determine the order" in capsys.readouterr().err
    assert PortfolioSqliteStore(database).load().get_state_at(date.max).positions["ABC"].quantity == Decimal("1")


def test_existing_csv_does_not_block_import_and_is_not_removed(paths):
    path, database, config = paths
    workbook(path)
    database.parent.mkdir(parents=True)
    (database.parent / "transactions.csv").write_text("existing", encoding="utf-8")
    assert command(path, config) == 0
    assert (database.parent / "transactions.csv").read_text(encoding="utf-8") == "existing"


def test_empty_snapshot_reconciles_and_store_dry_run_rolls_back(paths):
    path, database, _ = paths
    workbook(path, position=None, operations=[
        ["Transfer", None, None, None, "2026-01-01 09:00:00", 100, "1", None, None, None],
    ])
    batch = read_broker_export(path)
    store = PortfolioSqliteStore(database)
    store.initialize()
    before = database.read_bytes()
    assert store.merge_broker(batch, dry_run=True) == (1, 0)
    assert database.read_bytes() == before
    assert store.merge_broker(batch) == (1, 0)
    assert store.merge_broker(batch) == (0, 1)
    with pytest.raises(ValueError, match="Open positions do not match"):
        store.merge_broker(replace(batch, open_quantities_by_ticker={"ABC": Decimal("1")}))


def test_duplicate_ids_in_workbook_are_rejected_before_database_creation(paths, capsys):
    path, database, config = paths
    transfer = ["Transfer", None, None, None, "2026-01-01 09:00:00", 100, "1", None, None, None]
    workbook(path, position=None, operations=[transfer, transfer])
    assert command(path, config) == 1
    assert "duplicate ID" in capsys.readouterr().err
    assert not database.exists()


def test_database_rejects_duplicate_new_ids_and_rolls_back(paths):
    path, database, _ = paths
    workbook(path)
    batch = read_broker_export(path)
    batch = replace(batch, cash_movements=(*batch.cash_movements, batch.cash_movements[0]))
    store = PortfolioSqliteStore(database)
    store.initialize()
    before = database.read_bytes()
    with pytest.raises(sqlite3.IntegrityError, match="ledger_operations.id"):
        store.merge_broker(batch)
    assert database.read_bytes() == before


def test_import_rejects_a_different_source_account(paths):
    path, database, _ = paths
    workbook(path)
    batch = read_broker_export(path)
    store = PortfolioSqliteStore(database)
    store.initialize()
    store.merge_broker(batch)
    with pytest.raises(ValueError, match="Broker account differs"):
        store.merge_broker(replace(batch, account="different-synthetic-account"))
    assert store.load().get_state_at(batch.snapshot_at.date()).positions["ABC"].quantity == Decimal("1")


@pytest.mark.parametrize("kind", ["trade", "trade_offset", "flow", "event"])
def test_point_lookup_compares_payload(paths, kind):
    path, database, _ = paths
    workbook(path)
    batch = read_broker_export(path)
    store = PortfolioSqliteStore(database)
    store.initialize()
    assert store.merge_broker(batch) == (8, 0)
    if kind == "trade":
        changed = replace(batch, trades=(replace(batch.trades[0], fee_usd=Decimal("0.01")),))
    elif kind == "trade_offset":
        trade = batch.trades[0]
        at = trade.executed_at.astimezone(timezone(timedelta(hours=2)))
        changed = replace(batch, trades=(replace(trade, executed_at=at),))
    elif kind == "flow":
        flow = next(item for item in batch.cash_movements if item.type == "DEPOSIT")
        changed = replace(batch, cash_movements=(replace(flow, amount_usd=Decimal("101")),))
    else:
        event = next(item for item in batch.cash_movements if item.type == "TAX")
        changed = replace(batch, cash_movements=(replace(event, amount_usd=Decimal("-0.03")),))
    before = database.read_bytes()
    with pytest.raises(ValueError, match="Conflicting broker operation ID"):
        store.merge_broker(changed)
    assert database.read_bytes() == before


def test_merge_uses_point_queries_not_full_operation_maps(paths, monkeypatch):
    path, database, _ = paths
    workbook(path)
    batch = read_broker_export(path)
    store = PortfolioSqliteStore(database)
    store.initialize()
    store.merge_broker(batch)
    statements = []
    original = store._connect

    def connect(*, read_only=False):
        connection = original(read_only=read_only)
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(store, "_connect", connect)
    assert store.merge_broker(batch) == (0, 8)
    assert any("SELECT 1 FROM ledger_operations WHERE id =" in sql for sql in statements)
    assert not any("SELECT id FROM ledger_operations" in sql for sql in statements)
    assert any("FROM trades ORDER BY" in sql for sql in statements)


def test_same_instant_with_different_offset_remains_ambiguous(paths):
    path, database, _ = paths
    workbook(path)
    batch = read_broker_export(path)
    store = PortfolioSqliteStore(database)
    store.initialize()
    store.merge_broker(batch)
    existing = batch.trades[0]
    new = replace(existing, execution_id="new",
                  executed_at=existing.executed_at.astimezone(timezone(timedelta(hours=2))))
    changed = replace(batch, trades=(new,), cash_movements=())
    with pytest.raises(ValueError, match="Cannot determine the order"):
        store.merge_broker(changed)


def replay_trade(id_, at, side, quantity, price):
    return Trade(id_, datetime.fromisoformat(at + "+00:00"), "ABC", side,
                 Decimal(quantity), Decimal(price), Decimal("0"))


def replay_batch(trades, snapshot, quantity):
    positions = {"ABC": Decimal(quantity)} if Decimal(quantity) else {}
    return BrokerExport(
        "synthetic", datetime.fromisoformat(snapshot + "+00:00"), positions, tuple(trades), (),
    )


def replay_history():
    return [
        replay_trade("buy-1", "2026-01-01T09:00:00", "BUY", "2", "10"),
        replay_trade("buy-2", "2026-01-02T09:00:00", "BUY", "1", "11"),
        replay_trade("sell-1", "2026-01-20T09:00:00", "SELL", "1", "12"),
        replay_trade("sell-2", "2026-02-02T09:00:00", "SELL", "1", "13"),
    ]


def test_snapshot_cutoff_is_precise_even_with_later_same_day_trade(tmp_path):
    store = PortfolioSqliteStore(tmp_path / "portfolio.sqlite3")
    store.initialize()
    history = replay_history()
    store.merge_broker(replay_batch(history, "2026-02-05T12:00:00", "1"))
    sale = replay_trade("sell-3", "2026-03-01T18:00:00.000001", "SELL", "1", "14")
    # Validate the future sale too, but exclude it from the noon snapshot.
    store.merge_broker(replay_batch([sale], "2026-03-01T12:00:00", "1"))
    store.merge_broker(replay_batch([], "2026-03-01T18:00:00", "1"))
    store.merge_broker(replay_batch([], "2026-03-01T18:00:00.000001", "0"))
    with pytest.raises(ValueError, match="Open positions do not match"):
        store.merge_broker(replay_batch([], "2026-03-01T18:00:00.000001", "1"))


@pytest.mark.parametrize("method", ["add", "merge"])
def test_backdated_sale_detects_later_oversell_atomically(tmp_path, method):
    store = PortfolioSqliteStore(tmp_path / "portfolio.sqlite3")
    store.initialize()
    history = [
        replay_trade("buy", "2026-01-01T09:00:00", "BUY", "2", "10"),
        replay_trade("sale-1", "2026-02-01T09:00:00", "SELL", "1", "12"),
        replay_trade("sale-2", "2026-03-01T09:00:00", "SELL", "1", "13"),
    ]
    store.merge_broker(replay_batch(history, "2026-03-05T12:00:00", "0"))
    before = store.path.read_bytes()
    backdated = replay_trade("backdated", "2026-02-15T09:00:00", "SELL", "1", "14")
    with pytest.raises(ValueError, match="sale-2: cannot sell"):
        if method == "add":
            store.add([backdated], [])
        else:
            store.merge_broker(replay_batch([backdated], "2026-03-06T12:00:00", "0"))
    assert store.path.read_bytes() == before


def test_backdated_purchase_and_dry_run_leave_no_partial_changes(tmp_path):
    store = PortfolioSqliteStore(tmp_path / "portfolio.sqlite3")
    store.initialize()
    history = replay_history()
    store.merge_broker(replay_batch(history, "2026-02-05T12:00:00", "1"))
    buy = replay_trade("backdated", "2026-02-01T09:00:00", "BUY", "1", "20")
    batch = replay_batch([buy], "2026-03-05T12:00:00", "2")
    before = store.path.read_bytes()
    assert store.merge_broker(batch, dry_run=True) == (1, 0)
    assert store.path.read_bytes() == before
    store.merge_broker(batch)
    expected = PortfolioLedger(history + [buy], []).get_state_at(date.max)
    assert store.load().get_state_at(date.max) == expected


@pytest.mark.parametrize("case", ["precision", "rounding", "trap", "offset", "scale", "magnitude"])
def test_full_replay_handles_atypical_context_or_data(tmp_path, case):
    from decimal import ROUND_DOWN

    store = PortfolioSqliteStore(tmp_path / "portfolio.sqlite3")
    store.initialize()
    history = replay_history()
    store.merge_broker(replay_batch(history, "2026-02-05T12:00:00", "1"))
    buy = replay_trade("new", "2026-03-01T09:00:00", "BUY", "1", "10")
    if case == "offset":
        buy = replace(buy, executed_at=buy.executed_at.astimezone(timezone(timedelta(hours=2))))
    elif case == "scale":
        buy = replace(buy, price_usd=Decimal("10.00001"))
    elif case == "magnitude":
        buy = replace(buy, price_usd=Decimal("1000001"))
    with localcontext() as context:
        if case == "precision":
            context.prec = 12
        elif case == "rounding":
            context.rounding = ROUND_DOWN
        elif case == "trap":
            context.traps[Inexact] = True
        before = store.path.read_bytes()
        if case == "trap":
            with pytest.raises(Inexact):
                store.merge_broker(replay_batch([buy], "2026-03-05T12:00:00", "2"))
            assert store.path.read_bytes() == before
        else:
            store.merge_broker(replay_batch([buy], "2026-03-05T12:00:00", "2"))
            assert store.load().get_state_at(date.max) == PortfolioLedger(history + [buy], []).get_state_at(date.max)
