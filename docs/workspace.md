# Workspace

A workspace is a folder with your private inputs and the generated reports. It must be outside the repository
to help keep personal data out of Git.

![Workspace](images/workspace-light.svg#only-light)
![Workspace](images/workspace-dark.svg#only-dark)

```text
<workspace>/
├── imports/
│   ├── broker/
│   │   └── statement.xlsx                  example broker export
│   └── updates/
│       └── weeks.txt                       text updates copied from another source
├── portfolio/
│   ├── portfolio.sqlite3                   optional SQLite portfolio
│   └── prices.csv                          optional; merged by import-prices
├── updates/
│   └── raw.jsonl
├── import_status.json                     last completed import times
└── reports/
    ├── report.html
    ├── snapshots.xlsx                      with --excel
    └── history/
        └── report_YYYY-MM-DD_HHMM.html     with --archive
```

## Choosing the workspace

Copy `stockfolio.example.toml` to `stockfolio.toml` in the repository folder and set the path:

```toml
workspace = "C:/Users/me/Documents/StockfolioData"
```

Git ignores `stockfolio.toml`. A relative path is resolved from the repository folder, e.g.
`"../StockfolioData"`. Without the file, `import-updates`, `import-broker`, `import-prices` and `report`
without `--demo` stop with an error instead of writing anywhere else. They also stop when the workspace is the
repository folder or lies inside it.

The optional `import-prices` command also reads a Twelve Data API key from `.conf` in the repository folder.
Git ignores this file; it is separate from the workspace. The command sends ticker symbols and date ranges to
Twelve Data. See [Twelve Data price import](personal-data.md#twelve-data-price-import) for setup and privacy details.

`report --demo` is the exception: it does not read the config file or your private workspace. It uses a temporary
copy of the synthetic inputs and saves its outputs under `examples/demo/reports/` by default.
See [Demo mode](report.md#demo-mode) for the available report options.

One workspace holds one stream of tracked updates and one USD account. To switch to other data, change the path.

## What the report needs

- **Tracked portfolio:** `updates/raw.jsonl` provides the allocation history of the model portfolio you follow.
- **Your portfolio:** `portfolio/portfolio.sqlite3` contains trades and cash events from the broker import.
  The report uses it to rebuild the portfolio on the selected date. `prices.csv` remains a separate input.
- **Both:** the report also compares the two portfolios and estimates share adjustments towards the tracked weights.

`prices.csv` is needed to value open positions. Without a price for an open position, the value and weights on
that date are unavailable and the rest of the report still works.
`import_status.json` is stored in the workspace root, not in `portfolio/`. It records the last completed import time
for each source; it does not guarantee every symbol is up to date.

## Updates from other sources

The `import-updates` command reads tracked-update text from `<workspace>/imports/updates/` when no file path is
given. Put one `.txt` file directly in that folder, or pass an explicit path to select another file.

Any tool may write stored updates to `updates/raw.jsonl`, one JSON object per line:

```json
{"id": "unique-id", "timestamp": "2026-11-20T15:00:00+00:00", "content": "95:5 EQUITY:OPTIONS RATIO\n..."}
```

`id`, `timestamp` and `content` are required; `content` must be text and `timestamp` must be an ISO 8601 timestamp
with a UTC offset. Other fields are kept unchanged. The date in that offset is the update date.
`import-updates` skips updates that are already stored, even when they come from another source with different line
endings, bold markers or chat mentions.

## Private files

Everything in a workspace is private: trades, cash flows, updates and reports. The report with your portfolio is
marked as personal and uses a warmer dark theme, so it is easy to recognize.
If you use `--output-path`, keep that destination outside the repository as well.
The SQLite database is private too; SQLite does not automatically encrypt it. Use an appropriate backup method,
such as SQLite's backup API, rather than copying a database that may be in use.

The [broker import](personal-data.md#broker-excel-import) can create or incrementally update the SQLite portfolio.
Without an explicit file path, `import-broker` requires exactly one XLSX file directly in `imports/broker/`.
Pass a file path to select another export or choose one when several are present.
Excel exports, database files, temporary preview copies and backups all contain private data.
