import contextlib
import io
import json
import re
import sys
from pathlib import Path

import pytest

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
        for name in (
            "open_prepared", "closed_prepared", "cash_prepared", "open_validated", "positions",
            "closed_validated", "operations", "open_positions", "trade_table", "cash_table",
            "reconciliation",
        ):
            assert any(item is namespace[name] for item in displayed)
    else:
        assert displayed == []
        assert not any(character.isdigit() for character in text)
        batch = namespace["batch"]
        tickers = set(batch.open_quantities_by_ticker) | {trade.ticker for trade in batch.trades}
        assert tickers
        assert not [ticker for ticker in tickers if re.search(rf"\b{re.escape(ticker)}\b", text)]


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
