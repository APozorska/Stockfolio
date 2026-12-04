# Stockfolio

Stockfolio tracks your own stock portfolio over time and follows a **tracked model portfolio** that is kept as
text updates. Each part works on its own; with both, the report also compares them. 
It turns your trade history and the updates into a single offline HTML report:

- **your portfolio:** positions, cash, value, realized and unrealized P&L on any date, the history of trades,
  deposits and value, and closing prices next to your purchase prices;
- **the tracked portfolio:** the allocation week by week: categories, weights, core and new positions, options;
- **comparison:** your weight vs the tracked weight, new and closed positions on both sides, and estimated
  whole-share trades that would bring your weights closer to the latest update.

Everything runs locally from CSV and text files. No data is sent anywhere.

**[Demo report](https://apozorska.github.io/Stockfolio/demo/)**: the report built from the synthetic sample data in
[examples/demo](examples/demo), regenerated on every push to `main`.  
**[Documentation](https://apozorska.github.io/Stockfolio/)**: the guides from `docs/` as a searchable site.

> Stockfolio is a personal analysis tool, not investment advice. The rebalancing table is an estimate, not an order.

## Quick start

Requires Python 3.11 or newer.

```powershell
git clone https://github.com/APozorska/Stockfolio.git
cd Stockfolio
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

python -m stockfolio.run report --demo
```

Run all commands from the repository folder. `report --demo` runs the whole workflow on synthetic sample data from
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
│   ├── transactions.csv   # every buy and sell
│   ├── cash_flows.csv     # deposits and withdrawals
│   └── prices.csv         # closing prices (optional)
├── updates/
│   └── raw.jsonl          # written by `import-updates`
└── reports/
    └── report.html        # written by `report`
```

Point Stockfolio to it in a config file that Git ignores:

```powershell
copy stockfolio.example.toml stockfolio.toml   # then set: workspace = "C:/Users/me/Documents/StockfolioData"
```

Then:

```powershell
python -m stockfolio.run import-updates weeks.txt               # add updates copied into a text file
python -m stockfolio.run report                                 # the state for today
python -m stockfolio.run report --as-of 2026-11-20              # the state on another day
python -m stockfolio.run report --output-path ..\custom.html    # HTML outside the repository
python -m stockfolio.run report --excel                         # also write snapshots.xlsx
python -m stockfolio.run report --archive                       # also save a dated HTML copy
```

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

- [How it works](docs/how-it-works.md): interactive workflow overview and detailed diagrams.
- [Workspace](docs/workspace.md): folders, how the workspace is chosen, what is private.
- [Tracked data](docs/update-format.md): how to prepare and import model portfolio updates.
- [Personal data](docs/portfolio-csv.md): CSV columns for trades, cash flows and closing prices.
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

Tests use small synthetic datasets, including the CSV files in [tests/testdata](tests/testdata).
Shared fixtures copy those CSV files into a separate temporary workspace for each test, keeping the source data
unchanged. Temporary files are stored in `.pytest_tmp/`, which Git ignores.
GitHub Actions runs the suite on every push and pull request.

## Repository structure

The main files and their responsibilities are shown below; package `__init__.py` files are omitted.

```text
Stockfolio/
├── .github/workflows/
│   ├── tests.yml               # runs the tests on every push and pull request
│   └── pages.yml               # publishes the documentation site and the demo report to GitHub Pages
├── docs/                       # detailed documentation, also the MkDocs site sources
│   └── images/                 # diagrams, drawn when the site is built (ignored by Git)
├── examples/demo/              # synthetic sample data used by `report --demo`, the tests and GitHub Pages
│   ├── updates.txt             # six weekly updates with DATE: lines
│   └── portfolio/              # transactions.csv, cash_flows.csv, prices.csv
├── scripts/
│   └── draw_diagrams.py        # draws the diagrams of the documentation site
├── stockfolio/                 
│   ├── run.py                  # CLI entry point: parse arguments, dispatch and report errors
│   ├── cli/                    # command argument definitions and orchestration
│   │   ├── import_updates.py   # coordinate update validation, import and user messages
│   │   └── report.py           # coordinate private/demo inputs, HTML, Excel and archiving
│   ├── workspace.py            # workspace configuration and input/output file paths
│   ├── updates/                # tracked update parsing and persistence
│   │   ├── records.py          # raw update and tracked snapshot data models
│   │   ├── importer.py         # split DATE:-delimited text into raw updates
│   │   ├── parser.py           # parse weights, categories and option text into snapshots
│   │   └── store.py            # persist raw updates in JSONL and skip duplicates
│   ├── portfolio/              # personal portfolio accounting and valuation
│   │   ├── records.py          # trade, cash flow and portfolio state data models
│   │   ├── csv_store.py        # reads and validates transactions.csv and cash_flows.csv
│   │   ├── ledger.py           # reconstruct holdings, cash and realized P&L on a date
│   │   └── valuation.py        # market value, weights and unrealized P&L
│   ├── prices/                 # closing price storage and lookup
│   │   ├── csv_store.py        # reads and validates prices.csv
│   │   └── price_book.py       # closing prices by ticker and day
│   ├── analysis/               # allocation comparison and rebalancing estimates
│   │   ├── allocation.py       # your weights vs a tracked update
│   │   └── rebalance.py        # estimated whole-share trades
│   ├── report/                 # report data assembly, rendering and exports
│   │   ├── builder.py          # collects all report data from the workspace
│   │   ├── renderer.py         # writes the self-contained HTML file
│   │   ├── excel.py            # export tracked snapshots to an Excel workbook
│   │   ├── archive.py          # save timestamped copies of an HTML report
│   │   └── assets/             # template.html, report.css, report.js
│   └── utils/                  # shared file and path helpers
│       ├── csvfile.py          # strict CSV reading shared by portfolio and prices
│       └── paths.py            # locate the repository root
├── tests/                      # unit and CLI integration tests
│   ├── conftest.py             # shared fixtures that copy test data into a temporary folder
│   └── testdata/               # small synthetic input files, see Tests above
├── pytest.ini                  # test settings
├── mkdocs.yml                  # documentation site for GitHub Pages
├── requirements.txt            # runtime and test dependencies
├── requirements-docs.txt       # documentation build dependencies
├── stockfolio.example.toml     # copy to stockfolio.toml and set your workspace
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

1. **[Import updates](https://apozorska.github.io/Stockfolio/how-it-works/#flow-1-import)**:
   read dated text updates and save new ones to the workspace.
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

`import-updates FILE` runs step 1  
`report` runs the available parts of steps 2–7, using tracked updates, your portfolio or both.  
`report --demo` uses synthetic inputs instead, without accessing your private workspace.


## License

[MIT](LICENSE)
