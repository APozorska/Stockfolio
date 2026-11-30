from collections.abc import Iterable
from pathlib import Path

from stockfolio.updates.records import TrackedSnapshot


class ExcelExporter:
    """
    Writes two flat sheets: one row per update and one row per tracked position.

    Attributes:
        snapshots: Updates to export, in the given order.
    """

    SNAPSHOT_COLUMNS = (
        "date", "update_id", "equity_pct", "options_pct", "positions_count", "cash_pct", "invested_pct",
    )
    POSITION_COLUMNS = (
        "date", "update_id", "category", "category_weight_pct", "ticker", "weight_pct", "is_core", "is_new",
        "options_only", "share_cost_basis", "options", "raw",
    )

    def __init__(self, snapshots: Iterable[TrackedSnapshot]):
        self.snapshots = list(snapshots)

    def build_tables(self) -> dict[str, tuple[tuple[str, ...], list[tuple]]]:
        """Return the "snapshots" and "positions" sheets as (column names, rows)."""
        snapshot_rows = [
            (s.date, s.update_id, s.equity_pct, s.options_pct, s.positions_count, s.cash_pct,
             round(s.invested_pct, 2))
            for s in self.snapshots
        ]
        position_rows = [
            (s.date, s.update_id, category.name, category.weight_pct, position.ticker, position.weight_pct,
             position.is_core, position.is_new, position.options_only, position.share_cost_basis,
             "; ".join(position.options), position.raw)
            for s in self.snapshots for category, position in s.get_positions()
        ]
        return {
            "snapshots": (self.SNAPSHOT_COLUMNS, snapshot_rows),
            "positions": (self.POSITION_COLUMNS, position_rows),
        }

    def write(self, path: Path) -> Path:
        """
        Save the workbook, creating missing folders.

        Returns:
            `path`.

        Raises:
            ValueError: openpyxl is not installed, or the file is open in Excel.
        """
        try:
            from openpyxl import Workbook
        except ImportError as exc:
            raise ValueError("Excel export needs openpyxl: pip install -r requirements.txt") from exc

        workbook = Workbook()
        workbook.remove(workbook.active)
        for name, (columns, rows) in self.build_tables().items():
            sheet = workbook.create_sheet(name)
            sheet.append(columns)
            for row in rows:
                sheet.append(row)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            workbook.save(path)
        except PermissionError as exc:
            raise ValueError(f"Cannot write {path}; close the file in Excel and try again") from exc
        return path
