# Report

`python -m stockfolio.run report` writes one self-contained HTML file. It works offline; open it in any modern browser.

Use `--output-path PATH` to choose the HTML destination instead of the workspace's `reports/report.html`.

## Command options

| Option | Effect |
|---|---|
| `--demo` | Use synthetic sample data instead of your private workspace; no config file is read. |
| `--as-of YYYY-MM-DD` | Select the last date shown; default: today, or 2026-10-14 in demo mode. |
| `--output-path PATH` | Choose the HTML destination; does not change the Excel destination. |
| `--excel` | Also save `snapshots.xlsx` in the workspace's `reports/`, or `examples/demo/reports/` in demo mode. |
| `--archive` | Also save a dated HTML copy in `history/` alongside the HTML output. |

`--excel` and `--archive` are independent: use either one or both. HTML is generated in every case.
A relative `--output-path` is resolved from the directory where you run the command.
Keep destinations for private reports outside the repository.

The Excel destination is fixed: `<workspace>/reports/snapshots.xlsx`, or
`examples/demo/reports/snapshots.xlsx` with `--demo`. There is no separate option to choose its path.
Excel includes all parsed tracked snapshots, including updates after `--as-of`; that option limits only the HTML
timeline.

## Demo mode

`python -m stockfolio.run report --demo` uses only the synthetic data in `examples/demo/`, without reading
`stockfolio.toml` or your private workspace. It writes `examples/demo/reports/report.html`.

The default demo date is 2026-10-14, so the example remains reproducible. Use `--as-of YYYY-MM-DD` to select another
date. `--output-path PATH`, `--excel` and `--archive` work in demo mode too: the Excel file is saved in
`examples/demo/reports/`, and archived copies go to `history/` alongside the HTML output.

```powershell
python -m stockfolio.run report --demo
python -m stockfolio.run report --demo --output-path demo.html
python -m stockfolio.run report --demo --excel --archive
```

## Timeline

Every tracked update up to `--as-of` (default: today, or 2026-10-14 with `--demo`) is a date in the report.
When you have a portfolio, `--as-of` is added as a **Today** point compared with the latest update, unless an update was
published that day. Choose the date
in the header or click a date in the allocation history.
Multiple updates on the same day appear in publication order. Equal timestamps keep their stored/import order.

## Sections

The report uses two columns on wide screens and one on narrow screens. Sections depend on the available data.

- **Summary:** portfolio value, P&L, cash and allocation in a full-width row above the two columns.
  When both portfolios are available, the first cards are **My portfolio value**, **Tracked date** and
  **Equity : options**. On wide screens, the column divider aligns after the third card.
  Positions, cash and stocks pair **My / tracked** values when both portfolios are available, with your value first.
  Cash and stocks show percentages; dollar amounts underneath refer to your portfolio. Cards wrap on smaller screens.
- **Data freshness:** latest broker activity date, latest closing-price date and latest tracked-update date, alongside
  the last completed import run for each source. It appears beside **Changes**, aligned with the columns used by
  **Tracked positions** and **My open positions**. Times are shown in your browser's local time. Import-run times are
  recorded from this version onward; older runs cannot be reconstructed, so rerun each importer once to populate them.
- **Changes:** positions added or removed since the previous date, for both portfolios.
- **Tracked positions:** model portfolio categories, weights and options, with your weights alongside when available.
- **Estimated share adjustments:** estimated whole-share buys and sells towards the tracked weights.
  The estimate uses the latest closing prices available on or before the selected date, not live quotes; the
  table shows each ticker's price date.
- **Trade history:** buys and sells, fees and realized P&L using FIFO, with filters by stock and period.
  Defaults to **Since previous date**. On the first date, select **All history** to see earlier trades.
- **Deposits & withdrawals:** cash added to or taken out of your account.
  When available in a SQLite portfolio, other cash events are shown separately below.
- **My open positions:** shares held, costs, closing prices, market value, unrealized P&L and weights.
  An **Only mine** badge marks holdings absent from the selected tracked update.
- **Allocation history:** tracked or personal weights over time as a heat map and chart. Defaults to **Mine**
  when personal data is present, otherwise **Tracked**, with **Stocks: current**. Switch to **all** to include
  closed positions. In **Mine** view, an outlined marker identifies purchases since the previous displayed date;
  its tooltip gives the purchase date and quantity.
- **Value history:** total portfolio, stock and cash values over time.
- **Market prices and my purchases:** closing prices as a line (or a point when only one is available) and purchase
  prices as white-centered markers for one stock.

Trade history, deposits and withdrawals, and other cash events are shown in pages of 20 rows when needed.
All records remain available; trade totals cover all records matching the selected filters, not only the current page.
Pagination limits displayed rows, not the size of the HTML file: the report embeds the full history through
the selected end date.

## Your portfolio

- **Close price** is the latest closing price in `prices.csv` on or before the selected date; **Price date** shows its
  day. Market value, weights and unrealized P&L use it.
- **Execution price** comes from the broker trade and is used for purchase cost and sale proceeds. It is not
  replaced by the closing price, even when both occurred on the same day.
- **Cost basis** includes purchase fees for the remaining FIFO lots. The displayed unit cost is cost basis divided
  by shares held; sales consume the oldest remaining lots first.
- **Unrealized P&L** = market value − cost basis of the shares you still hold: a gain on paper that changes with the
  price.
- **Realized P&L** of a sale = proceeds after fees − cost of the oldest remaining lots sold (FIFO); it no longer changes. The trade
  history shows it for every sale, and the summary card adds up all sales through the selected date.
- FIFO lot costs also determine the cost basis of open shares and therefore their unrealized P&L. When a sale uses
  only part of a lot, its purchase fee is allocated proportionally to the shares sold.
- SQLite cash events for dividends, interest, taxes and other fees adjust cash on their dates. They are not deposits
  or withdrawals and do not change sale P&L. A fee included in a trade must not also be recorded as a cash event.
- SEC fees are recorded as separate cash events rather than allocated to sales. Their cumulative amount is shown
  through the selected date, and realized P&L excludes them.

## Comparison

- **Difference** = your weight − total tracked weight, in percentage points.
- Tracked weights may include option exposure; the update only gives the overall equity:options split.
- Positions only in your portfolio are listed under **Only mine**.

## Estimated share adjustments

- Your portfolio value is cash plus shares at the latest closing prices on or before the selected date.
- The report does not use live quotes; the estimated share adjustment table shows the closing-price date per ticker.
- Target value = tracked weight × your portfolio value; target shares = target value ÷ closing price, rounded to whole shares.
- Actions use whole shares only. Sales are limited to the whole shares held, so fractional holdings remain.
  The table shows shares before and after the action, with the whole-share target below when it differs.
- Weights of tickers with options are treated as share allocations; option contracts are not estimated.
- Positions held only in your portfolio have a zero target, so the estimate sells all whole shares held; fractional
  shares remain. Without a closing price the estimate is **Not calculated**.
- The table shows only suggested buys and sells. Tickers without a closing price are listed in a separate note;
  positions requiring no change are omitted.
- Fees, available cash and trading limits are ignored. This is an estimate, not an order.

## Warnings

- Closing prices older than 7 days are listed, because weights may be out of date.
- An update more than 7 days older than the selected date is flagged.
- Without a price for an open position, the value, weights and comparison for that date are unavailable, and the
  value chart has a gap.
- Unrecognized lines in updates are listed at the bottom of the report.
