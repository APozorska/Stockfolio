import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

TRADE_COMMENT = re.compile(
    r"^(?P<direction>OPEN|CLOSE) BUY (?:(?P<ticker>[A-Z][A-Z.]*\.US) )?(?P<quantity>\d+(?:\.\d+)?)"
    r"(?:/(?P<volume>\d+(?:\.\d+)?))? @ (?P<price>\d+(?:\.\d+)?)$"
)
CASH_TYPES = {
    "Dividend": "DIVIDEND",
    "Free funds interest": "INTEREST",
    "Free funds interest tax": "TAX",
    "Withholding tax": "TAX",
    "SEC fee": "SEC_FEE",
}


def decimal_value(value: object, field: str) -> Decimal:
    """Parse a finite decimal value with a field-specific error message."""
    try:
        result = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"{field}: expected a decimal number") from exc
    if not result.is_finite():
        raise ValueError(f"{field}: expected a finite decimal number")
    return result


def parse_time_utc(value: object, field: str) -> datetime:
    """Parse a UTC timestamp accepting datetime cells and ISO-like strings."""
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        if not re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}", value.strip()):
            raise ValueError(f"{field}: expected a UTC date and time")
        try:
            parsed = datetime.fromisoformat(value.strip())
        except ValueError as exc:
            raise ValueError(f"{field}: expected a UTC date and time") from exc
    else:
        raise ValueError(f"{field}: expected a UTC date and time")
    if parsed.utcoffset() is None:
        return parsed.replace(tzinfo=timezone.utc)
    if parsed.utcoffset().total_seconds() != 0:
        raise ValueError(f"{field}: expected UTC")
    return parsed.astimezone(timezone.utc)


def normalize_ticker(value: object, field: str) -> str:
    """Validate a supported US stock ticker and return it without `.US`."""
    symbol = str(value).strip().upper()
    if not re.fullmatch(r"[A-Z][A-Z.]{0,5}\.US", symbol):
        raise ValueError(f"{field}: unsupported ticker {symbol!r}; expected a US stock")
    return symbol[:-3]
