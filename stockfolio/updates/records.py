import re
from dataclasses import dataclass
from datetime import date

MENTION_RE = re.compile(r"<[@#][&!]?\d+>|@everyone|@here")


def normalize_content(content: str) -> str:
    """Drop chat mentions, bold markers, surrounding spaces and empty lines."""
    lines = []
    for line in content.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = MENTION_RE.sub("", line).replace("**", "").strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


@dataclass(frozen=True)
class RawUpdate:
    """
    One raw update as stored in updates/raw.jsonl.

    Attributes:
        id: Unique ID; text imports use a hash of the date and content.
        timestamp: ISO 8601 time of the update; its date is the update date.
        content: Update text as copied.
        source: Where the update came from, e.g. "text".
    """

    id: str
    timestamp: str
    content: str
    source: str = "unknown"

    @property
    def update_date(self) -> date:
        """Date part of the timestamp."""
        return date.fromisoformat(self.timestamp[:10])

    @property
    def key(self) -> tuple[str, str]:
        """Date and normalized content; the same update copied from different sources has the same key."""
        return self.timestamp[:10], normalize_content(self.content)

    @classmethod
    def from_dict(cls, data: dict) -> "RawUpdate":
        """Create an update from a validated JSON line; unknown fields are ignored."""
        return cls(str(data["id"]), data["timestamp"], data["content"], data.get("source", "unknown"))

    def to_dict(self) -> dict:
        """Return the fields stored in raw.jsonl."""
        return {"id": self.id, "timestamp": self.timestamp, "source": self.source, "content": self.content}


@dataclass(frozen=True)
class TrackedPosition:
    """
    One position listed in an update.

    Attributes:
        ticker: Stock symbol as written in the update, without "$".
        weight_pct: Weight in percent; the midpoint of a range, 0 for "Negligible".
        is_core: Marked with "*" or "- Core".
        is_new: Marked with "NEW".
        options_only: Listed with option legs but without a share cost basis.
        share_cost_basis: Share price after "@" or at the end of the line, if given.
        options: Option legs as written, e.g. "Mar '27 $25C @$2.40".
        raw: The original line of the update.
    """

    ticker: str
    weight_pct: float
    is_core: bool = False
    is_new: bool = False
    options_only: bool = False
    share_cost_basis: float | None = None
    options: tuple[str, ...] = ()
    raw: str = ""

    def to_dict(self) -> dict:
        """Return the fields as JSON-ready values."""
        return {
            "ticker": self.ticker, "weight_pct": self.weight_pct, "is_core": self.is_core,
            "is_new": self.is_new, "options_only": self.options_only,
            "share_cost_basis": self.share_cost_basis, "options": list(self.options), "raw": self.raw,
        }


@dataclass(frozen=True)
class TrackedCategory:
    """
    A group of positions in an update, e.g. "SEMICONDUCTORS - 34%".

    Attributes:
        name: Category name; None for positions listed before the first category.
        weight_pct: Weight stated in the update, if any.
        positions: Positions in the order of the update.
    """

    name: str | None
    weight_pct: float | None
    positions: tuple[TrackedPosition, ...] = ()

    def to_dict(self) -> dict:
        """Return the fields as JSON-ready values."""
        return {
            "name": self.name, "weight_pct": self.weight_pct,
            "positions": [position.to_dict() for position in self.positions],
        }


@dataclass(frozen=True)
class TrackedSnapshot:
    """
    The tracked allocation published in one update.

    Attributes:
        date: Update date.
        update_id: ID of the update the snapshot was parsed from.
        equity_pct: Equity part of the "N:M EQUITY:OPTIONS RATIO" header.
        options_pct: Options part of the header.
        cash_pct: Cash weight from the "CASH:" line; may be negative.
        positions_count: Count from the "N POSITIONS" line, if given.
        categories: Categories in the order of the update.
    """

    date: date
    update_id: str
    equity_pct: int
    options_pct: int
    cash_pct: float | None = None
    positions_count: int | None = None
    categories: tuple[TrackedCategory, ...] = ()

    def get_positions(self) -> list[tuple[TrackedCategory, TrackedPosition]]:
        """Return every position with its category, in the order of the update."""
        return [(category, position) for category in self.categories for position in category.positions]

    @property
    def invested_pct(self) -> float:
        """Sum of the weights of all positions."""
        return sum(position.weight_pct for _, position in self.get_positions())

    def to_dict(self) -> dict:
        """Return the fields as JSON-ready values."""
        return {
            "date": self.date.isoformat(), "update_id": self.update_id,
            "equity_pct": self.equity_pct, "options_pct": self.options_pct,
            "cash_pct": self.cash_pct, "positions_count": self.positions_count,
            "categories": [category.to_dict() for category in self.categories],
        }
