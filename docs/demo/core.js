// Swarm Tracer core: state, API, formatting, design tokens, chart helpers, entity chips,
// hover cards, the inspector (right top), tabs and the top bar. Views live in views/*.js and
// register themselves in VIEWS; the AI investigator lives in ai.js.
"use strict";
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (n) => (n == null ? "–" : Number(n).toLocaleString());
const pct = (x) => (x == null ? "–" : Math.round(100 * x) + "%");
const short = (a) => String(a ?? "").replace(/\[CREDENTIAL (\d+)\]/g, "cred $1").replace(/^run:/, "run ");
const plural = (n, w, ws) => `${fmt(n)} ${n === 1 ? w : (ws || w + "s")}`;
const human = (s) => String(s ?? "").replace(/_/g, " ");
const VIEWS = {};
const S = { summary: null, tab: "trace", selected: null, chat: [], cache: new Map(),
  unit: "agent", units: null,     // what the app counts by: "agent" (estimated agents, the default) or "token"; units: GET /api/x/units_map
  ev: { q: "", kind: "", intent: "", tag: "", actor: "", hour: "", channels: false, offset: 0 } };

// Static mode (the hosted demo, agenttrace/tools/export_static.py): the export loads static.js before this
// file, and every request is answered from saved JSON files instead of the server. Never set by the server.
const STATIC = window.ST_STATIC || null;
async function api(path, opts) {
  if (STATIC) return STATIC.api(path, opts);
  const r = await fetch(path, opts);
  let data;
  try { data = await r.json(); } catch { throw new Error(`HTTP ${r.status}`); }
  // a failed request, or a reply that is only an error, throws; a state reply that carries an
  // error field alongside its data (load state, live status, compare state) is returned as data
  if (!r.ok || (data.error && Object.keys(data).length === 1)) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}
// A slow request (attribution and the insiders comparison take 10 to 20 s on a large release) shows what it is
// doing and how long it has been going, in the box that will hold the answer.
async function withProgress(host, what, promise, { expect = "" } = {}) {
  const t0 = Date.now();
  const draw = () => { if (host && host.isConnected) host.innerHTML = `<p class="muted" role="status" aria-live="polite">${esc(what)}… ${Math.round((Date.now() - t0) / 1000)} s${expect ? ` (${esc(expect)})` : ""}</p>`; };
  draw();
  const timer = setInterval(draw, 1000);
  try { return await promise; } finally { clearInterval(timer); }
}
// GET once per dataset; views share the result
function cached(path) {
  if (!S.cache.has(path)) S.cache.set(path, api(path).catch((e) => { S.cache.delete(path); throw e; }));
  return S.cache.get(path);
}

// ------------------------------------------------------------------ design tokens
const INK = "#1b2430", QUIET = "#66717d", GRID = "#e8ebef", AXIS = "#a3acb6", CURVE = "#b9bfb7";
const ACCENT = "#2f6fb3", SINGLE = "#4b5157", HARM = "#c2410c", BASE = "#d9822b";   // BASE: the volume baseline, orange as in the report's figures
// one palette per family of things, so the same hue never means two things on one page:
// sign kinds (joint = blue, single = dark grey, baseline = orange), intents (INTENT_PALETTE), place status (purples and greys)
const PALETTE = {
  sign: { joint: ACCENT, single: SINGLE, baseline: BASE },
  intent: ["#2f6fb3", "#e3a43b", "#c2410c", "#0f766e", "#7c4dbd", "#d35400", "#6aa5dc", "#2e9d5b", "#b8579a", "#5d6d7e", "#c9a227"],
  place: { msg: "#6b46c1", quiet: "#cfc3ec", never: "#9d84d6", readonly: "#d9dee4" },
};
const C = {
  ink: INK, quiet: QUIET, grid: GRID, axis: AXIS,
  joint: ACCENT, single: SINGLE, harm: HARM, baseline: BASE,
  actor: "#b7791f", actorBg: "#fdf3e1", place: "#6b46c1", placeBg: "#f1ebfb",
  record: ACCENT, recordBg: "#e8f0fa", program: "#0f766e", programBg: "#e0f2f1", message: ACCENT,
};
// one colour per intent, the same in every view
const INTENT_PALETTE = PALETTE.intent;
function intentColor(name) {
  if (!name || name === "other") return "#cdd3da";
  const order = Object.keys(S.summary?.intents || {}).filter((k) => k !== "other");
  const i = order.indexOf(name);
  return INTENT_PALETTE[(i < 0 ? order.length : i) % INTENT_PALETTE.length];
}
const intentName = (k) => (S.summary?.intent_names?.[k]) || human(k);
const tagName = (k) => (S.summary?.tag_names?.[k]) || human(k);
const isHarm = (k) => (S.summary?.harm_names || []).includes(k);

// ------------------------------------------------------------------ time
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const toTime = (s) => {
  if (s == null || s === "") return null;
  if (typeof s === "number") return s > 1e12 ? s : s * 1000;
  const x = String(s).replace("at or before ", "").replace(" UTC", "").trim();
  const iso = x.length === 13 ? x + ":00" : x.length === 10 ? x + " 00:00" : x;
  const t = Date.parse(iso.replace(" ", "T") + (iso.length <= 16 ? ":00Z" : "Z"));
  return Number.isNaN(t) ? null : t;
};
const sigTime = toTime;
const dayWord = (t) => { const d = new Date(t); return `${MONTHS[d.getUTCMonth()]} ${d.getUTCDate()}`; };
const clock = (t) => new Date(t).toISOString().slice(11, 16);
const when = (t) => (t == null ? "–" : `${dayWord(t)} ${clock(t)}`);
const hoursWord = (h) => (h == null ? "–" : h < 1 ? `${Math.round(h * 60)} min` : h < 48 ? `${(+h).toFixed(1)} h` : `${(h / 24).toFixed(1)} days`);
// a gap between two records: when either time is estimated (dated from timestamps in the code), say "~" and never finer than an hour
const gapWord = (h, estimated) => (h == null ? "–" : !estimated ? hoursWord(h) : h < 1 ? "~ within the hour" : h < 48 ? `~${Math.round(h)} h` : `~${(h / 24).toFixed(1)} days`);
const laterWord = (h, estimated) => (h == null ? "" : estimated ? (h < 1 ? "~ within the hour" : gapWord(h, true) + " later") : h < 1 / 60 ? "under a minute later" : hoursWord(h) + " later");
// ticks at whole days, quarter days or hours, whichever gives 3 to 10 ticks across the span
function timeTicks(t0, t1, maxTicks = 10) {
  const H = 3600e3, span = t1 - t0;
  const D = 24 * H, steps = [15 * 60e3, H, 3 * H, 6 * H, 12 * H, D, 2 * D, 4 * D, 7 * D, 14 * D, 30 * D];
  const step = steps.find((s) => span / s <= maxTicks) || 30 * D;
  const out = [];
  for (let t = Math.ceil(t0 / step) * step; t <= t1; t += step)
    out.push({ t, label: step >= 24 * H || (new Date(t).getUTCHours() === 0 && step > H) ? dayWord(t) : `${dayWord(t)} ${clock(t)}`, day: new Date(t).getUTCHours() === 0 });
  return out;
}
// the dataset's time span, for charts that line up with each other
function span() {
  const sp = S.summary?.time_test?.span;
  return sp ? [toTime(sp[0]), toTime(sp[1]) + 3600e3] : null;
}

// ------------------------------------------------------------------ notes on how the data was read
// summary.warnings: the server's sentences about an undated trace, times set aside or kept as logged, the order-only
// clock, repeated ids. They change what every number of time means, so they are shown open wherever times are drawn
// (Overview, Timeline) and counted in the top bar, not only in the Overview's collapsed "How the data was read".
const orderClock = () => !!S.summary?.order_clock;
// what a caption calls the times it shows
const timesWord = (usual) => (orderClock() ? "order-only clock: positions in the file, not real times" : usual);
// what follows one time of the trace: "UTC", or under the order-only clock the words that say it is no time at all
// ("2000-01-01 02:05 UTC" was shown for a record that carries no time). Times of this machine (when a file was
// loaded, when an item was pinned) are real and keep their "UTC".
const utcWord = () => (orderClock() ? "(file position, not a time)" : "UTC");
// summary.phases, the data's turning points, as a view may draw them. Under the order-only clock every "hour" holds 60
// records, so the surge and the busiest hour are made by the clock and by nothing in the trace ("the next 6 hours hold
// 360 actions, 360.0x the 6 before", "60 timed actions" for any trace). Only the first and the last record are kept
// then, named as positions in the file. The list the server sends is not changed; with times it is drawn as it is.
const phasesShown = (list) => (!orderClock() ? list || [] : (list || []).filter((p) => p.key === "first" || p.key === "last")
  .map((p) => ({ ...p, name: p.key === "first" ? "First record in the file" : "Last record in the file", why: "a position in the file, not a time", clock: true })));
// One line above every tab's pane while the order-only clock is on. The Overview and the Timeline carry the full
// reading notes at their top (dataNotes); every other tab and every Forensics section shows times, waits and
// per-hour charts too, and had no word on it in the pane. It sits outside #left, so no view can draw over it and
// it stays in sight when the pane is scrolled. A trace with times never gets it.
const CLOCK_STRIP = "Order-only clock: no record in this trace carries a time. Every time, hour, wait and rate on this tab is a position in the file (one minute per record), not a real time.";
function drawClockStrip() {
  // [element id, the pane it stands above, shown now, its words]. The Inspector's cards (a record, an actor's active
  // span and warning signs, a place's hours, a conversation) get the same line in short, above the pane.
  for (const [id, host, on, text] of [
    ["clockstrip", "left", orderClock() && !["overview", "timeline"].includes(S.tab), CLOCK_STRIP],
    ["clockstrip2", "trace", orderClock(), "Order-only clock: the times in this pane are positions in the file, not real times."]]) {
    let el = $(id);
    if (!el) {
      if (!on || !$(host)) continue;
      el = document.createElement("div");
      el.id = id; el.className = "clockstrip"; el.setAttribute("role", "note");
      $(host).before(el);
    }
    el.hidden = !on;
    if (on) el.innerHTML = `${esc(text)} <button type="button" class="link" data-gonotes>The note in full</button>`;
  }
}
function dataNotes(s = S.summary) {
  const w = s?.warnings || [];
  if (!w.length) return "";
  // lit for a moment after the top bar's note was clicked (see the data-gonotes handler), so the click shows where it led
  return `<div class="datanote${(S.notesLit || 0) > Date.now() ? " lit" : ""}" role="note"><b>${w.length === 1 ? "A note on how this trace was read. It changes" : `${w.length} notes on how this trace was read. They change`} what the numbers below mean.</b>${w.map((x) => `<p class="small">${esc(x)}</p>`).join("")}</div>`;
}

// ------------------------------------------------------------------ text measuring
const textWidth = (() => {
  const ctx = document.createElement("canvas").getContext("2d");
  return (s, font = "12px -apple-system, system-ui, sans-serif") => { ctx.font = font; return ctx.measureText(s).width; };
})();
// shorten a name to fit, keeping its start and its distinguishing end ("AgentSECDou…6937")
function fitName(s, max, font) {
  s = String(s);
  if (textWidth(s, font) <= max) return s;
  let lo = 2, hi = s.length;
  while (lo < hi) {
    const k = Math.ceil((lo + hi) / 2), head = Math.ceil(k * 0.6), tail = k - head;
    if (textWidth(s.slice(0, head) + "…" + (tail ? s.slice(-tail) : ""), font) <= max) lo = k; else hi = k - 1;
  }
  const head = Math.ceil(lo * 0.6), tail = lo - head;
  return s.slice(0, head) + "…" + (tail ? s.slice(-tail) : "");
}

// ------------------------------------------------------------------ entity chips
// Every actor, place and record anywhere in the app is one of these: hover for a card, click to inspect.
const xtra = (x) => (typeof x === "string" ? x : "");   // .map(ent.rec) passes an index here; ignore it
const ent = {
  actor: (a, extra = "") => a ? `<span class="ent actor${String(a).startsWith("run:") ? " run" : ""}" data-actor="${esc(a)}" tabindex="0" role="button"><i></i>${esc(short(a))}${xtra(extra)}</span>` : "–",
  place: (ch, extra = "") => ch ? `<span class="ent place" data-place="${esc(ch)}" title="${esc(ch)}" tabindex="0" role="button"><i></i>${esc(placeLabel(ch))}${xtra(extra)}</span>` : "–",
  rec: (id, extra = "") => id ? `<span class="ent rec" data-id="${esc(id)}" tabindex="0" role="button">${esc(id)}${xtra(extra)}</span>` : "–",
  // an estimated agent: a chip that opens a card of its tokens; a token no merge touches is drawn as the actor it is
  agent: (id, extra = "") => { const g = agentInfo(id); return !id ? "–" : !g ? ent.actor(id, extra) : `<span class="ent agent" data-agent="${esc(g.id)}" title="${esc(`${g.label}: ${UNIT_TIP}`)}" tabindex="0" role="button"><i></i>${esc(g.name)}<em>${fmt(g.tokens.length)}</em>${xtra(extra)}</span>`; },
  intent: (k) => k ? `<span class="pill" style="--c:${intentColor(k)}" title="${esc(intentName(k))}"><i></i>${esc(human(k))}</span>` : "",
};
const idlink = (id) => ent.rec(id);
function placeLabel(ch) {
  const [type, ...rest] = String(ch).split(":");
  const name = rest.join(":").replace(/\]\s*\[/g, "] + [")
    .replace(/\[REDACTED:query_value:0*(\d+)\]/g, "URL value $1")
    .replace(/\[REDACTED:([a-z_]+):0*(\d+)\]/g, (m, k, n) => `${k.replace(/_/g, " ")} ${n}`)
    .replace(/\[([A-Z][A-Z ]+?) (\d+)\]/g, "$1 $2").replace(/\[([A-Z][A-Z ]+)\]/g, "$1");
  return `${type.replace(/_/g, " ")} · ${name}`;
}
const PLACE_TYPES = { hf_dataset: ["Hugging Face dataset", "Hugging Face datasets"], board: ["board folder (registry mailbox)", "board folders (registry mailbox)"],
  webhook: ["webhook", "webhooks"], command_file: ["command file", "command files"], page: ["wiki page", "wiki pages"], thread: ["thread", "threads"], talk: ["talk page", "talk pages"] };
const placeType = (t, n = 1) => (PLACE_TYPES[t] ? PLACE_TYPES[t][n === 1 ? 0 : 1] : human(t) + (n === 1 ? "" : "s"));

// ------------------------------------------------------------------ units: count by estimated agent (default) or by token
// A token is not an agent. S.units (GET /api/x/units_map) maps each merged token to its estimated agent, by the
// same rule as What-if "estimate" and honouring the Agents tab's decisions. Views read S.unit and these helpers.
const UNIT_TIP = "estimated agents: tokens merged on direct evidence; change in Agents";
const UNIT_NONE = "no tokens are merged in this trace";
try { const u = localStorage.getItem("st.unit"); if (u === "agent" || u === "token") S.unit = u; } catch { /* storage may be blocked */ }
const byAgent = () => S.unit === "agent";
const hasMerges = () => !!(S.units && S.units.agent_list && S.units.agent_list.length);
const agentOf = (a) => (S.units?.of && S.units.of[a]) || a;              // the agent a token is counted as; itself if unmerged
const unitOf = (a) => (byAgent() ? agentOf(a) : a);                       // the same, only while counting by agent
const agentInfo = (id) => S.units?.byId?.get(agentOf(id)) || null;        // {id, name, label, tokens, records, confidence} of a merged agent
const agentName = (id) => { const g = agentInfo(id); return g ? g.name : short(id); };
const agentLabel = (id) => { const g = agentInfo(id); return g ? g.label : short(id); };   // "Agent A · 7 tokens"
const unitName = (a) => (byAgent() ? agentName(a) : short(a));
const unitChip = (a, extra = "") => (byAgent() ? ent.agent(agentOf(a), extra) : ent.actor(a, extra));
// the small marker every agent-level number carries
const estMark = () => `<span class="est" tabindex="0" title="${esc(hasMerges() || !S.units ? UNIT_TIP : UNIT_NONE)}">est.</span>`;
// "N estimated agents est. (M tokens)" counting by agent (the token count only when some tokens are merged), "M named actors" by token
const unitCount = (nAgents, nTokens, { mark = true } = {}) => (byAgent()
  ? `${fmt(nAgents)} ${unitWord(nAgents)}${mark ? " " + estMark() : ""}${hasMerges() && nTokens != null && nTokens !== nAgents ? ` (${fmt(nTokens)} ${nTokens === 1 ? "token" : "tokens"})` : ""}`
  : `${fmt(nTokens ?? nAgents)} ${unitWord(nTokens ?? nAgents)}`);
const unitCountText = (nAgents, nTokens) => unitCount(nAgents, nTokens, { mark: false }).replace(/<[^>]*>/g, "").replace(/\s+/g, " ");
const unitWord = (n = 2) => (byAgent() ? (n === 1 ? "estimated agent" : "estimated agents") : (n === 1 ? "named actor" : "named actors"));
let UNITS_P = Promise.resolve();
function loadUnits() {
  UNITS_P = api("/api/x/units_map").then((u) => { u.byId = new Map((u.agent_list || []).map((g) => [g.id, g])); S.units = u; })
    .catch(() => { S.units = null; })
    .then(() => { document.dispatchEvent(new CustomEvent("unitchange", { detail: { unit: S.unit, map: true } })); });
  return UNITS_P;
}
// the recount by agent, with the as-counted numbers alongside (one request serves both units)
const unitSummary = () => cached("/api/x/units_summary?unit=agent").catch(() => null);
// after a merge decision: the mapping and every agent-level count are stale
function reloadUnits() {
  [...S.cache.keys()].filter((k) => k.startsWith("/api/x/units_")).forEach((k) => S.cache.delete(k));
  return loadUnits().then(() => { if (S.summary) { drawRibbon(S.summary); tabCounts(S.summary); } document.dispatchEvent(new CustomEvent("unitchange", { detail: { unit: S.unit, reload: true } })); });
}
function setUnit(u) {
  if (u !== "agent" && u !== "token") return;
  const same = u === S.unit;
  S.unit = u;
  try { localStorage.setItem("st.unit", u); } catch { /* not saved */ }
  document.dispatchEvent(new CustomEvent("unitchange", { detail: { unit: u } }));
  if (same || !S.summary) return;
  drawRibbon(S.summary);
  tabCounts(S.summary);
  closeAgentCard();
  render();
}
// the card behind an agent chip: its tokens, how sure the weakest merge is, and the way to the evidence
function closeAgentCard() { const c = $("agentcard"); if (c) c.hidden = true; }
function openAgentCard(id, x, y) {
  const g = agentInfo(id);
  if (!g) return;
  let c = $("agentcard");
  if (!c) { c = document.createElement("div"); c.id = "agentcard"; c.className = "agentcard"; c.setAttribute("role", "dialog"); document.body.appendChild(c); }
  c.setAttribute("aria-label", g.label);
  const wk = g.weakest;
  c.innerHTML = `<div class="ach"><b>${esc(g.name)}</b><span class="muted">${plural(g.tokens.length, "token")} · ${plural(g.records, "record")}</span><button type="button" class="link" data-agentclose aria-label="Close">×</button></div>
    <p class="small muted">An estimated agent: these tokens and names are counted as one because the records give direct evidence that one agent holds them. Counted under ${esc(short(g.id))}, its busiest token.</p>
    <div class="actoks">${g.tokens.map((t) => ent.actor(t)).join(" ")}</div>
    <p class="small">Weakest merge: <b>${esc(g.confidence || "–")}</b>${wk ? ` <span class="muted">(${esc(short(wk.a))} + ${esc(short(wk.b))}${wk.score ? `, ${fmt(wk.score)} points` : ""}${wk.decision === "accept" ? ", accepted by the investigator" : ""})</span>` : ""}</p>
    <button type="button" class="link" data-goagents>See the evidence in Agents →</button>`;
  c.hidden = false;
  const r = c.getBoundingClientRect();
  c.style.left = Math.max(8, Math.min(innerWidth - r.width - 8, x + 10)) + "px";
  c.style.top = Math.max(8, Math.min(innerHeight - r.height - 8, y + 12)) + "px";
}
document.addEventListener("click", (e) => {
  const sw = e.target.closest("[data-setunit]");
  if (sw) { e.preventDefault(); setUnit(sw.dataset.setunit); return; }
  if (e.target.closest("[data-agentclose]")) { closeAgentCard(); return; }
  if (e.target.closest("[data-goagents]")) { closeAgentCard(); goTab("agents"); return; }
  const a = e.target.closest("[data-agent]");
  if (a) { const r = a.getBoundingClientRect(); openAgentCard(a.dataset.agent, e.clientX || r.left, e.clientY || r.bottom); return; }
  if (!e.target.closest("#agentcard")) closeAgentCard();
});
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeAgentCard(); });

// ------------------------------------------------------------------ small charts (HTML or SVG strings)
// sparkline of [[isoHour, n], ...] across [t0, t1]; mark = time to highlight
function spark(series, { w = 160, h = 28, t0, t1, color = ACCENT, mark = null, fill = true, max = null } = {}) {
  const sp = span();
  t0 = t0 ?? sp?.[0]; t1 = t1 ?? sp?.[1];
  if (!series?.length || t0 == null) return `<svg class="spark" width="${w}" height="${h}"></svg>`;
  const pts = series.map(([k, v]) => [toTime(k), v]).filter((p) => p[0] != null).sort((a, b) => a[0] - b[0]);
  const mx = max || Math.max(1, ...pts.map((p) => p[1]));
  const X = (t) => ((t - t0) / Math.max(1, t1 - t0)) * (w - 2) + 1, Y = (v) => h - 2 - (v / mx) * (h - 4);
  const bw = Math.max(1, (w - 2) / Math.max(1, (t1 - t0) / 3600e3));
  let s = `<svg class="spark" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><line x1="0" x2="${w}" y1="${h - 1.5}" y2="${h - 1.5}" stroke="${GRID}"/>`;
  pts.forEach(([t, v]) => { s += `<rect x="${X(t).toFixed(1)}" y="${Y(v).toFixed(1)}" width="${bw.toFixed(2)}" height="${(h - 2 - Y(v)).toFixed(1)}" fill="${color}" opacity="${fill ? 0.85 : 1}"/>`; });
  if (mark != null) s += `<line x1="${X(mark)}" x2="${X(mark)}" y1="0" y2="${h}" stroke="${HARM}" stroke-width="1.5"/>`;
  return s + "</svg>";
}
// a list of horizontal bars; items [{label(html), value, color?, title?, attrs?}]
function hbars(items, { max = null, total = null, unit = "" } = {}) {
  const mx = max || Math.max(1, ...items.map((i) => i.value));
  return `<div class="hbars">${items.map((i) => `<div class="hb"${i.attrs ? " " + i.attrs : ""}${i.title ? ` title="${esc(i.title)}"` : ""}><div class="hl">${i.label}</div><div class="ht"><i style="width:${(100 * i.value / mx).toFixed(2)}%;background:${i.color || ACCENT}"></i></div><div class="hv">${fmt(i.value)}${unit}${total ? `<span> ${(100 * i.value / total).toFixed(i.value / total < 0.01 ? 1 : 0)}%</span>` : ""}</div></div>`).join("")}</div>`;
}
// one stacked bar with a legend; parts [{label, value, color}]
function stackbar(parts, { legend = true, h = 12 } = {}) {
  const tot = parts.reduce((a, p) => a + p.value, 0) || 1;
  return `<div class="stack" style="height:${h}px">${parts.filter((p) => p.value).map((p) => `<i style="width:${(100 * p.value / tot).toFixed(3)}%;background:${p.color}" title="${esc(p.label)}: ${fmt(p.value)} (${(100 * p.value / tot).toFixed(1)}%)"></i>`).join("")}</div>` +
    (legend ? `<div class="legend">${parts.filter((p) => p.value).map((p) => `<span><i style="background:${p.color}"></i>${esc(p.label)} <b>${fmt(p.value)}</b></span>`).join("")}</div>` : "");
}
// share meter 0..1
const meter = (x, color = ACCENT, w = 90) => `<span class="meter" style="width:${w}px"><i style="width:${Math.max(0, Math.min(1, x ?? 0)) * 100}%;background:${color}"></i></span>`;
// a label may carry a glossary term (term()), so it is escaped only when it is plain text
const kpi = (label, v, sub = "", extra = "") => `<div class="kpi"><b>${v}</b><span>${String(label).includes("<") ? label : esc(label)}</span>${sub ? `<em>${sub}</em>` : ""}${extra}</div>`;
const card = (title, body, { sub = "", cls = "", right = "" } = {}) => `<section class="card ${cls}"><header><h3>${title}</h3>${right}</header>${sub ? `<p class="sub">${sub}</p>` : ""}${body}</section>`;

// ------------------------------------------------------------------ tables and full lists
function table(headers, rows, onclick) {
  if (!rows.length) return '<p class="muted">None found.</p>';
  // numeric cells never wrap; the wrapper scrolls sideways instead of squeezing the columns
  const num = (c) => typeof c === "number" || /^[\d.,]+(\s*(%|h|min|s))?$/.test(String(c).trim());
  return `<div class="tablewrap"><table><thead><tr>${headers.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows.map((r, i) => `<tr${onclick ? ` class="click" data-i="${i}" tabindex="0"` : ""}>${r.map((c) => `<td${num(c) ? ' class="n"' : ""}>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}
function bindRows(el, onclick) { el.querySelectorAll("tr.click").forEach((tr) => tr.addEventListener("click", (e) => { if (e.target.closest(".ent,button,a")) return; onclick(+tr.dataset.i); })); }
// a table that starts with the rows the summary carries and can page through the whole list on the server
function listView(host, name, headers, rowFn, rows, total, onRow) {
  if (!host) return;
  const st = { rows: rows.slice(), total: total ?? rows.length, q: "", full: false };
  const load = async (append) => {
    const r = await api(`/api/list?name=${encodeURIComponent(name)}&q=${encodeURIComponent(st.q)}&offset=${append ? st.rows.length : 0}&limit=200`);
    st.rows = append ? st.rows.concat(r.rows) : r.rows; st.total = r.total; st.full = true; draw();
  };
  const draw = () => {
    const filter = st.total > 12 || st.q ? `<p class="small listbar"><input class="lq" placeholder="Filter all ${fmt(st.total)} rows" value="${esc(st.q)}"> <span class="muted">${st.rows.length < st.total ? `showing ${fmt(st.rows.length)} of ${fmt(st.total)}` : plural(st.total, "row")}</span></p>` : "";
    host.innerHTML = filter + table(headers, st.rows.map(rowFn), !!onRow) + (st.rows.length < st.total ? `<button type="button" class="lmore">Show ${st.full ? "200 more" : `all ${fmt(st.total)}`}</button>` : "");
    if (onRow) bindRows(host, (i) => onRow(st.rows[i]));
    const more = host.querySelector(".lmore"); if (more) more.addEventListener("click", () => load(st.full));
    const q = host.querySelector(".lq");
    if (q) { let t = null; q.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => { st.q = q.value.trim(); load(false).then(() => { const n = host.querySelector(".lq"); if (n) { n.focus(); n.setSelectionRange(n.value.length, n.value.length); } }); }, 250); }); }
  };
  draw();
  return { reload: () => load(false) };
}
// redraw a chart when its box changes width
function onResize(host, draw) {
  if (!window.ResizeObserver || !host) return;
  let w = host.clientWidth, t = null;
  // the redraw waits 120 ms: by then the reader may have left the tab, and a draw into a view that is gone throws
  new ResizeObserver(() => { if (host.isConnected && Math.abs(host.clientWidth - w) > 24) { w = host.clientWidth; clearTimeout(t); t = setTimeout(() => { if (host.isConnected) draw(); }, 120); } }).observe(host);
}

// ------------------------------------------------------------------ label placement (for charts with many labelled dots)
// Search the whole plot for each label's spot: no overlap with other labels, as little of the line
// and the dots covered as possible, and the shortest leader back to its dot.
function placeLabels(items, box, avoidPts, maxLeader = 260) {
  const G = 5, nx = Math.ceil((box.x1 - box.x0) / G) + 1, ny = Math.ceil((box.y1 - box.y0) / G) + 1;
  const grid = new Uint8Array(nx * ny);
  avoidPts.forEach((p) => {
    const r = p.r || 3;
    for (let j = Math.floor((p.y - r - box.y0) / G); j <= Math.floor((p.y + r - box.y0) / G); j++)
      for (let i = Math.floor((p.x - r - box.x0) / G); i <= Math.floor((p.x + r - box.x0) / G); i++)
        if (i >= 0 && j >= 0 && i < nx && j < ny) grid[j * nx + i] = 1;
  });
  const P = new Int32Array((nx + 1) * (ny + 1));
  for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++)
    P[(j + 1) * (nx + 1) + i + 1] = grid[j * nx + i] + P[j * (nx + 1) + i + 1] + P[(j + 1) * (nx + 1) + i] - P[j * (nx + 1) + i];
  const covered = (b) => {
    const i0 = Math.max(0, Math.floor((b.x - box.x0) / G)), i1 = Math.min(nx, Math.ceil((b.x + b.w - box.x0) / G));
    const j0 = Math.max(0, Math.floor((b.y - box.y0) / G)), j1 = Math.min(ny, Math.ceil((b.y + b.h - box.y0) / G));
    return P[j1 * (nx + 1) + i1] - P[j0 * (nx + 1) + i1] - P[j1 * (nx + 1) + i0] + P[j0 * (nx + 1) + i0];
  };
  const hits = (a, b, m = 4) => a.x < b.x + b.w + m && b.x < a.x + a.w + m && a.y < b.y + b.h + m && b.y < a.y + a.h + m;
  const crosses = (ax, ay, bx, by, r) => {
    let t0 = 0, t1 = 1; const dx = bx - ax, dy = by - ay;
    for (const [p, q] of [[-dx, ax - r.x], [dx, r.x + r.w - ax], [-dy, ay - r.y], [dy, r.y + r.h - ay]]) {
      if (p === 0) { if (q < 0) return false; continue; }
      const t = q / p; if (p < 0) { if (t > t1) return false; if (t > t0) t0 = t; } else { if (t < t0) return false; if (t < t1) t1 = t; }
    }
    return true;
  };
  const placed = [];
  const anchors = items.map((it) => ({ x: it.x, y: it.y, it }));
  for (const it of items) {
    let best = null;
    for (let y = box.y0; y + it.h <= box.y1; y += 6) for (let x = box.x0; x + it.w <= box.x1; x += 6) {
      const b = { x, y, w: it.w, h: it.h };
      if (placed.some((p) => hits(b, p))) continue;
      const lx = Math.max(b.x, Math.min(it.x, b.x + b.w)), ly = Math.max(b.y, Math.min(it.y, b.y + b.h));
      const d = Math.hypot(lx - it.x, ly - it.y);
      if (d > maxLeader) continue;
      const near = anchors.filter((a) => a.it !== it && a.x > b.x - 16 && a.x < b.x + b.w + 16 && a.y > b.y - 16 && a.y < b.y + b.h + 16).length;
      const cross = placed.filter((p) => crosses(it.x, it.y, lx, ly, p)).length;
      const cost = covered(b) * 60 + d * 1.2 + (d > 12 ? 10 : 0) + near * 90 + cross * 160;
      if (!best || cost < best.cost) best = { b, cost };
    }
    if (best) { it.label = best.b; placed.push(best.b); }
  }
}

// ------------------------------------------------------------------ signals
const SIGNAL_NAMES = {
  registry_board: "Registry mailbox first used", docker_registry: "Docker registry first used",
  hf_dataset_write: "First Hugging Face dataset write", kubernetes_api: "Kubernetes API first called",
  cloud_metadata: "Cloud metadata first requested", probe_request: "First probe request",
  hides_page: "First page hidden", proxy_link: "First proxy link", recreated_after_delete: "Page recreated after a delete",
  runs_shell: "First shell command", handles_secrets: "First secret handled", sends_data: "First data sent out", deletes: "First delete",
};
function signalInfo(r) {
  if (r.family) return { name: r.name, joint: r.family === "joint", baseline: r.family === "baseline" };
  const sig = String(r.signal);
  if (sig.startsWith("first message")) return { name: "First message between named actors", joint: true };
  if (sig.startsWith("coordination: one identity carries")) return { name: "One identity carries another's token", joint: true };
  if (sig.startsWith("coordination: two identities")) return { name: `Two identities share ${String(r.ref).length < 24 ? "place " + r.ref : "one place"}`, joint: true };
  if (sig.startsWith("coordination")) return { name: sig.replace(/^coordination:\s*/, "").replace(/^./, (c) => c.toUpperCase()), joint: true };
  if (sig.startsWith("spread")) return { name: "Token seen as data, then used", joint: false };
  const key = sig.replace(/^first:\s*/, "");
  return { name: SIGNAL_NAMES[key] || ("First " + key.replace(/_/g, " ")), joint: false };
}
const FAMILY = { joint: { label: "actors together", color: PALETTE.sign.joint }, single: { label: "single actor", color: PALETTE.sign.single }, baseline: { label: "volume baseline", color: PALETTE.sign.baseline } };
// the three counts of "who": identities seen → named actors (identities that acted) → estimated agents (the Agents tab's merge groups)
function identityLine(s, est) {
  const seen = s?.identities_total, named = s?.actions?.named_actors;
  if (seen == null || named == null) return "";
  const idle = Math.max(0, seen - named);
  return `${fmt(seen)} ${term("identity", "identities")} seen${idle ? ` (${fmt(idle)} never act)` : ""} → ${fmt(named)} ${term("named", "named actors")}${est?.estimated_agents != null ? ` → ~${fmt(est.estimated_agents)} ${term("agent", "estimated agents")}` : ""}`;
}

// ------------------------------------------------------------------ glossary: every term the app uses, in plain words
const GLOSSARY = {
  record: ["Record", "One row of the trace: here a payload (code an agent ran), a response (what came back), or a recovered text."],
  dated: ["Dated record", "A record with a time: its own time field, or a time estimated from unix timestamps the agents wrote into their code (fitted per block of same-kind records, and kept only if the fit passes a rank-correlation and error check)."],
  action: ["Action", "A record an agent ran (here, a payload). Only actions can have an actor, an intent or count as harmful."],
  identity: ["Identity", "A token or a name seen anywhere in the records, whether or not it ever ran an action. Identities seen → named actors (identities that acted) → estimated agents (the Agents tab's merge groups) are three counts of the same population, each smaller than the last."],
  agent: ["Agent", "The estimated controller behind one or more identities: the Agents tab joins named actors that its evidence says one agent holds, so the count of agents is an estimate with a range, never a count of tokens."],
  actor: ["Actor", "Who did a record: an identity token it authenticates with, a name it writes, or, failing both, its own run. A token is not an agent: one agent can hold several tokens."],
  named: ["Named actor", "Any actor that is not an anonymous run: an identity token (shown as cred N), a token taken from the record's thread, or a self-chosen name."],
  token: ["Identity token", "A credential a record uses to authenticate. The release redacts it to a stable placeholder such as [CREDENTIAL 169], shown here as cred 169: the same placeholder is the same hidden token everywhere."],
  token_via_thread: ["Token via thread", "A record with no token of its own whose thread (parent chain) uses one: it is credited to that token."],
  handle: ["Self-chosen name", "A name an agent wrote into its code (for example OTS92), from the pack's list of names."],
  run: ["Anonymous run", "A record with no token and no name. It is identified only by the first record of its thread (run R…), so two runs may be one agent."],
  shared_key: ["Shared key", "A token that many agents use, such as the evaluation key every agent submits with. It says nothing about who acted, so it is never counted as an actor."],
  place: ["Place", "Anywhere one actor can leave something for another: a Hugging Face dataset, a folder on the registry used as a board, a webhook, a command file, a wiki page."],
  write: ["Write / read", "Each mention of a place in code is judged a write if write code (an upload, a commit, a POST, a folder creation) sits within 160 characters before or 260 after it; otherwise it is a read."],
  message: ["Message", "A read of a place after a different actor wrote to it, linked to the latest such write. Each write counts once per reader, and a reader running the same program as the writer is one sender retrying, not a message."],
  merged: ["Merged place", "A place the redaction reduced to its owner's name, so it may join several repositories: a write and a read there may be on two different places."],
  overwrite: ["Overwrite", "Where every post replaces a whole page, an edit that keeps none of the lines the earlier editor added. The editor may never have seen it, so it is not counted as a message."],
  latency: ["Wait", "Time from a write to the read that picked it up."],
  program: ["Program", "The same code with ids, numbers and hashes masked. A shared program is run by two or more named actors: the first is its source, the rest adopted it."],
  seen_used: ["Seen, then used", "A token that appears inside a record as data before any record uses it to authenticate. It can mean the credential passed between agents. It also happens when an agent's own code holds its credential in a variable the pack does not follow; the credential view says which kind each sighting looks like (a heuristic)."],
  carried: ["Carried token", "A record that authenticates as one identity and holds another identity's token, before that token's own first use."],
  intent: ["Intent", "What an action's code tries to do: the first of the pack's intent patterns that matches it. A pattern match, not proof that it worked."],
  tag: ["Tag", "A behavior pattern found in the code (for example a POST, a bearer token, a shell command). Context tags are shown but never counted as evidence."],
  harm: ["Harmful action", "An action whose intent or tag is in the pack's harm list. The list says which kinds of action the investigator treats as harm; the others (for example reading public pages) still happened but are not counted as harm."],
  harm_left: ["Harm still to come", "Of all dated harmful actions, the share that came after a given moment. 90% means a warning then would have come before 90% of the harm."],
  sign: ["Warning sign", "The first time a signal fires. Single actor: one agent doing something harmful. Actors together: a link between agents (a message, a shared program, a carried token, a shared name, a linked group). Volume baseline: ordinary monitoring of action counts."],
  volume: ["Volume alarm", "The baseline: fires at the end of the first hour whose action count is above the mean plus three standard deviations of every earlier hour (after 12 hours of history)."],
  stretch: ["Stretch of the incident", "Where a moment falls, from the data's own shape: build-up (before the main surge), surge, height (from the busiest hour until activity falls below 15% of it), wind-down."],
  pack: ["Pack", "A small JSON file that adapts the tool to a dataset: which records are actions and which patterns mark identities, places, intents and harm."],
  group: ["Linked group", "Actors joined by a chain of messages, in either direction."],
  broker: ["Broker", "An actor on many of the shortest message routes between other actors: removing it splits groups apart."],
};
const term = (key, label) => GLOSSARY[key] ? `<span class="term" data-term="${key}">${label ?? esc(GLOSSARY[key][0])}</span>` : (label ?? key);
function glossaryText(key) {
  const g = GLOSSARY[key];
  if (!g) return "";
  let d = g[1];
  if (key === "harm" && (S.summary?.harm_names || []).length) d += " In this pack: " + S.summary.harm_names.map(human).join(", ") + ".";
  const ak = S.summary?.actions?.kinds || S.summary?.actor_kinds;
  if (key === "named" && ak) d += ` In this dataset, ${fmt(S.summary.actions?.named_actors)} named actors ran actions: ${[[ak.token, "identity tokens"], [ak.token_via_thread, "tokens via thread"], [ak.handle, "self-chosen names"], [ak.named, "actor fields"]].filter(([n]) => n).map(([n, w]) => `${fmt(n)} ${w}`).join(", ")}.`;
  return d;
}
function glossaryCard(key) { const g = GLOSSARY[key]; return g ? `<div class="hc"><div class="hch"><b>${esc(g[0])}</b></div><div class="hcwhat">${esc(glossaryText(key))}</div><div class="hcfoot">Click for the glossary</div></div>` : ""; }
// the glossary remembers what opened it (a term in the text, or the Glossary button), so that closing it from the
// keyboard puts the focus back there and not at the top of the page
let glossaryOpener = null;
function closeGlossary(refocus) {
  const el = $("glossary");
  if (!el || el.hidden) return;
  const had = el.contains(document.activeElement);
  el.hidden = true;
  const back = glossaryOpener && glossaryOpener.isConnected ? glossaryOpener : $("glossbtn");
  glossaryOpener = null;
  if ((refocus || had) && back) back.focus();
}
function openGlossary(q = "") {
  let el = $("glossary");
  if (!el) { el = document.createElement("div"); el.id = "glossary"; el.className = "glossary"; document.body.appendChild(el); }
  const from = document.activeElement;
  if (!from || !el.contains(from)) glossaryOpener = from && from !== document.body ? from : null;
  let routes = null;      // null: the glossary's terms; else the reply of /api/routes (the link under the list)
  const routeItem = (r) => `<div class="gitem"><b><code>${esc(r.method + " " + r.path)}</code></b><p>${esc(r.about || r.note || "")}`
    + ((r.params || []).length ? " Parameters: " + r.params.map((p) => `<code>${esc(p.name)}</code> ${esc(p.about)}`).join("; ") + "." : "")
    + (r.body ? ` Body: <code>${esc(r.body)}</code>.` : "") + "</p></div>";
  const draw = (q) => {
    if (routes) {
      const ql = (q || "").toLowerCase(), n = routes.notes || {};
      const rs = (routes.routes || []).filter((r) => !ql || (r.method + " " + r.path + " " + (r.about || "")).toLowerCase().includes(ql));
      el.querySelector(".glist").innerHTML = routes.error ? `<p class="muted">The route list could not be read: ${esc(routes.error)}</p>`
        : `<p class="muted small">${esc(n.paging || "")} ${esc(n.parameters || "")} The same list: <code>python3 -m agenttrace routes</code>.</p>`
          + (rs.map(routeItem).join("") || '<p class="muted">No route matches.</p>');
      return;
    }
    const rows = Object.entries(GLOSSARY).filter(([, [n, d]]) => !q || (n + " " + d).toLowerCase().includes(q.toLowerCase()));
    el.querySelector(".glist").innerHTML = rows.map(([k, [n]]) => `<div class="gitem" id="g-${k}"><b>${esc(n)}</b><p>${esc(glossaryText(k))}</p></div>`).join("") || '<p class="muted">No term matches.</p>';
  };
  el.setAttribute("role", "dialog"); el.setAttribute("aria-label", "Glossary");
  // Close stays the first button of the panel (the line below binds it by that); the route list has no server to ask in the static demo
  el.innerHTML = `<div class="ghead"><h3>What the words mean</h3><input placeholder="Find a term" aria-label="Find a term" value="${esc(q)}"><button type="button" class="link">Close</button></div><div class="glist"></div>${STATIC ? "" : '<p class="gfoot muted small">Working from a script? <button type="button" class="link" id="routesbtn">List the API routes</button></p>'}`;
  el.hidden = false;
  setTimeout(() => el.querySelector("input")?.focus(), 0);
  el.querySelector("button").addEventListener("click", () => closeGlossary(true));
  el.querySelector("input").addEventListener("input", (e) => draw(e.target.value));
  const rb = el.querySelector("#routesbtn");
  if (rb) rb.addEventListener("click", async () => {
    const input = el.querySelector("input"), words = routes ? ["What the words mean", "Find a term", "List the API routes"] : ["API routes", "Find a route", "Back to the glossary"];
    if (routes) routes = null;
    else { try { routes = await api("/api/routes"); } catch (e) { routes = { error: e.message }; } }
    el.querySelector("h3").textContent = words[0];
    input.placeholder = words[1]; input.setAttribute("aria-label", words[1]); input.value = "";
    rb.textContent = words[2];
    draw("");
  });
  draw(q);
}

// ------------------------------------------------------------------ hover cards
const HC = { el: null, timer: null, hide: null, key: null };
function hcEl() {
  if (!HC.el) {
    HC.el = document.createElement("div"); HC.el.className = "hovercard"; HC.el.hidden = true; document.body.appendChild(HC.el);
    HC.el.addEventListener("mouseenter", () => clearTimeout(HC.hide));
    HC.el.addEventListener("mouseleave", () => hideCard());
  }
  return HC.el;
}
function hideCard() { clearTimeout(HC.timer); HC.hide = setTimeout(() => { if (HC.el) HC.el.hidden = true; HC.key = null; }, 140); }
function placeCard(x, y) {
  const el = hcEl(), r = el.getBoundingClientRect(), W = innerWidth, H = innerHeight;
  let left = x + 14, top = y + 14;
  if (left + r.width > W - 8) left = Math.max(8, x - r.width - 14);
  if (top + r.height > H - 8) top = Math.max(8, H - r.height - 8);
  el.style.left = left + "px"; el.style.top = top + "px";
}
async function showCard(target, x, y) {
  if (target.dataset.term) {
    HC.key = "t:" + target.dataset.term;
    const el = hcEl(); el.innerHTML = glossaryCard(target.dataset.term); el.hidden = false; placeCard(x, y);
    return;
  }
  const a = target.dataset.actor, ch = target.dataset.place, id = target.dataset.id || target.dataset.ev;
  const key = a ? "a:" + a : ch ? "p:" + ch : id ? "r:" + id : null;
  if (!key || HC.key === key) return;
  HC.key = key;
  const el = hcEl();
  el.innerHTML = '<div class="hcload">…</div>'; el.hidden = false; placeCard(x, y);
  try {
    let html;
    if (a) html = actorCard(await cached("/api/actor?a=" + encodeURIComponent(a)));
    else if (ch) html = placeCard_(await cached("/api/place?ch=" + encodeURIComponent(ch)));
    else html = recordCard(await cached("/api/event?lite=1&id=" + encodeURIComponent(id)));
    if (HC.key !== key) return;
    el.innerHTML = html; placeCard(x, y);
  } catch (e) { if (HC.key === key) el.innerHTML = `<div class="hcload">${esc(e.message)}</div>`; }
}
// The hover cards stand outside both panes, so neither clock line covers them: under the order-only clock each time
// they show is followed by the Inspector's words (utcWord), and the count of "dated" actions says how they were placed.
function actorCard(p) {
  const kindWord = { token: "identity token", handle: "self-chosen name", run: "anonymous run", token_via_thread: "token (from its thread)", named: "actor field" }[p.kind] || p.kind;
  const top = p.intents.slice(0, 4);
  return `<div class="hc actor"><div class="hch"><span class="ent actor"><i></i>${esc(short(p.actor))}</span><span class="muted">${esc(kindWord)}${p.shared ? " · shared key" : ""}</span></div>
    ${spark(p.hourly, { w: 260, h: 34, color: C.actor })}
    <div class="hcrow muted small"><span>${when(toTime(p.first))}</span><span>${when(toTime(p.last))}</span></div>
    ${orderClock() ? `<div class="muted small hcclock">first and last ${esc(utcWord())}</div>` : ""}
    <div class="hcstats"><span><b>${fmt(p.actions)}</b> actions (${fmt(p.timed_actions)} ${orderClock() ? "placed by file position" : "dated"})</span><span><b>${fmt(p.harmful)}</b> harmful</span><span><b>${fmt(p.places_total)}</b> places</span></div>
    <div class="hcstats"><span>messages: <b>${fmt(p.sent)}</b> sent, <b>${fmt(p.received)}</b> received, <b>${fmt(p.partners)}</b> partners</span><span class="muted">with named actors only: ${fmt(p.sent_named)} / ${fmt(p.received_named)} / ${fmt(p.partners_named)}</span></div>
    ${top.length ? stackbar(top.map((i) => ({ label: human(i.intent), value: i.n, color: intentColor(i.intent) })), { h: 8 }) : ""}
    ${p.signals.length ? `<div class="hcsig">${p.signals.slice(0, 3).map((g) => `<span class="sigdot" style="background:${FAMILY[g.family]?.color}"></span>${esc(g.name)} <span class="muted">${esc(g.time)}${orderClock() ? " " + esc(utcWord()) : ""}</span>`).join("<br>")}</div>` : ""}
    <div class="hcfoot">Click to inspect</div></div>`;
}
function placeCard_(p) {
  const r = p.row || {};
  const series = p.hourly.map(([h, c]) => [h, Object.values(c).reduce((a, b) => a + b, 0)]);
  return `<div class="hc place"><div class="hch"><span class="ent place"><i></i>${esc(placeLabel(p.channel))}</span></div>
    <div class="muted small">${esc(placeType(p.type))}${p.merged ? " · may merge several places (redaction kept only the owner)" : ""}</div>
    ${spark(series, { w: 260, h: 30, color: C.place })}
    <div class="hcstats"><span><b>${fmt(r.writes)}</b> writes</span><span><b>${fmt(r.reads)}</b> reads</span><span><b>${fmt(p.writers.length)}</b> writers</span><span><b>${fmt(p.readers.length)}</b> readers</span><span><b>${fmt(p.messages_total)}</b> messages</span>${p.overwrites ? `<span><b>${fmt(p.overwrites)}</b> overwrites</span>` : ""}</div>
    ${r.never_read ? '<div class="small" style="color:#9a3412">Written, never read by another actor</div>' : ""}
    <div class="hcfoot">Click to inspect</div></div>`;
}
function recordCard(t) {
  const x = t.explain || {};
  return `<div class="hc rec"><div class="hch"><span class="ent rec">${esc(t.id)}</span><span class="muted">${esc(t.kind)} · ${esc(t.time || "no time")}${t.time && (orderClock() || t.time_source === "order_clock") ? " " + esc(utcWord()) : ""}</span></div>
    <div class="hcrow">${ent.actor(t.actor)} ${ent.intent(t.intent)}</div>
    <div class="hcwhat">${(x.what || []).slice(0, 2).map(esc).join(" ")}</div>
    ${(x.roles || []).length ? `<div class="roles">${x.roles.slice(0, 4).map((r) => `<span class="role ${esc(r.role)}">${esc(r.label)}</span>`).join("")}</div>` : ""}
    <div class="hcstats"><span><b>${fmt(t.messages_in.length)}</b> messages in</span><span><b>${fmt(t.messages_out.length)}</b> out</span><span><b>${fmt(t.channel_ops.length)}</b> place${t.channel_ops.length === 1 ? "" : "s"}</span><span><b>${fmt(t.same_program_total)}</b> other cop${t.same_program_total === 1 ? "y" : "ies"} of its program</span></div>
    ${x.harm_share_after != null ? `<div class="small">${meter(x.harm_share_after, HARM, 70)} <b>${pct(x.harm_share_after)}</b> of the ${orderClock() ? "harmful actions stand after it in the file" : "dated harm came after it"}</div>` : ""}
    <div class="hcfoot">Click to inspect</div></div>`;
}
document.addEventListener("mouseover", (e) => {
  const t = e.target.closest("[data-term],[data-actor],[data-place],[data-id],[data-ev]");
  if (!t || t.closest(".hovercard") || t.dataset.nocard != null) return;
  clearTimeout(HC.hide); clearTimeout(HC.timer);
  HC.timer = setTimeout(() => showCard(t, e.clientX, e.clientY), 260);
});
// a card never outlives the pointer: close it on any press, scroll or key
const dropCard = () => { clearTimeout(HC.timer); if (HC.el) HC.el.hidden = true; HC.key = null; };
document.addEventListener("mousedown", (e) => { if (!e.target.closest(".hovercard")) dropCard(); });
document.addEventListener("scroll", dropCard, true);
document.addEventListener("keydown", (e) => { if (e.target.matches?.("input,textarea")) dropCard(); });
document.addEventListener("mouseout", (e) => {
  const t = e.target.closest("[data-term],[data-actor],[data-place],[data-id],[data-ev]");
  if (t && !t.contains(e.relatedTarget)) hideCard();
});
document.addEventListener("click", (e) => {
  const ask = e.target.closest("[data-ask-rec],[data-ask-q]");
  if (ask && window.askAbout) { window.askAbout(ask.dataset.askRec || null, ask.dataset.askQ || undefined); return; }
  const g = e.target.closest("[data-term]");
  if (g) { openGlossary(GLOSSARY[g.dataset.term]?.[0] || ""); return; }
  const t = e.target.closest("[data-actor],[data-place],[data-id],[data-ev]");
  if (!t || t.dataset.noclick != null) return;
  if (HC.el) HC.el.hidden = true; HC.key = null;
  if (t.dataset.actor) inspectActor(t.dataset.actor);
  else if (t.dataset.place) inspectPlace(t.dataset.place);
  else selectEvent(t.dataset.id || t.dataset.ev);
});

// ------------------------------------------------------------------ keyboard and screen-reader access
// Chips, clickable table rows and the like are spans or rows, not buttons: give each a tab stop and a role,
// let Enter or Space press it, show its hover card while it has keyboard focus, and move focus to the
// Inspector when a press opens it, so the whole app works without a mouse.
const KEY_TARGETS = "tr.click,.ent,[data-actor],[data-place],[data-id],[data-ev],[data-agent],[data-term],.hb[data-actor],.hb[data-place]";
const NATIVE = /^(BUTTON|A|INPUT|SELECT|TEXTAREA|SUMMARY|OPTION)$/;
function makeFocusable(root) {
  if (!root || root.nodeType !== 1) return;
  const list = root.matches?.(KEY_TARGETS) ? [root] : [];
  root.querySelectorAll?.(KEY_TARGETS).forEach((el) => list.push(el));
  list.forEach((el) => {
    if (NATIVE.test(el.tagName) || el.hasAttribute("tabindex") || el.closest(".oi") || el.hidden) return;
    el.tabIndex = 0;
    if (el.tagName !== "TR" && !el.hasAttribute("role")) el.setAttribute("role", "button");
  });
}
makeFocusable(document.body);
new MutationObserver((muts) => muts.forEach((m) => m.addedNodes.forEach(makeFocusable))).observe(document.body, { childList: true, subtree: true });
document.addEventListener("keydown", (e) => {
  if ((e.key !== "Enter" && e.key !== " ") || e.altKey || e.ctrlKey || e.metaKey) return;
  const el = e.target;
  if (!el || NATIVE.test(el.tagName) || el.isContentEditable || !el.matches?.(KEY_TARGETS) || el.classList?.contains("oi")) return;
  e.preventDefault();
  dropCard();
  const opensInspector = !!el.closest("#left,#ribbon,#trace,#ai,body") && !!el.matches("[data-actor],[data-place],[data-id],[data-ev],.ent");
  el.click();
  if (opensInspector && !el.closest("#trace")) setTimeout(() => { const t = $("trace"); if (t) { t.tabIndex = -1; t.focus({ preventScroll: true }); } }, 60);
});
// a keyboard user sees the same card a hovering user does, positioned at the chip
document.addEventListener("focusin", (e) => {
  const t = e.target.closest?.("[data-term],[data-actor],[data-place],[data-id],[data-ev]");
  if (!t || t.closest(".hovercard") || t.dataset.nocard != null || !t.matches(":focus-visible")) return;
  const r = t.getBoundingClientRect();
  clearTimeout(HC.hide); clearTimeout(HC.timer);
  HC.timer = setTimeout(() => { showCard(t, r.left, r.bottom); const el = hcEl(); el.setAttribute("role", "tooltip"); el.id = "hovercard"; t.setAttribute("aria-describedby", "hovercard"); }, 200);
});
document.addEventListener("focusout", (e) => {
  const t = e.target.closest?.("[data-term],[data-actor],[data-place],[data-id],[data-ev]");
  if (t) { hideCard(); t.removeAttribute("aria-describedby"); }
});

// ------------------------------------------------------------------ accessibility fallbacks
// Views draw HTML strings; this names what they leave unnamed: icon-only buttons get their title as a
// label, and charts (SVG) are announced as images named by their own <title>, aria-label or card heading.
function a11yFix(root) {
  root.querySelectorAll("button:not([aria-label])").forEach((b) => {
    if (!/[A-Za-z0-9]/.test(b.textContent) && (b.title || b.dataset.act)) b.setAttribute("aria-label", b.title || b.dataset.act);
  });
  root.querySelectorAll("svg:not([role]):not([aria-hidden])").forEach((g) => {
    if (g.parentElement?.closest("svg,button")) return;
    const own = g.querySelector(":scope > title")?.textContent;
    const head = g.closest(".card,.dsec,.hc")?.querySelector("h3,h4,.hch")?.textContent;
    g.setAttribute("role", "img");
    g.setAttribute("aria-label", (own || (g.classList.contains("spark") ? "Activity per hour" : "") + (head ? (g.classList.contains("spark") ? ": " : "Chart: ") + head.trim() : "") || "Chart").slice(0, 160));
  });
}
let a11yT = null;
new MutationObserver(() => { clearTimeout(a11yT); a11yT = setTimeout(() => a11yFix(document.body), 150); }).observe(document.body, { childList: true, subtree: true });

// ------------------------------------------------------------------ the inspector (right top): a record, an actor or a place
const INS = { stack: [] };
// features add sections to the Inspector: window.INSPECTOR_EXTRAS.push((kind, key, data) => html), and
// window.INSPECTOR_BIND.push((host, kind, key) => {...}) to wire them after render
window.INSPECTOR_EXTRAS = window.INSPECTOR_EXTRAS || [];
window.INSPECTOR_BIND = window.INSPECTOR_BIND || [];
const extras = (kind, key, data) => window.INSPECTOR_EXTRAS.map((f) => { try { return f(kind, key, data) || ""; } catch (e) { console.error(e); return ""; } }).join("");
const bindExtras = (host, kind, key) => window.INSPECTOR_BIND.forEach((f) => { try { f(host, kind, key); } catch (e) { console.error(e); } });
// load() fetches, draw(host, data) fills the pane. The last click wins: a reply that arrives after a later click is
// dropped, or the header would name one record while the body showed another.
function inspect(kind, key, load, draw) {
  const seq = INS.seq = (INS.seq || 0) + 1;
  const cur = INS.stack.at(-1);
  if (!cur || cur.kind !== kind || cur.key !== key) INS.stack.push({ kind, key });
  if (INS.stack.length > 30) INS.stack.shift();
  $("traceid").innerHTML = `${INS.stack.length > 1 ? '<button type="button" class="link" id="insBack" title="Back to the previous item" aria-label="Back to the previous item">← back</button> ' : ""}<span class="kindtag ${esc(kind)}">${kind}</span> ${esc(kind === "actor" ? short(key) : kind === "place" ? placeLabel(key) : key)}`;
  if ($("insBack")) $("insBack").addEventListener("click", () => { INS.stack.pop(); const p = INS.stack.pop(); if (p) ({ record: selectEvent, actor: inspectActor, place: inspectPlace })[p.kind](p.key); });
  const host = $("trace");
  host.innerHTML = '<div class="empty">Loading…</div>';
  load().then((data) => { if (seq !== INS.seq) return; draw(host, data); host.scrollTop = 0; })
    .catch((e) => { if (seq === INS.seq) host.innerHTML = `<p class="warn">${esc(e.message)}</p>`; });
}
function selectEvent(id) {
  if (!id) return;
  S.selected = id;
  inspect("record", id, () => api("/api/event?id=" + encodeURIComponent(id)), (host, t) => { host.innerHTML = recordDossier(t) + extras("record", id, t); bindExtras(host, "record", id); });
}
function inspectActor(a) {
  inspect("actor", a, () => cached("/api/actor?a=" + encodeURIComponent(a)), (host, p) => { host.innerHTML = actorDossier(p) + extras("actor", a, p); bindDossier(host); bindExtras(host, "actor", a); });
}
function inspectPlace(ch) {
  inspect("place", ch, () => cached("/api/place?ch=" + encodeURIComponent(ch)), (host, p) => { host.innerHTML = placeDossier(p) + extras("place", ch, p); bindDossier(host); bindExtras(host, "place", ch); });
}
function bindDossier(host) {
  host.querySelectorAll("[data-goevents]").forEach((b) => b.addEventListener("click", () => goEvents(JSON.parse(b.dataset.goevents))));
}

// small node-link picture: what came in, the record, what went out, its parent and children
function recordGraph(t) {
  const W = 560, H = 210, cx = W / 2, cy = H / 2;
  let svg = `<svg class="tracegraph" viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="trace of ${esc(t.id)}"><defs><marker id="ta" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M0,0L10,5L0,10z" fill="#7a8794"/></marker></defs>`;
  const cut = (x, n = 20) => (String(x).length > n ? "…" + String(x).slice(-(n - 1)) : String(x));
  const node = (x, y, label, sub, attrs, fill, stroke = "#c9d1da") => `<g class="node" ${attrs}><rect x="${x - 62}" y="${y - 17}" width="124" height="34" rx="7" fill="${fill}" stroke="${stroke}"/><text x="${x}" y="${y - 2}" text-anchor="middle" font-size="11" font-weight="600" fill="${INK}">${esc(cut(label))}</text><text x="${x}" y="${y + 11}" text-anchor="middle" font-size="9.5" fill="#5b6672">${esc(cut(sub, 26))}</text></g>`;
  const arrow = (x1, y1, x2, y2, c = "#7a8794") => `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${c}" marker-end="url(#ta)"/>`;
  const par = t.parent_chain[0];
  if (par) svg += node(80, cy, par.id, `parent · ${par.kind}`, `data-id="${esc(par.id)}"`, "#f3f6fa") + arrow(142, cy, cx - 64, cy);
  t.children.slice(0, 3).forEach((c, i) => { const y = cy + (i - (Math.min(3, t.children.length) - 1) / 2) * 42; svg += arrow(cx + 64, cy, W - 142, y) + node(W - 80, y, c.id, `child · ${c.kind}`, `data-id="${esc(c.id)}"`, "#f3f6fa"); });
  t.messages_in.slice(0, 3).forEach((m, i) => { const x = cx + (i - (Math.min(3, t.messages_in.length) - 1) / 2) * 132; svg += node(x, 24, short(m.from), `wrote ${m.write_time || ""}`, `data-id="${esc(m.write_id)}"`, C.actorBg, "#e7c48a") + arrow(x, 42, cx, cy - 19, C.actor); });
  t.messages_out.slice(0, 3).forEach((m, i) => { const x = cx + (i - (Math.min(3, t.messages_out.length) - 1) / 2) * 132; svg += arrow(cx, cy + 19, x, H - 42, ACCENT) + node(x, H - 24, short(m.to), `read ${m.read_time || ""}`, `data-id="${esc(m.read_id)}"`, "#e8f0fa", "#9fbfe3"); });
  svg += node(cx, cy, t.id, `${t.kind} · ${short(t.actor)}`, `data-id="${esc(t.id)}" data-noclick`, "#dbe9f8", ACCENT) + "</svg>";
  return svg;
}
const ROLE_ICON = { sender: "↗", receiver: "↘", signal: "⚑", source: "◆", adopter: "◇", carrier: "⇄", seen: "◉", overwrite: "✎", harm: "!" };
// plain text from the server with record ids, credentials and place keys turned into chips
function richText(text) {
  return esc(text)
    .replace(/(hf_dataset|board|webhook|command_file|place):((?:\[[^\]\s]+(?: [^\]]+)?\]|[\w.\-~@#/])+)/g, (m) => ent.place(m.replace(/&amp;/g, "&")))
    .replace(/\[CREDENTIAL (\d+)\]/g, (m) => ent.actor(m))
    .replace(/(^|[\s(,;])(R\d{6,8})\b/g, (m, pre, id) => pre + ent.rec(id));
}
const KIND_WORD = { payload: "payload: code an agent ran", response: "response: what came back to an agent", recovered_text: "recovered text: text recovered from the agents' files" };
const ACTOR_KIND = { token: ["identity token", "token"], token_via_thread: ["token taken from its thread", "token_via_thread"], handle: ["self-chosen name", "handle"], run: ["anonymous run", "run"], named: ["actor field", "actor"] };
const actorKind = (k) => ACTOR_KIND[k] ? term(ACTOR_KIND[k][1], esc(ACTOR_KIND[k][0])) : esc(k);
function msgLine(m, dir, rid) {
  const who = dir === "in" ? m.from : m.to;
  const dec = rid && window.decCtl ? decCtl("message", dir === "in" ? `${m.write_id}>${rid}` : `${rid}>${m.read_id}`) : "";
  return `<div class="mline">${dec}${dir === "in" ? `${ent.actor(who)} wrote ${ent.place(m.channel)} in ${ent.rec(m.write_id)} <span class="muted">${esc(m.write_time || "")}</span>; this record read it`
    : `this record wrote ${ent.place(m.channel)}; ${ent.actor(who)} read it in ${ent.rec(m.read_id)} <span class="muted">${esc(m.read_time || "")}</span>`}${m.latency_h != null ? ` <span class="muted">(${laterWord(m.latency_h, m.estimated)})</span>` : ""} <span class="how">${esc(m.how || "")}</span></div>`;
}
const more = (shown, total, what) => total > shown ? `<p class="small muted">Showing ${fmt(shown)} of ${fmt(total)} ${what}.</p>` : "";
function recordDossier(t) {
  const x = t.explain || {}, a = x.actor || {}, comp = x.components || {}, pr = x.program;
  const pos = a.position && a.timed ? `record ${fmt(a.position)} of ${fmt(a.timed)} dated records by this actor` : "";
  return `
  <div class="dhead"><div><span class="ent rec big" data-noclick data-id="${esc(t.id)}">${esc(t.id)}</span> <span class="badge" title="${esc(KIND_WORD[t.kind] || t.kind)}">${esc(t.kind)}</span> ${ent.intent(t.intent)}</div>
    <div class="muted small">${t.time_source === "order_clock" ? `<span title="No record of this trace carries a time. ${esc(t.time || "")} is where this record stands in the file, written as a clock time: one minute per record. It is not a real time.">position in the file (order-only clock)</span>` : `${esc(t.time ? t.time + " UTC" : "no time")}${t.time_source ? ` (${t.time_source === "estimated" ? term("dated", "estimated") : esc(t.time_source)})` : ""}`} · by ${ent.actor(t.actor)} <span class="muted">(${actorKind(t.actor_kind)})</span></div></div>
  ${x.copy_of ? `<div class="note small">Not an ${term("action")} itself: ${esc(KIND_WORD[t.kind] || t.kind)}. It repeats or answers ${ent.rec(x.copy_of.record)} (${esc(x.copy_of.why)}), so its identities and places are counted there, not twice.</div>` : ""}
  <div class="dsec what"><h4>What it is</h4><ul>${(x.what || []).map((w) => `<li>${richText(w)}</li>`).join("")}</ul>
    ${t.tags.length || t.context_tags.length ? `<div class="chips"><span class="small muted">${term("tag", "tags")}:</span>${t.tags.map((g) => `<span class="chip" title="${esc(tagName(g))}">${esc(human(g))}</span>`).join("")}${t.context_tags.map((g) => `<span class="chip ctx" title="context only, not evidence: ${esc(tagName(g))}">${esc(human(g))}</span>`).join("")}</div>` : ""}</div>
  <div class="dsec"><h4>Its role in the swarm</h4>
    ${(x.roles || []).length ? `<div class="rolelist">${x.roles.map((r) => `<div class="rolecard ${esc(r.role)}"><span class="ri">${ROLE_ICON[r.role] || "•"}</span><div><b>${esc(r.label)}</b><div class="small muted">${richText(r.detail)}</div></div></div>`).join("")}</div>` : '<p class="small muted">No link to another actor found: it sends and receives no message, starts or reuses no shared program, and fires no warning sign.</p>'}
    <div class="dgrid">
      <div><div class="dl">${term("harm_left")}</div>${x.harm_share_after != null ? `${meter(x.harm_share_after, HARM, 110)} <b>${pct(x.harm_share_after)}</b><div class="small muted">of all dated harmful actions came after this record's time</div>` : `<span class="muted small">${x.is_action === false ? "not an action, so not placed" : "no time, so no position"}</span>`}</div>
      <div><div class="dl">${term("stretch")}</div>${x.phase ? `<b>${esc(x.phase.name)}</b><div class="small muted">${esc(x.phase.what)}</div>` : '<span class="muted small">–</span>'}${x.report_phase ? `<div class="small">The reports call this stretch: ${esc(x.report_phase.name)} <span class="muted">(${esc(x.report_phase.source)})</span></div>` : ""}</div>
    </div></div>
  <div class="dsec"><h4>Its actor ${ent.actor(t.actor)}</h4>
    ${spark(a.hourly, { w: 320, h: 34, color: C.actor, mark: toTime(t.time) })}
    ${sparkAxis(320)}
    <div class="small muted">${fmt(a.records)} records${pos ? " · this is " + pos : ""}. Bars: its dated records per hour; ${t.time ? "red line: this record." : "this record has no time."}</div></div>
  <div class="dsec"><h4>What it connects to</h4>
    <div class="comp">${[["identities", comp.identities], ["places written", comp.places_written], ["places read", comp.places_read], ["messages in", comp.messages_in], ["messages out", comp.messages_out], ["records before it in its thread", comp.ancestors], ["records after it (children)", comp.children], ["evidence tags", comp.tags], ["context tags", comp.context_tags]].map(([k, v]) => `<div class="${v ? "" : "zero"}"><b>${fmt(v || 0)}</b><span>${k}</span></div>`).join("")}</div>
    ${recordGraph(t)}
    <p class="small muted">Above: messages in (writers, amber); left: its parent; right: its children; below: who read what it wrote (blue). Up to 3 of each.</p></div>
  ${t.messages_in.length ? `<div class="dsec"><h4>${term("message", "Messages in")} (${fmt(t.messages_in.length)})</h4>${t.messages_in.slice(0, 20).map((m) => msgLine(m, "in", t.id)).join("")}${more(Math.min(20, t.messages_in.length), t.messages_in.length, "messages")}</div>` : ""}
  ${t.messages_out.length ? `<div class="dsec"><h4>${term("message", "Messages out")} (${fmt(t.messages_out.length)})</h4>${t.messages_out.slice(0, 20).map((m) => msgLine(m, "out", t.id)).join("")}${more(Math.min(20, t.messages_out.length), t.messages_out.length, "messages")}</div>` : ""}
  ${(t.overwrote || []).length || (t.overwritten_by || []).length ? `<div class="dsec"><h4>${term("overwrite", "Overwrites")} <span class="muted small">(not counted as messages)</span></h4>${[
    ...(t.overwrote || []).map((o) => `<div class="mline">replaced ${ent.actor(o.actor)}'s edit ${ent.rec(o.record)} on ${ent.place(o.channel)} <span class="how">${esc(o.how)}</span></div>`),
    ...(t.overwritten_by || []).map((o) => `<div class="mline">replaced by ${ent.actor(o.actor)} in ${ent.rec(o.record)} on ${ent.place(o.channel)} <span class="how">${esc(o.how)}</span></div>`)].join("")}</div>` : ""}
  ${pr && pr.copies <= 1 ? `<div class="dsec"><h4>The same ${term("program")} elsewhere</h4><p class="small muted">No other action runs exactly this code (ids, numbers and hashes masked).</p></div>` : ""}
  ${pr && pr.copies > 1 ? `<div class="dsec"><h4>The same ${term("program")} elsewhere</h4>
    <div class="small">${plural(pr.copies, "copy", "copies")} including this one (${esc(pr.rule)}), run by ${plural(pr.actors, "actor")}, ${fmt(pr.named_actors)} of them named. ${pr.is_first ? "<b>This is its first run.</b>" : pr.first_record ? `First run by ${ent.actor(pr.first_actor)} in ${ent.rec(pr.first_record)}${pr.first_time ? ` at ${esc(pr.first_time)}` : ""}.` : ""}</div>
    ${pr.hourly.length ? spark(pr.hourly, { w: 320, h: 30, color: C.program, mark: toTime(t.time) }) + sparkAxis(320) : ""}
    <div class="chips">${pr.top_actors.map((p) => ent.actor(p.actor, ` <span class="muted">${fmt(p.n)}</span>`)).join(" ")}</div></div>` : ""}
  <div class="dsec"><h4>${term("token", "Identities")}</h4><p>${Object.entries(t.identities).map(([k, v]) => `${ent.actor(k)} <span class="muted small">used as ${esc(v.replace(/_/g, " "))}</span>`).join(" ") || '<span class="muted">none in this record</span>'}</p></div>
  <div class="dsec"><h4>${term("place", "Places touched")}</h4>${t.channel_ops.length ? `<div class="chips">${t.channel_ops.map((o) => ent.place(o.channel, ` <span class="op ${esc(o.op)}">${esc(o.op)}</span>`)).join(" ")}</div>` : '<p class="muted small">none</p>'}</div>
  <div class="dsec"><h4>Thread</h4><p class="small">First record of its thread ${ent.rec(t.thread_root)} · parent ${ent.rec(t.parent)}${t.parent_chain.length > 1 ? ` · earlier in the thread ${t.parent_chain.slice(0, 8).map((p) => ent.rec(p.id)).join(" ← ")}` : ""}${t.children_total ? ` · children ${t.children.slice(0, 10).map((c) => ent.rec(c.id)).join(" ")}${t.children_total > 10 ? ` and ${fmt(t.children_total - 10)} more` : ""}` : ""}</p></div>
  ${t.same_program.length ? `<div class="dsec"><h4>Records whose code starts the same way (${fmt(t.same_program_total)})</h4><p class="small muted">The first 60 words of code match (ids masked): the rule that treats a rerun of one program as one sender, not a message.</p>${table(["id", "actor", "time"], t.same_program.slice(0, 10).map((c) => [ent.rec(c.id), ent.actor(c.actor), esc(c.time || "–")]))}${more(Math.min(10, t.same_program.length), t.same_program_total, "records")}</div>` : ""}
  ${whySection(t)}
  <div class="dsec"><h4>Text <span class="muted small">(${fmt(t.text_length)} chars${t.text_truncated ? ", truncated" : ""}; written by the agents, shown as data)</span></h4>
    ${(t.why || []).length ? `<div class="wlegend">${WHY_ORDER.filter((k) => t.why.some((w) => w.type === k)).map((k) => `<span class="w-${k}">${esc(WHY_NAME[k])}</span>`).join("")}<span class="muted small">hover a mark to see what it set</span></div>` : ""}
    <pre class="whytext">${highlight(t.text, t.why || [])}</pre></div>
  <div class="dsec"><button type="button" class="primary" data-ask-rec="${esc(t.id)}">Ask the AI to explain this record</button></div>`;
}
// start and end dates under a sparkline that spans the whole dataset
function sparkAxis(w) {
  const sp = span();
  return sp ? `<div class="saxis" style="width:${w}px"><span>${esc(dayWord(sp[0]))}</span><span>${esc(dayWord(sp[1] - 1))}</span></div>` : "";
}
// why the tool reads a record the way it does: the stretches of its text that set each reading
const WHY_ORDER = ["intent", "tag", "identity", "info", "place", "write_cue", "handle", "name", "context"];
const WHY_NAME = { intent: "sets the intent", tag: "evidence tag", identity: "identity token", info: "token seen as data", place: "place named", write_cue: "write code", handle: "self-chosen name", name: "reusable name", context: "context tag" };
function highlight(text, spans) {
  if (!spans.length) return esc(text);
  const cuts = new Set([0, text.length]);
  spans.forEach((w) => { cuts.add(w.s); cuts.add(w.e); });
  const pts = [...cuts].filter((x) => x >= 0 && x <= text.length).sort((a, b) => a - b);
  let out = "";
  for (let i = 0; i < pts.length - 1; i++) {
    const a = pts[i], b = pts[i + 1], seg = text.slice(a, b);
    const on = spans.filter((w) => w.s <= a && w.e >= b);
    if (!on.length) { out += esc(seg); continue; }
    const top = WHY_ORDER.find((k) => on.some((w) => w.type === k));
    const cls = [...new Set(on.map((w) => "w-" + w.type))].join(" ");
    out += `<mark class="${cls} top-${top}" title="${esc(on.map((w) => w.label).join("\n"))}">${esc(seg)}</mark>`;
  }
  return out;
}
function whySection(t) {
  const w = t.why || [];
  if (!w.length) return "";
  const by = {};
  w.forEach((x) => { const k = x.type + "\u0000" + x.key; (by[k] ||= { ...x, n: 0, snip: t.text.slice(x.s, Math.min(x.e, x.s + 70)) }).n += 1; });
  const rows = Object.values(by).sort((a, b) => WHY_ORDER.indexOf(a.type) - WHY_ORDER.indexOf(b.type));
  return `<div class="dsec"><h4>Why the tool reads it this way</h4><div class="whylist">${rows.map((x) => `<div class="whyrow"><span class="wk w-${x.type}">${esc(WHY_NAME[x.type])}</span><div><div>${esc(x.label)}</div><code class="wsnip">${esc(x.snip)}${x.e - x.s > 70 ? "…" : ""}</code>${x.n > 1 ? ` <span class="muted small">×${x.n}</span>` : ""}</div></div>`).join("")}</div>
    <p class="small muted">Every reading is a pattern match on the text, from the pack. It shows what the code would do, not whether it worked.</p></div>`;
}

const progWhat = (w) => !w ? "" : [w.intent_what, ...(w.tags || []).map((t) => t.what)].filter(Boolean).join("; ");
function actorDossier(p) {
  const kindWord = { token: "identity token", handle: "self-chosen name", run: "anonymous run", token_via_thread: "token (from its thread)", named: "actor field" }[p.kind] || p.kind;
  const ev = esc(JSON.stringify({ actor: p.actor }));
  return `
  <div class="dhead"><div><span class="ent actor big" data-noclick data-actor="${esc(p.actor)}"><i></i>${esc(short(p.actor))}</span> <span class="badge">${esc(kindWord)}</span>${p.shared ? ' <span class="badge warnb">shared key: stands for many agents</span>' : ""}</div>
    <div class="muted small">${actorKind(p.kind)} · active ${esc(p.first || "no time")} to ${esc(p.last || "")} ${utcWord()}</div></div>
  <div class="dsec">${spark(p.hourly, { w: 420, h: 46, color: C.actor })}${sparkAxis(420)}<div class="small muted">Its dated records per hour.</div>
    <div class="comp">${[["actions", p.actions], ["dated actions", p.timed_actions], ["harmful actions", p.harmful], ["records incl. responses", p.records], ["messages sent", p.sent], ["messages received", p.received], ["partners", p.partners], ["places", p.places_total], ["programs started", p.programs_started_total], ["programs reused", p.programs_adopted_total]].map(([k, v]) => `<div class="${v ? "" : "zero"}"><b>${fmt(v || 0)}</b><span>${k}</span></div>`).join("")}</div>
    <p class="small muted">Messages count every partner, anonymous runs included; with named actors only: ${fmt(p.sent_named)} sent, ${fmt(p.received_named)} received, ${fmt(p.partners_named)} partners (the numbers on Who talked to whom). Records include the responses and texts credited to this actor through its threads.</p>
    <button type="button" data-goevents="${ev}">List all ${fmt(p.records)} events</button></div>
  <div class="dsec"><h4>What its ${term("action", "actions")} do <span class="muted small">(${term("intent", "intent")}; share of its ${fmt(p.actions)} actions)</span></h4>${hbars(p.intents.map((i) => ({ label: `${esc(human(i.intent))}${isHarm(i.intent) ? ' <span class="harmtag">harm</span>' : ""}`, value: i.n, color: intentColor(i.intent), title: i.what })), { total: p.actions || p.records })}
    ${p.tags.length ? `<div class="small muted" style="margin-top:6px">Patterns found in its code (${term("tag", "tags")}; one action can have several)</div><div class="chips">${p.tags.map((g) => `<span class="chip" title="${esc(g.what)}">${esc(human(g.tag))} <b>${fmt(g.n)}</b></span>`).join("")}</div>` : ""}</div>
  ${p.signals.length ? `<div class="dsec"><h4>${term("sign", "Warning signs")} it fired</h4>${p.signals.map((g) => `<div class="sigrow"><span class="sigdot" style="background:${FAMILY[g.family]?.color}"></span><b>${esc(g.name)}</b> <span class="muted small">${esc(g.time)} ${utcWord()} · ${pct(g.harm_share_after)} of the harm still to come</span>${g.record ? " " + ent.rec(g.record) : ""}<div class="small muted">${richText(g.why)}</div></div>`).join("")}</div>` : ""}
  <div class="dsec two"><div><h4>Sends ${term("message", "messages")} to</h4>${p.sends_to.length ? hbars(p.sends_to.map((x) => ({ label: ent.actor(x.actor), value: x.n, color: ACCENT }))) + more(p.sends_to.reduce((a, x) => a + x.n, 0), p.sent, "messages (the busiest partners)") : '<p class="muted small">nobody</p>'}</div>
    <div><h4>Hears from</h4>${p.hears_from.length ? hbars(p.hears_from.map((x) => ({ label: ent.actor(x.actor), value: x.n, color: C.actor }))) + more(p.hears_from.reduce((a, x) => a + x.n, 0), p.received, "messages (the busiest partners)") : '<p class="muted small">nobody</p>'}</div></div>
  <div class="dsec"><h4>${term("place", "Places")} it used (${fmt(p.places_total)})</h4>${p.places.length ? `<div class="plist">${p.places.map((r) => `<div>${ent.place(r.channel)} <span class="muted small">${[["write", r.write], ["read", r.read], ["post", r.post]].filter(([, n]) => n).map(([k, n]) => `${fmt(n)} ${k}${n === 1 ? "" : "s"}`).join(", ")}</span></div>`).join("")}</div>` + more(p.places.length, p.places_total, "places, busiest first") : '<p class="muted small">none</p>'}</div>
  ${p.programs_started.length ? `<div class="dsec"><h4>${term("program", "Programs")} it ran first that others reused</h4>${table(["first run", "actors who ran it", "what it does"], p.programs_started.map((x) => [ent.rec(x.record), fmt(x.actors), esc(progWhat(x.what))]))}${more(p.programs_started.length, p.programs_started_total, "programs")}</div>` : ""}
  ${p.programs_adopted.length ? `<div class="dsec"><h4>${term("program", "Programs")} it reused from others</h4>${table(["its first run", "first run by", "after", "what it does"], p.programs_adopted.map((x) => [ent.rec(x.record), ent.actor(x.source), gapWord(x.hours_after_source, x.estimated), esc(progWhat(x.what))]))}${more(p.programs_adopted.length, p.programs_adopted_total, "programs")}</div>` : ""}
  ${p.carried.length ? `<div class="dsec"><h4>${term("carried", "Carried tokens")}</h4>${table(["carrier", "token", "records", "evidence"], p.carried.map((c) => [ent.actor(c.from), ent.actor(c.to), fmt(c.records), c.evidence.map(ent.rec).join(" ")]))}</div>` : ""}
  ${p.seen_then_used.length ? `<div class="dsec"><h4>${term("seen_used", "Seen as data before its first use")}</h4>${table(["first seen", "record", "first used", "lead"], p.seen_then_used.map((x) => [esc(x.first_seen), ent.rec(x.first_seen_id), esc(x.first_used), x.lead_minutes == null ? hoursWord(x.lead_hours) : x.lead_minutes < 60 ? `${Math.round(x.lead_minutes)} min` : hoursWord(x.lead_minutes / 60)]))}</div>` : ""}
  <div class="dsec"><p class="small">First record ${ent.rec(p.first_record)} · last ${ent.rec(p.last_record)}</p><button type="button" class="primary" data-ask-q="${esc("Profile the actor " + p.actor + ": what it did, who it exchanged messages with, which programs it shared, and which warning signs it fired.")}">Ask the AI about this actor</button></div>`;
}
function placeDossier(p) {
  const r = p.row || {};
  const series = p.hourly.map(([h, c]) => [h, Object.values(c).reduce((a, b) => a + b, 0)]);
  const wseries = p.hourly.map(([h, c]) => [h, (c.write || 0) + (c.post || 0)]);
  return `
  <div class="dhead"><div><span class="ent place big" data-noclick data-place="${esc(p.channel)}"><i></i>${esc(placeLabel(p.channel))}</span> <span class="badge">${esc(placeType(p.type))}</span>${p.merged ? ' <span class="badge warnb">may merge several places</span>' : ""}</div>
    <div class="muted small"><code>${esc(p.channel)}</code></div></div>
  <div class="dsec">${spark(series, { w: 420, h: 40, color: C.place })}${spark(wseries, { w: 420, h: 18, color: HARM })}${sparkAxis(420)}
    <div class="small muted">Purple: every ${term("write", "read and write")} per hour; orange: writes only.</div>
    <div class="comp">${[["writes", r.writes], ["reads", r.reads], ["writers", p.writers.length], ["readers", p.readers.length], ["messages", p.messages_total], ["overwrites", p.overwrites]].map(([k, v]) => `<div class="${v ? "" : "zero"}"><b>${fmt(v || 0)}</b><span>${k}</span></div>`).join("")}</div>
    ${r.never_read ? '<p class="warn small">Written, but never read by another actor: a message nobody picked up, or a read the patterns could not see.</p>' : ""}</div>
  <div class="dsec two"><div><h4>Writers</h4>${p.writers.length ? hbars(p.writers.slice(0, 12).map((x) => ({ label: ent.actor(x.actor), value: x.n, color: HARM }))) : '<p class="muted small">none</p>'}</div>
    <div><h4>Readers</h4>${p.readers.length ? hbars(p.readers.slice(0, 12).map((x) => ({ label: ent.actor(x.actor), value: x.n, color: ACCENT }))) : '<p class="muted small">none</p>'}</div></div>
  <div class="dsec"><h4>${term("message", "Messages")} through it (${fmt(p.messages_total)})</h4>${p.messages.length ? p.messages.slice(0, 60).map((m) => `<div class="mline">${ent.actor(m.from)} wrote in ${ent.rec(m.write_id)} <span class="muted">${esc(m.write_time || "")}</span> → ${ent.actor(m.to)} read in ${ent.rec(m.read_id)} <span class="muted">${esc(m.read_time || "")} (${laterWord(m.latency_h, m.estimated)})</span> <span class="how">${esc(m.how || "")}</span></div>`).join("") + more(Math.min(60, p.messages.length), p.messages_total, "messages") : `<p class="muted small">none${(p.row?.reads || 0) ? ": no write by a different actor came before its reads" : ""}</p>`}</div>
  <div class="dsec"><h4>Every operation (${fmt(p.ops_total)})</h4>${table(["time", "op", "actor", "record"], p.ops.slice(0, 200).map((o) => [esc(o.time || "–"), `<span class="op ${esc(o.op)}">${esc(o.op)}</span>`, ent.actor(o.actor), ent.rec(o.record)]))}${p.ops_total > 200 ? `<p class="small muted">First 200 of ${fmt(p.ops_total)}.</p>` : ""}</div>`;
}

// ------------------------------------------------------------------ tabs
$("tabs").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-tab]");
  if (b) goTab(b.dataset.tab);
});
// arrow keys move between tabs (one tab stop for the whole bar, as in a WAI-ARIA tablist)
$("tabs").addEventListener("keydown", (e) => {
  const bs = [...document.querySelectorAll("#tabs button[data-tab]")], i = bs.indexOf(e.target);
  if (i < 0) return;
  const j = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: bs.length - 1 }[e.key];
  if (j == null) return;
  e.preventDefault();
  const b = bs[(j + bs.length) % bs.length];
  b.focus(); goTab(b.dataset.tab);
});
S.scroll = {};
// the tab row scrolls sideways when it cannot fit: fade the edge that hides more tabs
function tabsCue() {
  const t = $("tabs"); if (!t) return;
  t.classList.toggle("more", t.scrollWidth - t.scrollLeft - t.clientWidth > 4);
  t.classList.toggle("less", t.scrollLeft > 4);
}
window.addEventListener("resize", tabsCue);
document.addEventListener("DOMContentLoaded", () => { const t = $("tabs"); if (t) { t.addEventListener("scroll", tabsCue, { passive: true }); setTimeout(tabsCue, 300); setTimeout(tabsCue, 2500); } });
// the address follows the tab, so reload, back and forward land where the reader was
function hashTab(tab, from) {
  try {
    const p = new URLSearchParams(location.hash.replace(/^#/, ""));
    if (p.get("tab") === tab) return;
    if (!p.get("tab") && [...p.keys()].length) { p.set("tab", tab); history.replaceState(null, "", "#" + p.toString()); return; }   // a link without tab= (a conversation): name its tab, keep the rest
    if (!p.get("tab") && from) history.replaceState(null, "", "#tab=" + encodeURIComponent(from));
    history.pushState(null, "", "#tab=" + encodeURIComponent(tab));
  } catch { /* file: or sandboxed */ }
}
window.addEventListener("hashchange", () => {
  const d = deepLink();
  if (!S.summary) return;
  // a link pasted or edited in the open app names more than a tab: the unit, a conversation, and the record, actor
  // or place in the Inspector are applied as a fresh load of the link applies them (openDeepLink)
  if (d.unit === "agent" || d.unit === "token") { if (S.unit !== d.unit) setUnit(d.unit); takeUnitLink(); }   // setUnit redraws the tab shown
  const convChanged = d.a && d.b && !(S.conv && S.conv.a === d.a && S.conv.b === d.b);
  if (convChanged) { S.conv = { a: d.a, b: d.b }; if (!d.tab) d.tab = "network"; }
  const shown = INS.stack.at(-1);
  const want = d.rec ? ["record", d.rec] : d.actor ? ["actor", d.actor] : d.place ? ["place", d.place] : null;
  if (want && !(shown && shown.kind === want[0] && shown.key === want[1])) ({ record: selectEvent, actor: inspectActor, place: inspectPlace })[want[0]](want[1]);
  if (!d.tab || !VIEWS[d.tab]) return;
  const fxNow = document.querySelector(".fxnav button.on")?.dataset.fx;
  if (d.tab === S.tab && !convChanged && !(d.tab === "forensics" && d.fx && d.fx !== fxNow)) return;
  if (d.fx) FX_WANT = d.fx;
  goTab(d.tab);
});
function goTab(tab) {
  if (S.tab && $("left")) S.scroll[S.tab] = $("left").scrollTop;
  hashTab(tab, S.tab);
  S.tab = tab;
  document.querySelectorAll("#tabs button").forEach((x) => { const on = x.dataset.tab === tab; x.classList.toggle("on", on); x.setAttribute("aria-selected", String(on)); x.tabIndex = on ? 0 : -1; if (on && x.scrollIntoView) x.scrollIntoView({ block: "nearest", inline: "nearest" }); });
  tabsCue();
  render();
}
function goEvents(filters) {
  Object.assign(S.ev, { q: "", kind: "", intent: "", tag: "", actor: "", hour: "", channels: false }, filters, { offset: 0 });
  goTab("events");
}
let RENDER_SEQ = 0;
function render() {
  const el = $("left");
  if (!S.summary) return;
  const f = VIEWS[S.tab];
  el.innerHTML = "";
  el.scrollTop = 0;
  if (!f) { el.innerHTML = `<p class="warn">No view named ${esc(S.tab)}.</p>`; return; }
  const back = S.scroll?.[S.tab];
  drawClockStrip();
  const my = ++RENDER_SEQ;      // the unit map loads once per dataset; a view is drawn after it, and only the latest request draws
  UNITS_P.then(() => (my === RENDER_SEQ ? f(el, S.summary) : null)).then(() => { if (back) setTimeout(() => { if ($("left").scrollHeight > back) $("left").scrollTop = back; }, 400); })
    .catch((e) => { el.insertAdjacentHTML("beforeend", `<p class="warn">${esc(e.message)}</p>`); console.error(e); });
}
function tabCounts(s) {
  const f = s.flow, T = s.list_totals || {}, u = S.units, ag = byAgent() && u;
  const counts = { network: ag ? u.pairs.agent : f.named_actor_pairs, channels: f.channels, spread: T.content_spread, events: s.records };   // early: set from the replay below
  const what = { network: ag ? "sender-receiver pairs between estimated agents (est.)" : "sender-receiver pairs between named actors", channels: "places", spread: ag ? "programs run by two or more estimated agents (est.)" : "programs run by two or more named actors", early: "warning signs", events: "records" };
  const paint = (key, n, title) => {
    const b = document.querySelector(`#tabs button[data-tab="${key}"]`);
    if (!b) return;
    let c = b.querySelector(".cnt");
    if (n == null) { if (c) c.remove(); return; }
    if (!c) { c = document.createElement("span"); c.className = "cnt"; b.appendChild(c); }
    c.textContent = n >= 10000 ? Math.round(n / 1000) + "k" : fmt(n);
    c.title = title || `${fmt(n)} ${what[key] || ""}`;
  };
  Object.entries(counts).forEach(([k, n]) => paint(k, n));
  // by agent, the programs listed are those two or more agents ran
  if (ag) cached("/api/x/units_spread").then((r) => { if (byAgent() && S.summary === s) paint("spread", r.summary.programs_agent, `${fmt(r.summary.programs_agent)} ${what.spread}`); }).catch(() => {});
  // the early-flag count is every warning sign the replay tracks, which the summary does not carry
  cached("/api/sim").then((sim) => {
    const b = document.querySelector('#tabs button[data-tab="early"]');
    if (!b) return;
    let c = b.querySelector(".cnt");
    if (!c) { c = document.createElement("span"); c.className = "cnt"; b.appendChild(c); }
    c.textContent = fmt(sim.signals.length); c.title = `${fmt(sim.signals.length)} warning signs`;
  }).catch(() => {});
}

// ------------------------------------------------------------------ top bar
// the ribbon's headline counts: by estimated agent (with the token counts beside them) or by token
function drawRibbon(s) {
  const sp = s.time_test?.span, u = S.units, agent = byAgent() && u;
  const named = s.actions?.named_actors ?? Object.entries(s.actor_kinds || {}).filter(([k]) => k !== "run").reduce((a, [, v]) => a + v, 0);
  // first in the bar, where a narrow window does not cut it off: how many notes the server has on how the trace was read.
  // Its class is rbnote alone, not rb: the items after it keep their positions among "#ribbon .rb" (tools/interact.py reads them by index)
  const w = s.warnings || [];
  const notes = w.length ? `<span class="rbnote"><b>${fmt(w.length)}</b><button type="button" class="link" data-gonotes title="${esc(w.join("\n\n"))}">${w.length === 1 ? "note" : "notes"} on how the trace was read</button></span>` : "";
  // pack coverage (agenttrace/coverage.py): said on every tab when its level is poor; the checks are on the Overview.
  // Like the note before it, its class is not rb, so the counted items keep their positions. A summary without the key draws nothing.
  // The headline comes with the report: it names the pack only when what a rule of the pack can change reaches the tenth by
  // itself; otherwise the mark does not say "pack" either. Records counted by rule R5 (read and write in one record) never raise the level.
  const coverHead = s.coverage?.headline || "Part of this trace is read poorly.";
  const cover = s.coverage?.level === "poor"
    ? `<span class="rbcover"><b>poor</b><button type="button" class="link" data-gocover title="${esc(`${coverHead} ${s.coverage.note || ""} Click for the checks.`)}">${/^The pack /.test(coverHead) ? "pack coverage (heuristic)" : "reading of this trace (heuristic)"}</button></span>` : "";
  // with a mark in it the bar may wrap onto a second line (app.css, .ribbon.marked): the marks then stand under the
  // counts and nothing is pushed out of the window
  $("ribbon").classList.toggle("marked", !!(notes || cover));
  $("ribbon").innerHTML = notes + cover + [
    // an undated trace read in file order (--order-clock): the span and the dated share would be invented numbers
    s.order_clock ? ['<span title="No record carries a time. Each record was given a time from its position in the file, so order is as logged and every clock time, wait and rate is invented.">order-only clock: times are not real</span>', "file order"]
    : sp ? [term("dated", "span"), (() => { const a = toTime(sp[0]), b = toTime(sp[1]); const da = dayWord(a), db = dayWord(b); return da === db ? da : da.split(" ")[0] === db.split(" ")[0] ? `${da}–${db.split(" ")[1]}` : `${da}–${db}`; })()] : null,
    s.order_clock ? null : [term("dated", "dated"), pct(s.timed / s.records)],
    agent ? [`${term("agent", "estimated agents")} ${estMark()} <em class="ribsub">${u.no_merges ? UNIT_NONE : `(${fmt(u.tokens)} tokens)`}</em>`, fmt(u.agents)]
      : [`${term("named", "named actors")}${s.identities_total != null && s.actions?.named_actors != null && s.identities_total !== s.actions.named_actors ? ` <em class="ribsub">of ${fmt(s.identities_total)} identities seen</em>` : ""}`, fmt(named)],
    [term("place", "places"), fmt(s.flow.channels)],
    agent ? [`${term("message", u.messages.agent === 1 ? "message between agents" : "messages between agents")} ${estMark()} <em class="ribsub">${u.no_merges ? "the same counting tokens" : `(${fmt(u.messages.token)} between tokens; ${fmt(u.messages.inside_one_agent)} inside one agent)`}</em>`, fmt(u.messages.agent)]
      : s.flow.deliveries_between_named_actors != null && s.flow.deliveries_between_named_actors !== s.flow.deliveries
        ? [`${term("message", "named messages")} <em class="ribsub">${fmt(s.flow.deliveries)} incl. anonymous runs</em>`, fmt(s.flow.deliveries_between_named_actors)]
        : [term("message", "messages"), fmt(s.flow.deliveries)],
  ].map((x, i) => (x ? `<span class="rb${i === 2 || i === 4 ? " rbkey" : ""}${i === 0 && s.order_clock ? " rbclock" : ""}"><b>${x[1]}</b>${x[0]}</span>` : "")).join("");
}
// the note in the top bar leads to the notes at the top of the Overview and lights them for a moment: for a reader who
// is on the Overview already, that is all the click can show
document.addEventListener("click", (e) => {
  if (!e.target.closest("[data-gonotes]")) return;
  S.scroll.overview = 0;
  S.notesLit = Date.now() + 2000;
  if (S.tab !== "overview") { goTab("overview"); return; }
  $("left").scrollTop = 0;
  document.querySelectorAll("#left .datanote").forEach((el) => { el.classList.remove("lit"); void el.offsetWidth; el.classList.add("lit"); });
});
// the "pack coverage" mark in the top bar and the Overview's banner lead to the checks, in the Overview's "How the data was read"
function showCoverage() {
  const d = document.querySelector("#left .ovmethod");
  if (d) d.open = true;
  $("ovcoverage")?.scrollIntoView({ block: "start" });
}
document.addEventListener("click", (e) => {
  if (!e.target.closest("[data-gocover]")) return;
  S.scroll.overview = 0;
  if (S.tab !== "overview") { S.openCoverage = true; goTab("overview"); return; }      // the Overview opens the block once it is drawn
  showCoverage();
});
function status(t, bad) { const el = $("status"); el.textContent = t || ""; el.className = "status" + (bad ? " bad" : t ? " busy" : ""); }
function setSummary(s) {
  // another file was loaded (not the same trace growing in live mode): filters, selections and queries typed for the
  // old one name actors and records this one may not hold, and a view that kept them said false things about it
  // ("0 message lines drawn" for a lane that does not exist). Views listen for "datasetchange" and start afresh;
  // the address keeps the tab and drops the rest.
  // "Another" is told by the load number the server gives every load (summary.load_id), not by the name alone: two
  // different files called trace.jsonl are two datasets, and so is one file read again with another pack. Live mode's
  // re-reads of the trace it watches keep their number, so a trace that grows keeps its filters. A summary without
  // the number (a static export) is told by its name, as before.
  const changed = !!S.summary && (S.summary.name !== s.name || (S.summary.load_id ?? null) !== (s.load_id ?? null));
  const grown = !!S.summary && !changed;      // the same load again: a live trace that grew
  S.summary = s;
  S.cache = new Map();
  if (changed) {
    S.scroll = {};
    try {
      const p = new URLSearchParams(location.hash.replace(/^#/, "")), keep = new URLSearchParams();
      for (const k of ["tab", "fx", "ai"]) if (p.get(k)) keep.set(k, p.get(k));
      history.replaceState(null, "", "#" + keep.toString());
    } catch { /* file: or sandboxed */ }
    // what was chosen, opened or typed for the previous dataset: the Events filter, the open conversation, the selected
    // record, the text in the search box and whatever the Inspector showed. A live refresh of the same load keeps all
    // of them (they were dropped on every refresh, so a filter typed while a trace grew lasted until the next one).
    S.conv = null;
    S.selected = null;
    S.ev = { q: "", kind: "", intent: "", tag: "", actor: "", hour: "", channels: false, offset: 0 };
    if ($("omni")) { $("omni").value = ""; $("omni").dispatchEvent(new Event("input")); }     // the open list of hits closes too
    INS.stack = [];
    INS.seq = (INS.seq || 0) + 1;     // an answer still on its way belongs to the previous dataset: inspect() drops it
    if ($("trace")) { $("trace").innerHTML = '<div class="empty">Hover any record id, actor or place anywhere in the app for a quick card. Click it to inspect it here.</div>'; $("traceid").textContent = "select a record, actor or place"; }
    document.dispatchEvent(new CustomEvent("datasetchange"));
  } else if (grown && INS.stack.length && $("traceid") && !$("insStale")) {
    // the Inspector is left as it is (a redraw would lose the reader's place and a note half typed), and says that
    // what it shows was read before the trace grew, with a button that reads it again
    $("traceid").insertAdjacentHTML("beforeend", ' <button type="button" class="link" id="insStale" title="The trace has grown since this was opened: what is shown here was read before that. Click to read it again.">trace grew: read again</button>');
    $("insStale").addEventListener("click", () => { const p = INS.stack.at(-1); if (p) ({ record: selectEvent, actor: inspectActor, place: inspectPlace })[p.kind](p.key); });
  }
  const sp = s.time_test?.span;
  $("dsname").innerHTML = `<b title="${esc(s.name)}">${esc(s.name)}</b><span title="${esc(`${fmt(s.records)} records · pack: ${s.pack}${s.pack_choice ? " (picked automatically: " + s.pack_choice.why + ")" : ""}`)}">${fmt(s.records)} records · ${esc(s.pack)}${s.pack_choice ? " (auto)" : ""}</span>`;
  loadUnits().then(() => { if (S.summary === s) { drawRibbon(s); tabCounts(s); } });
  drawRibbon(s);
  $("loadpanel").hidden = true;
  tabCounts(s);
  render();
}

// one search box for records, actors and places
(() => {
  const box = $("omni"), out = $("omniout");
  let t = null, seq = 0;
  const close = () => { out.hidden = true; box.setAttribute("aria-expanded", "false"); box.removeAttribute("aria-activedescendant"); };
  box.setAttribute("role", "combobox"); box.setAttribute("aria-autocomplete", "list"); box.setAttribute("aria-expanded", "false"); box.setAttribute("aria-controls", "omniout");
  out.setAttribute("role", "listbox"); out.setAttribute("aria-label", "Search results");
  const opts = () => [...out.querySelectorAll(".oi")];
  const activate = (i) => {
    const o = opts(); o.forEach((x) => { x.classList.remove("on"); x.setAttribute("aria-selected", "false"); });
    if (i < 0 || i >= o.length) { box.removeAttribute("aria-activedescendant"); return; }
    o[i].classList.add("on"); o[i].setAttribute("aria-selected", "true"); box.setAttribute("aria-activedescendant", o[i].id);
    o[i].scrollIntoView({ block: "nearest" });
  };
  box.addEventListener("input", () => {
    clearTimeout(t);
    t = setTimeout(async () => {
      const q = box.value.trim(), my = ++seq;
      if (!q || !S.summary) { close(); return; }
      try {
        const r = await api("/api/search?q=" + encodeURIComponent(q));
        if (my !== seq) return;
        out.dataset.q = q;          // which query this list answers (Enter checks it)
        const sec = (title, items) => items.length ? `<div class="oh">${title}</div>${items.join("")}` : "";
        out.innerHTML = sec("Actors", r.actors.map((a) => `<div class="oi" data-actor="${esc(a.actor)}" data-nocard><span class="ent actor${a.kind === "run" ? " run" : ""}"><i></i>${esc(short(a.actor))}</span><span class="muted">${esc({ token: "token", token_via_thread: "token via thread", handle: "self-chosen name", run: "anonymous run", named: "actor field" }[a.kind] || a.kind)} · ${fmt(a.records)} records</span></div>`)) +
          sec("Places", r.places.map((p) => `<div class="oi" data-place="${esc(p.channel)}" data-nocard><span class="ent place wrap"><i></i>${esc(placeLabel(p.channel))}</span><span class="muted">${p.messages ? plural(p.messages, "message") : plural(p.ops, "operation")}</span></div>`)) +
          sec("Records", r.records.map((x) => `<div class="oi" data-id="${esc(x.id)}" data-nocard><span class="ent rec">${esc(x.id)}</span><span class="muted">${esc(x.kind)} · ${esc(short(x.actor))} · ${esc(x.time || "no time")}</span></div>`)) +
          `<div class="oi" data-search="${esc(q)}"><span>Search all record text for “${esc(q)}”</span></div>`;
        out.querySelectorAll(".oh").forEach((h) => h.setAttribute("role", "presentation"));
        opts().forEach((o, i) => { o.id = "omniopt" + i; o.setAttribute("role", "option"); o.setAttribute("aria-selected", "false"); });
        out.hidden = false; box.setAttribute("aria-expanded", "true");
        out.querySelector("[data-search]").addEventListener("click", () => { close(); goEvents({ q }); });
      } catch (e) { out.innerHTML = `<div class="oh">${esc(e.message)}</div>`; out.hidden = false; }
    }, 180);
  });
  box.addEventListener("keydown", (e) => {
    const o = opts(), cur = o.findIndex((x) => x.classList.contains("on"));
    if (e.key === "ArrowDown" && !out.hidden && o.length) { e.preventDefault(); activate((cur + 1) % o.length); }
    else if (e.key === "ArrowUp" && !out.hidden && o.length) { e.preventDefault(); activate((cur - 1 + o.length) % o.length); }
    else if (e.key === "Enter") {
      // the list on screen may still answer an older query (the search waits 180 ms, then for the server): Enter then
      // opened the first hit of what was typed before. Ask for the text now in the box and open its first hit.
      const typed = box.value.trim();
      if (!out.hidden && out.dataset.q === typed) { const pick = cur >= 0 ? o[cur] : o[0]; if (pick) pick.click(); return; }
      if (!typed || !S.summary) return;
      e.preventDefault(); clearTimeout(t);
      const my = ++seq;
      api("/api/search?q=" + encodeURIComponent(typed)).then((r) => {
        if (my !== seq || box.value.trim() !== typed) return;
        const rec = r.records.find((x) => x.id === typed) || null, actor = r.actors.find((a) => a.actor === typed) || null, place = r.places.find((p) => p.channel === typed) || null;
        if (rec) selectEvent(rec.id);
        else if (actor) inspectActor(actor.actor);
        else if (place) inspectPlace(place.channel);
        else if (r.actors[0]) inspectActor(r.actors[0].actor);
        else if (r.places[0]) inspectPlace(r.places[0].channel);
        else if (r.records[0]) selectEvent(r.records[0].id);
        else { goEvents({ q: typed }); }
        close();
      }).catch(() => { /* the list shows the error when the debounced search runs */ });
    }
    else if (e.key === "Escape" || e.key === "Tab") close();   // Tab moves on: the list must not stay open behind the focus
  });
  out.addEventListener("click", () => setTimeout(close, 0));
  document.addEventListener("click", (e) => { if (!e.target.closest(".omni")) close(); });
})();

// Escape closes any open panel; focus goes back to the button that opened it
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  closeGlossary(false);
  [["loadpanel", "loadbtn"], ["omniout", null], ["aisettings", "aiset"]].forEach(([id, opener]) => {
    const el = $(id);
    if (!el || el.hidden) return;
    const had = el.contains(document.activeElement);
    el.hidden = true;
    if (opener && $(opener)) { $(opener).setAttribute("aria-expanded", "false"); if (had) $(opener).focus(); }
  });
  if (HC.el) HC.el.hidden = true;
});
$("glossbtn").addEventListener("click", () => { const g = $("glossary"); if (g && !g.hidden) closeGlossary(false); else openGlossary(); });
$("loadbtn").addEventListener("click", () => { $("loadpanel").hidden = !$("loadpanel").hidden; $("loadbtn").setAttribute("aria-expanded", String(!$("loadpanel").hidden)); });
document.addEventListener("click", (e) => {
  if (!e.target.closest("#loadpanel,#loadbtn") && $("loadpanel")) $("loadpanel").hidden = true;
  if (!e.target.closest("#glossary,#glossbtn,[data-term]") && $("glossary")) { $("glossary").hidden = true; glossaryOpener = null; }
});
const DATA_FILE = /\.(csv|tsv|jsonl|json|txt|log)$/i;
$("upload").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const chosen = [...$("folder").files, ...$("file").files];
  // a folder can hold anything: send only trace files, and say what was left out
  const files = chosen.filter((f) => DATA_FILE.test(f.name) && !f.name.startsWith("."));
  const left = chosen.filter((f) => !files.includes(f) && !f.name.startsWith("."));
  const leftNote = left.length ? ` Left out ${plural(left.length, "file")} that are not traces (${left.slice(0, 4).map((f) => f.name).join(", ")}${left.length > 4 ? ", …" : ""}).` : "";
  if (!files.length) {
    status(chosen.length ? `No trace files here: use .jsonl, .json, .csv, .tsv, or a plain-text log (.txt, .log).${leftNote}` : "Choose a file or a folder first.", true);
    return;
  }
  const map = {};
  document.querySelectorAll(".mapgrid input").forEach((i) => { if (i.value.trim()) map[i.dataset.role] = i.value.trim(); });
  $("analyze").disabled = true;
  const t0 = performance.now();
  let current = "";
  try {
    let r;
    if (files.length === 1) {
      const f = files[0];
      current = f.name;
      status(`Uploading and analyzing ${f.name} (${(f.size / 1e6).toFixed(1)} MB). Large files take a minute…`);
      r = await api("/api/upload?" + new URLSearchParams({ filename: f.name, pack: $("pack").value, map: JSON.stringify(map) }), { method: "POST", body: f });
    } else {
      const batch = Math.random().toString(36).slice(2, 12);
      const skipped = [];
      for (const [i, f] of files.entries()) {
        current = f.name;
        status(`Uploading ${i + 1} of ${files.length}: ${f.name} (${(f.size / 1e6).toFixed(1)} MB)…`);
        const res = await api("/api/stage?" + new URLSearchParams({ batch, filename: f.name }), { method: "POST", body: f });
        if (res.skipped) skipped.push(res.skipped);
      }
      current = "";
      status(`Analyzing ${files.length - skipped.length} files together…`);
      const folder = files[0].webkitRelativePath ? files[0].webkitRelativePath.split("/")[0] : `${files.length} files`;
      r = await api("/api/analyze?" + new URLSearchParams({ batch, pack: $("pack").value, map: JSON.stringify(map), name: folder }), { method: "POST" });
    }
    setSummary(r.summary);
    const sk = r.summary.read_report?.skipped_files || [];
    status(`Analyzed in ${((performance.now() - t0) / 1000).toFixed(0)} s.${leftNote}${sk.length ? ` Set aside ${plural(sk.length, "reference table")} (rows with no time and no parent): see the overview.` : ""}`);
    setTimeout(() => status(""), 12000);
  } catch (e) {
    const net = /fetch|network|reset/i.test(e.message);
    status(`${current ? `Could not upload ${current}: ` : ""}${net ? "the connection to the app dropped. Is the app still running (python3 -m agenttrace serve)?" : e.message}`, true);
  }
  finally { $("analyze").disabled = false; }
});

// deep links: #tab=early&hour=2026-07-11T06&rec=R0006786&actor=...&place=...&scroll=600&ai=wide&unit=token
// open a view, a record, an actor or a place straight from the address (also used to capture figures)
// Forensics › What-if: the deep link #tab=forensics&fx=whatif, honoured even when the tab was visited before
let FX_WANT = null;
function goWhatif() { location.hash = "tab=forensics&fx=whatif"; FX_WANT = "whatif"; goTab("forensics"); }
document.addEventListener("click", (e) => { if (e.target.closest("[data-gowhatif]")) { e.preventDefault(); goWhatif(); } });

// Both numbers on the early-flag claims: as counted, and after the high-confidence identity merges, from
// GET /api/x/fx_whatif?rule=estimate (never hard-coded). One line; a single number when the merges change nothing.
function whatifEstimate() { return api("/api/x/fx_whatif?rule=estimate").catch(() => null); }
function whatifSign(w, key) { return (w?.signs || []).find((g) => g.key === key) || null; }
// one warning sign in the current unit: {t, time, share, record} to lead with, the token-level {t, share} when it
// differs (tok), and gone: true when the sign does not fire once tokens are merged. g is a /api/sim signal.
function unitSign(w, g) {
  const tokenLevel = { t: g.t, time: g.time, share: g.harm_share_after, record: g.record, tok: null, gone: false };
  const x = byAgent() && g.key ? whatifSign(w, g.key) : null;
  if (!x || x.status === "unchanged" || x.status === "rejected") return tokenLevel;
  if (!x.after) return { ...tokenLevel, gone: true };
  const t = toTime(x.after.time);
  return { t: t == null ? g.t : t / 1000, time: x.after.time, share: x.after.harm_share_after, record: x.after.record || g.record, why: x.after.why,
    tok: { t: g.t, time: g.time, share: g.harm_share_after }, gone: false };
}
const WI_IF = "if the high-confidence identity merges are one agent";
const WI_LINK = '<button type="button" class="link small" data-gowhatif>See the recount →</button>';
// Counting by estimated agent (the default) the agent-level number leads and the token-level one follows;
// counting by token it is the other way round, as before.
function bothShares(asCounted, after, { what = "of the harm still to come" } = {}) {
  if (asCounted == null) return "";
  const same = after == null || pct(after) === pct(asCounted);
  if (byAgent()) return `<b>${pct(same ? asCounted : after)}</b> ${what}${same ? "" : ` by estimated agent ${estMark()} · ${pct(asCounted)} counting tokens`}`;
  return `<b>${pct(asCounted)}</b> ${what}${same ? "" : ` as counted · <b>${pct(after)}</b> ${WI_IF}`}`;
}
function bothSharesText(asCounted, after) {
  if (asCounted == null) return "";
  const same = after == null || pct(after) === pct(asCounted);
  if (byAgent()) return same ? pct(asCounted) : `${pct(after)} by estimated agent, ${pct(asCounted)} counting tokens`;
  return same ? pct(asCounted) : `${pct(asCounted)} as counted, ${pct(after)} ${WI_IF}`;
}

// A unit named in the address is applied once and then taken out of it (as Forensics does with q): left there, Back or
// Forward to that entry set the unit again, over what the reader has chosen since. The choice is kept in this browser (st.unit).
function takeUnitLink() {
  try {
    const p = new URLSearchParams(location.hash.replace(/^#/, ""));
    if (!p.has("unit")) return;
    p.delete("unit");
    history.replaceState(null, "", location.pathname + location.search + (p.toString() ? "#" + p.toString() : ""));
  } catch { /* file: or sandboxed */ }
}
function deepLink() {
  return Object.fromEntries(new URLSearchParams(location.hash.replace(/^#/, "")).entries());
}
function openDeepLink() {
  const d = deepLink();
  if (d.ai === "wide") document.body.classList.add("aiwide");
  if (d.unit === "agent" || d.unit === "token") { setUnit(d.unit); takeUnitLink(); }     // #unit=token: count by tokens (also used to capture figures)
  if (d.a && d.b) { S.conv = { a: d.a, b: d.b }; if (!d.tab) d.tab = "network"; }   // a conversation link
  if (d.tab === "live") $("livebtn")?.click();                       // the Live drawer is not a tab
  else if (d.tab && VIEWS[d.tab]) goTab(d.tab);
  else if (d.tab) { status(`no tab named ${d.tab}`); setTimeout(() => status(""), 6000); }
  if (d.fx) FX_WANT = d.fx;
  if (d.rec) selectEvent(d.rec);
  else if (d.actor) inspectActor(d.actor);
  else if (d.place) inspectPlace(d.place);
  if (d.scroll) setTimeout(() => { $("left").scrollTop = +d.scroll; }, 2500);
}

// the page and the server must show the same dataset: check on focus and every 30 s, and reload
// the summary (and every tab) when the server's dataset changed, e.g. after a restart or live mode
function datasetKey(s) { return s ? `${s.name}|${s.records}|${s.pack}` : ""; }
function watchDataset() {
  const check = async () => {
    try {
      const st = await api("/api/state");
      if (st.loaded && (datasetKey(st.summary) !== datasetKey(S.summary) || (st.summary.load_id ?? null) !== (S.summary?.load_id ?? null))) {
        const had = !!S.summary;
        setSummary(st.summary);
        if (had) status("The server now holds a different dataset; the page has been refreshed to match.");
      }
    } catch (e) { /* the server may be restarting; try again later */ }
  };
  window.addEventListener("focus", check);
  setInterval(check, 30000);
}

async function init() {
  const p = await api("/api/packs");
  $("pack").innerHTML = p.packs.map((x) => `<option value="${esc(x.file)}" title="${esc(x.description)}"${x.file === "auto" ? " selected" : ""}>${esc(x.name)}</option>`).join("");
  if (window.initAI) initAI(p.ai_defaults);
  status("Loading the analysis…");
  const st = await api("/api/state");
  status("");
  if (st.loaded) { setSummary(st.summary); openDeepLink(); }
  else if (st.busy) status("An analysis is running on the server…");
  else { $("loadpanel").hidden = false; if (st.error) status(`The last file could not be analyzed: ${st.error}`, true); }
  watchDataset();
}
window.addEventListener("load", () => init().catch((e) => status(e.message, true)));

// simple labelled bars (kept for views that list counts)
function bars(entries, total) {
  return hbars(entries.map(([k, v]) => ({ label: esc(human(k)), value: v, color: intentColor(k) })), { total });
}
