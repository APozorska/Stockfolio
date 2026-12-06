from __future__ import annotations

from contextlib import closing
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

import pandas as pd
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException


def load_broker_sheets(path: Path) -> dict[str, pd.DataFrame]:
    """Load the required worksheets into raw DataFrames."""
    required = ("Closed Positions", "Cash Operations", "Open Positions")
    try:
        with closing(load_workbook(path, read_only=True, data_only=False)) as workbook:
            for name in required:
                if name not in workbook.sheetnames:
                    raise ValueError(f"Missing sheet: {name}")
                workbook[name].reset_dimensions()
            sheets = {}
            for name in required:
                values = list(workbook[name].iter_rows(values_only=True))
                width = max((len(row) for row in values), default=0)
                sheets[name] = pd.DataFrame(
                    [list(row) + [None] * (width - len(row)) for row in values], dtype=object,
                )
            return sheets
    except (InvalidFileException, BadZipFile, KeyError, ParseError) as exc:
        raise ValueError(f"Invalid XLSX workbook: {exc}") from exc
