import shutil
from datetime import datetime
from pathlib import Path


class ReportArchive:
    """
    Keeps dated copies like history/report_2026-11-20_1505.html.

    Attributes:
        directory: Folder for the copies; created when needed.
    """

    def __init__(self, directory: Path):
        self.directory = directory

    def save(self, report: Path, *, stamp: datetime | None = None) -> Path:
        """
        Copy `report` into the archive.

        Args:
            report: File to copy.
            stamp: Time used in the name; defaults to now. A number is added when the minute repeats.

        Returns:
            Path of the copy.
        """
        self.directory.mkdir(parents=True, exist_ok=True)
        base = f"{report.stem}_{(stamp or datetime.now()):%Y-%m-%d_%H%M}"
        target = self.directory / f"{base}{report.suffix}"
        number = 2
        while target.exists():
            target = self.directory / f"{base}_{number}{report.suffix}"
            number += 1
        shutil.copy2(report, target)
        return target
