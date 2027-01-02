# Workflow

Follow the steps from input files to the finished report. Diagrams read from left to right; click one to open it
full screen. Use **Legend** below each diagram to see what the shapes mean.
Method-call arrows match their label color; data-flow arrows are gray.

## Workflow at a glance

Select a step to see its diagram and explanation.

<div class="workflow-grid">
  <a class="workflow-card" href="#flow-1-import">
    <span class="workflow-card__step">Flow 1a</span>
    <strong class="workflow-card__title">Import updates</strong>
    <span class="workflow-card__description">Save new dated text updates.</span>
  </a>
  <a class="workflow-card" href="#flow-broker-import">
    <span class="workflow-card__step">Flow 1b</span>
    <strong class="workflow-card__title">Import broker</strong>
    <span class="workflow-card__description">Validate Excel and merge into SQLite.</span>
  </a>
  <a class="workflow-card" href="#flow-2-tracked">
    <span class="workflow-card__step">Flow 2</span>
    <strong class="workflow-card__title">Tracked portfolio</strong>
    <span class="workflow-card__description">Read categories, weights and options.</span>
  </a>
  <a class="workflow-card" href="#flow-3-personal">
    <span class="workflow-card__step">Flow 3</span>
    <strong class="workflow-card__title">Personal portfolio</strong>
    <span class="workflow-card__description">Rebuild holdings, cash and P&amp;L.</span>
  </a>
  <a class="workflow-card" href="#flow-4-prices">
    <span class="workflow-card__step">Flow 4</span>
    <strong class="workflow-card__title">Market prices</strong>
    <span class="workflow-card__description">Load closing prices by ticker.</span>
  </a>
  <a class="workflow-card" href="#flow-5-valuation">
    <span class="workflow-card__step">Flow 5</span>
    <strong class="workflow-card__title">Valuation</strong>
    <span class="workflow-card__description">Calculate portfolio value and weights.</span>
  </a>
  <a class="workflow-card" href="#flow-6-comparison">
    <span class="workflow-card__step">Flow 6</span>
    <strong class="workflow-card__title">Comparison</strong>
    <span class="workflow-card__description">Compare weights and estimate trades.</span>
  </a>
  <a class="workflow-card" href="#flow-7-report">
    <span class="workflow-card__step">Flow 7</span>
    <strong class="workflow-card__title">Report</strong>
    <span class="workflow-card__description">Write HTML and optional exports.</span>
  </a>
</div>

## Overview

![Overview](images/overview-light.svg#only-light)
![Overview](images/overview-dark.svg#only-dark)

<details class="diagram-legend" markdown="1">
<summary>Legend</summary>

![Legend](images/legend-light.svg#only-light)
![Legend](images/legend-dark.svg#only-dark)

</details>

The overview groups the workflow into loading, valuation, comparison and report generation.
Steps in the same column are independent, but Stockfolio runs them one after another.

- `import-updates FILE` saves new tracked updates (flow 1a).
- `import-broker [FILE]` validates the broker export and saves portfolio operations to SQLite (flow 1b). Without
  `FILE`, it reads the only XLSX file in `<workspace>/imports/broker/`.
- `import-prices` optionally fetches daily closing prices from Twelve Data and merges them into `prices.csv`.
- `report` reads the saved inputs and builds the report (steps 2–7).
- `report --demo` uses synthetic inputs instead of your private workspace.

You can use tracked updates, your portfolio, or both. The comparison needs both.
Demo mode uses a temporary copy of the inputs, removes it after the run and keeps the report in
`examples/demo/reports/`. Its default date is 2026-10-14. See [Demo mode](report.md#demo-mode) for options.

See [Workspace](workspace.md) for the folder layout and configuration.

## 1a. Import updates { #flow-1-import }

![Import updates](images/flow-1-import-light.svg#only-light)
![Import updates](images/flow-1-import-dark.svg#only-dark)

<details class="diagram-legend" markdown="1">
<summary>Legend</summary>

![Legend](images/legend-light.svg#only-light)
![Legend](images/legend-dark.svg#only-dark)

</details>

`python -m stockfolio.run import-updates FILE` runs this flow.

1. Read the text file, splitting it at `DATE:` lines and removing text before each portfolio header.
2. Check the update content and list unrecognized lines in the terminal.
3. Save new updates to `updates/raw.jsonl`. Reimporting the same updates adds no duplicates.

See [Tracked data](tracked-data.md) for the input format.

## 1b. Import broker { #flow-broker-import }

![Import broker](images/flow-broker-import-light.svg#only-light)
![Import broker](images/flow-broker-import-dark.svg#only-dark)

<details class="diagram-legend" markdown="1">
<summary>Legend</summary>

![Legend](images/legend-light.svg#only-light)
![Legend](images/legend-dark.svg#only-dark)

</details>

`python -m stockfolio.run import-broker [FILE]` runs this flow with the requirements described in
[Personal data](personal-data.md#broker-excel-import).

1. The XLSX adapter reads the broker's three sheets, extracts metadata and cleans their rows.
2. It validates the provider-specific data and maps it to a normalized import batch: an account ID, typed
   `Trade` and `CashMovement` records, and the broker's position snapshot.
3. The shared importer checks account provenance, overlapping operation IDs and trade ordering.
4. It replays stored and incoming history, reconciles the snapshot before inserting, then commits atomically.
   With `--dry-run`, it validates using a temporary database.

See [Database](database.md) for the schema, relationships and storage rules.

## 2. Tracked portfolio { #flow-2-tracked }

![Tracked portfolio](images/flow-2-tracked-light.svg#only-light)
![Tracked portfolio](images/flow-2-tracked-dark.svg#only-dark)

<details class="diagram-legend" markdown="1">
<summary>Legend</summary>

![Legend](images/legend-light.svg#only-light)
![Legend](images/legend-dark.svg#only-dark)

</details>

1. Read the saved update texts.
2. Extract each update's categories, tickers, weights, cash and option descriptions.
3. Build dated snapshots for the report's tables and allocation history.

The original text is kept, so parser improvements also apply to updates imported earlier.
Parsing warnings are shown in the report.

## 3. Personal portfolio { #flow-3-personal }

![Personal portfolio](images/flow-3-personal-light.svg#only-light)
![Personal portfolio](images/flow-3-personal-dark.svg#only-dark)

<details class="diagram-legend" markdown="1">
<summary>Legend</summary>

![Legend](images/legend-light.svg#only-light)
![Legend](images/legend-dark.svg#only-dark)

</details>

1. Read the transactions and cash events already imported into SQLite.
2. Select records through the selected day; replay trades in execution order and calculate cash from trades and movements.
3. Calculate shares held, their FIFO lot cost, cash and realized P&L. Sales consume the oldest remaining purchase
   lots first.

The same history can rebuild your portfolio on any date. See [Personal data](personal-data.md) for the import.

## 4. Market prices { #flow-4-prices }

![Market prices](images/flow-4-prices-light.svg#only-light)
![Market prices](images/flow-4-prices-dark.svg#only-dark)

<details class="diagram-legend" markdown="1">
<summary>Legend</summary>

![Legend](images/legend-light.svg#only-light)
![Legend](images/legend-dark.svg#only-dark)

</details>

1. Optionally run `import-prices` to request closes from Twelve Data and merge them into `prices.csv`.
   Tickers come from portfolio trades and saved tracked updates.
2. Read closing prices from `prices.csv`, if available, when building a report.
3. For each ticker and valuation day, use the latest close on or before that day.

Prices are also used to estimate trades in tickers you do not hold yet.
To populate the file from Twelve Data, see the [price import guide](personal-data.md#twelve-data-price-import).
The import contacts the provider; report generation reads the saved file offline.

## 5. Valuation { #flow-5-valuation }

![Valuation](images/flow-5-valuation-light.svg#only-light)
![Valuation](images/flow-5-valuation-dark.svg#only-dark)

<details class="diagram-legend" markdown="1">
<summary>Legend</summary>

![Legend](images/legend-light.svg#only-light)
![Legend](images/legend-dark.svg#only-dark)

</details>

Valuation combines your holdings with closing prices:

- **On a selected date:** calculate stock value, total value including cash, weights and unrealized P&L.
- **Over time:** repeat for dates with a trade, cash movement, price or update, plus the selected end date, to build the
  value history chart.

Without a price for an open position, the report shows a warning instead of a valuation or weights.
That date leaves a gap in the value chart.

## 6. Comparison { #flow-6-comparison }

![Comparison](images/flow-6-comparison-light.svg#only-light)
![Comparison](images/flow-6-comparison-dark.svg#only-dark)

<details class="diagram-legend" markdown="1">
<summary>Legend</summary>

![Legend](images/legend-light.svg#only-light)
![Legend](images/legend-dark.svg#only-dark)

</details>

1. Compare your weights with the latest tracked update on or before that date, showing differences.
2. Estimate target shares: tracked weight × your portfolio value ÷ closing price, rounded to whole shares.
3. Show buy, sell or hold estimates. A position missing from the update has a zero target; the estimate sells whole
   shares and leaves any fractional shares.

An update more than 7 days old is flagged. Without a closing price, the share estimate is not calculated.
Fees, available cash and trading limits are ignored.

## 7. Report { #flow-7-report }

![Report](images/flow-7-report-light.svg#only-light)
![Report](images/flow-7-report-dark.svg#only-dark)

<details class="diagram-legend" markdown="1">
<summary>Legend</summary>

![Legend](images/legend-light.svg#only-light)
![Legend](images/legend-dark.svg#only-dark)

</details>

1. Collect the results for every update through `--as-of`. With your portfolio, also add the selected end date if
   it is not already an update date.
2. Write one HTML file with its data, styles and scripts included, so it works offline.
3. With `--excel`, also save the tracked snapshots in `snapshots.xlsx`, in the workspace's `reports/` folder
   or `examples/demo/reports/` in demo mode.
4. With `--archive`, save a dated copy in `history/` alongside the HTML output.

See [Report](report.md) for sections, options and warnings.

Diagrams are generated when the site is built. For a local preview, run `python scripts/draw_diagrams.py` before
`mkdocs serve`.
