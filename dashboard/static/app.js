// Stock-AI dashboard. Plain JS, no framework, no build step.
// SECURITY: headlines and names come from outside sources, so every string we
// put on the page goes through esc() first (prevents HTML/script injection).

const $ = (sel) => document.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (n) => (n == null ? "n/a" : (n < 0 ? "-$" : "$") +
  Math.abs(n).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
// Gains/losses never rely on color alone: sign + arrow too (colorblind-friendly).
const signed = (n, suffix = "%") => n == null ? '<span class="muted">n/a</span>'
  : `<span class="${n > 0 ? "up" : n < 0 ? "down" : ""}">${n > 0 ? "\u25B2 +" : n < 0 ? "\u25BC " : ""}${
      suffix === "$" ? money(n) : n.toFixed(2) + suffix}</span>`;
const pct = (n) => (n == null ? "n/a" : n.toFixed(1) + "%");

function toast(msg, isErr = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast show" + (isErr ? " err" : "");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.className = "toast"), 2600);
}

async function api(path, opts = {}) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  const isJson = (res.headers.get("content-type") || "").includes("json");
  const body = isJson ? await res.json() : await res.text();
  if (!res.ok) {
    const d = isJson ? body.detail : body;
    throw new Error(Array.isArray(d) ? d.map((x) => x.msg).join("; ") : d || res.statusText);
  }
  return body;
}

// ---------- tabs ----------
document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === b));
  document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("hidden", p.id !== "tab-" + b.dataset.tab));
  ({ alerts: loadAlerts, experiment: loadExperiment, trades: loadTrades })[b.dataset.tab]();
}));

// ---------- header ----------
async function loadStatus() {
  try {
    const s = await api("/api/status");
    $("#status").textContent = `Watching ${s.watchlist} stocks \u00b7 ${s.alerts} alert(s) so far \u00b7 last run: ${s.last_run || "not yet"}`;
  } catch (e) { $("#status").textContent = "Couldn't reach the server"; }
}

// ---------- alerts ----------
let alertFilter = "";
document.querySelectorAll("#alertFilters .chip").forEach((c) => c.addEventListener("click", () => {
  document.querySelectorAll("#alertFilters .chip").forEach((x) => x.classList.toggle("active", x === c));
  alertFilter = c.dataset.f;
  loadAlerts();
}));

async function loadAlerts() {
  const box = $("#alerts");
  try {
    const rows = await api("/api/alerts" + (alertFilter ? "?classification=" + alertFilter : ""));
    if (!rows.length) {
      box.innerHTML = `<div class="empty">No alerts yet. The scan runs weekdays at 5:00 AM PT; a stock has to drop 4%+ to show up here.</div>`;
      return;
    }
    box.innerHTML = rows.map(alertCard).join("");
  } catch (e) { box.innerHTML = `<div class="empty">Error: ${esc(e.message)}</div>`; }
}

function alertCard(a) {
  const cls = a.classification || "none";
  const label = a.classification ? `${a.classification.replace("_", " ")} \u00b7 ${Math.round(a.confidence * 100)}%` : "not classified";
  const m = [
    a.pe != null && `P/E ${a.pe}`,
    a.revenue_growth != null && `Rev growth ${a.revenue_growth}%`,
    a.debt_to_equity != null && `Debt/equity ${a.debt_to_equity}`,
    a.market_cap != null && `Mkt cap $${Math.round(a.market_cap / 1000).toLocaleString()}B`,
  ].filter(Boolean).map(esc).join("</span><span>");
  const arts = (a.articles || []).map((x) =>
    `<li><a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer">${esc(x.headline)}</a>
       <span class="muted">\u2014 ${esc(x.source)}, ${esc(x.published_at)}</span></li>`).join("");
  return `<div class="card">
    <div class="card-top">
      <span class="ticker">${esc(a.ticker)}</span>
      <span class="company">${esc((a.names || [])[0] || "")}</span>
      <span class="drop down">\u25BC ${Math.abs(a.drop_pct).toFixed(2)}%</span>
      <span class="badge b-${esc(cls)}">${esc(label)}</span>
      <span class="badge b-tier">${esc(a.tier)}</span>
      <span class="muted small">${esc(a.run_date)} \u00b7 ${a.prev_close.toFixed(2)} \u2192 ${a.price.toFixed(2)}</span>
    </div>
    ${a.catalyst ? `<div class="catalyst">${esc(a.catalyst)}</div>` : ""}
    ${m ? `<div class="metrics"><span>${m}</span></div>` : ""}
    ${a.reasoning ? `<details><summary>Gemini's reasoning</summary><p>${esc(a.reasoning)}</p></details>` : ""}
    ${arts ? `<details><summary>${a.articles.length} article(s)</summary><ul class="articles">${arts}</ul></details>` : ""}
    <div class="actions">
      <button class="btn small" onclick="copyPrompt(${a.id})">Copy prompt for Claude</button>
      <button class="btn small ghost" onclick="tradeFromAlert('${esc(a.ticker)}', ${a.id})">Paper trade this</button>
    </div>
  </div>`;
}

async function copyPrompt(id) {
  try {
    const text = await api(`/api/alerts/${id}/prompt`);
    try { await navigator.clipboard.writeText(text); }
    catch {                                     // fallback for older browsers
      const ta = Object.assign(document.createElement("textarea"), { value: text });
      document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove();
    }
    toast("Copied. Paste it into Claude for a blind second opinion.");
  } catch (e) { toast(e.message, true); }
}

function tradeFromAlert(ticker, alertId) {
  document.querySelector('.tab[data-tab="trades"]').click();
  const f = $("#tradeForm");
  f.ticker.value = ticker;
  f.alert_id.value = alertId;
  f.amount.focus();
}

// ---------- experiment ----------
async function loadExperiment() {
  try {
    const rows = await api("/api/performance");
    $("#perfTable").innerHTML = `<tr><th>Account</th><th class="num">Value</th><th class="num">Account %</th>
      <th class="num">Per trade %</th><th class="num">Trades</th><th class="num">Open</th><th class="num">Win rate</th>
      <th class="num">SPY same period</th><th class="num">vs SPY</th></tr>` +
      rows.map((r) => `<tr class="${r.is_bot ? "bot-row" : ""}">
        <td>${esc(r.name)}<span class="rule">${esc(r.rule)}${r.since ? " \u00b7 since " + esc(r.since) : ""}</span></td>
        <td class="num">${money(r.value)}</td><td class="num">${signed(r.account_pct)}</td>
        <td class="num">${signed(r.avg_trade_pct)}</td><td class="num">${r.trades}</td><td class="num">${r.open}</td>
        <td class="num">${pct(r.win_rate)}</td><td class="num">${signed(r.spy_pct_same_period)}</td>
        <td class="num">${signed(r.beat_spy)}</td></tr>`).join("");
    const tiers = rows.filter((r) => r.is_bot);
    $("#tierTable").innerHTML = `<tr><th>Bot</th><th class="num">Core trades</th><th class="num">Core per trade %</th>
      <th class="num">Core win</th><th class="num">Extended trades</th><th class="num">Extended per trade %</th>
      <th class="num">Extended win</th></tr>` +
      tiers.map((r) => {
        const c = r.by_tier.core || {}, x = r.by_tier.extended || {};
        return `<tr class="bot-row"><td>${esc(r.name)}</td>
          <td class="num">${c.trades || 0}</td><td class="num">${signed(c.avg_trade_pct)}</td><td class="num">${pct(c.win_rate)}</td>
          <td class="num">${x.trades || 0}</td><td class="num">${signed(x.avg_trade_pct)}</td><td class="num">${pct(x.win_rate)}</td></tr>`;
      }).join("");
  } catch (e) { $("#perfTable").innerHTML = `<tr><td>Error: ${esc(e.message)}</td></tr>`; }
}

// ---------- my trades ----------
let accounts = [];

async function loadTrades() {
  accounts = (await api("/api/accounts")).filter((a) => !a.is_bot);
  const sel = $("#acctSelect"), keep = sel.value;
  sel.innerHTML = accounts.map((a) => `<option value="${a.id}">${esc(a.name)}</option>`).join("");
  if (keep && accounts.some((a) => String(a.id) === keep)) sel.value = keep;
  const s = await api("/api/settings");
  $("#taxForm").st.value = (s.st_tax_rate * 100).toFixed(1);
  $("#taxForm").lt.value = (s.lt_tax_rate * 100).toFixed(1);
  await loadAccount();
}

async function loadAccount() {
  const id = $("#acctSelect").value;
  const a = accounts.find((x) => String(x.id) === id);
  if (!a) return;
  const s = a.summary;
  const stat = (label, v) => `<div class="stat"><div class="label">${label}</div><div class="value">${v}</div></div>`;
  $("#acctStats").innerHTML = [
    stat("Cash", money(s.cash)), stat("In open trades", money(s.open_positions_cost)),
    stat("Realized P/L", signed(s.realized_pl, "$")), stat("Est. tax", money(s.est_tax)),
    stat("After tax", signed(s.after_tax_pl, "$")), stat("Win rate", pct(s.win_rate)),
    stat("Per trade %", signed(s.avg_trade_pct)), stat("vs SPY (same trades)", signed(s.beat_spy_by, "$")),
  ].join("");
  const trades = await api(`/api/accounts/${id}/trades`);
  const open = trades.filter((t) => !t.closed), closed = trades.filter((t) => t.closed);
  $("#openTable").innerHTML = open.length ? `<tr><th>Ticker</th><th>Entry</th><th class="num">Shares</th>
      <th class="num">Price</th><th class="num">Cost</th><th>Notes</th><th></th></tr>` +
    open.map((t) => `<tr><td><b>${esc(t.ticker)}</b></td><td>${esc(t.entry_date)}</td>
      <td class="num">${t.shares.toFixed(4)}</td><td class="num">${money(t.entry_price)}</td><td class="num">${money(t.cost)}</td>
      <td>${esc(t.notes || "")}</td>
      <td><button class="btn small" onclick="closeTrade(${t.id})">Sell</button>
          <button class="btn small danger" onclick="deleteTrade(${t.id})">Delete</button></td></tr>`).join("")
    : `<tr><td class="muted">No open trades.</td></tr>`;
  $("#closedTable").innerHTML = closed.length ? `<tr><th>Ticker</th><th>Held</th><th class="num">P/L</th>
      <th class="num">%</th><th>Term</th><th class="num">SPY same window</th><th></th></tr>` +
    closed.map((t) => `<tr><td><b>${esc(t.ticker)}</b></td><td>${esc(t.entry_date)} \u2192 ${esc(t.exit_date)}</td>
      <td class="num">${signed(t.pl, "$")}</td><td class="num">${signed(t.pl_pct)}</td><td>${esc(t.term)}-term</td>
      <td class="num">${signed(t.spy_pct)}</td>
      <td><button class="btn small danger" onclick="deleteTrade(${t.id})">Delete</button></td></tr>`).join("")
    : `<tr><td class="muted">No closed trades yet.</td></tr>`;
}

$("#acctSelect").addEventListener("change", loadAccount);

$("#newAcctBtn").addEventListener("click", async () => {
  const name = prompt("Account name?");
  if (!name) return;
  const cash = parseFloat(prompt("Starting cash?", "10000"));
  if (!(cash > 0)) return toast("Starting cash must be a positive number", true);
  try {
    const r = await api("/api/accounts", { method: "POST", body: JSON.stringify({ name, starting_cash: cash }) });
    await loadTrades();
    $("#acctSelect").value = r.id;
    await loadAccount();
    toast(`Created "${name}"`);
  } catch (e) { toast(e.message, true); }
});

$("#tradeForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target, btn = f.querySelector("button");
  const body = { account_id: +$("#acctSelect").value, ticker: f.ticker.value, amount: +f.amount.value };
  if (f.entry_date.value) body.entry_date = f.entry_date.value;
  if (f.entry_price.value) body.entry_price = +f.entry_price.value;
  if (f.notes.value) body.notes = f.notes.value;
  if (f.alert_id.value) body.alert_id = +f.alert_id.value;
  btn.disabled = true;
  try {
    const r = await api("/api/trades", { method: "POST", body: JSON.stringify(body) });
    toast(`Bought ${r.shares} ${body.ticker.toUpperCase()} @ ${money(r.entry_price)}`);
    f.reset();
    await loadTrades();
  } catch (e) { toast(e.message, true); }
  btn.disabled = false;
});

async function closeTrade(id) {
  const date = prompt("Sell date (YYYY-MM-DD). Leave blank for today:", "");
  if (date === null) return;
  const price = prompt("Sell price. Leave blank to auto-fill from that day's close:", "");
  if (price === null) return;
  const body = {};
  if (date.trim()) body.exit_date = date.trim();
  if (price.trim()) body.exit_price = +price;
  try {
    const r = await api(`/api/trades/${id}/close`, { method: "POST", body: JSON.stringify(body) });
    toast(`Sold @ ${money(r.exit_price)}`);
    await loadTrades();
  } catch (e) { toast(e.message, true); }
}

async function deleteTrade(id) {
  if (!confirm("Delete this trade? This can't be undone.")) return;
  try { await api(`/api/trades/${id}`, { method: "DELETE" }); await loadTrades(); toast("Deleted"); }
  catch (e) { toast(e.message, true); }
}

$("#taxForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target;
  try {
    await api("/api/settings", { method: "PUT",
      body: JSON.stringify({ st_tax_rate: +f.st.value / 100, lt_tax_rate: +f.lt.value / 100 }) });
    toast("Tax rates saved");
    await loadTrades();
  } catch (e) { toast(e.message, true); }
});

loadStatus();
loadAlerts();
