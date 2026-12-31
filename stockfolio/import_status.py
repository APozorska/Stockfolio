import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

ImportSource = Literal["broker", "prices", "updates"]
IMPORT_SOURCES = frozenset({"broker", "prices", "updates"})


class ImportStatusStore:
    """Persist the last completed import time for each workspace data source."""

    def __init__(self, path: Path):
        """Set the workspace import-status path."""
        self.path = Path(path)

    def load(self) -> dict[str, datetime]:
        """Load validated import timestamps; return an empty mapping when no imports are recorded."""
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{self.path}: invalid import status JSON: {exc.msg}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"{self.path}: import status must be a JSON object")

        statuses = {}
        for source, value in data.items():
            if source not in IMPORT_SOURCES or not isinstance(value, str):
                raise ValueError(f"{self.path}: invalid import status entry for {source!r}")
            try:
                imported_at = datetime.fromisoformat(value)
            except ValueError as exc:
                raise ValueError(f"{self.path}: invalid import timestamp for {source}") from exc
            if imported_at.utcoffset() is None:
                raise ValueError(f"{self.path}: import timestamp for {source} must include a UTC offset")
            statuses[source] = imported_at
        return statuses

    def record_completed(self, source: ImportSource, at: datetime | None = None) -> None:
        """Record a completed import in UTC, preserving timestamps for the other sources."""
        if source not in IMPORT_SOURCES:
            raise ValueError(f"Unknown import source: {source}")
        completed_at = at or datetime.now(timezone.utc)
        if completed_at.utcoffset() is None:
            raise ValueError("Import completion time must include a UTC offset")
        statuses = self.load()
        statuses[source] = completed_at.astimezone(timezone.utc)
        content = {
            key: value.isoformat(timespec="seconds")
            for key, value in sorted(statuses.items())
        }

        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.path.parent,
                prefix=f".{self.path.name}.", suffix=".tmp", delete=False,
            ) as file:
                temporary_path = Path(file.name)
                json.dump(content, file, indent=2)
                file.write("\n")
            os.replace(temporary_path, self.path)
            temporary_path = None
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
