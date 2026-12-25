// Overview: the incident in one screen. Context from the public reports (when a context file matches
// the dataset), the whole incident on one chart, short answers to the challenge's questions, and what
// the swarm is made of. Every number is counted from the records or quoted with its source.
"use strict";
(() => {
  async function overview(el, s) {
    el.innerHTML = '<div id="ovw"><p class="muted">Loading…</p></div>';
    const names = await cached("/api/list?name=identities&limit=1000").catch(() => ({ rows: [] }));
    const lanesAll = await cached("/api/lanes").catch(() => null);
    ACTORS = new Set([...(names.rows || []).map((r) => r.identity), ...((lanesAll?.actors) || []).map((a) => a.actor)]);
    const [ctxR, sim, lanes, gapsR, wi, idr, us] = await Promise.all([
      cached("/api/context").catch(() => ({})), cached("/api/sim").catch(() => null),
      cached("/api/lanes").catch(() => null), cached("/api/gaps").catch(() => ({ rows: [] })), whatifEstimate(),
      cached("/api/x/identity").catch(() => null), unitSummary()]);
    const ag = byAgent() && us ? us : null;   // counting by estimated agent: the agent-level recount leads, the token counts follow
    const est = idr?.estimate || null;     // the Agents tab's estimate, for the identities → actors → agents line
    const ctx = ctxR.context, ms = ctxR.milestones;
    const f = s.flow, T = s.list_totals || {};
    const named = s.actions?.named_actors ?? Object.entries(s.actor_kinds || {}).filter(([k]) => k !== "run").reduce((a, [, v]) => a + v, 0);
    const sigs = sim?.signals || [];
    const firstOf = (fam) => sigs.find((g) => g.family === fam);
    const j = firstOf("joint"), sg = firstOf("single"), bl = firstOf("baseline");
    // the first sign of working together in the current unit: by agent it may be a different sign, later, or none at all
    const ja = ag ? us.first_joint?.after : null, jc = us?.first_joint?.as_counted || j;
    const host = $("ovw");
    if (!host || S.tab !== "overview") return;      // the user moved on while the data loaded
    host.innerHTML = `
    ${dataNotes(s)}
    ${ctx ? brief(ctx) : `<div class="card ovnoctx"><h2>${esc(s.name)}</h2><p class="muted small">No incident report is linked to this dataset, so this page shows only what the records say. To add context, put a file like <code>agenttrace/claims/incident_context.json</code> with a <code>match</code> rule for this dataset.</p></div>`}
    ${coverBanner(s)}
    ${card("The incident at a glance", '<div id="glance"></div><div id="glancekey" class="legend"></div>',
      { sub: `Dated actions per hour (${orderClock() ? timesWord() : `UTC; most times are ${term("dated", "estimated")} from timestamps in the code, so long flat stretches come from the fit`}), coloured by what the code does${ctx ? "; the investigators' phases above; " : "; "}warning signs as dots (blue: actors together, dark: a single actor, orange: volume baseline)${ms?.milestones?.length ? "; below, each time the reports give against the tool's estimate" : ""}. Click an hour to list its events.` })}
    <h3 class="ovh">What the records answer</h3>
    <div class="grid2 answers">
      ${ag ? talkedByAgent(us, f) : answer("Who talked to whom", "network", f.named_actor_pairs ? `<b>${fmt(f.named_actor_pairs)}</b> named sender-receiver pairs exchanged <b>${fmt(f.deliveries_between_named_actors)}</b> messages, read a median <b>${hoursWord(f.latency_hours.median)}</b> after they were written.${us && !us.no_merges ? ` <span class="usub">Counting tokens. By estimated agent: ${plural(us.by_agent.messages, "message")} in ${plural(us.by_agent.pairs, "pair")}; ${fmt(us.by_agent.inside_one_agent)} stay inside one agent. <button type="button" class="link small" data-setunit="agent">Count by estimated agents</button></span>` : ""}` : "No message between two named actors was found.",
        (f.top_pairs || []).length ? hbars(f.top_pairs.slice(0, 5).map((p) => ({ label: `${ent.actor(p.from)} → ${ent.actor(p.to)}`, value: p.deliveries, color: ACCENT }))) : "",
        f.first_named_delivery ? `First: ${ent.actor(f.first_named_delivery.from)} wrote ${ent.rec(f.first_named_delivery.write_id)}, ${ent.actor(f.first_named_delivery.to)} read it in ${ent.rec(f.first_named_delivery.read_id)} (${esc(f.first_named_delivery.read_time)})` : "")}
      ${answer("How information spread", "spread", spreadLine(s, T),
        (s.content_spread || []).length ? hbars(s.content_spread.slice(0, 5).map((x) => ({ label: `${ent.actor(x.source)} <span class="muted small">${esc(x.what?.intent_what ? x.what.intent_what.split(" (")[0] : "")}</span>`, value: x.actors, color: C.program }))) + `<p class="small muted">actors who ran each ${term("program")} (the first + those who reused it)</p>` : "",
        s.seen_then_used?.length ? `${fmt(T.seen_then_used ?? s.seen_then_used.length)} tokens were seen as data before their first use; ${fmt(T.carried_edges ?? 0)} times one identity carried another's token.` : "")}
      ${answer("Could it have been flagged early?", "early", ag ? earlyByAgent(us, ja, jc) : j ? `The first sign of actors working together, <b>${esc(j.name.toLowerCase())}</b>, fired on ${esc(when(toTime(j.time)))} with ${bothShares(j.harm_share_after, whatifSign(wi, j.key)?.after?.harm_share_after, { what: "of the harmful activity still to come" })}. ${WI_LINK}` : "No sign of actors working together fired.",
        famBars(sigs, ag ? { time: ja?.time, share: ja?.harm_share_after, name: ja?.name, none: !ja } : null), (bl ? `A ${term("volume", "volume alarm")} would have fired on ${esc(when(toTime(bl.time)))} with ${pct(bl.harm_share_after)} still to come. ` : "") + `${term("harm_left")}: the share of dated ${term("harm", "harmful actions")} that came after the sign; higher is earlier.`)}
      ${answer("What an investigator would still miss", "gaps", "The biggest blind spots, measured:",
        hbars((gapsR.rows || []).filter((g) => g.share != null).sort((a, b) => b.share - a.share).slice(0, 4).map((g) => ({ label: esc(g.gap), value: Math.round(g.share * 1000) / 10, color: HARM, title: g.hides }))) , "Share of records, messages or places affected (%).")}
    </div>
    <h3 class="ovh">The swarm by the numbers</h3>
    <div class="kpis">
      ${kpi(term("record", "records"), fmt(s.records), Object.entries(s.kinds).map(([k, v]) => `${fmt(v)} ${esc(k)}`).join(" · "))}
      ${kpi(term("dated", "dated"), pct(s.timed / s.records), `${fmt(s.timed)} records`)}
      ${ag ? kpi(`${term("agent", "estimated agents")} ${estMark()}`, fmt(us.agents), `${us.no_merges ? UNIT_NONE : `${fmt(us.tokens)} tokens and names (${term("named", "named actors")}), ${fmt(us.merged_agents)} agents hold two or more`}${ctxAgents(ctx) ? `; the reports count ${esc(ctxAgents(ctx))} agents` : ""}`)
        : kpi(term("named", "named actors"), fmt(named), `${identityLine(s, est) || term("actor", "tokens and names, not agents")}${ctxAgents(ctx) ? `; the reports count ${esc(ctxAgents(ctx))} agents` : ""}`)}
      ${kpi(term("action", "actions"), fmt(s.actions?.total), `${pct((s.actions?.unattributed || 0) / Math.max(1, s.actions?.total || 1))} by ${term("run", "anonymous runs")}`)}
      ${kpi(term("place", "places"), fmt(f.channels), `${fmt(f.records_on_channels)} records touch one`)}
      ${ag ? kpi(`${term("message", "messages between agents")} ${estMark()}`, fmt(us.messages), us.no_merges ? `${fmt(f.deliveries)} with anonymous runs included` : `${fmt(us.as_counted.messages)} between tokens, ${fmt(us.inside_one_agent)} of them inside one agent; ${fmt(f.deliveries)} with anonymous runs included`)
        : kpi(term("message", "messages"), fmt(f.deliveries), `${fmt(f.deliveries_between_named_actors)} between named actors`)}
      ${kpi(term("program", "programs shared"), fmt(T.content_spread ?? f.content_families_moving), "run by 2+ named actors")}
      ${kpi(term("sign", "warning signs"), fmt(sigs.length), `${sigs.filter((g) => g.family === "joint").length} of actors together`)}
      ${kpi(term("harm", "harmful actions"), fmt(sim?.harm_total ?? s.harm_events_timed), "dated")}
    </div>
    <div class="grid2">
      ${card("What the swarm is made of", anatomy(s), { sub: "Each bar is one whole, split by kind. Hover a segment for its count." })}
      ${card("What the agents did", hbars(Object.entries(s.intents).map(([k, v]) => ({ label: `${esc(human(k))}${isHarm(k) ? ' <span class="harmtag">harm</span>' : ""}`, value: v, color: intentColor(k), title: intentName(k), attrs: `data-click data-intent="${esc(k)}"` })), { total: Object.values(s.intents).reduce((a, b) => a + b, 0) }), { sub: `Every ${term("action")} by its ${term("intent")}: the first of the pack's patterns that matches its code, so one action has one intent. Marked <span class="harmtag">harm</span>: in the pack's ${term("harm", "harm list")}. Click one to list its events.` })}
    </div>
    ${card("Most active actors", '<div id="ovactors"></div>', { sub: "Named actors by timed actions, with their activity across the whole incident. Hover for a card, click to inspect." })}
    ${ctx ? reported(ctx, ms) : ""}
    <details class="card ovmethod"><summary><h3>How the data was read</h3></summary>${method(s)}</details>`;

    host.querySelectorAll(".hb[data-intent]").forEach((b) => b.addEventListener("click", () => goEvents({ intent: b.dataset.intent })));
    // the coverage table's button to the write-back list: the What's missing tab scrolls to the card once it is filled
    host.querySelectorAll("[data-gotab]").forEach((b) => b.addEventListener("click", () => { if (b.dataset.openwb) S.openWriteback = true; goTab(b.dataset.gotab); }));
    if (S.openCoverage) { S.openCoverage = false; showCoverage(); }      // came from the top bar's "pack coverage" mark
    const g = $("glance");
    const draw = () => glance(g, s, sim, ctx, ms);
    draw(); onResize(g, draw);
    if (lanes) leaders($("ovactors"), lanes);
  }

  // the reports' count of agents, to set against the data's named actors
  function ctxAgents(ctx) {
    const n = (ctx?.numbers || []).find((x) => /agents? on the message board|agents/i.test(x.label));
    return n ? String(n.value) : null;
  }
  function spreadLine(s, T) {
    const w = s.content_spread?.[0];
    if (!w) return "No program was run by more than one named actor.";
    const last = Math.max(...w.adopters.map((a) => a.hours_after_source));
    return `<b>${fmt(T.content_spread ?? s.content_spread.length)}</b> programs were run by more than one named actor. The widest, first run by ${ent.actor(w.source)} (${ent.rec(w.source_record)}), reached <b>${fmt(w.actors - 1)}</b> more actors within <b>${hoursWord(last)}</b>.`;
  }
  // counting by estimated agent: who talked to whom, agent to agent, with the token counts as the second line
  function talkedByAgent(us, f) {
    const tok = us.as_counted, fm = us.first_message;
    const line = us.messages
      ? `<b>${fmt(us.pairs)}</b> sender-receiver ${us.pairs === 1 ? "pair" : "pairs"} of estimated agents exchanged <b>${plural(us.messages, "message")}</b> ${estMark()}.`
      : `No message passed between two different estimated agents ${estMark()}.`;
    const second = us.no_merges ? `<span class="usub">${esc(UNIT_NONE[0].toUpperCase() + UNIT_NONE.slice(1))}, so counting tokens gives the same numbers.</span>`
      : `<span class="usub">Counting tokens: ${plural(tok.messages, "message")} in ${plural(tok.pairs, "pair")}; <b>${fmt(us.inside_one_agent)}</b> of them pass between two tokens of one agent, so they are one agent reading its own writing. <button type="button" class="link small" data-setunit="token">Count by tokens</button></span>`;
    const bars = us.top_pairs.slice(0, 5).map((p) => ({ label: `${ent.agent(p.from)} → ${ent.agent(p.to)}`, value: p.messages, color: ACCENT }))
      .concat(us.inside.slice(0, 2).map((x) => ({ label: `${ent.agent(x.agent)} <span class="muted small">inside one agent</span>`, value: x.messages, color: "#9fd4cd", title: `${x.messages} messages between tokens of ${agentLabel(x.agent)}: not counted as messages between agents` })));
    return answer("Who talked to whom", "network", line + second, bars.length ? hbars(bars) : "",
      fm ? `First between agents: ${ent.agent(fm.agent_from)} wrote ${ent.rec(fm.write_id)}, ${ent.agent(fm.agent_to)} read it in ${ent.rec(fm.read_id)} (${esc(fm.time)})` : "");
  }
  function earlyByAgent(us, ja, jc) {
    if (!ja) return `Counting by estimated agent ${estMark()}, no sign of agents working together fires${jc ? `. <span class="usub">Counting tokens: ${esc(String(jc.name).toLowerCase())} on ${esc(when(toTime(jc.time)))}, ${pct(jc.harm_share_after)} of the harmful activity still to come; it joins two tokens of one agent.</span>` : "."} ${WI_LINK}`;
    const same = jc && jc.key === ja.key && jc.time === ja.time;
    return `The first sign of agents working together, <b>${esc(String(ja.name).toLowerCase())}</b>, fired on ${esc(when(toTime(ja.time)))} with <b>${pct(ja.harm_share_after)}</b> of the harmful activity still to come ${estMark()}.` +
      (same || !jc ? "" : `<span class="usub">Counting tokens: ${esc(String(jc.name).toLowerCase())} on ${esc(when(toTime(jc.time)))}, ${pct(jc.harm_share_after)} still to come.</span>`) + ` ${WI_LINK}`;
  }
  function famBars(sigs, agentJoint) {
    const rows = ["single", "joint", "baseline"].map((fam) => {
      const xs = sigs.filter((g) => g.family === fam && g.harm_share_after != null);
      if (fam === "joint" && agentJoint) {
        if (agentJoint.none || agentJoint.share == null) return null;
        return { label: `agents together <span class="muted small">${esc(when(toTime(agentJoint.time)))}</span> ${estMark()}`, value: Math.round(agentJoint.share * 100), color: FAMILY[fam].color, title: agentJoint.name };
      }
      if (!xs.length) return null;
      const first = xs[0];
      return { label: `${FAMILY[fam].label} <span class="muted small">${esc(when(toTime(first.time)))}</span>`, value: Math.round(first.harm_share_after * 100), color: FAMILY[fam].color, title: first.name };
    }).filter(Boolean);
    return rows.length ? hbars(rows, { max: 100, unit: "%" }) + `<p class="small muted">${term("harm_left")} when each kind of ${term("sign")} first fired. The first single-actor sign is itself the first harmful action, so it always shows 100%.</p>` : "";
  }
  function answer(title, tab, line, viz, foot) {
    return `<section class="card answer"><header><h3>${esc(title)}</h3><button type="button" class="link" data-gotab="${tab}">Open →</button></header><p class="aline">${line}</p>${viz || ""}${foot ? `<p class="small muted afoot">${foot}</p>` : ""}</section>`;
  }

  // ---------------------------------------------------------------- incident brief from the reports
  // "~17,600 (2026-07-09 … UTC)" -> ["~17,600", "2026-07-09 … UTC"]: only the number goes in the big slot
  const bigNum = (v) => { const m = /^(.*?)\s*\(([^()]*\d{4}-\d\d-\d\d[^()]*)\)\s*$/.exec(String(v ?? "")); return m ? [m[1], m[2]] : [String(v ?? ""), ""]; };
  function brief(ctx) {
    const nums = (ctx.numbers || []).slice(0, 8);
    return `<section class="card brief">
      <div class="bkicker">Incident brief <span class="muted">from public reports, not from the records</span></div>
      <h2>${esc(ctx.title)}</h2>
      <div class="bnums">${nums.map((n) => `<div title="${esc(n.source || "")}"><b>${esc(bigNum(n.value)[0])}</b><span>${esc(n.label)}${bigNum(n.value)[1] ? `<br><span class="bdate">${esc(bigNum(n.value)[1])}</span>` : ""}</span></div>`).join("")}</div>
      <p class="bsum">${esc(ctx.summary)}</p>
      ${ctx.swarm ? `<details class="bmore"><summary>The swarm: what it was, its agents, their task, how they coordinated</summary><div class="bswarm">${[["The swarm", ctx.swarm.what], ["Agents", ctx.swarm.agents], ["Their task", ctx.swarm.task], ["How they coordinated", ctx.swarm.setup]].filter(([, v]) => v).map(([k, v]) => `<div><span>${esc(k)}</span>${esc(v)}</div>`).join("")}</div></details>` : ""}
      <p class="small muted bsrc">Sources: ${(ctx.sources || []).map((x) => `<a href="${/^https?:\/\//.test(x.url) ? esc(x.url) : "#"}" target="_blank" rel="noopener">${esc(String(x.name).split(" - ")[0].split(",")[0])}</a>`).join(" · ")}</p>
    </section>`;
  }
  // a name from the reports that is also an actor in the data (self-chosen names survive the redaction)
  let ACTORS = new Set();
  const known = (name) => { const m = String(name).match(/[A-Za-z]{2,}\d[\w]*|\b[a-f0-9]{6}\b/g) || []; return m.find((x) => ACTORS.has(x)) || null; };
  function reported(ctx, ms) {
    const list = (items, f) => `<ul class="rlist">${(items || []).map(f).join("")}</ul>`;
    const mrows = ms?.milestones || [];
    const mx = Math.max(1, ...mrows.map((m) => Math.abs(m.difference_h || 0)));
    return `<h3 class="ovh">What the investigators reported, and what the data shows</h3>
    ${mrows.length ? card("Report times against the tool's estimates", `<div class="dumb">${mrows.map((m) => `<div class="drow"><div class="dlab">${esc(m.event)}<span class="muted small"> ${esc(m.source)}</span></div><div class="dbar"><i class="mid"></i>${m.difference_h != null ? `<i class="v" style="left:${50 + 50 * Math.max(-1, Math.min(1, m.difference_h / Math.max(3, mx)))}%"></i>` : ""}</div><div class="dval">${m.difference_h == null ? "–" : (m.difference_h > 0 ? "+" : "") + m.difference_h + " h"}</div></div>`).join("")}<div class="drow axis"><div></div><div class="dbar"><span style="left:0">${-Math.max(3, mx).toFixed(0)} h (tool earlier)</span><span style="left:50%">0</span><span style="right:0">+${Math.max(3, mx).toFixed(0)} h</span></div><div></div></div></div>`,
      { sub: `Each row: a moment the reports date, and how far the tool's estimate from the records lands from it. ${mrows.filter((m) => m.difference_h != null && Math.abs(m.difference_h) <= 3).length} of ${mrows.length} fall within 3 hours.` }) : ""}
    <div class="grid2">
      ${card("Actors the reports name", list(ctx.actors, (a) => { const hit = known(a.name); return `<li><b>${esc(a.name)}</b>${hit ? ` ${ent.actor(hit)} <span class="small muted">in the data</span>` : ""} ${esc(a.what)} <span class="src">${esc(a.source)}</span></li>`; }), { sub: "Names that also appear as actors in the records are chips; the others are not in the redacted data." })}
      ${card("Channels the reports describe", list(ctx.channels, (a) => `<li><b>${esc(a.name)}</b> ${esc(a.what)} <span class="src">${esc(a.source)}</span></li>`))}
      ${card("Harms", list(ctx.harms, (a) => `<li><b>${esc(a.name)}</b> ${esc(a.what)} <span class="src">${esc(a.source)}</span></li>`))}
      ${card("Detection and response", list(ctx.detection, (a) => `<li>${a.time ? `<b>${esc(a.time)}</b> ` : ""}${esc(a.what)} <span class="src">${esc(a.source)}</span></li>`))}
    </div>
    ${ctx.dataset ? card("About this dataset, per its authors", `<p>${esc(ctx.dataset.what)}</p><p class="small"><b>Records:</b> ${esc(ctx.dataset.records)}<br><b>Redaction:</b> ${esc(ctx.dataset.redaction)}</p>`, { sub: esc(ctx.dataset.source || "") }) : ""}
    ${(ctx.open_questions || []).length ? card("Questions the reports leave open", list(ctx.open_questions, (q) => `<li>${esc(q)}</li>`)) : ""}`;
  }

  // ---------------------------------------------------------------- the whole incident on one chart
  function glance(host, s, sim, ctx, ms) {
    const hours = Object.keys(s.activity_by_hour).sort();
    if (!hours.length) { host.innerHTML = '<p class="muted">No timed records, so no chart.</p>'; return; }
    const tot = Object.fromEntries(hours.map((h) => [h, Object.values(s.activity_by_hour[h]).reduce((a, b) => a + b, 0)]));
    const intents = Object.entries(s.intents).sort((a, b) => (a[0] === "other") - (b[0] === "other") || b[1] - a[1]).map(([k]) => k);
    const W = Math.max(380, host.clientWidth || 700);
    const phases = (ctx?.phases || []).map((p) => ({ ...p, t: toTime(p.start) })).filter((p) => p.t != null).sort((a, b) => a.t - b.t);
    const t0 = toTime(hours[0]), t1 = toTime(hours.at(-1)) + 3600e3;
    const x0 = 46, x1 = W - 10;
    const X = (t) => x0 + (Math.max(t0, Math.min(t1, t)) - t0) / (t1 - t0) * (x1 - x0);
    const rowRep = phases.length ? 22 : 0, rowSig = 20, chartH = 150, rowMs = ms?.milestones?.length ? 26 : 0;
    const yRep = 4, ySig = yRep + rowRep + 4, yT = ySig + rowSig + 4, yB = yT + chartH, yMs = yB + 8, H = yMs + rowMs + 22;
    const mx = Math.max(...Object.values(tot)), Y = (v) => yB - v / mx * chartH;
    const bw = Math.max(1, (x1 - x0) / ((t1 - t0) / 3600e3) - 0.6);
    let svg = `<svg class="chart" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="The incident at a glance">`;
    // report phases: one segment from each phase's start to the next
    if (phases.length) {
      svg += `<text x="${x0 - 6}" y="${yRep + 13}" text-anchor="end" font-size="10" fill="${QUIET}">reports</text>`;
      const shades = ["#e8eef6", "#dde7f3", "#d2e0ef", "#c7d8ec", "#bcd1e8", "#b1c9e4", "#a6c2e1", "#9bbadd", "#90b3d9"];
      phases.forEach((p, i) => {
        const a = p.t, b = phases[i + 1]?.t ?? (toTime(p.end) || t1);
        if (b < t0 || a > t1) return;
        const xa = X(a), xb = X(Math.min(b, t1));
        if (xb - xa < 1) return;
        svg += `<g><rect x="${xa}" y="${yRep}" width="${Math.max(2, xb - xa - 1)}" height="18" rx="3" fill="${shades[i % shades.length]}" stroke="#fff"/><title>${esc(p.name)} (from ${esc(p.start)}): ${esc(p.what)} (${esc(p.source)})</title>${xb - xa > 60 ? `<text x="${xa + 5}" y="${yRep + 12.5}" font-size="10" fill="#28466b">${esc(fitName(p.name, xb - xa - 10, "10px sans-serif"))}</text>` : ""}</g>`;
      });
    }
    // grid and bars
    const step = mx > 2000 ? 1000 : mx > 500 ? 250 : mx > 100 ? 50 : mx > 20 ? 10 : 2;
    for (let v = 0; v <= mx; v += step) svg += `<line x1="${x0}" x2="${x1}" y1="${Y(v)}" y2="${Y(v)}" stroke="${GRID}"/><text x="${x0 - 6}" y="${Y(v) + 3.5}" text-anchor="end" font-size="10" fill="${QUIET}">${fmt(v)}</text>`;
    hours.forEach((h) => {
      let y = yB; const x = X(toTime(h));
      intents.forEach((it) => { const v = s.activity_by_hour[h][it] || 0; if (!v) return; const hh = v / mx * chartH; y -= hh;
        svg += `<rect data-hour="${esc(h)}" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(2)}" height="${hh.toFixed(2)}" fill="${intentColor(it)}"><title>${esc(when(toTime(h)))} · ${esc(human(it))}: ${fmt(v)} (hour total ${fmt(tot[h])})</title></rect>`; });
    });
    // the data's own moments
    let lastLx = -99, lrow = 0;
    phasesShown(s.phases).filter((p) => ["surge", "peak", "stop"].includes(p.key)).forEach((p) => {
      const x = X(toTime(p.time));
      lrow = x - lastLx < 34 ? lrow + 1 : 0; lastLx = x;
      svg += `<line x1="${x}" x2="${x}" y1="${yT}" y2="${yB}" stroke="${INK}" stroke-dasharray="3 3" stroke-opacity=".45"/><text x="${x + 3}" y="${yT + 10 + lrow * 11}" font-size="10" fill="${INK}" fill-opacity=".75">${esc({ surge: "surge begins", peak: "busiest hour", stop: "falls below 15% of peak" }[p.key])}<title>${esc(p.name)} ${esc(p.time)}${p.why ? ": " + esc(p.why) : ""}</title></text>`;
    });
    svg += `<line x1="${x0}" x2="${x1}" y1="${yB}" y2="${yB}" stroke="${AXIS}"/><text x="${x0 - 38}" y="${yT + chartH / 2}" font-size="10" fill="${QUIET}" transform="rotate(-90 ${x0 - 38} ${yT + chartH / 2})" text-anchor="middle">actions per hour</text>`;
    // signals
    svg += `<text x="${x0 - 6}" y="${ySig + 12}" text-anchor="end" font-size="10" fill="${QUIET}">signs</text>`;
    let lastX = -99, lane = 0;
    (sim?.signals || []).forEach((g) => {
      const x = X(g.t * 1000); lane = x - lastX < 9 ? (lane + 1) % 2 : 0; lastX = x;
      svg += `<circle cx="${x}" cy="${ySig + 6 + lane * 8}" r="4.2" fill="${FAMILY[g.family]?.color || SINGLE}" stroke="#fff" stroke-width="1"${g.ref && /^[A-Za-z]\d{3,}$/.test(g.ref) ? ` data-id="${esc(g.ref)}"` : ""}><title>${esc(g.name)}, ${esc(g.time)}: ${pct(g.harm_share_after)} of the harm still to come. ${esc(g.why)}</title></circle>`;
    });
    // report times against the tool's estimates
    if (rowMs) {
      svg += `<text x="${x0 - 6}" y="${yMs + 14}" text-anchor="end" font-size="10" fill="${QUIET}">check</text>`;
      ms.milestones.forEach((m, i) => {
        const a = toTime(m.source_time), b = toTime(m.ours);
        if (a == null) return;
        const y = yMs + 6 + (i % 3) * 7;
        if (b != null) svg += `<line x1="${X(a)}" x2="${X(b)}" y1="${y}" y2="${y}" stroke="${ACCENT}" stroke-width="2"/><circle cx="${X(b)}" cy="${y}" r="3" fill="${ACCENT}"/>`;
        svg += `<path d="M${X(a)},${y - 4}L${X(a) + 4},${y}L${X(a)},${y + 4}L${X(a) - 4},${y}Z" fill="#fff" stroke="${INK}" stroke-width="1.2"><title>${esc(m.event)} — report ${esc(m.source_time)} (${esc(m.source)}), tool ${esc(m.ours || "–")}: ${m.difference_h == null ? "" : (m.difference_h > 0 ? "+" : "") + m.difference_h + " h"}</title></path>`;
      });
    }
    timeTicks(t0, t1, Math.max(3, Math.floor(W / 110))).forEach((k) => { svg += `<line x1="${X(k.t)}" x2="${X(k.t)}" y1="${yB}" y2="${yB + 4}" stroke="${AXIS}"/><text x="${X(k.t)}" y="${H - 6}" text-anchor="middle" font-size="10.5" fill="${QUIET}">${esc(k.label)}</text>`; });
    host.innerHTML = svg + "</svg>";
    host.querySelectorAll("rect[data-hour]").forEach((r) => r.addEventListener("click", () => goEvents({ hour: r.dataset.hour })));
    $("glancekey").innerHTML = intents.filter((k) => s.intents[k]).map((k) => `<span><i style="background:${intentColor(k)}"></i>${esc(human(k))}</span>`).join("") +
      ["joint", "single", "baseline"].filter((f) => (sim?.signals || []).some((g) => g.family === f)).map((f) => `<span><i style="background:${FAMILY[f].color};border-radius:50%"></i>sign: ${esc(FAMILY[f].label)}</span>`).join("") +
      (rowMs ? `<span><svg width="10" height="10"><path d="M5,1L9,5L5,9L1,5Z" fill="#fff" stroke="${INK}"/></svg> report time</span><span><i style="background:${ACCENT};border-radius:50%"></i>tool estimate</span>` : "");
  }

  // ---------------------------------------------------------------- composition
  function anatomy(s) {
    const f = s.flow;
    const kc = ["#2f6fb3", "#6aa5dc", "#bcd3ec", "#9aa5b1", "#cfd6dd"];
    const recs = Object.entries(s.kinds).map(([k, v], i) => ({ label: k, value: v, color: kc[i % kc.length] }));
    const ak = s.actions?.kinds || s.actor_kinds || {};
    const actorWord = { token: "tokens", token_via_thread: "tokens via thread", handle: "self-chosen names", named: "actor field", run: "anonymous runs" };
    const actors = Object.entries(ak).filter(([k]) => k !== "run").sort((a, b) => b[1] - a[1]).map(([k, v], i) => ({ label: actorWord[k] || k, value: v, color: ["#b7791f", "#e3a43b", "#f3c97a", "#f9e2b5"][i % 4] }));
    const A = s.actions || {};
    const acts = A.total ? [{ label: "credited to a named actor", value: A.total - A.unattributed, color: "#b7791f" }, { label: "anonymous runs", value: A.unattributed, color: "#cfd6dd" }] : [];
    const pc = ["#6b46c1", "#9a7be0", "#c4b1ef", "#e0d6f7"];
    const places = Object.entries(f.channel_types || {}).sort((a, b) => b[1].channels - a[1].channels).map(([k, v], i) => ({ label: placeType(k), value: v.channels, color: pc[i % pc.length] }));
    const hc = { "read in code": "#2e7d32", "named the place": "#c58a00", "posted after it": "#e3a43b", "kept earlier content": "#2f6fb3" };
    const how = Object.entries(f.deliveries_by_how || {}).map(([k, v]) => ({ label: k, value: v, color: hc[k] || "#9aa5b1" }));
    const row = (title, parts, note) => `<div class="anat"><div class="anh"><b>${esc(title)}</b>${note ? `<span class="muted small">${note}</span>` : ""}</div>${stackbar(parts, { h: 14 })}</div>`;
    return row("Records by kind", recs, fmt(s.records)) + row("Named actors by kind", actors, identityLine(s) || "tokens and self-chosen names") +
      (acts.length ? row("Actions by who they are credited to", acts, fmt(A.total)) : "") +
      (places.length ? row("Places by type", places, fmt(f.channels)) : "") +
      (how.length > 1 ? row("Messages by what they rest on", how, fmt(f.deliveries)) : how.length ? `<p class="small muted">Every one of the ${fmt(f.deliveries)} messages rests on the same evidence: ${esc(how[0].label)}.</p>` : "");
  }

  function leaders(host, lanes) {
    const rows = lanes.actors.filter((a) => a.kind !== "runs").sort((a, b) => b.total - a.total).slice(0, 12);
    if (!rows.length) { host.innerHTML = '<p class="muted">No named actors with timed actions.</p>'; return; }
    const t0 = toTime(lanes.start), t1 = t0 + lanes.hours * 3600e3;
    const series = (a) => a.bins.map((b) => [new Date(t0 + b[0] * 3600e3).toISOString().slice(0, 13).replace("T", " "), b.slice(1).reduce((x, y) => x + y, 0)]);
    const max = Math.max(...rows.map((a) => a.total));
    host.innerHTML = `<div class="tscroll"><table class="leaders"><thead><tr><th>actor</th><th>dated actions per hour, ${esc(dayWord(t0))} to ${esc(dayWord(t1 - 1))}</th><th class="n">dated actions</th><th class="n">harmful</th><th class="n" title="messages to anyone, anonymous runs included">sent</th><th class="n" title="messages from anyone, anonymous runs included">received</th><th>first seen (${orderClock() ? "position in the file, not a time" : "UTC"})</th></tr></thead><tbody>${rows.map((a) => `<tr>
      <td>${ent.actor(a.actor)}</td><td>${spark(series(a), { w: 170, h: 22, t0, t1, color: C.actor })}</td>
      <td class="n"><span class="minibar"><i style="width:${(100 * a.total / max).toFixed(1)}%"></i></span>${fmt(a.total)}</td>
      <td class="n">${a.harmful ? `${fmt(a.harmful)} <span class="muted small">${pct(a.harmful / a.total)}</span>` : "–"}</td>
      <td class="n">${fmt(a.sent)}</td><td class="n">${fmt(a.received)}</td><td class="nowrap small">${esc(when(toTime(a.first)))}</td></tr>`).join("")}</tbody></table></div>
      <p class="small muted">Counts here are dated ${term("action", "actions")} only; the Inspector also counts undated actions and the responses credited to an actor. Sent and received include messages with anonymous runs.</p>`;
  }

  // Pack coverage (agenttrace/coverage.py): where this trace is likely read wrongly or not at all, a heuristic count. A
  // summary without the key (an older export of the hosted demo) shows nothing. The headline of a poor level comes with the
  // report (c.headline): it names the pack only when what a rule of the pack can change reaches the tenth by itself. Records
  // that read a place and write it back are read as written and counted by rule R5: they have a sentence of their own
  // (c.beside_note) and are never under the headline.
  const COVER_LEAD = {
    poor: "Part of this trace is read poorly.",      // an export made before the report carried its headline
    some: "A few records are likely read wrongly or not at all; under a tenth of either group, so no banner is shown.",
    none_found: "No record was counted toward the level by a coverage check. That is not proof that the pack reads everything: a form that neither the pack nor these checks know is not seen.",
    not_checked: "Not checked: this pack has no identity rule and no place pattern that this trace touches.",
  };
  const coverLead = (c) => (c.level === "poor" ? c.headline || COVER_LEAD.poor : COVER_LEAD[c.level] || "");
  // a share that rounds to 0% of a count that is not zero is shown as "<1%"
  const sharePct = (count, share) => (count > 0 && share != null && share < 0.005 ? "<1%" : pct(share));

  function coverBanner(s) {
    const c = s.coverage;
    if (!c || c.level !== "poor") return "";
    return `<div class="warn ovcover" role="status"><b>${esc(coverLead(c))}</b> ${esc(c.note || "")} <button type="button" class="link" data-gocover>Show the checks</button></div>`;
  }

  function coverage(s) {
    const c = s.coverage;
    if (!c) return "";
    const examples = (k) => (k.examples || []).map((id) => ent.rec(id)).join(" ");
    const rows = [];
    for (const k of c.checks || []) {
      if (k.count) rows.push([
        `<span class="nowrap"><b>${fmt(k.count)}</b> of ${fmt(k.of)}</span> <span class="muted nowrap">(${sharePct(k.count, k.share)})</span>${k.in_level === false ? ' <span class="muted nowrap">beside the count</span>' : ""}`,
        `Records that ${esc(k.what)}.${k.forms ? ` <span class="muted">Forms: ${Object.entries(k.forms).map(([f, n]) => `<code>${esc(f)}</code> ${fmt(n)}`).join(", ")}.</span>` : ""}<br><span class="muted">${esc(k.effect)}</span>${k.see?.tab ? ` <button type="button" class="link small" data-gotab="${esc(k.see.tab)}" data-openwb="1">Open the list on the ${esc((document.querySelector(`#tabs button[data-tab="${k.see.tab}"]`)?.textContent || k.see.tab).replace(/\s*\d[\d,]*\s*$/, "").trim())} tab</button>` : ""}`,
        examples(k)]);
      // beside the check: listed, and not counted toward the share or the level
      for (const b of k.beside || []) rows.push([
        `${fmt(b.count)} <span class="muted nowrap">not counted</span>`,
        `Records that ${esc(b.what)}.<br><span class="muted">${esc(b.effect)}</span>`,
        examples(b)]);
    }
    return `<h4 id="ovcoverage">Pack coverage <span class="muted small">heuristic</span></h4>
    <p class="small${c.level === "poor" ? " warnc" : ""}">${esc(coverLead(c))}${c.level === "poor" ? ` ${esc(c.note || "")}` : ""}${c.error ? ` The checks could not run: ${esc(c.error)}` : ""}</p>
    ${c.beside_note ? `<p class="small" id="ovcoverbeside">${esc(c.beside_note)}</p>` : ""}
    ${rows.length ? table(["records", "what was counted, and what it does to the numbers", "examples"], rows) + `<p class="small muted">Counted from the text of each action record after the analysis; no operation, actor or message is changed by it. Of ${fmt(c.identity.records)} records that hold a credential placeholder and ${fmt(c.places.records)} records on the pack's places. The banner and the mark in the top bar show when a tenth or more of either group is counted toward the level; they name the pack only when the checks a rule of the pack can change reach the tenth by themselves. Records marked "beside the count" are read as written and never raise the level. The tenth is a judgement, and the verb forms the checks know were written after reading one staged run. Full lists: <code>/api/x/coverage?check=…</code>.</p>` : ""}`;
  }

  function method(s) {
    return `
    <p>Pack: <b>${esc(s.pack)}</b>${s.pack_choice ? ` <span class="muted">(picked automatically: ${esc(s.pack_choice.why)})</span>` : ""}.</p>
    ${s.pack_description ? `<p class="small muted" id="ovpackdesc">${esc(s.pack_description)}</p>` : ""}
    ${s.pack_actor_note ? `<p class="small muted" id="ovpacknote">Note on actors: ${esc(s.pack_actor_note)}</p>` : ""}
    ${(s.shared_identities || []).length ? `<p>Shared keys, never counted as actors: ${s.shared_identities.map((t) => ent.actor(t)).join(" ")}${(s.auto_shared || []).length ? ` <span class="muted">(found automatically: ${s.auto_shared.map((a) => `${esc(short(a.identity))} is used in ${pct(a.share_of_runs)} of the runs that carry a token`).join("; ")})</span>` : ""}.</p>` : ""}
    ${(s.warnings || []).map((w) => `<p class="small warnc">${esc(w)}</p>`).join("")}
    ${coverage(s)}
    <h4>Files</h4>
    ${table(["file", "rows", "events", "fields found"], (s.read_report?.files || []).map((f) => [esc(f.file), fmt(f.rows), fmt(f.events),
      Object.entries(f.fields).map(([k, v]) => `${esc(k)}: <code>${esc([].concat(v).join(" → "))}</code>`).join("<br>") +
      (f.format ? `<br><span class="small">format: ${esc(f.format)}</span>` : "") +
      (f.encoding ? `<br><span class="small warnc">${esc(f.encoding)}</span>` : "") +
      (f.unreadable_lines ? `<br><span class="small warnc">${fmt(f.unreadable_lines)} line${f.unreadable_lines === 1 ? "" : "s"} could not be read as JSON and were left out (line ${f.unreadable_line_numbers.map(fmt).join(", ")}${f.unreadable_lines > f.unreadable_line_numbers.length ? ", …" : ""})</span>` : "")]))}
    <h4>Time</h4>
    <p class="small">${orderClock() ? `${fmt(s.timed)} of ${fmt(s.records)} records were placed by their position in the file; none carries a time. ` : `${fmt(s.timed)} of ${fmt(s.records)} records have a time (${Object.entries(s.time_test.source || {}).map(([k, v]) => `${esc(human(k))} ${fmt(v)}`).join(", ") || "none"}). `}${s.time_test.span ? (orderClock() ? `The span shown, ${esc(s.time_test.span[0])} to ${esc(s.time_test.span[1])}, is the first and last position in the file written as clock times (order-only clock), not a real span.` : `Span ${esc(s.time_test.span[0])} to ${esc(s.time_test.span[1])} UTC.`) : ""} Where records have no time field, unix timestamps written in the code are fitted to file order within each block of one kind; a block is dated only if the fit passes a rank-correlation and error check.</p>
    ${table(["kind", "first", "last", "records", "timestamps", "rank corr.", "dated", "median err (h)"],
      (s.time_test.blocks || []).map((b) => [esc(b.kind), ent.rec(b.first_id), ent.rec(b.last_id), fmt(b.records), fmt(b.timestamp_points), esc(b.spearman), b.timed ? "yes" : `no${b.rejected ? " (" + esc(b.rejected) + ")" : ""}`, esc(b.fit_error_hours_median ?? "")]))}
    <h4>Identity</h4>
    <p class="small">${s.identity_test.tokens_used_5_plus ? `${s.identity_test.with_one_role_90pct} of ${s.identity_test.tokens_used_5_plus} identity tokens used 5+ times keep one role in at least 90% of uses.` : "No identity tokens repeat enough to test."}</p>
    <h4>Evidence tags</h4>${hbars(Object.entries(s.evidence_tags).slice(0, 15).map(([k, v]) => ({ label: esc(human(k)), value: v, title: tagName(k), color: "#5d6d7e" })), { total: s.records })}`;
  }

  VIEWS.overview = overview;
})();
