"""
Draw the "How it works" diagrams as SVG files in docs/images/, one light and one dark version of each.

Positions are set by hand, so boxes line up in columns and arrows only run horizontally or vertically.
Run from the repository folder after changing a diagram:

    python scripts/draw_diagrams.py
"""

from dataclasses import dataclass
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "docs" / "images"
WIDTH = 1300
RIGHT = WIDTH - 20  # every diagram ends at the same right edge
# the natural size of the files: pages scale the diagrams down to fit, but a zoomed lightbox shows them this large
ZOOM = 1.6
FONT = "ui-monospace, SFMono-Regular, Menlo, Consolas, 'DejaVu Sans Mono', monospace"

THEMES = {
    "light": {
        "text": "#1f2328", "muted": "#57606a", "arrow": "#6e7781", "label_bg": "#ffffff",
        "group_fill": "#f3f4f6", "group_stroke": "#d0d7de", "loop": "#8c959f",
        "schema_fill": "#f4ede3", "schema_stroke": "#b9a58f",
        "source": "#f57c00", "mine": "#8e24aa", "file": "#78909c", "step": "#1e88e5", "data": "#43a047", "warn": "#d32f2f",
    },
    "dark": {  # the brown dark theme of the report, so the site and the report look alike
        "background": "#1b1612",
        "text": "#f2ebe4", "muted": "#bcb0a6", "arrow": "#a89c92", "label_bg": "#1b1612",
        "group_fill": "#2a231e", "group_stroke": "#403a35", "loop": "#8a7f76",
        "schema_fill": "#2a231e", "schema_stroke": "#78614f",
        "source": "#f0a35e", "mine": "#d98ca0", "file": "#a8a29e", "step": "#9fb8d6", "data": "#a7d6a5", "warn": "#ef9a9a",
    },
}


@dataclass
class Box:
    x: float
    y: float
    w: float
    h: float

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h


def esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


FILES = ("source", "mine", "file")
ROW = 17  # arrows between class boxes run at the middle of the class name, this far below the top


def class_width(name: str, attrs=(), methods=()) -> float:
    return max(len(name) * 11 + 26, *(len(line) * 9.7 + 20 for line in (*attrs, *methods)), 120)


def class_height(attrs=(), methods=()) -> float:
    return 34 + sum(20 * len(section) + 10 for section in (attrs, methods) if section)


def node_height(kind: str, lines: int) -> float:
    return 16 + 22 + 20 * (lines - 1) + (16 if kind in FILES else 0)


def file_width(lines: list[str]) -> float:
    return max(len(line) for line in lines) * 11 + 18


class Diagram:
    """Collects shapes; `render` turns them into one SVG per theme."""

    def __init__(self, height: float, name_cls="t", *, width: float = WIDTH):
        self.height = height
        self.width = width
        self.name_cls = name_cls  # the overview has more boxes side by side, so its names are smaller
        self.parts: list[str] = []

    def text(self, x, y, line, cls="t", anchor="middle"):
        self.parts.append(f'<text class="{cls}" x="{x}" y="{y}" text-anchor="{anchor}">{esc(line)}</text>')

    def lines(self, box: Box, lines: list[str], rest_cls="d"):
        """Center the lines in the box; lines after the first are a smaller, muted description."""
        heights = [22 if i == 0 else 20 for i in range(len(lines))]
        y = box.cy - sum(heights) / 2 + 16
        for i, line in enumerate(lines):
            self.text(box.cx, y, line, self.name_cls if i == 0 else rest_cls)
            y += heights[i]

    def node(self, kind: str, x, y, w, lines: list[str], h=None) -> Box:
        """A file (cylinder), class (rectangle), data class or warning (rounded); taller when it has more lines."""
        h = h or node_height(kind, len(lines))
        box = Box(x, y, w, h)
        if kind in FILES:
            ry = 7
            self.parts.append(
                f'<path class="{kind}" d="M{x},{y + ry} a{w / 2},{ry} 0 0,1 {w},0 v{h - 2 * ry} '
                f'a{w / 2},{ry} 0 0,1 {-w},0 z M{x},{y + ry} a{w / 2},{ry} 0 0,0 {w},0"/>'
            )
            self.lines(Box(x, y + ry, w, h - ry), lines, rest_cls=self.name_cls)
        else:
            rx = h / 2 if kind in ("data", "warn") else 3
            self.parts.append(f'<rect class="{kind}" x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}"/>')
            self.lines(box, lines)
        return box

    def group(self, x, y, w, title: str, items: list[tuple[str, list[str]]], gap=10, pad=11) -> tuple[Box, list[Box]]:
        """A grey frame with a title and the items stacked from top to bottom, joined by arrows."""
        boxes = []
        cy = y + 30
        inner_w = w - 2 * pad
        start = len(self.parts)
        for kind, lines in items:
            boxes.append(self.node(kind, x + pad, cy, inner_w, lines))
            cy = boxes[-1].bottom + gap
        frame = Box(x, y, w, cy - gap + pad - y)
        self.parts.insert(start, f'<rect class="group" x="{x}" y="{y}" width="{w}" height="{frame.h}" rx="4"/>')
        self.text(x + w / 2, y + 20, title, "g")
        for a, b in zip(boxes, boxes[1:]):
            self.arrow([(a.cx, a.bottom), (b.cx, b.y)])
        return frame, boxes

    def arrow(self, points, label=None, at=None, dashed=False, pos=None, *, call=False):
        """
        A polyline with an arrow head at the end.

        The label sits at `pos`, or on the segment `at` (default: the first): above it when the segment is horizontal,
        so the arrow stays visible, and on it when the segment is vertical.
        """
        d = " ".join(f"{px},{py}" for px, py in points)
        is_call = call or bool(label and "(" in label)
        cls = "a call" if is_call else "a"
        if dashed:
            cls += " dash"
        head = "head-call" if is_call else "head"
        self.parts.append(f'<polyline class="{cls}" points="{d}" marker-end="url(#{head})"/>')
        if label and pos:
            self.label(*pos, label)
        elif label:
            (x1, y1), (x2, y2) = points[at or 0], points[(at or 0) + 1]
            lift = (18 * len(label.split("\n")) + 4) / 2 + 3 if y1 == y2 else 0
            self.label((x1 + x2) / 2, (y1 + y2) / 2 - lift, label)

    def label(self, x, y, label: str, cls=None):
        # a label with parentheses is a method call and gets the class color
        cls = cls or ("lc" if "(" in label else "l")
        rows = label.split("\n")
        w = max(len(r) for r in rows) * (10.2 if cls == "h" else 8.5) + 8
        h = 18 * len(rows) + 4
        self.parts.append(f'<rect class="lbg" x="{x - w / 2}" y="{y - h / 2}" width="{w}" height="{h}" rx="2"/>')
        for i, row in enumerate(rows):
            self.text(x, y - h / 2 + 16 + 18 * i, row, cls)

    def frame(self, x, y, w, h, title: str):
        self.parts.append(f'<rect class="loop" x="{x}" y="{y}" width="{w}" height="{h}" rx="8"/>')
        self.text(x + w / 2, y + 14, title, "h2")

    def cls(self, kind: str, x, y, name: str, attrs=(), methods=(), w=None, h=None) -> Box:
        """A class box like in UML: the name, then the attributes, then the methods and properties."""
        w = w or class_width(name, attrs, methods)
        h = max(h or 0, class_height(attrs, methods))
        self.parts.append(f'<rect class="{kind}" x="{x}" y="{y}" width="{w}" height="{h}" rx="{8 if kind == "data" else 3}"/>')
        self.text(x + w / 2, y + 23, name)
        cy = y + 34
        for section in (attrs, methods):
            if not section:
                continue
            self.parts.append(f'<line class="{kind}" x1="{x}" y1="{cy}" x2="{x + w}" y2="{cy}"/>')
            for i, line in enumerate(section):
                self.text(x + 10, cy + 20 + 20 * i, line, "m", "start")
            cy += 20 * len(section) + 10
        return Box(x, y, w, h)

    def render(self, theme: str) -> str:
        c = THEMES[theme]
        kinds = "".join(
            f".{k}{{fill:{c[k]}33;stroke:{c[k]};stroke-width:1.5}}" for k in ("source", "mine", "file", "step", "data", "warn")
        ) + f".config{{fill:{c['mine']}33;stroke:{c['mine']};stroke-width:1.5}}.warn{{stroke-dasharray:5 3}}"
        style = (
            f"text{{font-family:{FONT}}}"
            f".t{{font-size:18px;fill:{c['text']}}}.d{{font-size:16px;fill:{c['muted']}}}"
            f".g{{font-size:16px;fill:{c['text']};letter-spacing:.5px}}"
            f".h{{font-size:16px;fill:{c['muted']};letter-spacing:.5px}}.h2{{font-size:14px;fill:{c['muted']}}}"
            f".l{{font-size:14px;fill:{c['muted']}}}.lbg{{fill:{c['label_bg']}}}"
            f".lc{{font-size:14px;fill:{c['step']}}}.m{{font-size:16px;fill:{c['text']}}}"
            f".group{{fill:{c['group_fill']};stroke:{c['group_stroke']}}}"
            f".schema{{fill:{c['schema_fill']};stroke:{c['schema_stroke']};stroke-width:1.5}}"
            f".loop{{fill:none;stroke:{c['loop']};stroke-dasharray:6 4}}"
            f".sep{{stroke:{c['loop']};stroke-dasharray:6 4}}"
            f".a{{fill:none;stroke:{c['arrow']};stroke-width:1.3}}.dash{{stroke-dasharray:4 3}}"
            f".a.call{{stroke:{c['step']}}}"
            f".head{{fill:{c['arrow']}}}.head-call{{fill:{c['step']}}}{kinds}"
        )
        markers = "".join(
            f'<marker id="{name}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
            f'orient="auto-start-reverse"><path class="{name}" d="M0,0 L10,5 L0,10 z"/></marker>'
            for name in ("head", "head-call")
        )
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.width * ZOOM:g}" height="{self.height * ZOOM:g}" '
            f'viewBox="0 0 {self.width} {self.height}">'
            f"<style>{style}</style>"
            + (f'<rect width="100%" height="100%" rx="6" fill="{c["background"]}"/>' if "background" in c else "")
            + f"<defs>{markers}</defs>"
            + "".join(self.parts) + "</svg>\n"
        )


def workspace() -> Diagram:
    """Show the repository config and the workspace folder structure."""
    d = Diagram(0, name_cls="m")
    workspace_x, workspace_y = 380, 36
    workspace_w = RIGHT - workspace_x - 20
    workspace_h = 620
    d.parts.append(
        f'<rect class="loop" x="{workspace_x}" y="{workspace_y}" '
        f'width="{workspace_w}" height="{workspace_h}" rx="8"/>'
    )
    d.text(workspace_x + 16, workspace_y + 22,
           "<workspace>/  your data, outside the repository", "h", "start")

    d.parts.append(
        f'<rect class="loop" x="20" y="{workspace_y}" width="270" height="{workspace_h}" rx="8"/>'
    )
    d.text(36, 58, "Stockfolio/  the repository", "h", "start")
    config = d.node("config", 45, workspace_y + (workspace_h - node_height("config", 2)) / 2, 220,
                    ["stockfolio.toml", 'workspace = "<folder>"'])
    d.arrow([(config.right, config.cy), (workspace_x, config.cy)],
            "Workspace.\nfrom_config()", pos=(317, config.cy - 50))

    def folder_frame(x: float, y: float, w: float, h: float, name: str) -> None:
        d.parts.append(f'<rect class="group" x="{x}" y="{y}" width="{w}" height="{h}" rx="4"/>')
        d.text(x + 14, y + 20, name, "g", "start")

    imports_w, imports_y, imports_h = 840, 82, 150
    imports_x = workspace_x + (workspace_w - imports_w) / 2
    folder_frame(imports_x, imports_y, imports_w, imports_h, "imports/")

    portfolio_y = 246
    panel_gap = 10
    portfolio_w = updates_w = 205
    reports_w, reports_h = 410, 270
    content_w = portfolio_w + panel_gap + updates_w + panel_gap + reports_w
    portfolio_x = imports_x + (imports_w - content_w) / 2
    portfolio_h = 270
    updates_x = portfolio_x + portfolio_w + panel_gap
    reports_x = updates_x + updates_w + panel_gap

    import_node_w = 185
    broker_x = updates_x + (updates_w - import_node_w) / 2
    updates_import_x = reports_x + 10
    d.text(broker_x + import_node_w / 2, imports_y + 43, "imports/broker/", "g")
    d.text(updates_import_x + import_node_w / 2, imports_y + 43, "imports/updates/", "g")
    d.node("source", broker_x, imports_y + 56, import_node_w, ["BROKER EXPORT", "statement.xlsx"])
    d.node("source", updates_import_x, imports_y + 56, import_node_w, ["TRACKED UPDATES", "weeks.txt"])

    folder_frame(portfolio_x, portfolio_y, portfolio_w, portfolio_h, "portfolio/")
    d.node("mine", portfolio_x + 10, portfolio_y + 54, 185, ["MY PORTFOLIO", "portfolio.sqlite3"])
    prices = d.node("file", portfolio_x + 10, portfolio_y + 166, 185, ["SHARE PRICES", "prices.csv"])

    folder_frame(updates_x, portfolio_y, updates_w, portfolio_h, "updates/")
    d.node("file", updates_x + 10, portfolio_y + 54, 185, ["STORED UPDATES", "raw.jsonl"])

    folder_frame(reports_x, portfolio_y, reports_w, reports_h, "reports/")
    report_width = 185
    d.node("file", reports_x + 10, portfolio_y + 52, report_width, ["REPORT", "report.html"])
    d.node("file", reports_x + 215, portfolio_y + 52, report_width, ["SNAPSHOT", "snapshots.xlsx"])
    d.text(reports_x + reports_w / 2, portfolio_y + 149, "reports/history/", "g")
    archive_width = report_width
    d.node("file", reports_x + (reports_w - archive_width) / 2, portfolio_y + 156,
           archive_width, ["DATED REPORT", "report_YYYY-MM-DD", "_HHMM.html"])

    d.node("file", workspace_x + (workspace_w - 185) / 2, portfolio_y + portfolio_h + 20, 185,
           ["IMPORT STATUS", "import_status.json", "workspace root"])
    price_config = d.node("config", 45, prices.cy - node_height("config", 2) / 2, 220,
                          [".conf (optional)", "Twelve Data API key"])
    d.arrow([(price_config.right, price_config.cy), (prices.x, prices.cy)],
            "import-prices", pos=(330, price_config.cy - 28))
    d.height = workspace_y + workspace_h + 20
    return d


def group_width(name: str) -> float:
    """A group in the overview just wide enough for its longest class name."""
    return len(name) * 9.7 + 30


def overview() -> Diagram:
    d = Diagram(0, name_cls="m")
    fw, ow = 15 * 9.7 + 18, 112
    w1, w2, w3, w4 = (group_width(name) for name in
                      ("UpdateTextImporter", "ValuedPortfolioState", "AllocationComparison", "HtmlReportRenderer"))
    c0 = 20
    gap = (RIGHT - c0 - fw - w1 - w2 - w3 - w4) / 4
    c1 = c0 + fw + gap
    c2 = c1 + w1 + gap
    c3 = c2 + w2 + gap
    c4 = c3 + w3 + gap

    # 0 IMPORT: a separate command that stores the updates, in one row
    d.text(20, 22, "IMPORT  -  python -m stockfolio.run import-updates FILE", "h",
           "start")
    imp, _ = d.group(c1, 58, w1, "IMPORT UPDATES", [("step", ["UpdateTextImporter"]), ("step", ["RawUpdateStore"])])
    txt = d.node("source", c0, imp.cy - 37, fw, ["TRACKED UPDATES", "(.txt)"])
    d.arrow([(txt.right, imp.cy), (imp.x, imp.cy)], "READ")
    saved = d.node("file", c2 + (w2 - fw) / 2, imp.cy - 37, fw, ["STORED UPDATES", "(.jsonl)"])
    d.arrow([(imp.right, imp.cy), (saved.x, imp.cy)], "SAVE")
    broker_heading = imp.bottom + 44
    d.text(20, broker_heading, "IMPORT  -  python -m stockfolio.run import-broker FILE", "h", "start")
    broker, _ = d.group(c1, broker_heading + 36, w1, "IMPORT BROKER",
                        [("step", ["parse_broker_export"]), ("step", ["merge_import"])])
    workbook = d.node("source", c0, broker.cy - 37, fw, ["BROKER EXPORT", "(.xlsx)"])
    database = d.node("mine", c2 + (w2 - fw) / 2, broker.cy - 37, fw, ["MY PORTFOLIO", "(.sqlite3)"])
    d.arrow([(workbook.right, broker.cy), (broker.x, broker.cy)], "READ")
    d.arrow([(broker.right, broker.cy), (database.x, broker.cy)], "MERGE")

    price_heading = broker.bottom + 44
    d.text(20, price_heading, "IMPORT  -  python -m stockfolio.run import-prices", "h", "start")
    price_import, _ = d.group(c1, price_heading + 36, w1, "IMPORT PRICES",
                              [("step", ["PriceProvider"]), ("step", ["PriceCsvStore"])])
    provider = d.node("source", c0, price_import.cy - 37, fw, ["TWELVE DATA", "(remote API)"])
    prices = d.node("file", c2 + (w2 - fw) / 2, price_import.cy - 37, fw, ["SHARE PRICES", "(prices.csv)"])
    d.arrow([(provider.right, price_import.cy), (price_import.x, price_import.cy)], "CLOSES")
    d.arrow([(price_import.right, price_import.cy), (prices.x, price_import.cy)], "MERGE")
    sep = price_import.bottom + 24
    d.parts.append(f'<line class="sep" x1="20" y1="{sep}" x2="{WIDTH - 20}" y2="{sep}"/>')

    # 1-4: python -m stockfolio.run report
    top = sep + 26
    d.text(20, top, "REPORT  -  python -m stockfolio.run report  -  "
                    "Workspace: file paths from stockfolio.toml", "h", "start")
    for x, w, head in ((c1, w1, "1  LOAD (independent)"), (c2, w2, "2  VALUE"), (c3, w3, "3  COMPARE"),
                       (c4, w4, "4  BUILD")):
        d.label(x + w / 2, top + 40, head, "h")

    tracked, _ = d.group(c1, top + 70, w1, "TRACKED PORTFOLIO",
                         [("step", ["RawUpdateStore"]), ("step", ["UpdateParser"]), ("data", ["TrackedSnapshot"])])
    personal, _ = d.group(c1, tracked.bottom + 24, w1, "PERSONAL PORTFOLIO",
                          [("step", ["PortfolioSqliteStore"]), ("step", ["PortfolioLedger"]), ("data", ["PortfolioState"])])
    market, _ = d.group(c1, personal.bottom + 24, w1, "MARKET PRICES",
                        [("step", ["PriceCsvStore"]), ("data", ["PriceBook"])])

    # every input of the report is a file, the stored updates included
    stored = d.node("file", c0, tracked.cy - 37, fw, ["STORED UPDATES", "(.jsonl)"])
    tx = d.node("mine", c0, personal.cy - 37, fw, ["MY PORTFOLIO", "(.sqlite3)"])
    pr = d.node("file", c0, market.cy - tx.h / 2, fw, ["SHARE PRICES", "(prices.csv)"])
    for f, target in ((stored, tracked), (tx, personal), (pr, market)):
        d.arrow([(f.right, f.cy), (target.x, f.cy)], "LOAD")

    group_h = 30 + 2 * node_height("step", 1) + 10 + 11
    row = market.y - 24 - group_h
    valuation, _ = d.group(c2, row, w2, "VALUATION", [("step", ["Valuator"]), ("data", ["ValuedPortfolioState"])])
    comparison, _ = d.group(c3, row, w3, "COMPARISON", [("data", ["AllocationComparison"]), ("data", ["RebalancePlan"])])
    report, _ = d.group(c4, row, w4, "REPORT", [("step", ["ReportBuilder"]), ("step", ["HtmlReportRenderer"])])
    d.frame(c2 - 10, row - 30, c3 + w3 - c2 + 20, valuation.h + 40, "for every point on the timeline")

    y = valuation.y + 46
    d.arrow([(personal.right, y), (valuation.x, y)], "HOLDINGS")
    d.arrow([(valuation.right, y), (comparison.x, y)], "COMPARE")
    d.arrow([(comparison.right, y), (report.x, y)], "BUILD\nREPORT")
    # the report file sits above the report, so the diagram stays as wide as the others
    html = d.node("file", report.right - 12 - ow, tracked.cy + 30, ow, ["REPORT", "(.html)"])
    d.arrow([(html.cx, report.y), (html.cx, html.bottom)], "WRITE")

    # tracked portfolio: to the comparison and, above it, to the report; both centered on the group
    enter = report.x + 28
    d.arrow([(tracked.right, tracked.cy - 20), (enter, tracked.cy - 20), (enter, report.y)], "TRACKED ALLOCATION", 0)
    d.arrow([(tracked.right, tracked.cy + 20), (comparison.cx, tracked.cy + 20), (comparison.cx, comparison.y)],
            "COMPARE", 0)

    # market prices: to the valuation, the comparison and the report, in three lanes centered on the group
    lanes = [market.cy - 20, market.cy, market.cy + 20]
    # the lanes are close together, so their labels sit on the line, each in a different gap
    d.arrow([(market.right, lanes[0]), (valuation.cx, lanes[0]), (valuation.cx, valuation.bottom)], "CLOSING PRICES",
            pos=((market.right + valuation.cx) / 2, lanes[0]))
    d.arrow([(market.right, lanes[1]), (comparison.cx, lanes[1]), (comparison.cx, comparison.bottom)],
            "CLOSING PRICES", pos=((valuation.right + comparison.x) / 2, lanes[1]))
    d.arrow([(market.right, lanes[2]), (report.cx, lanes[2]), (report.cx, report.bottom)], "PRICE CHART",
            pos=((comparison.right + report.x) / 2, lanes[2]))
    d.height = max(market.bottom, lanes[2]) + 24
    return d


def import_broker() -> Diagram:
    """Draw the validated broker import and its optional preview."""
    d = Diagram(0, name_cls="m")
    source = d.node("source", 20, 86, 190, ["BROKER EXPORT", "(.xlsx)"])
    parse, _ = d.group(250, 40, 260, "PARSE AND VALIDATE", [
        ("step", ["parse_broker_export"]),
        ("data", ["PortfolioImportBatch"]),
    ])
    merge, _ = d.group(560, 40, 280, "ATOMIC MERGE", [
        ("step", ["compare operation IDs"]),
        ("step", ["replay + reconcile"]),
    ])
    target = d.node("mine", 910, 86, 200, ["PORTFOLIO", "(.sqlite3)"])
    d.arrow([(source.right, source.cy), (parse.x, source.cy)], "READ")
    d.arrow([(parse.right, parse.cy), (merge.x, parse.cy)], "VALIDATED")
    d.arrow([(merge.right, merge.cy), (target.x, merge.cy)], "COMMIT")
    d.text(700, merge.bottom + 40, "--dry-run uses a temporary database; errors roll back the import", "m")
    d.height = merge.bottom + 70
    return d


def portfolio_database() -> Diagram:
    """Draw the SQLite tables and foreign keys from referenced to referencing tables."""
    d = Diagram(720, width=1600)
    # Center the 980-pixel-wide group of tables within the diagram width.
    left, right = 310, 860
    operations = d.cls("schema", left, 130, "ledger_operations", ["id TEXT PK", "imported_at TEXT"], w=390)
    trades = d.cls("schema", right, 110, "trades", [
        "sequence INTEGER PK", "id TEXT UNIQUE FK", "executed_at TEXT", "trade_date TEXT",
        "executed_at_utc INTEGER", "ticker TEXT", "side TEXT",
        "quantity TEXT", "price TEXT", "fee TEXT",
    ], w=430)
    cash = d.cls("schema", right, 400, "cash_movements", [
        "sequence INTEGER PK", "id TEXT UNIQUE FK", "date TEXT", "type TEXT", "amount TEXT",
    ], w=430)
    d.cls("schema", left, 395, "import_account", ["id INTEGER PK", "account_hash TEXT UNIQUE"], w=390)
    operation_id = operations.y + 49
    cash_id = cash.y + 69
    bend = (operations.right + right) / 2
    d.arrow([(operations.right, operation_id), (trades.x, trades.y + 69)])
    d.arrow([(operations.right, operation_id), (bend, operation_id), (bend, cash_id), (cash.x, cash_id)])
    d.text(800, 675, "PK = primary key; FK = foreign key; arrows point from PK to FK.", "m")
    d.text(800, 700, "import_account is checked by the importer and has no foreign keys.", "m")
    return d


def place(d: Diagram, specs, y, x0=20, x1=RIGHT) -> list[Box]:
    """
    Place boxes left to right between x0 and x1 with equal gaps, their tops at `y`.

    A spec is (file kind, width or None, lines) for a file, or (kind, name, attributes, methods[, width]) for a class.
    Files start at the same height as the classes.
    """
    widths = [
        (spec[1] or file_width(spec[2])) if spec[0] in FILES else spec[4] if len(spec) > 4 else class_width(*spec[1:4])
        for spec in specs
    ]
    gap = (x1 - x0 - sum(widths)) / max(len(specs) - 1, 1)
    boxes, x = [], x0
    for spec, w in zip(specs, widths):
        if spec[0] in FILES:
            boxes.append(d.node(spec[0], x, y, w, spec[2]))
        else:
            boxes.append(d.cls(spec[0], x, y, *spec[1:4], w=w))
        x += w + gap
    return boxes


def link(d: Diagram, a: Box, b: Box, y, label=None, dashed=False):
    """A horizontal arrow from the right side of `a` to the left side of `b` at height `y`."""
    d.arrow([(a.right, y), (b.x, y)], label, dashed=dashed)


def ref_width(*line_sets) -> float:
    """The width of the boxes for objects from other flows: the name is larger than the lines below it."""
    return max(max(len(lines[0]) * 11, *(len(line) * 9.7 for line in lines[1:])) + 34 for lines in line_sets)


def ref(d: Diagram, x, y, w, lines) -> Box:
    """An object that comes from another flow."""
    return d.node("data", x, y, w, lines)


def import_updates() -> Diagram:
    d = Diagram(0)
    y = 30
    h = y + ROW
    txt, importer, raw, store = place(d, [
        ("source", None, ["TRACKED UPDATES", "(.txt)"]),
        ("step", "UpdateTextImporter", ['SOURCE = "text"'], ["read(path) -> list[RawUpdate]", "parse(text) -> list[RawUpdate]"]),
        ("data", "RawUpdate", ["id: str", "timestamp: str", "content: str", "source: str"],
         ["update_date -> date", "key -> (date, text)", "to_dict() -> dict", "from_dict(data)"]),
        ("step", "RawUpdateStore", ["path: Path"], ["load() -> list[RawUpdate]", "add(updates) -> int"]),
    ], y)
    link(d, txt, importer, h, "READ")
    link(d, importer, raw, h, "read(path)")
    link(d, raw, store, h, "SAVE")
    # the store writes the file itself, so its method sits on the arrow to the file
    lines = ["STORED UPDATES", "(.jsonl)"]
    out = d.node("file", store.cx - file_width(lines) / 2, store.bottom + 60, file_width(lines), lines)
    d.arrow([(store.cx, store.bottom), (store.cx, out.y)], "add(updates)")

    parser_methods = ["build_snapshots(updates)", "  -> list[(TrackedSnapshot, lines)]"]
    pw = class_width("UpdateParser", [], parser_methods)
    parser = d.cls("step", raw.cx - pw / 2, raw.bottom + 60, "UpdateParser", [], parser_methods, w=pw)
    d.arrow([(raw.cx, raw.bottom), (raw.cx, parser.y)], "CHECK", dashed=True)
    py = parser.y + ROW
    warn_lines = ["unrecognized lines", "-> terminal warnings"]
    warn = d.node("warn", parser.x - 110 - 240, py - node_height("data", 2) / 2, 240, warn_lines)
    d.arrow([(parser.x, py), (warn.right, py)], dashed=True)
    d.height = max(parser.bottom, warn.bottom, out.bottom) + 20
    return d


def tracked_portfolio() -> Diagram:
    d = Diagram(0)
    y = 30
    h = y + ROW
    raw_file, store, raw, parser = place(d, [
        ("file", None, ["STORED UPDATES", "(.jsonl)"]),
        ("step", "RawUpdateStore", ["path: Path"], ["load() -> list[RawUpdate]", "add(updates) -> int"]),
        ("data", "RawUpdate", ["id: str", "timestamp: str", "content: str", "source: str"], ["update_date -> date"]),
        ("step", "UpdateParser", [], ["has_header(content) -> bool", "parse(update)", "build_snapshots(updates)", "  -> list[(TrackedSnapshot, lines)]"]),
    ], y)
    link(d, raw_file, store, h, "LOAD")
    link(d, store, raw, h, "load()")
    link(d, raw, parser, h, "updates")

    # unrecognized lines go down to the right, the snapshots down to the left
    warn = d.node("warn", RIGHT - 240, parser.bottom + 30, 240, ["unrecognized lines", "-> report warnings"])
    d.arrow([(warn.cx, parser.bottom), (warn.cx, warn.y)], dashed=True)
    mid = max(store.bottom, raw.bottom, parser.bottom) + 60
    y2 = max(mid, warn.bottom) + 40
    specs = [
        ("data", "TrackedSnapshot", ["date: date", "update_id: str", "equity_pct: int", "options_pct: int",
                                      "cash_pct: float | None", "positions_count: int | None",
                                      "categories: tuple[TrackedCategory]"],
         ["invested_pct -> float", "get_positions()", "to_dict() -> dict"]),
        ("data", "TrackedCategory", ["name: str | None", "weight_pct: float | None",
                                      "positions: tuple[TrackedPosition]"], ["to_dict() -> dict"]),
        ("data", "TrackedPosition", ["ticker: str", "weight_pct: float", "is_core: bool", "is_new: bool",
                                      "options_only: bool", "share_cost_basis: float | None",
                                      "options: tuple[str]", "raw: str"], ["to_dict() -> dict"]),
    ]
    # TrackedSnapshot starts under the stored updates and TrackedPosition ends under UpdateParser
    snapshot, category, position = place(d, specs, y2)
    down = parser.x + 20
    d.arrow([(down, parser.bottom), (down, mid), (snapshot.cx, mid), (snapshot.cx, snapshot.y)],
            "build_snapshots(updates)\none snapshot per update, oldest first", 1)
    link(d, snapshot, category, y2 + ROW, "categories")
    link(d, category, position, y2 + ROW, "positions")
    d.height = max(snapshot.bottom, position.bottom) + 20
    return d


def personal_portfolio() -> Diagram:
    d = Diagram(0)
    y = 30
    fw = file_width(["MY PORTFOLIO"]) - 6
    database = d.node("mine", 20, y, 2 * fw + 14, ["MY PORTFOLIO", "(.sqlite3)"])
    store_spec = ("PortfolioSqliteStore", ["path: Path"], ["load() -> PortfolioLedger"])

    trade_spec = ("Trade", ["execution_id: str", "executed_at: datetime", "ticker: str", "side: str",
                            "quantity: Decimal", "price_usd: Decimal", "fee_usd: Decimal"],
                  ["is_buy -> bool", "trade_date -> date", "amount_usd -> Decimal"])
    cash_spec = ("CashMovement", ["event_id: str", "date: date", "type: str", "amount_usd: Decimal"], [])
    ledger_spec = ("PortfolioLedger", ["_trades: tuple[Trade]", "_cash_flows: tuple[CashMovement]",
                                      "_cash_events: tuple[CashMovement]"],
                   ["get_event_dates()", "get_trades_through(as_of)",
                    "get_cash_flows_through(as_of)", "get_state_at(as_of)",
                    "get_realized_pnl_by_sale(as_of)"])
    state_spec = ("PortfolioState", ["as_of: date", "cash_usd: Decimal", "positions: dict[str, PortfolioPosition]",
                                     "realized_pnl_usd: Decimal"], [])
    position_spec = ("PortfolioPosition", ["quantity: Decimal", "cost_basis_usd: Decimal"], ["average_cost_usd -> Decimal"])
    tw = max(class_width(*spec) for spec in (trade_spec, cash_spec))
    lw = max(class_width(*spec) for spec in (ledger_spec, state_spec, position_spec))
    # the label to Trade and CashMovement is wider than the two-line one to the ledger, so its gap is wider too
    room = RIGHT - database.right - tw - lw
    gap = room - 112

    h = y + ROW
    trade = d.cls("data", database.right + gap, y, *trade_spec, w=tw)
    cash = d.cls("data", trade.x, trade.bottom + 30, *cash_spec, w=tw)
    ledger = d.cls("step", RIGHT - lw, y, *ledger_spec, w=lw)
    # the store sits low enough for both of its arrows to run straight: to Trade and to CashMovement
    out_cash = class_height(*store_spec[1:]) - 24
    store = d.cls("step", 20, max(database.bottom + 50, cash.y + ROW - out_cash), *store_spec, w=database.right - 20)
    d.arrow([(database.cx, database.bottom), (database.cx, store.y)], "LOAD")
    link(d, store, trade, store.y + ROW, "trade records")
    link(d, store, cash, cash.y + ROW, "cash records")
    link(d, trade, ledger, h, "load()")
    lane2 = (trade.right + ledger.x) / 2
    d.arrow([(cash.right, cash.y + ROW), (lane2, cash.y + ROW), (lane2, h + 40), (ledger.x, h + 40)])

    state = d.cls("data", ledger.x, ledger.bottom + 60, *state_spec, w=lw)
    d.arrow([(ledger.cx, ledger.bottom), (state.cx, state.y)], "get_state_at(day)")
    position = d.cls("data", state.x, state.bottom + 50, *position_spec, w=lw)
    d.arrow([(state.cx, state.bottom), (position.cx, position.y)], "positions")
    d.height = max(cash.bottom, position.bottom) + 20
    return d


def market_prices() -> Diagram:
    d = Diagram(0)
    d.text(20, 22, "OPTIONAL IMPORT  -  python -m stockfolio.run import-prices", "h", "start")
    importer, _ = d.group(250, 55, 215, "IMPORT PRICES", [
        ("step", ["collect tickers"]),
        ("step", ["PriceProvider"]),
    ])
    database = d.node("mine", 20, 55, 180, ["MY PORTFOLIO", "(.sqlite3)"])
    updates = d.node("file", 20, 140, 180, ["TRACKED UPDATES", "(optional)"])
    provider = d.node("source", 565, importer.cy - 37, 170, ["TWELVE DATA", "(remote API)"])
    store = d.node("step", 835, importer.cy - 29, 180, ["PriceCsvStore", "add(prices)"])
    prices = d.node("file", 1090, importer.cy - 37, 190, ["SHARE PRICES", "(prices.csv)"])
    d.arrow([(database.right, database.cy), (importer.x, database.cy)], "LOAD")
    d.arrow([(updates.right, updates.cy), (importer.x, updates.cy)], "LOAD")
    d.arrow([(importer.right, importer.cy), (provider.x, importer.cy)], "TICKERS\n+ DATES")
    d.arrow([(provider.right, provider.cy), (store.x, provider.cy)], "CLOSES")
    d.arrow([(store.right, store.cy), (prices.x, store.cy)], "MERGE")

    sep = max(importer.bottom, updates.bottom, prices.bottom) + 24
    d.parts.append(f'<line class="sep" x1="20" y1="{sep}" x2="{RIGHT}" y2="{sep}"/>')
    d.text(20, sep + 26, "REPORT  -  read saved prices offline", "h", "start")
    y = sep + 50
    h = y + ROW
    pr, store, close, book = place(d, [
        ("file", None, ["SHARE PRICES", "(prices.csv)"]),
        ("step", "PriceCsvStore", ["path: Path"], ["load()"]),
        ("data", "ClosingPrice", ["date: date", "ticker: str", "close_usd: Decimal"], []),
        ("data", "PriceBook", [], ["from_store(store)", "find_latest(ticker, as_of)", "get_history(ticker, until)",
                                   "get_dates()"]),
    ], y)
    link(d, pr, store, h, "LOAD")
    link(d, store, close, h, "load()")
    link(d, close, book, h, "from_store(store)")
    d.height = max(pr.bottom, book.bottom, close.bottom) + 20
    return d


def valuation() -> Diagram:
    """Two separate uses of the Valuator: one day for the comparison, every day for the value history chart."""
    d = Diagram(0)
    # it inherits as_of, cash_usd and realized_pnl_usd and narrows positions to valued ones
    valuation_spec = ("ValuedPortfolioState", ["positions:", "  dict[str, ValuedPortfolioPosition]"],
                      ["total_value_usd, stocks_usd", "cash_pct, stocks_pct", "unrealized_pnl_usd",
                       "calculate_weights()", "find_stale_positions(days)"])
    # it inherits quantity, cost_basis_usd and average_cost_usd, so only its own fields are listed
    valued_spec = ("ValuedPortfolioPosition", ["ticker: str", "price: ClosingPrice", "weight_pct: Decimal | None"],
                   ["market_value_usd", "unrealized_pnl_usd", "calculate_price_age_days(as_of)"])
    point_spec = ("ValuationPoint", ["date: date", "valuation: ValuedPortfolioState | None"], [])
    book_lines = ["PriceBook", "from flow 4"]
    state_lines, ledger_lines = ["PortfolioState", "from flow 3"], ["PortfolioLedger", "from flow 3"]
    rw = ref_width(book_lines, state_lines, ledger_lines)
    # the results on the right and the two Valuator boxes are stacked, so they share their widths
    pw = max(class_width(*spec) for spec in (valuation_spec, valued_spec, point_spec))
    vw = class_width("Valuator", ["prices: PriceBook"], ["get_history(ledger, as_of)"])
    vx = 20 + rw + 134  # just wide enough for CLOSING PRICES, so get_history(ledger, as_of) fits on the right

    def inputs(y, method: str, lines: list[str], label: str) -> tuple[Box, Box]:
        """The PriceBook and one more input on the left, as high as the Valuator, which is tall enough for both."""
        book = ref(d, 20, y, rw, book_lines)
        other = ref(d, 20, book.bottom + 12, rw, lines)
        valuator = d.cls("step", vx, y, "Valuator", ["prices: PriceBook"], [method], w=vw, h=other.bottom - y)
        link(d, book, valuator, book.cy, "CLOSING PRICES")
        link(d, other, valuator, other.cy, label)
        return valuator, other

    d.text(20, 22, "Value of the portfolio on one day", "h", "start")
    y = 56
    valuator, state = inputs(y, "value(state)", state_lines, "HOLDINGS")
    valuation = d.cls("data", RIGHT - pw, y, *valuation_spec, w=pw)
    # level with CLOSING PRICES, at the middle of the PriceBook
    link(d, valuator, valuation, y + node_height("data", 2) / 2, "value(state)")
    valued = d.cls("data", valuation.x, valuation.bottom + 50, *valued_spec, w=pw)
    d.arrow([(valuation.cx, valuation.bottom), (valued.cx, valued.y)], "positions")
    missing = d.node("warn", valuator.cx - 125, valuator.bottom + 60, 250, ["MissingPriceError", "-> warning, no weights"])
    d.arrow([(valuator.cx, valuator.bottom), (missing.cx, missing.y)], "no price", dashed=True)

    sep = max(valued.bottom, missing.bottom, state.bottom) + 28
    d.parts.append(f'<line class="sep" x1="20" y1="{sep}" x2="{WIDTH - 20}" y2="{sep}"/>')
    d.text(20, sep + 28, "Value of the portfolio on every day, for the Value history chart", "h", "start")
    y2 = sep + 62
    valuator2, ledger = inputs(y2, "get_history(ledger, as_of)", ledger_lines, "EVERY DAY")
    point = d.cls("data", RIGHT - pw, y2, *point_spec, w=pw)
    link(d, valuator2, point, y2 + node_height("data", 2) / 2, "get_history(ledger, as_of)")
    d.height = max(point.bottom, ledger.bottom, valuator2.bottom) + 20
    return d


def comparison() -> Diagram:
    d = Diagram(0)
    y = 30
    comp_spec = ("AllocationComparison", ["as_of: date", "snapshot: TrackedSnapshot", "rows: tuple[AllocationRow]"],
                 ["compare(snapshot, valuation)", "snapshot_age_days -> int", "is_stale -> bool"])
    plan_spec = ("RebalancePlan", ["_adjustments: tuple[ShareAdjustment]"],
                 ["build(comparison, valuation, prices)", "__iter__() -> ShareAdjustment"])
    row_spec = ("AllocationRow", ["ticker: str", "tracked_pct: Decimal | None", "personal_pct: Decimal | None"],
                ["difference_pp -> Decimal", "status -> AllocationStatus"])
    status_spec = ("AllocationStatus", ["BOTH", "ONLY_TRACKED", "ONLY_MINE"], [])
    adj_spec = ("ShareAdjustment", ["ticker: str", "action: ShareAction", "current_shares: Decimal",
                                    "current_value_usd: Decimal", "target_value_usd: Decimal | None",
                                    "target_shares: Decimal | None", "change_shares: Decimal | None",
                                    "price: ClosingPrice | None"], [])
    action_spec = ("ShareAction", ["BUY, SELL, HOLD", "REVIEW", "NOT_CALCULATED"], [])
    snap_lines, val_lines, book_lines = ["TrackedSnapshot", "from flow 2"], ["ValuedPortfolioState", "from flow 5"], \
        ["PriceBook", "from flow 4"]
    rw = ref_width(snap_lines, val_lines, book_lines)
    lw = max(class_width(*spec) for spec in (comp_spec, plan_spec))
    # the enums sit under the objects that use them, so the columns stay wide enough for the labels
    cw = max(class_width(*spec) for spec in (row_spec, status_spec, adj_spec, action_spec))
    gap = (RIGHT - 20 - rw - lw - cw) / 2
    x1, x2 = 20 + rw + gap, RIGHT - cw
    ref_h = node_height("data", 2)

    comp = d.cls("data", x1, y, *comp_spec, w=lw)
    row = d.cls("data", x2, y, *row_spec, w=cw)
    status = d.cls("data", x2, row.bottom + 50, *status_spec, w=cw)
    snap = ref(d, 20, y + ROW - ref_h / 2, rw, snap_lines)
    link(d, snap, comp, y + ROW, "compare(snapshot,\nvaluation)")
    link(d, comp, row, y + ROW, "rows")
    d.arrow([(row.cx, row.bottom), (status.cx, status.y)], "status")

    y2 = max(comp.bottom, status.bottom) + 90
    plan = d.cls("data", x1, y2, *plan_spec, w=lw)
    adj = d.cls("data", x2, y2, *adj_spec, w=cw)
    action = d.cls("data", x2, adj.bottom + 50, *action_spec, w=cw)
    d.arrow([(comp.cx, comp.bottom), (plan.cx, plan.y)], "build(comparison,\nvaluation, prices)")
    link(d, plan, adj, y2 + ROW, "for item in plan")
    d.arrow([(adj.cx, adj.bottom), (action.cx, action.y)], "action")

    # the valuation goes up to the comparison and down to the plan, so it sits between them
    val = ref(d, 20, (comp.bottom + plan.y) / 2 - ref_h / 2, rw, val_lines)
    lane = comp.x - 30
    d.arrow([(val.right, val.cy), (lane, val.cy), (lane, comp.y + 60), (comp.x, comp.y + 60)], "PORTFOLIO\nVALUE", 0)
    d.arrow([(val.right, val.cy), (lane, val.cy), (lane, y2 + ROW), (plan.x, y2 + ROW)])
    book = ref(d, 20, y2 + 60 - ref_h / 2, rw, book_lines)
    link(d, book, plan, y2 + 60, "CLOSING PRICES")
    d.height = max(action.bottom, book.bottom) + 20
    return d


def report() -> Diagram:
    d = Diagram(0)
    y = 50
    input_lines = [["TrackedSnapshot", "from flow 2"], ["PortfolioLedger", "from flow 3"],
                   ["ValuedPortfolioState", "ValuationPoint", "from flow 5"], ["PriceBook", "from flow 4"],
                   ["AllocationComparison", "RebalancePlan", "from flow 6"]]
    rw = ref_width(*input_lines)
    inputs, ry = [], y
    for lines in input_lines:
        inputs.append(ref(d, 20, ry, rw, lines))
        ry = inputs[-1].bottom + 12

    # one row from the builder to the renderer; each output and its files are stacked under the class that writes them
    builder_spec = ("ReportBuilder", ["workspace: Workspace", "as_of: date", "generated_at: datetime"],
                    ["build() -> ReportData"])
    # the long types are on their own lines, so the column under ReportData stays narrow
    data_spec = ("ReportData", ["payload: dict", "snapshots:", "  tuple[TrackedSnapshot]", "warnings: tuple[str]"], [])
    excel_spec = ("ExcelExporter", ["snapshots:", "  list[TrackedSnapshot]"], ["build_tables()", "write(path) -> Path"])
    renderer_spec = ("HtmlReportRenderer", ["ASSETS: Path"], ["render(payload) -> str", "write(payload, path)"])
    archive_spec = ("ReportArchive", ["directory: Path"], ["save(report)"])
    bw = class_width(*builder_spec)
    dw = max(class_width(*spec) for spec in (data_spec, excel_spec))
    rnw = max(class_width(*renderer_spec), class_width(*archive_spec), file_width(["REPORTS HISTORY"]))
    lane_gap = 60
    gap = (RIGHT - (20 + rw + lane_gap) - bw - dw - rnw) / 2
    builder = d.cls("step", 20 + rw + lane_gap, y, *builder_spec, w=bw)
    data = d.cls("data", builder.right + gap, y, *data_spec, w=dw)
    renderer = d.cls("step", data.right + gap, y, *renderer_spec, w=rnw)

    lane = builder.x - 30
    # the first input runs straight and carries the label; the others join it from below
    link(d, inputs[0], builder, inputs[0].cy, "INPUTS")
    for i, box in enumerate(inputs[1:], start=1):
        enter = inputs[0].cy + i * 14
        d.arrow([(box.right, box.cy), (lane, box.cy), (lane, enter), (builder.x, enter)])
    link(d, builder, data, y + ROW, "build()")
    link(d, data, renderer, y + ROW, "payload")

    html = d.node("file", renderer.x, renderer.bottom + 60, rnw, ["REPORT", "(.html)"])
    d.arrow([(renderer.cx, renderer.bottom), (html.cx, html.y)], "write(payload, path)")
    archive = d.cls("step", renderer.x, html.bottom + 50, *archive_spec, w=rnw)
    d.arrow([(html.cx, html.bottom), (archive.cx, archive.y)], "--archive", dashed=True)
    hist = d.node("file", renderer.x, archive.bottom + 50, rnw, ["REPORTS HISTORY", "(.html)"])
    d.arrow([(archive.cx, archive.bottom), (hist.cx, hist.y)], "save(report)")

    excel = d.cls("step", data.x, data.bottom + 70, *excel_spec, w=dw)
    d.arrow([(data.cx, data.bottom), (excel.cx, excel.y)], "snapshots\n--excel", dashed=True)
    xlsx = d.node("file", data.x, excel.bottom + 60, dw, ["SNAPSHOT", "(.xlsx)"])
    d.arrow([(excel.cx, excel.bottom), (xlsx.cx, xlsx.y)], "write(path)", dashed=True)
    d.height = max(inputs[-1].bottom, xlsx.bottom, hist.bottom) + 20
    return d


def legend() -> Diagram:
    d = Diagram(0, width=420)
    d.parts.append('<style>.m{font-family:Roboto,"Segoe UI",Arial,sans-serif;font-size:13px}</style>')
    items = [
        ("source", "outside data: tracked updates, share prices"),
        ("mine", "your records: transactions, cash flows"),
        ("file", "a file written by Stockfolio"),
        ("step", "a class that reads, calculates or writes"),
        ("data", "a data class: a result passed on"),
        ("warn", "a warning or an error, not a result"),
        ("arrow", "data passed on, labeled with the action"),
        ("call", "the call that creates the next object"),
        ("dashed", "a side result or an optional output"),
    ]
    row_h, shape_w, margin = 24, 32, 8
    for i, (kind, text) in enumerate(items):
        x = margin
        cy = margin + (i + 0.5) * row_h
        if kind in FILES:
            d.node(kind, x, cy - 11, shape_w, [], h=22)
        elif kind in ("step", "data", "warn"):
            d.node(kind, x, cy - 9, shape_w, [], h=18)
        else:
            d.arrow([(x, cy), (x + shape_w, cy)], dashed=kind == "dashed", call=kind == "call")
        d.text(x + shape_w + 16, cy + 4, text, "m", "start")
    d.height = 2 * margin + len(items) * row_h
    return d


DIAGRAMS = {
    "legend": legend,
    "workspace": workspace,
    "overview": overview,
    "flow-broker-import": import_broker,
    "portfolio-database": portfolio_database,
    "flow-1-import": import_updates,
    "flow-2-tracked": tracked_portfolio,
    "flow-3-personal": personal_portfolio,
    "flow-4-prices": market_prices,
    "flow-5-valuation": valuation,
    "flow-6-comparison": comparison,
    "flow-7-report": report,
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, draw in DIAGRAMS.items():
        diagram = draw()
        for theme in THEMES:
            (OUT / f"{name}-{theme}.svg").write_text(diagram.render(theme), encoding="utf-8")
    print(f"{len(DIAGRAMS) * len(THEMES)} files in {OUT}")


if __name__ == "__main__":
    main()
