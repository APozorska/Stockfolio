# Workspace

A workspace is a folder with your private inputs and the generated reports. It must be outside the repository
to help keep personal data out of Git.

![Workspace](images/workspace-light.svg#only-light)
![Workspace](images/workspace-dark.svg#only-dark)

```text
<workspace>/
├── portfolio/
│   ├── transactions.csv
│   ├── cash_flows.csv
│   └── prices.csv          optional
├── updates/
│   └── raw.jsonl
└── reports/
    ├── report.html
    ├── snapshots.xlsx      with --excel
    └── history/            with --archive
```

## Choosing the workspace

Copy `stockfolio.example.toml` to `stockfolio.toml` in the repository folder and set the path:

```toml
workspace = "C:/Users/me/Documents/StockfolioData"
```

Git ignores `stockfolio.toml`. A relative path is resolved from the repository folder, e.g.
`"../StockfolioData"`. Without the file, `import-updates` and `report` without `--demo` stop with an error instead of
writing anywhere else. They also stop when the workspace is the repository folder or lies inside it.

`report --demo` is the exception: it does not read the config file or your private workspace. It uses a temporary
copy of the synthetic inputs and saves its outputs under `examples/demo/reports/` by default.
See [Demo mode](report.md#demo-mode) for the available report options.

One workspace holds one stream of tracked updates and one USD account. To switch to other data, change the path.

## What the report needs

- **Tracked portfolio:** `updates/raw.jsonl` provides the allocation history of the model portfolio you follow.
- **Your portfolio:** `portfolio/transactions.csv` and `portfolio/cash_flows.csv` provide your trades and cash flows.
  Together, they let the report rebuild your portfolio on the selected date.
- **Both:** the report also compares the two portfolios and estimates share adjustments towards the tracked weights.

`prices.csv` is needed to value open positions. Without a price for an open position, the value and weights on
that date are unavailable and the rest of the report still works.

## Updates from other sources

Any tool may write updates to `updates/raw.jsonl`, one JSON object per line:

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
