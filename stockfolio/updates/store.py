import json
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

from stockfolio.updates.records import RawUpdate


class RawUpdateStore:
    """
    updates/raw.jsonl: one JSON object per line with at least id, timestamp and content.

    Other fields, e.g. written by an external importer, are kept unchanged.

    Attributes:
        path: Path of the JSON Lines file.
    """

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> list[RawUpdate]:
        """
        Read every stored update.

        Raises:
            ValueError: A line is not valid JSON or has invalid required fields.
        """
        return [RawUpdate.from_dict(record) for record in self._read().values()]

    def add(self, updates: Iterable[RawUpdate]) -> int:
        """
        Append new updates and keep the file sorted by timestamp.

        An update is skipped when its id is already stored or another update has the same date and normalized content.

        Returns:
            The number of updates added.
        """
        records = self._read()
        keys = {RawUpdate.from_dict(record).key for record in records.values()}
        added = 0
        for update in updates:
            if update.id in records or update.key in keys:
                continue
            records[update.id] = update.to_dict()
            keys.add(update.key)
            added += 1
        if added:
            self._write(records)
        return added

    def _read(self) -> dict[str, dict]:
        if not self.path.is_file():
            return {}
        records = {}
        with self.path.open(encoding="utf-8") as file:
            for number, line in enumerate(file, start=1):
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{self.path}:{number}: invalid JSON: {exc.msg}") from exc
                if not isinstance(record, dict) or not {"id", "timestamp", "content"} <= record.keys():
                    raise ValueError(f"{self.path}:{number}: expected an object with id, timestamp and content")
                if not isinstance(record["content"], str):
                    raise ValueError(f"{self.path}:{number}: content must be text")
                timestamp = record["timestamp"]
                if not isinstance(timestamp, str):
                    raise ValueError(f"{self.path}:{number}: timestamp must be ISO 8601 text with a UTC offset")
                try:
                    parsed = datetime.fromisoformat(timestamp)
                    if parsed.utcoffset() is None or timestamp[:10] != parsed.date().isoformat():
                        raise ValueError("expected YYYY-MM-DD and a UTC offset")
                except ValueError as exc:
                    raise ValueError(
                        f"{self.path}:{number}: timestamp must be ISO 8601 text with a UTC offset"
                    ) from exc
                records[str(record["id"])] = record
        return records

    def _write(self, records: dict[str, dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        with temporary.open("w", encoding="utf-8") as file:
            for record in sorted(records.values(), key=lambda record: datetime.fromisoformat(record["timestamp"])):
                file.write(json.dumps(record, ensure_ascii=False) + "\n")
        temporary.replace(self.path)
