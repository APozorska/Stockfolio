# Stockfolio

Stockfolio tracks your own stock portfolio over time and follows a **tracked model portfolio** that is published as
weekly text updates. Each part works on its own; with both, the report also compares them. It turns your trade history
and the updates into a single offline HTML report.

<div class="home-demo" markdown="1">

[Demo report &rarr;](https://apozorska.github.io/Stockfolio/demo/){ .home-demo__link }

Explore a report built from synthetic sample data.
{ .home-demo__description }

</div>

## What the report shows

- **your portfolio:** positions, cash, value, realized and unrealized P&L on any date, the history of trades,
  deposits and value, and closing prices next to your purchase prices;
- **the tracked portfolio:** the allocation week by week: categories, weights, core and new positions, options;
- **comparison:** your weight vs the tracked weight, new and closed positions on both sides, and estimated
  whole-share trades that would bring your weights closer to the latest update.

Reports and calculations run locally from broker Excel, SQLite, price CSV and text files. The optional
`import-prices` command sends ticker symbols and a date range to Twelve Data; it does not send trades or account
values. See [Twelve Data price import](personal-data.md#twelve-data-price-import) for details.

!!! note
    Stockfolio is a personal analysis tool, not investment advice. The rebalancing table is an estimate, not an order.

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

Open `examples/demo/reports/report.html` in a browser. Demo mode uses synthetic inputs without reading
`stockfolio.toml` or your private workspace. Its default date is 2026-10-14; use `--as-of YYYY-MM-DD` to change it.
The same report command supports `--output-path PATH`, `--excel` and `--archive` in either mode.
See [Report](report.md) for examples and output locations.

## Documentation

- [Workspace](workspace.md): folders, how the workspace is chosen, what is private.
- [Tracked data](tracked-data.md): how to prepare and import model portfolio updates.
- [Personal data](personal-data.md): broker Excel import and closing prices.
- [Workflow](how-it-works.md): a step-by-step workflow with diagrams.
- [Database](database.md): SQLite schema, relationships and storage rules.
- [Report](report.md): sections, comparison, rebalancing estimate and warnings.
