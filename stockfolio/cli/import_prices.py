import argparse
import tomllib
from datetime import date, timedelta
from pathlib import Path

from stockfolio.import_status import ImportStatusStore
from stockfolio.portfolio.sqlite_store import PortfolioSqliteStore
from stockfolio.prices.csv_store import PriceCsvStore
from stockfolio.prices.provider import (
    NoPriceDataError,
    PriceProvider,
    ProviderDataAccessError,
    UnsupportedSymbolError,
)
from stockfolio.updates.parser import UpdateParser
from stockfolio.updates.store import RawUpdateStore
from stockfolio.workspace import Workspace

PRICE_CONFIG_PATH = Path(__file__).resolve().parents[2] / ".conf"


def configure(parser: argparse.ArgumentParser) -> None:
    """Define the import-prices arguments and handler."""
    parser.add_argument(
        "--from-date",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help="first date to import (default: earliest portfolio trade)",
    )
    parser.add_argument(
        "--to-date",
        type=date.fromisoformat,
        metavar="YYYY-MM-DD",
        help="last date to import (default: yesterday)",
    )
    parser.set_defaults(handler=run)


def run(args: argparse.Namespace) -> None:
    """Import Twelve Data daily closing prices for portfolio and tracked tickers."""
    workspace = Workspace.from_config(args.config_file)
    api_key = _load_api_key()

    ledger = PortfolioSqliteStore(workspace.portfolio_database).load()
    trades = ledger.get_trades_through(date.max)
    if not trades and args.from_date is None:
        raise ValueError(
            f"No portfolio trades found in {workspace.portfolio_database}; pass --from-date to specify a start date"
        )
    start = args.from_date or min(trade.trade_date for trade in trades)

    snapshots = UpdateParser().build_snapshots(RawUpdateStore(workspace.updates_file).load())
    tickers = {trade.ticker for trade in trades}
    for snapshot, unrecognized_lines in snapshots:
        for line in unrecognized_lines:
            print(f"  ? {snapshot.date}: unrecognized line: {line}")
        tickers.update(position.ticker for _, position in snapshot.get_positions())
    if not tickers:
        raise ValueError("No tickers found in portfolio trades or tracked updates")

    latest_completed_date = date.today() - timedelta(days=1)
    end = args.to_date or latest_completed_date
    if end > latest_completed_date:
        raise ValueError(f"Price import end date {end} is after the latest completed date {latest_completed_date}")
    if start > end:
        raise ValueError(f"Price import start date {start} is after end date {end}")

    store = PriceCsvStore(workspace.prices_file)
    latest_prices = {}
    for price in store.load():
        latest_prices[price.ticker] = max(latest_prices.get(price.ticker, price.date), price.date)

    client = PriceProvider(api_key)
    ordered_tickers = sorted(tickers)
    total_added = 0
    fetched_count = 0
    skipped_without_request = 0
    skipped_with_warnings = []
    requests = []
    for index, ticker in enumerate(ordered_tickers, start=1):
        latest_date = latest_prices.get(ticker)
        if latest_date is not None and latest_date >= end:
            print(f"Skipping {ticker}: stored prices already reach {latest_date}.")
            skipped_without_request += 1
            continue

        ticker_start = start
        if latest_date is not None:
            ticker_start = max(start, latest_date + timedelta(days=1))
        if not any(
            (ticker_start + timedelta(days=offset)).weekday() < 5
            for offset in range((end - ticker_start).days + 1)
        ):
            print(f"Skipping {ticker}: no weekdays to update from {ticker_start} through {end}.")
            skipped_without_request += 1
            continue

        requests.append((ticker, ticker_start, end, index))

    for offset in range(0, len(requests), client.MAX_BATCH_SIZE):
        batch = requests[offset:offset + client.MAX_BATCH_SIZE]
        for ticker, ticker_start, ticker_end, index in batch:
            print(
                f"Fetching daily prices for {ticker} ({index}/{len(ordered_tickers)}) "
                f"from {ticker_start} through {ticker_end}..."
            )
        fatal_errors = []
        for ticker, result in client.get_daily_closes_batch(
            [(ticker, ticker_start, ticker_end) for ticker, ticker_start, ticker_end, _ in batch]
        ):
            if isinstance(result, UnsupportedSymbolError):
                print(f"warning: skipping unsupported ticker {ticker}: {result}")
                skipped_with_warnings.append(ticker)
            elif isinstance(result, NoPriceDataError):
                print(f"warning: skipping ticker {ticker} with no returned prices: {result}")
                skipped_with_warnings.append(ticker)
            elif isinstance(result, ProviderDataAccessError):
                print(f"warning: skipping ticker {ticker} because its data feed is restricted: {result}")
                skipped_with_warnings.append(ticker)
            elif isinstance(result, ValueError):
                fatal_errors.append(f"{ticker}: {result}")
            else:
                added = store.add(result)
                fetched_count += 1
                total_added += added
                row_label = "row" if added == 1 else "rows"
                price_label = "price" if len(result) == 1 else "prices"
                print(f"Saved {added} new {row_label} for {ticker} ({len(result)} daily {price_label} fetched).")
        if fatal_errors:
            raise ValueError(f"Twelve Data batch failed: {'; '.join(fatal_errors)}")

    row_label = "row" if total_added == 1 else "rows"
    ImportStatusStore(workspace.import_status_file).record_completed("prices")
    print(f"Price import finished: {total_added} new {row_label}; destination: {workspace.prices_file}")
    warning_symbols = f" ({', '.join(skipped_with_warnings)})" if skipped_with_warnings else ""
    print(
        f"Symbols: {fetched_count} fetched, {skipped_without_request} skipped without request, "
        f"{len(skipped_with_warnings)} skipped with warnings{warning_symbols}."
    )


def _load_api_key() -> str:
    """Load the Twelve Data API key from the ignored repository-root config file."""
    try:
        settings = tomllib.loads(PRICE_CONFIG_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(
            f"Price provider config file not found: {PRICE_CONFIG_PATH}; "
            'copy .conf.example to .conf and set twelve_data_api_key = "your-twelve-data-api-key"'
        ) from exc
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(
            f"Invalid price provider config file: {PRICE_CONFIG_PATH}; expected twelve_data_api_key = \"...\""
        ) from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Could not read price provider config file: {PRICE_CONFIG_PATH}") from exc

    api_key = settings.get("twelve_data_api_key")
    if not isinstance(api_key, str) or not api_key.strip():
        raise ValueError(
            f"Price provider config file must define a non-empty twelve_data_api_key: {PRICE_CONFIG_PATH}"
        )
    return api_key.strip()
