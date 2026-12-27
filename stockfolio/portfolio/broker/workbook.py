from __future__ import annotations

from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

import pandas as pd
from openpyxl.utils.exceptions import InvalidFileException


def load_broker_sheets(path: Path) -> dict[str, pd.DataFrame]:
    """Load the required worksheets into raw DataFrames."""
    required = ("Closed Positions", "Cash Operations", "Open Positions")
    try:
        with pd.ExcelFile(path, engine="openpyxl", engine_kwargs={"data_only": False}) as workbook:
            for name in required:
                if name not in workbook.sheet_names:
                    raise ValueError(f"Missing sheet: {name}")
                workbook.book[name].reset_dimensions()
            sheets = pd.read_excel(
                workbook, sheet_name=list(required), header=None, dtype=object, keep_default_na=False,
            )
            return {name: sheet.replace("", None) for name, sheet in sheets.items()}
    except (InvalidFileException, BadZipFile, KeyError, ParseError) as exc:
        raise ValueError(f"Invalid XLSX workbook: {exc}") from exc
