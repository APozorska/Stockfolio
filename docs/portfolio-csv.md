# Personal data

Record your trades, deposits, withdrawals and closing prices in three CSV files.

All amounts are in USD. Use a comma as the separator, a decimal point and UTF-8. The first row is the header; the
column order may differ. A file with only the header means no events. Examples are in
[examples/demo/portfolio](https://github.com/APozorska/Stockfolio/tree/main/examples/demo/portfolio).

## transactions.csv

| execution_id | executed_at | ticker | side | quantity | price_usd | fee_usd |
|---|---|---|---|---:|---:|---:|
| T-001 | 2026-09-04T10:05:00-04:00 | ACME | BUY | 80 | 48.00 | 1.00 |
| T-007 | 2026-09-21T10:15:00-04:00 | DYNE | SELL | 100 | 15.40 | 1.00 |

- `execution_id`: unique identifier of the execution.
- `executed_at`: execution date and time in ISO 8601 with a UTC offset, e.g. `2026-09-04T10:05:00-04:00`.
  The trade date is the day in that offset.
- `ticker`: stock symbol, stored in upper case.
- `side`: `BUY` for a purchase or `SELL` for a sale.
- `quantity`: number of shares bought or sold; must be positive.
- `price_usd`: actual execution price per share in USD; must be positive.
- `fee_usd`: execution fee in USD; zero or positive.

One execution per row: adding to a position is another `BUY`, a partial sale is a `SELL` of part of the shares.

## cash_flows.csv

| event_id | date | type | amount_usd |
|---|---|---|---:|
| CF-001 | 2026-09-03 | DEPOSIT | 12000.00 |
| CF-003 | 2026-10-06 | WITHDRAWAL | 500.00 |

- `event_id`: unique identifier of the cash flow.
- `date`: date of the deposit or withdrawal, written as `YYYY-MM-DD`.
- `type`: `DEPOSIT` to add cash or `WITHDRAWAL` to remove it.
- `amount_usd`: amount deposited or withdrawn in USD; must be positive for either type.

Do not record the cash from sales here; it is calculated from `transactions.csv`.

## prices.csv

| date | ticker | close_usd |
|---|---|---:|
| 2026-10-14 | ACME | 56.40 |

- `date`: trading day of the closing price, written as `YYYY-MM-DD`.
- `ticker`: stock symbol, stored in upper case.
- `close_usd`: closing price per share in USD; must be positive.

Use at most one closing price per date and ticker. These are not execution prices. Prices for tickers you do not
hold are used by the rebalancing estimate. This file is optional, but open positions need prices for valuation.

## How holdings are calculated

- The calculation starts from an empty account, so the ledger must be complete.
- Events are included through the end of the selected date. Trades with the same execution time are applied in file order.
- A purchase fee increases the cost of the position; a sale fee reduces the proceeds.
- A sale removes cost with the average cost method; realized P&L = proceeds after fee − removed cost.
- Selling more shares than held is an error.
- Valuation uses the latest closing price on or before the selected date and shows its date. Without a price for
  an open position, the value is unavailable. Weights need a positive total value.
