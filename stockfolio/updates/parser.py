import re
from collections.abc import Iterable
from datetime import datetime

from stockfolio.updates.records import (
    RawUpdate, TrackedCategory, TrackedPosition, TrackedSnapshot, normalize_content,
)


class UpdateParser:
    """
    Recognizes updates in this format (see docs/update-format.md):

        95:5 EQUITY:OPTIONS RATIO              header, required as the first line
        7 POSITIONS                            optional count
        SEMICONDUCTORS - 34%                   category, the weight is optional
        20% - $ACME* @ $48.20                  position: * core, (NEW), @ share cost basis
        14% - $BOLT @ $22.10 + Mar '27 $25C @$2.40
        8% - $FLUX (options only) Jan '27 $40C @$3.10
        20-22% - $ACME*                        a range counts as its midpoint
        Negligible - $DYNE                     weight 0
        HEDGES: $INDEX Dec '26 $500P @$9.80 - 2%
        CASH: 18%                              the last parsed line; the footer is ignored

    Option legs are kept as text, e.g. "Mar '27 $25C @$2.40".
    """

    RATIO_RE = re.compile(r"^(\d+)\s*:\s*(\d+)\s*-?\s*EQUITY\s*:\s*OPTIONS RATIO", re.I)
    POSITIONS_COUNT_RE = re.compile(r"^(\d+)\s+POSITIONS$", re.I)
    CASH_RE = re.compile(r"^cash\s*[:\-]\s*([+-])?\s*(\d+(?:\.\d+)?)%", re.I)
    HEDGE_RE = re.compile(r"^hedges?:\s*(?P<rest>.+?)\s*-\s*(?P<weight>\d+(?:\.\d+)?)%$", re.I)
    POSITION_RE = re.compile(
        r"^(?:(?P<weight>\d+(?:\.\d+)?(?:\s*-\s*\d+(?:\.\d+)?)?)%|(?P<negligible>negligible))"
        r"\s*(?:\([^)]*\))?\s*[:\-]?\s*(?P<rest>.+)$",
        re.I,
    )
    CATEGORY_RE = re.compile(r"^(?P<name>[A-Z][A-Z0-9 .&+/,'-]*?)(?:\s*-\s*(?P<weight>\d+(?:\.\d+)?)%)?$")
    TICKER_RE = re.compile(r"^\$?(?P<ticker>[A-Z][A-Z.]{0,5})(?P<core>\*)?(?=\s|@|\(|$)")
    SHARE_COST_RE = re.compile(r"^\s*@\s*\$?(\d[\d,]*(?:\.\d+)?)")
    TRAILING_COST_RE = re.compile(r"\s+-\s+\$?(\d[\d,]*(?:\.\d+)?)\s*$")
    CORE_LABEL_RE = re.compile(r"(?:^|\s)-\s*CORE\b", re.I)
    NEW_RE = re.compile(r"\bNEW\b", re.I)
    LABELS_RE = re.compile(r"\(NEW\)|\(options only\)", re.I)
    OPTION_LEG_RE = re.compile(r"\$\d+(?:\.\d+)?[CP]\b")
    OPTION_SEPARATOR_RE = re.compile(r"\+|\band\b")
    PREAMBLE = ("LISTING FORMAT", "Core positions will be marked", "CORE HOLDINGS")

    @classmethod
    def has_header(cls, content: str) -> bool:
        """Return True when the first non-empty line is the "N:M EQUITY:OPTIONS RATIO" header."""
        lines = normalize_content(content).split("\n")
        return bool(cls.RATIO_RE.match(lines[0]))

    def parse(self, update: RawUpdate) -> tuple[TrackedSnapshot, tuple[str, ...]] | None:
        """
        Parse one update.

        Returns:
            The recognized allocation and the lines that matched no known pattern (shown as warnings),
            or None when the text does not start with the portfolio header.
        """
        lines = normalize_content(update.content).split("\n")
        ratio = self.RATIO_RE.match(lines[0])
        if not ratio:
            return None

        categories: list[tuple[str | None, float | None, list[TrackedPosition]]] = []
        positions_count = None
        cash_pct = None
        unparsed = []

        def current_category() -> list[TrackedPosition]:
            if not categories:
                categories.append((None, None, []))
            return categories[-1][2]

        for line in lines[1:]:
            if match := self.POSITIONS_COUNT_RE.match(line):
                positions_count = int(match[1])
            elif match := self.CASH_RE.match(line):
                cash_pct = float(match[2]) * (-1 if match[1] == "-" else 1)
                break
            elif match := self.HEDGE_RE.match(line):
                if position := self._parse_position(match["rest"], float(match["weight"]), line):
                    categories.append(("HEDGES", None, [position]))
                else:
                    unparsed.append(line)
            elif match := self.POSITION_RE.match(line):
                weight = 0.0 if match["negligible"] else self._parse_weight(match["weight"])
                if position := self._parse_position(match["rest"].strip(), weight, line):
                    current_category().append(position)
                else:
                    unparsed.append(line)
            elif match := self.CATEGORY_RE.match(line):
                categories.append((match["name"].strip(), float(match["weight"]) if match["weight"] else None, []))
            elif not any(line.casefold().startswith(prefix.casefold()) for prefix in self.PREAMBLE):
                unparsed.append(line)

        snapshot = TrackedSnapshot(
            date=update.update_date,
            update_id=update.id,
            equity_pct=int(ratio[1]),
            options_pct=int(ratio[2]),
            cash_pct=cash_pct,
            positions_count=positions_count,
            categories=tuple(TrackedCategory(name, weight, tuple(items)) for name, weight, items in categories),
        )
        return snapshot, tuple(unparsed)

    def build_snapshots(self, updates: Iterable[RawUpdate]) -> list[tuple[TrackedSnapshot, tuple[str, ...]]]:
        """Return snapshots by date and publication time, keeping input order for equal timestamps."""
        ordered = sorted(updates, key=lambda update: (update.update_date, datetime.fromisoformat(update.timestamp)))
        return [result for update in ordered if (result := self.parse(update))]

    @staticmethod
    def _parse_weight(text: str) -> float:
        """Return a weight like "12.5" or the midpoint of a range like "12-13"."""
        values = [float(value) for value in re.split(r"\s*-\s*", text)]
        return sum(values) / len(values)

    @staticmethod
    def _parse_amount(text: str) -> float:
        """Return a price like "48.20" or "1,250.00"; commas are thousands separators."""
        return float(text.replace(",", ""))

    def _parse_position(self, text: str, weight: float, raw: str) -> TrackedPosition | None:
        """Parse the part of a line after the weight; None when it does not start with a ticker."""
        ticker = self.TICKER_RE.match(text)
        if not ticker:
            return None
        tail = text[ticker.end():]
        is_new = bool(self.NEW_RE.search(tail))
        tail = self.LABELS_RE.sub("", tail)

        share_cost = None
        if cost := self.SHARE_COST_RE.match(tail):
            share_cost = self._parse_amount(cost[1])
            tail = tail[cost.end():]
        elif cost := self.TRAILING_COST_RE.search(tail):
            share_cost = self._parse_amount(cost[1])
            tail = tail[:cost.start()]
        options = self._parse_options(tail)

        return TrackedPosition(
            ticker=ticker["ticker"],
            weight_pct=weight,
            is_core=bool(ticker["core"]) or bool(self.CORE_LABEL_RE.search(tail)),
            is_new=is_new,
            options_only=share_cost is None and bool(options),
            share_cost_basis=share_cost,
            options=options,
            raw=raw,
        )

    @classmethod
    def _parse_options(cls, text: str) -> tuple[str, ...]:
        """Return option legs as written, e.g. "Feb '27 $20C @$1.50" and "$22C @$0.90"."""
        return tuple(
            segment.strip(" ()-,;")
            for segment in cls.OPTION_SEPARATOR_RE.split(text)
            if cls.OPTION_LEG_RE.search(segment)
        )
