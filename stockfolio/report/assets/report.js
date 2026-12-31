"use strict";

(() => {
  const button = document.getElementById("theme");
  const key = "stockfolio-theme";
  const apply = theme => {
    document.documentElement.dataset.theme = theme;
    button.textContent = button.dataset[theme === "dark" ? "lightLabel" : "darkLabel"];
    try { localStorage.setItem(key, theme); } catch {}
  };
  let saved = null;
  try { saved = localStorage.getItem(key); } catch {}
  apply(saved === "light" ? "light" : "dark");
  button.addEventListener("click", () => apply(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));
})();

const points = DATA.points;
const both = DATA.has_updates && DATA.has_portfolio;

const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = v => v == null ? "–" : `${v.toFixed(1)}%`;
const money = v => v == null ? "–"
  : `${v < 0 ? "-" : ""}$${Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const shares = v => v == null ? "–" : Number(v).toLocaleString("en-US", { maximumFractionDigits: 4 });
const sign = v => v > 0 ? "up" : v < 0 ? "down" : "";
const label = p => p.is_today ? "Today" : p.date.slice(5);
const daysBetween = (from, to) => Math.round((Date.parse(to) - Date.parse(from)) / 86400000);
const arrow = d => Math.abs(d) < 0.05
  ? '<span class="muted">–</span>'
  : `<span class="${d > 0 ? "up" : "down"}">${d > 0 ? "▲" : "▼"} ${Math.abs(d).toFixed(1)}</span>`;
const pp = v => v == null ? "–" : Math.abs(v) < 0.05
  ? '<span class="muted">0.0 pp</span>'
  : `<span class="${sign(v)}">${v > 0 ? "+" : ""}${v.toFixed(1)} pp</span>`;

function table(headers, rows, empty) {
  if (!rows.length) return `<p class="muted note">${esc(empty)}</p>`;
  const head = headers.map(([text, cls = ""]) => `<th class="${cls}">${text}</th>`).join("");
  const body = rows.map(row => `<tr>${row.map(([html, cls = ""]) => `<td class="${cls}">${html}</td>`).join("")}</tr>`).join("");
  return `<div class="scroll"><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
}

const card = (title, value, sub = "", cls = "") =>
  `<div class="card ${cls}"><div class="label">${esc(title)}</div><div class="value">${esc(value)}</div><div class="sub">${sub}</div></div>`;

function renderSourceFreshness() {
  const date = value => value ? esc(value) : "No data";
  const importedAt = value => value
    ? esc(new Date(value).toLocaleString(undefined, {
      year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
    }))
    : '<span class="muted">Not recorded yet</span>';
  const sources = DATA.source_freshness;
  const rows = [
    [["Broker activity"], [date(sources.broker.data_through)], [importedAt(sources.broker.last_import_at)]],
    [["Closing prices"], [date(sources.prices.data_through)], [importedAt(sources.prices.last_import_at)]],
    [["Tracked updates"], [date(sources.updates.data_through)], [importedAt(sources.updates.last_import_at)]],
  ];
  $("source-freshness").innerHTML = table(
    [["Source"], ["Data through"], ["Last import run"]], rows, "No data sources."
  );
}

// Tracked weights and personal weights share one shape: Map(ticker -> weight) or null when unknown.
const trackedPositions = t => t.categories.flatMap(c => c.positions.map(p => ({ ...p, category: c.name })));
const trackedInvested = t => trackedPositions(t).reduce((sum, p) => sum + p.weight_pct, 0);
function trackedWeights(t) {
  const weights = new Map();
  for (const p of trackedPositions(t)) weights.set(p.ticker, (weights.get(p.ticker) || 0) + p.weight_pct);
  return weights;
}
const weightsFor = (p, personal) => personal
  ? (p.personal?.available ? new Map(Object.entries(p.personal.weights)) : null)
  : (p.tracked ? trackedWeights(p.tracked) : null);
const cashFor = (p, personal) => personal
  ? (p.personal?.available ? p.personal.cash_pct : null)
  : (p.tracked ? p.tracked.cash_pct : null);
const investedFor = (p, personal) => personal
  ? (p.personal?.available ? p.personal.stocks_pct : null)
  : (p.tracked ? trackedInvested(p.tracked) : null);

let mode = DATA.has_portfolio ? "personal" : "tracked";
const showAll = { tracked: false, personal: false };
const pageSize = 20;
const pages = { trades: 0, flows: 0, events: 0 };

function paged(name, items) {
  const count = items.length;
  const last = Math.max(0, Math.ceil(count / pageSize) - 1);
  pages[name] = Math.min(pages[name], last);
  const start = pages[name] * pageSize;
  const label = { trades: "trades", flows: "deposits and withdrawals", events: "other cash events" }[name];
  const controls = count <= pageSize ? "" :
    `<div class="pagination" aria-label="${label} pagination"><button type="button" aria-label="Previous ${label} page" data-page="${name}" data-step="-1"` +
    `${pages[name] === 0 ? " disabled" : ""}>Previous</button>` +
    `<span>${start + 1}–${Math.min(start + pageSize, count)} of ${count}</span>` +
    `<button type="button" aria-label="Next ${label} page" data-page="${name}" data-step="1"` +
    `${pages[name] === last ? " disabled" : ""}>Next</button></div>`;
  return { items: items.slice(start, start + pageSize), controls };
}

function resetPages() {
  pages.trades = pages.flows = pages.events = 0;
}

let showOptions = true;
try {
  showOptions = localStorage.getItem("stockfolio-options") !== "off";
  showAll.tracked = localStorage.getItem("stockfolio-tickers") === "all";
} catch {}

function renderSummary(p, prev) {
  const cards = [];
  const me = p.personal, t = p.tracked;
  document.body.classList.toggle("paired-summary", Boolean(me && t));
  const vsPrevious = (now, before) => prev && now != null && before != null
    ? `${arrow(now - before)} <span>vs ${esc(label(prev))}</span>` : "";
  const allocationCard = (name, own, model, ownDetails = "", change = "") => card(
    me && t ? `My / tracked ${name}` : me ? `My ${name}` : name,
    me && t ? `${own} / ${model}` : me ? own : model,
    [ownDetails, change ? `${me ? "Tracked: " : ""}${change}` : ""].filter(Boolean).join("<br>"),
  );
  if (me) {
    cards.push(card("My portfolio value", money(me.total_value), `Cash: ${esc(money(me.cash_usd))}`, "primary"));
  }
  if (t) {
    if (me) {
      const age = daysBetween(t.date, p.date);
      cards.push(card("Tracked date", t.date, age ? `${age} days before ${esc(p.date)}` : "same day"));
    }
    cards.push(card("Equity : options", `${t.equity_pct} : ${t.options_pct}`));
  }
  if (me || t) {
    const changed = t && prev?.tracked && prev.tracked.update_id !== t.update_id;
    const trackedStocks = t ? trackedInvested(t) : null;
    cards.push(
      allocationCard("positions", me ? String(me.position_count) : null,
        t ? String(t.positions_count ?? trackedPositions(t).length) : null),
      allocationCard("cash", pct(me?.cash_pct), pct(t?.cash_pct),
        me ? `My cash: ${esc(money(me.cash_usd))}` : "",
        changed ? vsPrevious(t.cash_pct, prev.tracked.cash_pct) : ""),
      allocationCard("stocks", pct(me?.stocks_pct), pct(trackedStocks),
        me ? `My stocks: ${esc(money(me.stocks_usd))}` : "",
        changed ? vsPrevious(trackedStocks, trackedInvested(prev.tracked)) : ""),
    );
  }
  if (me) {
    cards.push(
      card("Realized P&L", money(me.realized_pnl)),
      card("Unrealized P&L", money(me.unrealized_pnl)),
    );
  }
  $("summary").innerHTML = cards.join("");

  const notices = [];
  if (me && me.sec_fees > 0) notices.push(
    `SEC fees through this date: ${money(me.sec_fees)}. Realized P&L excludes these separate fees.`
  );
  if (me) notices.push("Personal report: contains your portfolio and trade history. Do not share.");
  if (me?.warning) notices.push(me.warning);
  if (t && me && daysBetween(t.date, p.date) > DATA.stale_days) {
    notices.push(`The latest tracked update is ${daysBetween(t.date, p.date)} days older than ${p.date}. Its allocation may be out of date.`);
  }
  if (me && !t && DATA.has_updates) notices.push(`No tracked update on or before ${p.date}.`);
  $("notices").innerHTML = notices.map(text => `<p class="warning note">${esc(text)}</p>`).join("");
}

function renderChanges(p, prev) {
  const box = $("changes");
  if (!prev) {
    box.style.gridTemplateColumns = "";
    box.innerHTML = '<p class="muted">No previous date.</p>';
    return;
  }
  const difference = (now, before) => ({
    added: [...now].filter(([ticker]) => !before.has(ticker)),
    removed: [...before].filter(([ticker]) => !now.has(ticker)),
  });
  const column = (title, items, cls) => `<div class="${cls}"><h3>${title} <span class="muted">(${items.length})</span></h3>` +
    (items.length ? `<ul>${items.join("")}</ul>` : '<p class="muted">None</p>') + "</div>";
  const unavailable = title => `<div><h3>${title}</h3><p class="muted">Not available</p></div>`;
  const added = entries => entries.map(([ticker, weight]) => `<li><b>${esc(ticker)}</b> ${pct(weight)}</li>`);
  const removed = entries => entries.map(([ticker, weight]) => `<li><b>${esc(ticker)}</b> was ${pct(weight)}</li>`);
  const tracked = DATA.has_updates && p.tracked && prev.tracked ? difference(trackedWeights(p.tracked), trackedWeights(prev.tracked)) : null;
  const mineNow = weightsFor(p, true), mineBefore = weightsFor(prev, true);
  const mine = DATA.has_portfolio && mineNow && mineBefore ? difference(mineNow, mineBefore) : null;

  const columns = [];
  if (DATA.has_updates) columns.push(tracked ? column(both ? "New tracked" : "New", added(tracked.added), "new-txt") : unavailable("New tracked"));
  if (DATA.has_portfolio) columns.push(mine ? column(both ? "New mine" : "New", added(mine.added), "new-txt") : unavailable("New mine"));
  if (DATA.has_updates) columns.push(tracked ? column(both ? "Closed tracked" : "Closed", removed(tracked.removed), "down") : unavailable("Closed tracked"));
  if (DATA.has_portfolio) columns.push(mine ? column(both ? "Closed mine" : "Closed", removed(mine.removed), "down") : unavailable("Closed mine"));
  box.style.gridTemplateColumns = `repeat(${columns.length}, minmax(0, 1fr))`;
  box.innerHTML = columns.join("");
}

function renderPositions(p, prev) {
  const t = p.tracked;
  $("positions-panel").hidden = !t;
  $("comparison-note").hidden = !both;
  if (!t) return;
  const now = trackedWeights(t);
  const before = prev?.tracked ? trackedWeights(prev.tracked) : null;
  const comparison = p.comparison;
  const myPositions = new Map((p.personal?.positions ?? []).map(position => [position.ticker, position]));
  const myNow = weightsFor(p, true), myBefore = prev ? weightsFor(prev, true) : null;
  const columns = both ? 8 : 4;
  const rendered = new Set();

  const comparisonCells = ticker => {
    const row = comparison?.rows[ticker];
    if (!row) return '<td class="num">–</td><td class="num delta">–</td><td class="num">–</td><td class="num">–</td>';
    const mine = myPositions.get(ticker);
    const delta = myNow?.has(ticker) && myBefore?.has(ticker) ? arrow(myNow.get(ticker) - myBefore.get(ticker)) : "";
    return `<td class="num">${pct(row.mine)}</td><td class="num delta">${delta}</td>` +
      `<td class="num">${mine ? money(mine.average_cost) : "–"}</td><td class="num">${pp(row.difference)}</td>`;
  };
  const positionRows = position => {
    const options = showOptions ? position.options.map(text => `<span class="opt">${esc(text)}</span>`).join("") : "";
    const first = !rendered.has(position.ticker);
    rendered.add(position.ticker);
    const delta = before?.has(position.ticker) ? arrow(now.get(position.ticker) - before.get(position.ticker)) : "";
    return `<tr class="${options ? "has-opts" : ""}">
      <td class="ticker">${esc(position.ticker)}${position.is_core ? ' <span class="badge core" title="core position">CORE</span>' : ""}${position.is_new ? ' <span class="badge new">NEW</span>' : ""}</td>
      <td class="num">${pct(position.weight_pct)}</td><td class="num delta">${delta}</td>
      <td class="num">${position.share_cost_basis != null ? money(position.share_cost_basis) : position.options_only ? '<span class="muted" title="options only">options</span>' : "–"}</td>
      ${both ? (first ? comparisonCells(position.ticker) : comparisonCells(null)) : ""}
    </tr>` + (options ? `<tr class="opts-row"><td colspan="${columns}">${options}</td></tr>` : "");
  };
  const groups = t.categories.map(category => {
    const total = category.positions.reduce((sum, position) => sum + position.weight_pct, 0);
    return `<tr class="cat"><td colspan="${columns}">${esc(category.name ?? "Uncategorized")} <span class="muted">${pct(category.weight_pct ?? total)}</span></td></tr>` +
      category.positions.map(positionRows).join("");
  }).join("");
  const onlyMine = comparison?.only_mine ?? [];
  const mineRows = onlyMine.length
    ? `<tr class="cat"><td colspan="${columns}">Only mine</td></tr>` + onlyMine.map(ticker =>
      `<tr><td class="ticker">${esc(ticker)}</td><td class="num">–</td><td></td><td></td>${comparisonCells(ticker)}</tr>`).join("")
    : "";
  const widths = both ? [16, 11, 9, 13, 11, 9, 15, 16] : [40, 18, 16, 26];
  const personalHeaders = both
    ? '<th class="num">My<br>weight</th><th class="num">Δ</th><th class="num">My avg<br>cost</th><th class="num">Difference</th>' : "";
  $("categories").innerHTML = `<table><colgroup>${widths.map(w => `<col style="width:${w}%">`).join("")}</colgroup>
    <thead><tr><th>Stock</th><th class="num">${both ? "Tracked<br>weight" : "Weight"}</th><th class="num">Δ</th>
    <th class="num">${both ? "Tracked<br>cost" : "Cost basis"}</th>${personalHeaders}</tr></thead>
    <tbody>${groups}${mineRows}</tbody></table>`;
}

function renderSharePlan(p) {
  const section = $("share-plan-section");
  section.hidden = !both;
  if (!both) return;
  const comparison = p.comparison;
  if (!comparison) {
    $("share-plan").innerHTML = `<p class="muted">${p.tracked
      ? "Estimates need a valuation of your portfolio on this date." : "No tracked update on or before this date."}</p>`;
    return;
  }
  const actions = {
    buy: item => `Buy ${shares(item.change_shares)}`,
    sell: item => `Sell ${shares(Math.abs(Number(item.change_shares)))}`,
  };
  const shareEstimate = item => {
    const holdings = `${esc(item.current_shares)} → ${esc(item.resulting_shares ?? "–")}`;
    const fractionKept = item.resulting_shares != null && /\.\d*[1-9]/.test(item.resulting_shares);
    return holdings + (fractionKept
      ? `<br><span class="muted">Whole-share target: ${shares(item.target_shares)}; fraction kept</span>` : "");
  };
  const suggested = comparison.share_plan.filter(item => item.action === "buy" || item.action === "sell");
  const rows = suggested.map(item => [
    [esc(item.ticker), "ticker"],
    [money(item.current_value), "num"],
    [money(item.target_value), "num"],
    [shareEstimate(item), "num"],
    [item.price == null ? "–" : `$${Number(item.price).toFixed(2)}`, "num"],
    [item.price == null ? "–" : esc(item.price_date), "num"],
    [esc(actions[item.action](item)), `num ${item.action === "buy" ? "up" : item.action === "sell" ? "down" : ""}`],
  ]);
  const unavailable = comparison.share_plan.filter(item => item.action === "not_calculated").map(item => item.ticker);
  const unavailableNote = unavailable.length
    ? `<p class="warning note">No estimate without a closing price: ${esc(unavailable.join(", "))}.</p>` : "";
  const emptyMessage = unavailable.length ? "No suggestions from the available prices." : "No suggested changes.";
  $("share-plan").innerHTML = table([
    ["Ticker"], ["Current<br>value", "num"], ["Target<br>value", "num"], ["Shares<br>current → after action", "num"],
    ["Close<br>price", "num"], ["Price<br>date", "num"], ["Estimated<br>action", "num"],
  ], rows, emptyMessage) + unavailableNote;
}

function renderHistory(selected) {
  const personal = mode === "personal";
  const historyTable = $("history");
  const visibleWidth = $("history-scroll").clientWidth;
  const tickerWidth = 70;
  const dateWidth = Math.max(40, (visibleWidth - tickerWidth) / 13);
  const weights = points.map(p => weightsFor(p, personal));
  const current = weights[selected] ?? new Map();
  const previous = selected > 0 ? weights[selected - 1] ?? new Map() : new Map();
  const purchases = new Map();
  if (personal) {
    for (const trade of DATA.ledger.trades) {
      if (trade.side !== "BUY") continue;
      const pointIndex = points.findIndex((point, index) =>
        trade.date <= point.date && (index === 0 ? trade.date === point.date : trade.date > points[index - 1].date)
      );
      if (pointIndex < 0) continue;
      const byPoint = purchases.get(trade.ticker) ?? new Map();
      const trades = byPoint.get(pointIndex) ?? [];
      trades.push(trade);
      byPoint.set(pointIndex, trades);
      purchases.set(trade.ticker, byPoint);
    }
  }
  $("purchase-mark-description").hidden = !personal;
  // Current positions first, then those closed on the selected date, then the rest.
  const rank = ticker => current.has(ticker) ? 0 : previous.has(ticker) ? 1 : 2;
  const weightOf = ticker => current.get(ticker) ?? previous.get(ticker) ?? 0;
  const tickers = [...new Set(weights.flatMap(m => m ? [...m.keys()] : []))]
    .filter(ticker => showAll[mode] || rank(ticker) < 2)
    .sort((a, b) => rank(a) - rank(b) || weightOf(b) - weightOf(a) || a.localeCompare(b));
  const max = weights.reduce((maximum, m) => {
    if (m) for (const value of m.values()) maximum = Math.max(maximum, value);
    return maximum;
  }, 1);
  const sel = i => i === selected ? "sel" : "";
  const head = `<tr><th>Date</th>${points.map((p, i) =>
    `<th class="num ${sel(i)}" data-i="${i}" title="${esc(p.date)}"><span class="date-btn">${esc(label(p))}</span></th>`).join("")}</tr>`;
  const cash = `<tr class="cash"><td>Cash</td>${points.map((p, i) => {
    const value = cashFor(p, personal);
    return `<td class="num ${sel(i)}"${value == null ? ' title="not available"' : ""}>${value == null ? "–" : value.toFixed(1)}</td>`;
  }).join("")}</tr>`;
  const rows = tickers.map(ticker => `<tr class="${weights[selected] == null || current.has(ticker) ? "" : "closed"}"><td class="ticker">${esc(ticker)}</td>${weights.map((m, i) => {
    if (!m) return `<td class="num ${sel(i)}" title="not available">–</td>`;
    const weight = m.get(ticker);
    const knownBefore = i > 0 && weights[i - 1] != null;
    const before = knownBefore ? weights[i - 1].get(ticker) : undefined;
    const buyTrades = purchases.get(ticker)?.get(i) ?? [];
    const buyDescription = buyTrades.map(trade => `${shares(trade.quantity)} on ${trade.date}`).join("; ");
    const buyMark = buyTrades.length
      ? `<span class="history-buy" role="img" aria-label="Bought ${esc(buyDescription)}" title="Bought ${esc(buyDescription)}"></span>`
      : "";
    if (i === selected && weight == null && before != null) {
      return `<td class="removed ${sel(i)}" title="closed (was ${pct(before)})">&times;</td>`;
    }
    const isNew = i === selected && weight != null && knownBefore && before == null;
    const alpha = weight ? 0.08 + 0.82 * weight / max : 0;
    const title = [isNew ? "new position" : "", buyDescription ? `Bought ${buyDescription}` : ""].filter(Boolean).join("; ");
    return `<td class="num ${sel(i)} ${alpha > 0.5 ? "dark" : ""} ${isNew ? "new" : ""}"${title ? ` title="${esc(title)}"` : ""}` +
      ` style="background:rgb(var(--heat-rgb) / calc(${alpha.toFixed(2)} * var(--heat-max)))">${weight == null ? "" : weight.toFixed(1)}${buyMark}</td>`;
  }).join("")}</tr>`).join("");
  historyTable.style.width = `${Math.max(visibleWidth, tickerWidth + dateWidth * points.length)}px`;
  historyTable.innerHTML = `<colgroup><col style="width:${tickerWidth}px">${points.map(() => `<col style="width:${dateWidth}px">`).join("")}</colgroup>` +
    `<thead>${head}</thead><tbody>${cash}${rows}</tbody>`;
}

function renderChart(selected) {
  const personal = mode === "personal";
  const historyTable = $("history");
  const columns = [...historyTable.querySelectorAll("th[data-i]")];
  const W = historyTable.offsetWidth, H = 160, T = 10, B = 10;
  const left = historyTable.querySelector("th").offsetWidth;
  const series = [
    { name: "Invested", cls: "invested", color: "var(--c-invested)", values: points.map(p => investedFor(p, personal)) },
    { name: "Cash", cls: "cash", color: "var(--c-cash)", values: points.map(p => cashFor(p, personal)) },
  ];
  const all = series.flatMap(s => s.values).filter(v => v != null).concat(0);
  const low = all.reduce((a, b) => Math.min(a, b)), high = all.reduce((a, b) => Math.max(a, b));
  // Chart points sit exactly above the centres of the table columns below.
  const x = i => columns[i].offsetLeft + columns[i].offsetWidth / 2;
  const y = v => T + (high - v) / (high - low || 1) * (H - T - B);
  let svg = "", axis = "";
  for (const v of new Set([low, 0, high])) {
    svg += `<line x1="${left}" x2="${W}" y1="${y(v)}" y2="${y(v)}" class="grid"/>`;
    axis += `<text x="${left - 6}" y="${y(v) + 4}" text-anchor="end">${v.toFixed(0)}%</text>`;
  }
  svg += `<line x1="${x(selected)}" x2="${x(selected)}" y1="0" y2="${H}" class="cursor"/>`;
  for (const s of series) {
    const segments = [[]];
    s.values.forEach((v, i) => {
      if (v != null) segments[segments.length - 1].push({ x: x(i), y: y(v), v, i });
      else if (segments[segments.length - 1].length) segments.push([]);
    });
    for (const segment of segments.filter(segment => segment.length)) {
      svg += `<polyline class="${s.cls}" fill="none" style="stroke:${s.color}" stroke-width="2" points="${segment.map(pt => `${pt.x},${pt.y}`).join(" ")}"/>`;
      svg += segment.map(pt => `<circle cx="${pt.x}" cy="${pt.y}" r="3" style="fill:${s.color}"><title>${esc(s.name)} ${esc(points[pt.i].date)}: ${pt.v.toFixed(1)}%</title></circle>`).join("");
    }
  }
  // The y axis sticks to the left like the ticker column and covers the chart while scrolling.
  $("chart").innerHTML = `<div class="chart-wrap" style="width:${W}px; height:${H}px">` +
    `<svg width="${W}" height="${H}" class="chart plot">${svg}</svg>` +
    `<div class="chart-axis" style="width:${left}px"><svg width="${left}" height="${H}" class="chart">${axis}</svg></div></div>`;
  $("bar-inner").style.width = `${W}px`;
  $("legend").innerHTML = series.map(s => `<span><i style="background:${s.color}"></i>${esc(s.name)}</span>`).join("");
}

function renderOpenPositions(p) {
  // what I paid, the price now, what it is worth now, the gain on paper and the share of the portfolio
  const trackedTickers = p.tracked ? trackedWeights(p.tracked) : null;
  const rows = p.personal.positions.map(position => {
    const onlyMine = trackedTickers != null && !trackedTickers.has(position.ticker);
    return [
      [`<span class="position-label">${esc(position.ticker)}${onlyMine ? '<span class="badge position-status only-mine">Only mine</span>' : ""}</span>`, "ticker"],
      [shares(position.shares), "num"],
      [money(position.average_cost), "num"],
      [money(position.cost_basis), "num"],
      [position.close == null ? "–" : `$${esc(position.close)}`, "num"],
      [esc(position.price_date ?? "–")],
      [money(position.value), "num"],
      [money(position.pnl), `num ${sign(position.pnl)}`],
      [position.weight == null ? "–" : `${position.weight.toFixed(2)}%`, "num"],
    ];
  });
  $("open-positions").innerHTML = table([
    ["Ticker"], ["Shares", "num"], ["Unit cost", "num"], ["Cost basis", "num"], ["Close price", "num"], ["Price date"],
    ["Market value", "num"], ["Unrealized P&amp;L", "num"], ["Weight", "num"],
  ], rows, "No open positions.");
}

function renderTrades(index) {
  const day = points[index].date;
  const previousDay = index > 0 ? points[index - 1].date : null;
  const upToDay = DATA.ledger.trades.filter(trade => trade.date <= day);
  const select = $("trade-ticker");
  const chosen = select.value;
  const tickers = [...new Set(upToDay.map(trade => trade.ticker))].sort();
  select.innerHTML = '<option value="">All stocks</option>' + tickers.map(t => `<option value="${esc(t)}">${esc(t)}</option>`).join("");
  if (tickers.includes(chosen)) select.value = chosen;
  const sincePrevious = $("trade-period").value === "previous";
  if (sincePrevious && !previousDay) {
    $("trades").innerHTML = '<p class="muted note">There is no previous date to define this period.</p>';
    return;
  }
  const shown = upToDay
    .filter(trade => (!sincePrevious || trade.date > previousDay) && (!select.value || trade.ticker === select.value))
    .reverse();
  const totals = shown.reduce((result, trade) => {
    if (trade.side === "BUY") result.buy += trade.amount;
    if (trade.side === "SELL") result.sell += trade.amount;
    result.realized += trade.realized_pnl ?? 0;
    return result;
  }, { buy: 0, sell: 0, realized: 0 });
  const period = sincePrevious ? `<p class="muted note">After ${esc(previousDay)} through ${esc(day)} (inclusive).</p>` : "";
  const page = paged("trades", shown);
  $("trades").innerHTML = period +
    `<div class="trade-totals"><span>Total purchases: <strong>${money(totals.buy)}</strong></span>` +
    `<span>Total sales: <strong>${money(totals.sell)}</strong></span>` +
    `<span>Realized P&amp;L (FIFO): <strong class="${sign(totals.realized)}">${money(totals.realized)}</strong></span></div>` +
    '<p class="muted note">Totals cover all filtered trades, across all pages. Purchases include fees; sales are after fees. ' +
    "Realized P&amp;L = proceeds after fees − the cost of the oldest remaining purchase lots sold (FIFO). " +
    "Times use the offset recorded for each trade.</p>" +
    table([["Time"], ["Ticker"], ["Side"], ["Shares", "num"], ["Price", "num"], ["Fee", "num"], ["Total", "num"],
      ["Realized P&amp;L (FIFO)", "num"]],
      page.items.map(trade => [
        [esc(trade.time)], [esc(trade.ticker), "ticker"], [trade.side === "BUY" ? "Buy" : "Sell"],
        [shares(trade.quantity), "num"], [`$${esc(trade.price)}`, "num"], [money(trade.fee), "num"], [money(trade.amount), "num"],
        trade.realized_pnl == null ? ["", "num"] : [money(trade.realized_pnl), `num ${sign(trade.realized_pnl)}`],
      ]),
      sincePrevious ? "No trades in this period." : "No trades through the selected date.") + page.controls;
}

function renderCashFlows(day) {
  const flows = DATA.ledger.cash_flows.filter(flow => flow.date <= day).reverse();
  const events = (DATA.ledger.cash_events ?? []).filter(event => event.date <= day).reverse();
  const flowPage = paged("flows", flows), eventPage = paged("events", events);
  $("cash-flows").innerHTML = table([["Date"], ["Type"], ["Amount", "num"]],
    flowPage.items.map(flow => [[esc(flow.date)], [flow.type === "DEPOSIT" ? "Deposit" : "Withdrawal"], [money(flow.amount), "num"]]),
    "No deposits or withdrawals through the selected date.") + flowPage.controls +
    (events.length ? '<h3>Other cash events</h3>' + table([["Date"], ["Type"], ["Amount", "num"]],
      eventPage.items.map(event => [[esc(event.date)], [esc(event.type)], [money(event.amount), "num"]])) +
      eventPage.controls : "");
}

function renderValueChart(day) {
  const history = DATA.value_history.filter(point => point.date <= day);
  const valued = history.filter(point => !point.missing);
  if (!valued.length) {
    $("value-history").innerHTML = '<p class="muted note">No valued dates through the selected date.</p>';
    return;
  }
  const series = [["Portfolio value", "total"], ["Stocks", "stocks"], ["Cash", "cash"]];
  let low = 0, high = -Infinity;
  for (const point of valued) for (const [, key] of series) {
    low = Math.min(low, point[key]);
    high = Math.max(high, point[key]);
  }
  if (high === low) high = low + 1;
  const height = 220, pad = 10;
  const first = Date.parse(history[0].date), span = Date.parse(history[history.length - 1].date) - first;
  const x = point => span === 0 ? 50 : 1 + 98 * (Date.parse(point.date) - first) / span;
  const y = amount => pad + (high - amount) / (high - low) * (height - 2 * pad);
  const ticks = [low, (low + high) / 2, high];
  let svg = ticks.map(tick => `<line class="grid" x1="0" x2="100%" y1="${y(tick).toFixed(1)}" y2="${y(tick).toFixed(1)}"></line>`).join("");
  for (const [name, key] of series) {
    history.forEach((point, i) => {
      const before = history[i - 1];
      if (i && !point.missing && !before.missing) {
        svg += `<line class="series ${key}" x1="${x(before).toFixed(2)}%" y1="${y(before[key]).toFixed(1)}" x2="${x(point).toFixed(2)}%" y2="${y(point[key]).toFixed(1)}"></line>`;
      }
    });
    if (valued.length <= 90) {
      svg += valued.map(point => `<circle class="${key}" cx="${x(point).toFixed(2)}%" cy="${y(point[key]).toFixed(1)}" r="3">` +
        `<title>${esc(point.date)} · ${esc(name)}: ${esc(money(point[key]))}</title></circle>`).join("");
    }
  }
  const yLabels = ticks.map(tick => `<span style="top:${y(tick).toFixed(1)}px">${Math.round(tick).toLocaleString("en-US")}</span>`).join("");
  const step = Math.max(1, Math.floor((history.length + 4) / 6));
  const labelled = history.filter((_, i) => i % step === 0);
  if (labelled[labelled.length - 1] !== history[history.length - 1]) labelled.push(history[history.length - 1]);
  const xLabels = labelled.map(point => `<span style="left:${x(point).toFixed(2)}%">${esc(point.date)}</span>`).join("");
  const legend = series.map(([name, key]) => `<li><span class="swatch ${key}"></span>${esc(name)}</li>`).join("");
  const missing = history.filter(point => point.missing).map(point => point.date);
  $("value-history").innerHTML = `<ul class="value-legend">${legend}</ul><div class="value-chart"><div class="y-axis">${yLabels}</div>` +
    `<svg role="img" aria-label="Portfolio, stock and cash value in USD" height="${height}">${svg}</svg>` +
    `<div class="x-axis">${xLabels}</div></div>` +
    (missing.length ? `<p class="muted note">No point for ${esc(missing.join(", "))}: missing closing price for an open position.</p>` : "");
}

function renderPriceChart(day) {
  const purchases = DATA.ledger.trades.filter(trade => trade.side === "BUY" && trade.date <= day);
  const tickers = [...new Set(purchases.map(trade => trade.ticker))].sort();
  const select = $("price-ticker");
  const chosen = select.value;
  select.innerHTML = tickers.map(t => `<option value="${esc(t)}">${esc(t)}</option>`).join("");
  if (tickers.includes(chosen)) select.value = chosen;
  if (!tickers.length) {
    $("price-chart").innerHTML = '<p class="muted note">No purchases through this date.</p>';
    return;
  }
  const ticker = select.value;
  const prices = DATA.prices.filter(price => price.ticker === ticker && price.date <= day);
  const buys = purchases.filter(trade => trade.ticker === ticker);
  let first = Infinity, last = -Infinity, low = Infinity, high = -Infinity;
  for (const group of [prices, buys]) for (const item of group) {
    const time = Date.parse(item.date), value = Number(item.price);
    first = Math.min(first, time); last = Math.max(last, time);
    low = Math.min(low, value); high = Math.max(high, value);
  }
  if (low === high) { low = Math.max(0, low * 0.95); high *= 1.05; }
  const width = 900, height = 260, left = 75, right = 18, top = 18, bottom = 35;
  const x = item => first === last ? (left + width - right) / 2
    : left + (Date.parse(item.date) - first) / (last - first) * (width - left - right);
  const y = value => top + (high - value) / (high - low) * (height - top - bottom);
  const grid = [low, (low + high) / 2, high].map(v =>
    `<line class="grid" x1="${left}" x2="${width - right}" y1="${y(v)}" y2="${y(v)}"/>` +
    `<text x="${left - 8}" y="${y(v) + 4}" text-anchor="end">$${v.toFixed(2)}</text>`).join("");
  const line = prices.length > 1
    ? `<polyline class="market-line" points="${prices.map(price => `${x(price)},${y(Number(price.price))}`).join(" ")}"/>` : "";
  const closePoint = prices.length === 1
    ? `<circle class="market-point" cx="${x(prices[0])}" cy="${y(Number(prices[0].price))}" r="3">` +
      `<title>${esc(prices[0].date)} close: $${esc(prices[0].price)}</title></circle>`
    : "";
  const dots = buys.map(trade => `<circle class="purchase-point" cx="${x(trade)}" cy="${y(Number(trade.price))}" r="6">` +
    `<title>${esc(trade.time)}: bought ${esc(trade.quantity)} at $${esc(trade.price)}; fee ${esc(money(trade.fee))}</title></circle>`).join("");
  const iso = time => new Date(time).toISOString().slice(0, 10);
  $("price-chart").innerHTML =
    `<svg class="price-chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="Closing and purchase prices for ${esc(ticker)}">` +
    `${grid}${line}${closePoint}${dots}<text x="${left}" y="${height - 8}">${iso(first)}</text>` +
    `<text x="${width - right}" y="${height - 8}" text-anchor="end">${iso(last)}</text></svg>` +
    (prices.length ? "" : '<p class="warning note">No closing prices for this stock through this date.</p>');
}

function renderParseWarnings() {
  const section = $("parse-warnings");
  section.hidden = !DATA.warnings.length;
  section.innerHTML = `<details><summary class="warning">Unrecognized lines in updates (${DATA.warnings.length})</summary>` +
    `<ul class="muted">${DATA.warnings.map(text => `<li>${esc(text)}</li>`).join("")}</ul></details>`;
}

const pointSelect = $("point");
const scrollers = ["chart-scroll", "bar-scroll", "history-scroll"].map($);
const setScroll = left => scrollers.forEach(el => { el.scrollLeft = left; });
for (const el of scrollers) {
  el.addEventListener("scroll", () => scrollers.forEach(other => {
    if (other.scrollLeft !== el.scrollLeft) other.scrollLeft = el.scrollLeft;
  }));
}
// The selected date ends at the right edge; the browser clamps scrollLeft.
function scrollToPoint(i) {
  const th = $("history").querySelector(`th[data-i="${i}"]`);
  setScroll(th.offsetLeft + th.offsetWidth - $("history-scroll").clientWidth);
}

function render({ keepScroll = false } = {}) {
  const i = Number(pointSelect.value);
  const p = points[i], prev = points[i - 1];
  const scrollLeft = $("history-scroll").scrollLeft;
  renderSummary(p, prev);
  renderChanges(p, prev);
  renderPositions(p, prev);
  renderSharePlan(p);
  renderHistory(i);
  renderChart(i);
  if (DATA.has_portfolio) {
    renderOpenPositions(p);
    renderTrades(i);
    renderCashFlows(p.date);
    renderValueChart(p.date);
    renderPriceChart(p.date);
  }
  if (keepScroll) setScroll(scrollLeft); else scrollToPoint(i);
}

function updateToggles() {
  $("options-toggle").textContent = showOptions ? "on" : "off";
  $("options-toggle").setAttribute("aria-pressed", String(showOptions));
  $("ticker-filter").textContent = showAll[mode] ? "all" : "current";
  $("show-tracked").setAttribute("aria-pressed", String(mode === "tracked"));
  $("show-personal").setAttribute("aria-pressed", String(mode === "personal"));
}

$("options-toggle").addEventListener("click", () => {
  showOptions = !showOptions;
  try { localStorage.setItem("stockfolio-options", showOptions ? "on" : "off"); } catch {}
  updateToggles();
  render({ keepScroll: true });
});
$("ticker-filter").addEventListener("click", () => {
  showAll[mode] = !showAll[mode];
  if (mode === "tracked") {
    try { localStorage.setItem("stockfolio-tickers", showAll.tracked ? "all" : "current"); } catch {}
  }
  updateToggles();
  render({ keepScroll: true });
});
for (const [id, value] of [["show-tracked", "tracked"], ["show-personal", "personal"]]) {
  $(id).addEventListener("click", () => { mode = value; updateToggles(); render(); });
}
$("trade-ticker").addEventListener("change", () => { pages.trades = 0; renderTrades(Number(pointSelect.value)); });
$("trade-period").addEventListener("change", () => { pages.trades = 0; renderTrades(Number(pointSelect.value)); });
for (const id of ["trades", "cash-flows"]) {
  $(id).addEventListener("click", event => {
    const button = event.target.closest("button[data-page]");
    if (!button) return;
    pages[button.dataset.page] += Number(button.dataset.step);
    if (id === "trades") renderTrades(Number(pointSelect.value));
    else renderCashFlows(points[Number(pointSelect.value)].date);
  });
}
$("price-ticker").addEventListener("change", () => renderPriceChart(points[Number(pointSelect.value)].date));
pointSelect.addEventListener("change", () => { resetPages(); render(); });
$("history").addEventListener("click", event => {
  const th = event.target.closest("th[data-i]");
  if (!th) return;
  const top = th.getBoundingClientRect().top;
  pointSelect.value = th.dataset.i;
  resetPages();
  render({ keepScroll: true });
  window.scrollBy(0, $("history").querySelector(`th[data-i="${th.dataset.i}"]`).getBoundingClientRect().top - top);
});
window.addEventListener("resize", () => {
  const i = Number(pointSelect.value);
  renderHistory(i);
  renderChart(i);
  scrollToPoint(i);
});
// Fonts may change the table width after loading.
window.addEventListener("load", () => {
  const i = Number(pointSelect.value);
  renderChart(i);
  scrollToPoint(i);
});

$("title").textContent = DATA.title;
$("generated").textContent = DATA.generated_at;
document.title = `Stockfolio – ${DATA.title}`;
document.body.classList.toggle("personal", DATA.has_portfolio);
renderSourceFreshness();
for (const section of document.querySelectorAll(".personal-sections")) section.hidden = !DATA.has_portfolio;
$("allocation-toggle").hidden = !both;
$("allocation-heading").textContent = both ? "Allocation history" : DATA.has_updates ? "Tracked allocation history" : "My allocation history";
points.forEach((p, i) => pointSelect.add(new Option(p.is_today ? `${p.date} (today)` : p.date, i), 0));
pointSelect.value = points.length - 1;
updateToggles();
renderParseWarnings();
render();
