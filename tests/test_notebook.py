import contextlib
import io
import json
import re
import shutil
import sys
from pathlib import Path

import pytest
import pandas as pd
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOK = ROOT / "notebooks" / "broker_import.ipynb"


def _code_cells() -> list[dict]:
    cells = json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]
    return [cell for cell in cells if cell["cell_type"] == "code"]


def test_broker_notebook_is_saved_without_outputs():
    for cell in _code_cells():
        assert cell["outputs"] == []
        assert cell["execution_count"] is None


@pytest.mark.parametrize("show_details", [False, True])
def test_broker_notebook_runs_on_synthetic_demo(monkeypatch, show_details):
    monkeypatch.delenv("STOCKFOLIO_BROKER_XLSX", raising=False)
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(sys, "path", list(sys.path))
    displayed = []
    namespace = {"__name__": "__notebook__", "display": lambda *objects, **_: displayed.extend(objects)}
    setup, *stages = _code_cells()
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        exec(compile("".join(setup["source"]), "setup cell", "exec"), namespace)
        namespace["show_details"] = show_details
        for number, cell in enumerate(stages, 1):
            exec(compile("".join(cell["source"]), f"code cell {number}", "exec"), namespace)

    assert namespace["consistent"]
    assert namespace["wrapper_matches"]
    assert namespace["walkthrough_export"] == namespace["batch"]
    assert namespace["differences"].empty
    assert namespace["duplicates"] == 0
    sql_previews = namespace["sql_table_previews"]
    assert set(sql_previews) == {"ledger_operations", "trades", "cash_movements"}
    trades = namespace["batch"].trades
    movements = namespace["batch"].cash_movements
    assert sql_previews["ledger_operations"]["id"].tolist() == [
        *(trade.execution_id for trade in trades),
        *(movement.event_id for movement in movements),
    ]
    assert sql_previews["trades"]["id"].tolist() == [trade.execution_id for trade in trades]
    assert sql_previews["trades"]["executed_at"].tolist() == [
        trade.executed_at.isoformat() for trade in trades
    ]
    assert sql_previews["trades"]["quantity"].tolist() == [str(trade.quantity) for trade in trades]
    assert sql_previews["cash_movements"]["id"].tolist() == [movement.event_id for movement in movements]
    assert sql_previews["cash_movements"]["amount"].tolist() == [
        str(movement.amount_usd) for movement in movements
    ]
    text = output.getvalue()
    shown = text + "".join(item.to_string() for item in displayed)
    assert namespace["batch"].account_id not in shown
    if show_details:
        assert displayed
        for label in (
            "Synthetic raw sheet:", "Header Excel line:",
            "rows below header", "all columns named", "empty rows removed", "summary validated and removed",
            "selected and named columns", "Excel line and reset index", "selected text stripped",
            "Open groups and IDs", "Open tickers", "Open quantities and group totals checked",
            "Closed eligibility and tickers", "Closed numeric checks", "Closed UTC times and IDs checked",
            "Cash structural checks", "Cash parsed operations",
        ):
            assert label in text
        assert "[account redacted]" in shown
    else:
        assert displayed == []
        assert not any(character.isdigit() for character in text)
        batch = namespace["batch"]
        assert batch.snapshot is not None
        tickers = set(batch.snapshot.quantities_by_ticker) | {trade.ticker for trade in batch.trades}
        assert tickers
        assert not [ticker for ticker in tickers if re.search(rf"\b{re.escape(ticker)}\b", text)]


@pytest.mark.parametrize("show_details", [False, True])
def test_notebook_never_displays_raw_private_sheets(monkeypatch, tmp_path, show_details):
    source = tmp_path / "synthetic-private-path.xlsx"
    shutil.copyfile(ROOT / "examples" / "demo" / "portfolio" / "demo_export.xlsx", source)
    book = load_workbook(source)
    for sheet in book:
        sheet.cell(1, sheet.max_column + 1, "RAW-METADATA-SENTINEL")
    book.save(source)
    book.close()
    monkeypatch.setenv("STOCKFOLIO_BROKER_XLSX", str(source))
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(sys, "path", list(sys.path))
    displayed = []
    namespace = {"__name__": "__notebook__", "display": lambda *items, **_: displayed.extend(items)}
    setup, *stages = _code_cells()
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        exec(compile("".join(setup["source"]), "setup", "exec"), namespace)
        namespace["show_details"] = show_details
        for cell in stages:
            exec(compile("".join(cell["source"]), "stage", "exec"), namespace)
    shown = output.getvalue() + "".join(frame.to_string() for frame in displayed)
    assert "RAW-METADATA-SENTINEL" not in shown
    assert namespace["account"] not in shown
    assert "Synthetic raw sheet:" not in shown
    assert namespace["consistent"] and namespace["wrapper_matches"]
    assert bool(displayed) is show_details
    namespace["safe_display"](pd.DataFrame([[namespace["account"]]], columns=[namespace["account"]]))
    assert namespace["account"] not in displayed[-1].to_string()
    assert displayed[-1].columns.tolist() == ["[account redacted]"]


def test_broker_notebook_stops_on_consistency_mismatch(monkeypatch):
    monkeypatch.delenv("STOCKFOLIO_BROKER_XLSX", raising=False)
    monkeypatch.chdir(ROOT)
    monkeypatch.setattr(sys, "path", list(sys.path))
    namespace = {"__name__": "__notebook__", "display": lambda *objects, **_: None}
    cells = ["".join(cell["source"]) for cell in _code_cells()]
    consistency = next(index for index, source in enumerate(cells) if "parse_broker_export(source)" in source)
    output = io.StringIO()

    with contextlib.redirect_stdout(output):
        for number, source in enumerate(cells[:consistency]):
            exec(compile(source, f"code cell {number}", "exec"), namespace)
        assert len(namespace["trade_table"]) > 1
        namespace["trade_table"] = namespace["trade_table"].iloc[::-1]
        with pytest.raises(RuntimeError, match="^Stage results differ from parse_broker_export$"):
            exec(compile(cells[consistency], "consistency cell", "exec"), namespace)

    assert "trades: MISMATCH" in output.getvalue()
    assert "Manual result vs parse_broker_export: FAILED" in output.getvalue()
