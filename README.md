# Stockfolio

Stockfolio tracks your own stock portfolio over time and follows a **tracked model portfolio** that is kept as
text updates. Each part works on its own; with both, the report also compares them. 
It turns your trade history and the updates into a single offline HTML report:

- **your portfolio:** positions, cash, value, realized and unrealized P&L on any date, the history of trades,
  deposits and value, and closing prices next to your purchase prices;
- **the tracked portfolio:** the allocation week by week: categories, weights, core and new positions, options;
- **comparison:** your weight vs the tracked weight, new and closed positions on both sides, and estimated
  whole-share trades that would bring your weights closer to the latest update.

Reports and calculations run locally from CSV, Excel and text files or a local SQLite database. By default, no data is
sent anywhere. The optional `import-prices` command contacts Twelve Data with ticker symbols and a date range to retrieve
daily closing prices. It does not send trades or account values, but the ticker list may reveal securities held or
considered.

**[Demo report](https://apozorska.github.io/Stockfolio/demo/)**: the report built from the synthetic sample data in
[examples/demo](examples/demo), regenerated on every push to `main`.  
**[Documentation](https://apozorska.github.io/Stockfolio/)**: the guides from `docs/` as a searchable site.

> Stockfolio is a personal analysis tool, not investment advice. The rebalancing table is an estimate, not an order.

## Quick start

Requires Python 3.11 or newer. Install `requirements.txt` before running commands; pandas and openpyxl are required
at startup.

```powershell
git clone https://github.com/APozorska/Stockfolio.git
cd Stockfolio
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

python -m stockfolio.run report --demo
```

Run all commands from the repository folder. `report --demo` runs the report workflow on synthetic sample data from
[examples/demo](examples/demo), so you can see how Stockfolio works without using any real or private data. The report
is saved as `examples\demo\reports\report.html` (ignored by Git); open it in a browser. Demo mode never reads
`stockfolio.toml` or accesses your own workspace.

The demo uses 2026-10-14 by default to keep its results reproducible; `--as-of YYYY-MM-DD` selects another date.
The usual report options work in demo mode too:

```powershell
python -m stockfolio.run report --demo --output-path demo.html  # choose the HTML destination
python -m stockfolio.run report --demo --excel                  # also write examples\demo\reports\snapshots.xlsx
python -m stockfolio.run report --demo --archive                # also save a dated copy beside the default HTML
```

`--excel` and `--archive` may also be combined. See [Report](docs/report.md) for output locations and all options.

## Your own data

Keep your data in a **workspace** folder outside the repository:

```text
StockfolioData/
├── portfolio/
│   ├── portfolio.sqlite3  # broker trades and cash movements
│   └── prices.csv         # closing prices (optional)
├── imports/
│   ├── broker/
│   │   └── statement.xlsx # example broker export
│   └── updates/
│       └── weeks.txt      # text updates copied from another source
├── updates/
│   └── raw.jsonl          # written by `import-updates`
├── import_status.json     # last completed import times
└── reports/
    ├── report.html        # written by `report`
    ├── snapshots.xlsx     # written with --excel
    └── history/           # written with --archive
```

Point Stockfolio to it in a config file that Git ignores:

```powershell
copy stockfolio.example.toml stockfolio.toml   # then set: workspace = "C:/Users/me/Documents/StockfolioData"
```

Then:

```powershell
python -m stockfolio.run import-updates                                    # import the only TXT in imports/updates/
python -m stockfolio.run import-updates "D:\Exports\weeks.txt"             # import an alternate text file
python -m stockfolio.run import-broker --dry-run                            # preview the only XLSX in imports/broker/
python -m stockfolio.run import-broker                                      # import after reviewing the preview
python -m stockfolio.run import-broker "D:\Exports\other.xlsx" --dry-run    # preview an alternate export
python -m stockfolio.run import-prices                                      # fetch Twelve Data daily closes (requires .conf)
python -m stockfolio.run import-prices --from-date 2025-01-01 --to-date 2025-06-30  # import a specific date range
python -m stockfolio.run report                                             # the state for today
python -m stockfolio.run report --as-of 2026-11-20                          # the state on another day
python -m stockfolio.run report --output-path ..\custom.html                # HTML outside the repository
python -m stockfolio.run report --excel                                     # also write snapshots.xlsx
python -m stockfolio.run report --archive                                   # also save a dated HTML copy
```

Preview the broker export before importing it. Read the [broker import guide](docs/personal-data.md#broker-excel-import)
for supported layouts, first-import requirements and limitations before saving data. Without an explicit path,
the folder `<workspace>/imports/broker/` must contain exactly one XLSX file. An explicit path overrides this selection.

Before running `import-prices`, copy `.conf.example` to `.conf` in the repository root and add your Twelve Data API
key. The local `.conf` file is ignored by Git. See the
[Twelve Data price import guide](docs/personal-data.md#twelve-data-price-import) for setup and data-sharing details.

### Optional broker import notebook

The notebook walkthrough uses synthetic demo data by default. From the repository root, with the project environment
active, install its dependencies and register that environment as a Jupyter kernel:

```powershell
python -m pip install -r requirements-notebooks.txt
python -m ipykernel install --user --name stockfolio --display-name "Python (Stockfolio)"
python -m jupyter lab
```

Open `notebooks/broker_import.ipynb` in JupyterLab and select the `Python (Stockfolio)` kernel. The separate
notebook requirements include the main dependencies; JupyterLab and `ipykernel` are not added to
`requirements.txt`. See [Personal data](docs/personal-data.md#broker-excel-import) for notebook privacy precautions.

### Output files

`<workspace>` is the data folder set in `stockfolio.toml`. Default output locations:

- **HTML report:**
  - your data: `<workspace>/reports/report.html`;
  - demo mode: `examples/demo/reports/report.html`.
- **Excel (`--excel`):**
  - your data: `<workspace>/reports/snapshots.xlsx`;
  - demo mode: `examples/demo/reports/snapshots.xlsx`.
- **Archive (`--archive`):**
  - your data: `<workspace>/reports/history/report_YYYY-MM-DD_HHMM.html`;
  - demo mode: `examples/demo/reports/history/report_YYYY-MM-DD_HHMM.html`.

`--output-path` changes the HTML destination. With `--archive`, dated copies go into a `history/` folder beside that
HTML file, using its filename and the time of generation. Excel always uses the fixed location above; there is no
separate Excel output-path option.
Excel includes all parsed tracked snapshots; `--as-of` limits only the HTML timeline.

The report shows whatever is available: updates only, your portfolio only, or both with the comparison.
**A report with your portfolio contains private amounts and trades; do not share it.**
Keep custom HTML destinations outside the repository too.

## Documentation

- [Workspace](docs/workspace.md): folders, how the workspace is chosen, what is private.
- [Tracked data](docs/tracked-data.md): how to prepare and import model portfolio updates.
- [Personal data](docs/personal-data.md): broker Excel import and closing prices.
- [Workflow](docs/how-it-works.md): interactive workflow overview and detailed diagrams.
- [Database](docs/database.md): SQLite schema, relationships and storage rules.
- [Report](docs/report.md): sections, comparison, rebalancing estimate and warnings.
- [Contribution standards](.github/STANDARDS.md): branch names, commit messages and Python docstring conventions for contributors and AI agents.
- [AI-assisted development](docs/ai-workflow.md): Copilot setup, agent roles, skills and example prompts.

## Tests

The test suite covers:

- **Input handling:** update parsing, duplicate imports and CSV validation.
- **Calculations:** holdings, cash, realized and unrealized P&L, valuation, allocation comparison and rebalancing estimates.
- **Report workflow:** CLI commands, HTML generation, Excel export, archiving and isolated demo runs.

Run the suite from the repository folder:

```powershell
python -m pytest
```

Tests use small synthetic datasets, including the closing prices in [tests/testdata](tests/testdata).
Shared fixtures create a SQLite portfolio and copy prices into a separate temporary workspace for each test.
Temporary files are stored in `.pytest_tmp/`, which Git ignores.
GitHub Actions runs the suite on every push and pull request.

## Repository structure

The main files and their responsibilities are shown below; package `__init__.py` files are omitted.

```text
Stockfolio/
├── .github/workflows/
│   ├── tests.yml                   # runs the tests on every push and pull request
│   └── pages.yml                   # publishes the documentation site and the demo report to GitHub Pages
├── docs/                           # detailed documentation, also the MkDocs site sources
│   └── images/                     # diagrams, drawn when the site is built (ignored by Git)
├── examples/demo/                  # synthetic sample data used by `report --demo`, the tests and GitHub Pages
│   ├── updates.txt                 # six weekly updates with DATE: lines
│   └── portfolio/                  # synthetic broker demo_export.xlsx and prices.csv
├── notebooks/
│   └── broker_import.ipynb         # optional Jupyter walkthrough of the broker import on synthetic data
├── scripts/
│   └── draw_diagrams.py            # draws the diagrams of the documentation site
├── stockfolio/                 
│   ├── run.py                      # CLI entry point: parse arguments, dispatch and report errors
│   ├── cli/                        # command argument definitions and orchestration
│   │   ├── import_broker.py        # coordinate broker validation and SQLite import
│   │   ├── import_prices.py        # coordinate Twelve Data price import into the workspace
│   │   ├── import_updates.py       # coordinate update validation, import and user messages
│   │   └── report.py               # coordinate private/demo inputs, HTML, Excel and archiving
│   ├── workspace.py                # workspace configuration and input/output file paths
│   ├── updates/                    # tracked update parsing and persistence
│   │   ├── records.py              # raw update and tracked snapshot data models
│   │   ├── importer.py             # split DATE:-delimited text into raw updates
│   │   ├── parser.py               # parse weights, categories and option text into snapshots
│   │   └── store.py                # persist raw updates in JSONL and skip duplicates
│   ├── portfolio/                  # personal portfolio accounting and valuation
│   │   ├── records.py              # trade, cash flow and portfolio state data models
│   │   ├── import_payload.py       # shared normalized data passed from source pipelines
│   │   ├── broker/                 # broker Excel import helpers
│   │   │   ├── pipeline.py         # broker XLSX import entrypoint and orchestration
│   │   │   ├── workbook.py         # load XLSX sheets into DataFrames
│   │   │   ├── preprocessing.py    # extract metadata and normalize worksheet data
│   │   │   ├── normalization.py    # value normalization helpers for broker fields
│   │   │   ├── validation.py       # broker business validation
│   │   │   └── mapping.py          # map validated data to portfolio records
│   │   ├── sqlite_store.py         # persist and merge portfolio events
│   │   ├── schema.sql              # SQLite tables, constraints and indexes
│   │   ├── ledger.py               # reconstruct holdings, cash and realized P&L on a date
│   │   └── valuation.py            # market value, weights and unrealized P&L
│   ├── prices/                     # closing price import, storage and lookup
│   │   ├── csv_store.py            # reads, validates and merges prices.csv
│   │   ├── provider.py             # fetches daily candles from Twelve Data
│   │   └── price_book.py           # closing prices by ticker and day
│   ├── analysis/                   # allocation comparison and rebalancing estimates
│   │   ├── allocation.py           # your weights vs a tracked update
│   │   └── rebalance.py            # estimated whole-share trades
│   ├── report/                     # report data assembly, rendering and exports
│   │   ├── builder.py              # collects all report data from the workspace
│   │   ├── renderer.py             # writes the self-contained HTML file
│   │   ├── excel.py                # export tracked snapshots to an Excel workbook
│   │   ├── archive.py              # save timestamped copies of an HTML report
│   │   └── assets/                 # template.html, report.css, report.js
│   └── utils/                      # shared file and path helpers
│       ├── csvfile.py              # strict CSV reading for closing prices
│       └── paths.py                # locate the repository root
├── tests/                          # unit and CLI integration tests
│   ├── conftest.py                 # shared fixtures that copy test data into a temporary folder
│   └── testdata/                   # small synthetic input files, see Tests above
├── pytest.ini                      # test settings
├── mkdocs.yml                      # documentation site for GitHub Pages
├── requirements.txt                # runtime and test dependencies
├── requirements-notebooks.txt      # optional broker import notebook dependencies
├── requirements-docs.txt           # documentation build dependencies
├── stockfolio.example.toml         # copy to stockfolio.toml and set your workspace
├── LICENSE
└── README.md
```

Created locally and ignored by Git:

- private workspace configuration: `stockfolio.toml`;
- local Python environment, test files and caches: `.venv/`, `__pycache__/`, `.pytest_tmp/` and `.pytest_cache/`;
- generated documentation site and diagrams: `site/` and `docs/images/`;
- generated demo reports and exports: `examples/demo/reports/`;
- temporary demo inputs, removed after each run including failures: `examples/demo/.work-*/`.

## Workflow overview

![Overview](https://apozorska.github.io/Stockfolio/images/overview-light.svg#gh-light-mode-only)
![Overview](https://apozorska.github.io/Stockfolio/images/overview-dark.svg#gh-dark-mode-only)

1. **Imports**:
   [updates](https://apozorska.github.io/Stockfolio/how-it-works/#flow-1-import) (flow 1a) save dated text updates;
   [broker](https://apozorska.github.io/Stockfolio/how-it-works/#flow-broker-import) (flow 1b) saves portfolio operations.
2. **[Tracked portfolio](https://apozorska.github.io/Stockfolio/how-it-works/#flow-2-tracked)**:
   parse the saved updates into dated portfolio snapshots.
3. **[Personal portfolio](https://apozorska.github.io/Stockfolio/how-it-works/#flow-3-personal)**:
   rebuild holdings, cash and realized P&L from transactions and cash flows.
4. **[Market prices](https://apozorska.github.io/Stockfolio/how-it-works/#flow-4-prices)**:
   load closing prices for valuation and estimated trades.
5. **[Valuation](https://apozorska.github.io/Stockfolio/how-it-works/#flow-5-valuation)**:
   calculate portfolio value, weights, unrealized P&L and value history.
6. **[Comparison](https://apozorska.github.io/Stockfolio/how-it-works/#flow-6-comparison)**:
   compare allocations and estimate whole-share adjustments.
7. **[Report](https://apozorska.github.io/Stockfolio/how-it-works/#flow-7-report)**:
   write the offline HTML report, with optional Excel export and archiving.

- `import-updates FILE` runs flow 1a.
- `import-broker [FILE]` runs flow 1b and imports a supported broker export into SQLite; without `FILE`, it uses
  the only XLSX file in `<workspace>/imports/broker/`.
- `import-prices` optionally sends ticker symbols and a date range to Twelve Data and merges daily closes into
  `<workspace>/portfolio/prices.csv`; reports themselves remain offline.
- `report` runs the available parts of steps 2–7, using tracked updates, your portfolio or both.
- `report --demo` uses synthetic inputs instead, without accessing your private workspace.

The demo creates its SQLite portfolio from synthetic fixtures; it does not demonstrate broker Excel import.


## License

[MIT](LICENSE)
