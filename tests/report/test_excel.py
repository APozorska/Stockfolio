from datetime import date

import pytest

from stockfolio.updates.records import TrackedCategory, TrackedPosition, TrackedSnapshot
from stockfolio.report.excel import ExcelExporter


def test_writes_sheets(tmp_path):
    """The "snapshots" and "positions" sheets have the expected columns; option legs are joined with "; "."""
    openpyxl = pytest.importorskip("openpyxl")
    snapshot = TrackedSnapshot(date(2026, 11, 20), "m1", 95, 5, cash_pct=60, categories=(
        TrackedCategory("CHIPS", 40, (
            TrackedPosition("ABC", 30, is_core=True, share_cost_basis=10.0, raw="30% - $ABC* @ $10"),
            TrackedPosition("OPT", 10, options_only=True, options=("Jan '27 $40C", "$45C")),
        )),
    ))

    path = ExcelExporter([snapshot]).write(tmp_path / "reports" / "snapshots.xlsx")

    workbook = openpyxl.load_workbook(path)
    assert workbook.sheetnames == ["snapshots", "positions"]
    rows = list(workbook["positions"].iter_rows(values_only=True))
    assert rows[0] == ExcelExporter.POSITION_COLUMNS
    assert rows[2][4] == "OPT"
    assert rows[2][10] == "Jan '27 $40C; $45C"
    assert list(workbook["snapshots"].iter_rows(values_only=True))[1][-1] == 40
