# Personal data

Import trades and cash movements from a broker Excel export into the local SQLite portfolio. Closing prices
remain in a separate CSV file and can be imported from Twelve Data. See [Workspace](workspace.md) for private data and paths.

## prices.csv

Use a comma as the separator, a decimal point and UTF-8. The first row is the header; the column order may differ.

| date | ticker | close_usd |
|---|---|---:|
| 2026-10-14 | ACME | 56.40 |

- `date`: trading day of the closing price, written as `YYYY-MM-DD`.
- `ticker`: stock symbol, stored in upper case.
- `close_usd`: closing price per share in USD; must be positive.

Use at most one closing price per date and ticker. These are not execution prices. Prices for tickers you do not
hold are used by the rebalancing estimate. This file is optional, but open positions need prices for valuation.

## Twelve Data price import

`import-prices` downloads daily closing candles from Twelve Data and merges them into `<workspace>/portfolio/prices.csv`.
It requests symbols found in portfolio trades and parsed tracked updates, starting from the earliest portfolio trade
and ending at the previous local calendar day to avoid importing an unfinished current-day candle. The report itself
does not make network requests.
The API request's upper timestamp uses the current local clock time on the day after each requested range end, so the
final daily close is included without a hard-coded time. Any returned candle dated after the requested end date is
discarded.

The Basic plan allows 8 API credits per minute and 800 per day. The importer groups up to 8 requests and limits its
own usage to 8 credits per 60.1 seconds. Each symbol and date chunk still consumes a credit. Other applications or
earlier runs may also consume credits, so Twelve Data can still reject a batch for exceeding the account limit.
Historical data was tested for AAPL in a recent range and in January 2020; verify that your own
earliest required date is available before relying on a full import.

From the repository root, copy the example and replace its placeholder with your Twelve Data API key:

```bash
cp .conf.example .conf
```

Edit `.conf` and set your key:

```toml
twelve_data_api_key = "your-twelve-data-api-key"
```

`.conf` is ignored by Git. Keep it private and do not commit or share it. Then run the command from the repository root:

```bash
python -m stockfolio.run import-prices
```

By default, the command starts at the earliest portfolio trade and ends yesterday. To import a smaller window, pass
inclusive bounds with `--from-date` and `--to-date`; `--to-date` cannot be today or a future date:

```bash
python -m stockfolio.run import-prices --from-date 2025-01-01 --to-date 2025-06-30
```

The portfolio database must exist. If it has no trades, supply `--from-date`; the importer can then fetch symbols
from tracked updates. At least one symbol must be present in trades or tracked updates.

For each ticker, the importer still skips dates through its latest stored close and requests only the later part of
the selected window. This supports importing long histories in chronological chunks, but it does not backfill gaps
before the latest stored close.

The key is read from `.conf` and sent to Twelve Data as required by its API.
Only ticker symbols and the requested date range are sent, not trades, quantities, cash movements or account values.
The symbols can still reveal securities held or considered, so use the command only if that disclosure is acceptable.
The importer does not specify an adjustment mode. According to the
[Twelve Data time-series documentation](https://twelvedata.com/docs/market-data/time-series), its default is
`splits`, so historical closes are split-adjusted. Stockfolio's ledger does not model stock splits as events;
combining these prices with recorded historical quantities can produce incorrect valuations around a split.
Treat such valuations as unreliable. Existing CSV rows have no adjustment-mode metadata and are not automatically
replaced on reimport.

Requests are made in date chunks for ranges longer than ten years; the endpoint's 5,000-candle limit is checked to
avoid silently accepting a truncated chunk.
Existing price rows are preserved. Re-importing identical prices adds no duplicate rows. For each ticker, the importer
skips the API request when stored prices already reach the requested end date; otherwise it requests only dates after
that ticker's latest stored price. It prints progress and saves each completed ticker, including successful results
from a batch containing an individual provider error, so prices already saved remain in the CSV if a later request
fails. A ticker with an incomplete multi-chunk history is not saved. This incremental check does not detect missing older days
before the latest stored price. If Twelve Data returns a different close for an existing ticker and date, that ticker's
additions are rejected and the import stops so the discrepancy can be reviewed. Tickers that Twelve Data explicitly
rejects as unknown, returns no prices for, or denies access to a required data feed for are reported and skipped so
other tickers can still be imported. The final summary counts fetched symbols, symbols skipped without a request and
symbols skipped with warnings; it lists the latter by ticker. A completed run does not mean every ticker has a price
through the requested end date. Other API, authentication, rate-limit and malformed-response errors stop the import.
This importer is intended for USD-listed symbols supported by the portfolio workflow. Check Twelve Data's data terms
before using or redistributing imported prices.

## Broker Excel import

The importer supports a restricted XLSX layout based on the described export; it has been tested with synthetic
workbooks, not a real broker export. Keep the export outside the repository. By default, put one XLSX file directly
in `<workspace>/imports/broker/`, with any filename. Without a file argument, import stops if the folder contains
no XLSX files or more than one. The `.xlsx` extension is case-insensitive; files in subfolders are not considered.
The importer reads the worksheets into raw pandas tables with `pandas.read_excel()` and its openpyxl engine, then
extracts metadata and cleans the tables.
It validates the data and maps it to open quantities and typed trade and cash movement records before the SQLite
merge.
Position groups and independent checks are processed across each table. Numeric Excel cells are read by pandas and
converted from their returned values to `Decimal` for validation and subsequent financial calculations.
Errors identify the sheet and row where possible.
Close the workbook in Excel first: its temporary lock file may also count as an XLSX file.
Alternatively, pass a file path to select an export explicitly. Preview first:

```powershell
python -m stockfolio.run import-broker --dry-run
python -m stockfolio.run import-broker
python -m stockfolio.run import-broker "D:\Exports\other.xlsx" --dry-run
```

For interactive exploration, the notebook `notebooks/broker_import.ipynb` shows the production cleaning and validation
stages by calling the same preprocessing operations and validation phases as the importer. It compares
them with the parsed export, reconciles open quantities per ticker and
validates against a temporary empty database. It defaults to the synthetic demo workbook. Detailed display is opt-in:
raw tables are shown only for the demo, with account values redacted; private raw sheets are never displayed.
Each sheet's preprocessing steps occupy separate cells; discovered names are assigned before empty rows and
summary metadata are removed. All columns remain available until summary validation is complete. Validation
phases also occupy separate cells; cash operations are parsed in row order with the shared position registry.
Cleaned and intermediate private data can still be sensitive. From the repository root, install the optional
notebook dependencies, register the active project environment as a kernel, and start JupyterLab:

```powershell
python -m pip install -r requirements-notebooks.txt
python -m ipykernel install --user --name stockfolio --display-name "Python (Stockfolio)"
python -m jupyter lab
```

Open the notebook and select the `Python (Stockfolio)` kernel. These optional dependencies include
`requirements.txt`; JupyterLab and `ipykernel` are not part of the main requirements. A local environment variable can
select a private export; see the notebook for instructions and privacy precautions. It does not replace a dry run
against the actual portfolio.

Only USD accounts are supported: the account and **every** operation must be in USD. When the export has a
`Currency` column, other currencies are rejected. The importer normalizes supported
broker symbols such as `ABC.US` to `ABC`; your prices and tracked symbols must use the same ticker.
The first export must contain the entire account history from an empty account, including all cash movements;
open-position reconciliation cannot prove that history is complete. An operation ID
repeated within one workbook is rejected. Subsequent exports may overlap existing operations: the importer skips
an existing ID only when the stored trade or cash movement matches, and rejects conflicts.
SQLite also enforces ID uniqueness. Fields that are not stored, such as a cash movement's time within the same day
or a position ID, are not compared. Closed-position rows are validated but not stored or compared across imports.
The importer cannot prove that there are no gaps between exports; make sure each export
covers all missing operations.

The broker's cash-operation ID identifies an operation; `Position ID` identifies a position. Position IDs are
validated within one workbook: each must keep the same ticker, open and closed positions must have one, and
transfers and free-funds interest and its tax must not have one. Position IDs are not stored; the ledger tracks
holdings by ticker. The same position ID may occur in multiple closed-position rows, for example after partial
sales; those rows are validated independently and are not matched to individual cash operations.
Open-position quantities are checked at import time but individual snapshot observations are not stored.
SQLite enforces foreign keys on application connections; other SQLite clients must enable
`PRAGMA foreign_keys = ON` for their own connections. See [Database](database.md) for the schema.

The import requires the three sheets `Cash Operations`, `Closed Positions` and `Open Positions`, account numbers
on each sheet, and an actual UTC timestamp alongside `Data as of report generated`. It reads executions and cash
events from `Cash Operations`; `Closed Positions` is checked for unsupported commissions, swaps, rollovers and
conversion rates, but it is not imported as a separate execution history.
An optional final `Closed Positions` summary has `Profit/Loss` in `Instrument` and amounts in `Profit/Loss` and
`Gross Profit`; an optional final `Cash Operations` summary has `Total` in `Type` and an amount in `Amount`.
Other cells in these rows must be empty and no data may follow them. Summary amount cells are ignored. These totals
are not imported or reconciled against the rows; trades and cash movements come from individual cash operations.
`Open Positions` must contain either
individual stock positions or stock group rows followed by their position rows. It checks aggregate share
quantities per ticker at the snapshot time, not individual position IDs or cash balances. An absent timestamp,
unsupported layout, unknown operation, mismatching quantity or ambiguous data stops the entire import.
The importer resets worksheet dimensions before reading, so it reads actual worksheet contents even if the workbook
omits or understates its sheet dimensions; missing required values still stop the import. Cells are read as stored,
not as calculated: a formula in any imported value is read as formula text and stops the import, so use the broker's
original export rather than an edited copy that uses formulas.

The execution price for each trade is read from its `Cash Operations` comment, such as `OPEN BUY TICKER.US 2 @ PRICE`
or `OPEN BUY 2 @ PRICE`. The ticker in the comment is optional; the trade's ticker comes from the required `Ticker`
column, and when the comment names a ticker, both must match. That actual purchase or sale price
is used for cash, cost basis and realized P&L, and is shown in trade history. It is not replaced by a closing price.
The `/N` form appears on partial fills of purchases and on partial closes: `OPEN BUY 4/9 @ PRICE` buys 4 of 9
shares and `CLOSE BUY 3/4 @ PRICE` sells 3 of 4, with or without a ticker in the comment. The first number is the
traded quantity and must not exceed the second, which must be positive; the parts are not summed, as the
open-position snapshot is the final check.
The synthetic demo includes both comment forms and split buy and sell fills. Its pre-header report dates and summary
values provide context only; they are not validated or imported as financial inputs.
The closing price in `prices.csv` is separate: it values the shares still held and determines unrealized P&L.
For example, one share bought at 10 USD and valued at a 15 USD close has a 10 USD cost and a 5 USD unrealized gain.
Without a closing price, the cost and realized P&L remain available but the market value is unavailable.

Only long US stock trades whose cash amount exactly matches quantity times price are supported. Nonzero commissions,
currency conversion, and other unsupported operations are rejected rather than estimated. Transfer is treated as
an external deposit or withdrawal according to its sign. SEC fees are separate cash events dated using the sale
date in their comment; they do not reduce realized sale P&L. Exported current prices are not closing prices and
are not imported; keep maintaining `prices.csv` separately.

The first successful import creates `portfolio/portfolio.sqlite3`; subsequent imports merge atomically.
The first import builds the database in a temporary folder and hard-links it into place, so the workspace must be on
a drive that supports hard links, such as NTFS; on FAT, exFAT or some network shares it stops without creating
the database.
Imports need only the new and overlapping export rows. Validation replays the complete stored history, including
trades after the snapshot, and compares open quantities at the snapshot's exact timestamp.
Preview uses a temporary folder inside the existing workspace, removes it on normal completion
or handled failure, and does not create or alter the portfolio database. Create the workspace folder before preview.
An interrupted process may leave a temporary folder containing private data.
Keep a backup before importing. See [Database](database.md) for schema version compatibility and rebuild requirements.

## How holdings are calculated

- The calculation starts from an empty account, so the ledger must be complete.
- Events are included through the end of the selected date, using each trade's recorded offset's local day and each
  cash movement's date. Trades are ordered by actual UTC time; equal instants retain insertion order.
- A purchase fee increases the cost of the position; a sale fee reduces the proceeds.
- A sale removes cost from the oldest remaining purchase lots for that ticker (FIFO), including purchase fees
  proportionally when a lot is only partly sold. Realized P&L = proceeds after sale fee − removed FIFO lot cost.
- The cost basis of open shares is the cost, including fees, of the remaining FIFO lots; unrealized P&L uses that
  cost basis.
- Selling more shares than held is an error.
- Valuation uses the latest closing price on or before the selected date and shows its date. Without a price for
  an open position, the value is unavailable. Weights need a positive total value.
