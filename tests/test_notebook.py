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

from stockfolio.portfolio.broker import preprocessing as broker_preprocessing
from stockfolio.portfolio.broker import validation as broker_validation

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
    stage_names = (
        "discover_sheet_header", "sheet_rows_below_header", "name_sheet_columns", "remove_empty_sheet_rows",
        "remove_sheet_summary", "select_sheet_columns", "add_excel_lines", "strip_sheet_text",
    )
    stage_calls = []
    named_frames = {}
    previous_frames = {}
    for name in stage_names:
        original = getattr(broker_preprocessing, name)

        def traced_stage(*args, _name=name, _original=original, **kwargs):
            stage_calls.append((_name, args[1]))
            if _name == "name_sheet_columns":
                assert args[0] is previous_frames[args[1]]
                result = _original(*args, **kwargs)
                assert result.columns.tolist() == args[2]
                named_frames[args[1]] = result
                previous_frames[args[1]] = result
                return result
            if _name == "remove_empty_sheet_rows":
                assert args[0] is named_frames[args[1]]
            if _name in ("remove_sheet_summary", "select_sheet_columns", "add_excel_lines", "strip_sheet_text"):
                assert args[0] is previous_frames[args[1]]
            result = _original(*args, **kwargs)
            if _name != "discover_sheet_header":
                previous_frames[args[1]] = result
            return result

        monkeypatch.setattr(broker_preprocessing, name, traced_stage)
    validator_calls = []
    for name in ("validate_open_positions", "validate_closed_positions", "validate_cash_operations"):
        original = getattr(broker_validation, name)

        def traced(*args, _name=name, _original=original, **kwargs):
            registry = args[1] if _name == "validate_open_positions" else args[2]
            validator_calls.append((_name, registry))
            return _original(*args, **kwargs)

        monkeypatch.setattr(broker_validation, name, traced)

    displayed = []
    namespace = {"__name__": "__notebook__", "display": lambda *objects, **_: displayed.extend(objects)}
    setup, *stages = _code_cells()
    output = io.StringIO()
    cell_stage_calls = []
    cell_displays = []

    with contextlib.redirect_stdout(output):
        exec(compile("".join(setup["source"]), "setup cell", "exec"), namespace)
        namespace["show_details"] = show_details
        for number, cell in enumerate(stages, 1):
            before = len(stage_calls)
            displayed_before = len(displayed)
            exec(compile("".join(cell["source"]), f"code cell {number}", "exec"), namespace)
            cell_stage_calls.append(stage_calls[before:])
            if len(stage_calls) > before and len(stage_calls) - before == 1:
                cell_displays.append(len(displayed) - displayed_before)

    assert namespace["consistent"]
    assert namespace["wrapper_matches"]
    assert namespace["walkthrough_export"] == namespace["batch"]
    assert namespace["differences"].empty
    assert namespace["duplicates"] == 0
    expected_stages = [
        (stage, sheet) for sheet in ("Open Positions", "Closed Positions", "Cash Operations")
        for stage in stage_names
    ]
    assert stage_calls == expected_stages * 3
    step_cells = [calls for calls in cell_stage_calls if calls]
    assert step_cells[:len(expected_stages)] == [[stage] for stage in expected_stages]
    assert cell_displays[:len(expected_stages)] == [int(show_details)] * len(expected_stages)
    assert [name for name, _ in validator_calls] == [
        "validate_open_positions", "validate_closed_positions", "validate_cash_operations",
        "validate_open_positions", "validate_closed_positions", "validate_cash_operations",
        "validate_open_positions", "validate_closed_positions", "validate_cash_operations",
    ]
    assert all(registry is validator_calls[0][1] for _, registry in validator_calls[:3])
    assert all(registry is validator_calls[3][1] for _, registry in validator_calls[3:6])
    assert all(registry is validator_calls[6][1] for _, registry in validator_calls[6:])
    assert validator_calls[0][1] is not validator_calls[3][1]
    assert validator_calls[3][1] is not validator_calls[6][1]
    text = output.getvalue()
    shown = text + "".join(item.to_string() for item in displayed)
    assert namespace["batch"].account not in shown
    if show_details:
        assert displayed
        for label in (
            "Synthetic raw sheet:", "temporary stripped cells for header discovery", "Header Excel line:",
            "rows below header", "all columns named", "empty rows removed", "summary validated and removed",
            "selected and named columns", "Excel line and reset index", "selected text stripped",
            "persistent group and position IDs", "persistent normalized and forward-filled ticker",
            "temporary forward-filled group ticker",
            "persistent Decimal quantities", "temporary group totals and expected volumes",
            "temporary Decimal", "temporary parsed UTC times",
            "temporary row UTC time and Decimal amount", "persistent parsed trade comment fields",
            "persistent parsed columns joined",
        ):
            assert label in text
        assert "[account redacted]" in shown
    else:
        assert displayed == []
        assert not any(character.isdigit() for character in text)
        batch = namespace["batch"]
        tickers = set(batch.open_quantities_by_ticker) | {trade.ticker for trade in batch.trades}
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
    consistency = next(index for index, source in enumerate(cells) if "read_broker_export(source)" in source)
    output = io.StringIO()

    with contextlib.redirect_stdout(output):
        for number, source in enumerate(cells[:consistency]):
            exec(compile(source, f"code cell {number}", "exec"), namespace)
        assert len(namespace["trade_table"]) > 1
        namespace["trade_table"] = namespace["trade_table"].iloc[::-1]
        with pytest.raises(RuntimeError, match="^Stage results differ from read_broker_export$"):
            exec(compile(cells[consistency], "consistency cell", "exec"), namespace)

    assert "trades: MISMATCH" in output.getvalue()
    assert "Manual result vs read_broker_export: FAILED" in output.getvalue()
