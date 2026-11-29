import hashlib
import re
from datetime import date, datetime, time, timezone
from pathlib import Path

from stockfolio.updates.parser import UpdateParser
from stockfolio.updates.records import RawUpdate, normalize_content


class UpdateTextImporter:
    """
    Splits text like this into updates:

        DATE: 2026-09-04
        Weekly update               <- lines before the portfolio header are dropped
        95:5 EQUITY:OPTIONS RATIO
        ...
        DATE: 2026-09-11
        95:5 EQUITY:OPTIONS RATIO
        ...

    The update id is derived from the date and content, so importing the same file again adds nothing.
    """

    DATE_PREFIX = "DATE:"
    DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
    SOURCE = "text"

    def read(self, path: Path) -> list[RawUpdate]:
        """Read a UTF-8 file, with or without a byte order mark, and parse it like `parse`."""
        return self.parse(path.read_text(encoding="utf-8-sig"))

    def parse(self, text: str) -> list[RawUpdate]:
        """
        Split text into updates.

        Returns:
            One update per DATE: line, in the order of the text.

        Raises:
            ValueError: No updates, text before the first DATE: line, an invalid date, an empty update or an update
                without the portfolio header.
        """
        updates: list[RawUpdate] = []
        update_date: date | None = None
        lines: list[str] = []
        for number, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if stripped.upper().startswith(self.DATE_PREFIX):
                self._finish(update_date, lines, updates)
                update_date = self._parse_date(stripped[len(self.DATE_PREFIX):].strip(), number)
                lines = []
            else:
                lines.append(line)
        self._finish(update_date, lines, updates)
        if not updates:
            raise ValueError("no updates found; add DATE: YYYY-MM-DD before each update")
        return updates

    def _parse_date(self, text: str, line_number: int) -> date:
        try:
            if not self.DATE_RE.fullmatch(text):
                raise ValueError
            return date.fromisoformat(text)
        except ValueError as exc:
            raise ValueError(f"invalid date on line {line_number}; expected DATE: YYYY-MM-DD") from exc

    def _finish(self, update_date: date | None, lines: list[str], updates: list[RawUpdate]) -> None:
        has_text = any(line.strip() for line in lines)
        if update_date is None:
            if has_text:
                raise ValueError("each update must be preceded by DATE: YYYY-MM-DD")
            return
        if not has_text:
            raise ValueError(f"missing update content for date {update_date}")
        header = next((index for index, line in enumerate(lines) if UpdateParser.has_header(line)), None)
        if header is None:
            raise ValueError(f"update dated {update_date} has no recognized portfolio header")
        updates.append(self._create_update(update_date, "\n".join(lines[header:]).strip()))

    def _create_update(self, update_date: date, content: str) -> RawUpdate:
        timestamp = datetime.combine(update_date, time.min, tzinfo=timezone.utc).isoformat(timespec="seconds")
        digest = hashlib.sha256(f"{update_date.isoformat()}\n{normalize_content(content)}".encode()).hexdigest()
        return RawUpdate(f"text-{digest[:16]}", timestamp, content, self.SOURCE)
