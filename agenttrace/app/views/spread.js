// Spread: how programs and tokens moved between actors.
// A program is the same code (ids, numbers and hashes masked) run by several named actors; the first
// run is its source. Tokens move too: seen inside a record as data, then used as an identity.
"use strict";
(() => {
  let U = "actor";   // what is counted: "agent" (estimated agents) or "actor" (named actors, i.e. tokens)
  const ST = { sel: null, q: "", sort: "reach", matrixAll: false, tree: true, heard: null };
  document.addEventListener("datasetchange", () => { ST.sel = null; ST.q = ""; ST.heard = null; });   // another trace: no selection or filter carried over
  let RUN = 0;
  const H = 3600e3;
  const tOf = (s) => toTime(s);
  const lastAfter = (x) => Math.max(0, ...x.adopters.map((a) => a.hours_after_source ?? 0));
  // the lead of a token seen, then used: from lead_minutes (the gap between the two times). lead_hours is rounded to a
  // tenth of an hour, so "20 minutes" read from it came out as 18 min; it is only the fallback for a row without the new key
  const sameMinute = (x) => (x.lead_minutes != null ? x.lead_minutes < 1 : !x.lead_hours);
  const leadWord = (x) => (x.lead_minutes == null ? hoursWord(x.lead_hours) : x.lead_minutes < 60 ? `${Math.round(x.lead_minutes)} min` : hoursWord(x.lead_minutes / 60));
  const firstAfter = (x) => Math.min(...x.adopters.map((a) => a.hours_after_source ?? Infinity));

  // an actor drawn as the unit counted: an estimated agent (a chip that opens its card) or a token
  const AG_NOW = () => U === "agent";
  const who = (a) => (AG_NOW() ? ent.agent(a) : ent.actor(a));
  const nm = (a) => (U === "agent" ? agentName(a) : short(a));
  const nodeAttr = (a) => (U === "agent" && agentInfo(a) ? `data-agent="${esc(a)}"` : `data-actor="${esc(a)}"`);

  // one line that says what a program does, from the pack's own words
  const lowFirst = (s) => String(s || "").replace(/^([A-Z])(?![A-Z])/, (c) => c.toLowerCase());
  function whatLine(w) {
    if (!w) return "No description";
    const tags = (w.tags || []).map((t) => lowFirst(t.what));
    const head = w.intent && w.intent !== "other" ? w.intent_what : (tags.length ? tags.shift().replace(/^./, (c) => c.toUpperCase()) : "No known pattern");
    return head + (tags.length ? "; " + tags.slice(0, 2).join("; ") : "");
  }
  const callLine = (w) => (w?.calls || []).slice(0, 2).join("  ·  ");

  async function view(el, s) {
    const my = ++RUN;
    el.innerHTML = `<h2>How information spread</h2><div id="spLead" class="muted">Loading every program run by several actors…</div>`;
    const AG = byAgent() && !!S.units;
    U = AG ? "agent" : "actor";
    const [{ rows, summary: SUM }, stu, car] = await Promise.all([
      cached(AG ? "/api/x/units_spread" : "/api/spread"),
      cached("/api/list?name=seen_then_used&limit=1000"),
      cached("/api/list?name=carried_edges&limit=1000"),
    ]);
    // who had read whom, and when: reader -> writer -> read times (seconds), for the "who copied whom" tree
    try {
      const m = await cached("/api/messages");
      const heard = new Map();
      m.rows.forEach((r) => { const to = unitOf(r[1]), from = unitOf(r[0]); if (!heard.has(to)) heard.set(to, new Map()); const w = heard.get(to); if (!w.has(from)) w.set(from, []); w.get(from).push(r[6] * 1000); });
      ST.heard = heard;
    } catch { ST.heard = null; }
    if (my !== RUN || !el.isConnected || S.tab !== "spread") return;
    const progs = rows.map((x, i) => ({ ...x, i, reach: x.actors - 1, last: lastAfter(x), first: firstAfter(x), t: tOf(x.source_time) }));
    const actors = new Set(), adopterSet = new Set();
    progs.forEach((x) => { actors.add(x.source); x.adopters.forEach((a) => { actors.add(a.actor); adopterSet.add(a.actor); }); });
    const startOnly = [...actors].filter((a) => !adopterSet.has(a)).length;
    const grid3 = new Set(); progs.filter((x) => x.actors >= 3).forEach((x) => { grid3.add(x.source); x.adopters.forEach((a) => grid3.add(a.actor)); });
    const adoptions = progs.reduce((a, x) => a + x.adopters.length, 0);
    const firsts = progs.map((x) => x.first).filter(Number.isFinite).sort((a, b) => a - b);
    const allAfter = progs.flatMap((x) => x.adopters.map((a) => a.hours_after_source)).filter((h) => h != null).sort((a, b) => a - b);
    const med = (xs) => (xs.length ? xs[Math.floor(xs.length / 2)] : null);
    const widest = progs.slice().sort((a, b) => b.actors - a.actors || b.copies - a.copies)[0];
    const quick = progs.filter((x) => x.adopters.length >= 2 && x.last <= 1).length;
    if (ST.sel == null || !progs[ST.sel] || ST.selFamily !== progs[ST.sel]?.family) { ST.sel = widest ? widest.i : 0; ST.selFamily = widest?.family; }

    const stuRows = stu.rows || [], carRows = car.rows || [];
    el.innerHTML = `
    <h2>How information spread</h2>
    ${progs.length ? `<p class="lead">${AG ? `<b>${plural(progs.length, "program")}</b> ${estMark()} ${progs.length === 1 ? "was" : "were"} run by more than one estimated agent` : `${plural(progs.length, "program")} ${progs.length === 1 ? "was" : "were"} run by more than one named actor`}, with ${plural(adoptions, "adoption")} in all (a program reaching one more ${AG ? "agent" : "actor"}). The widest ran under ${plural(widest.actors, AG ? "agent" : "actor")}: first ${who(widest.source)} (<i>${esc(lowFirst(whatLine(widest.what)))}</i>), then ${fmt(widest.reach)} who reused it within ${hoursWord(widest.last)}.${quick ? ` ${plural(quick, "program")} reached two or more other ${AG ? "agents" : "actors"} within an hour of the first run.` : ""} The median reuse came ${hoursWord(med(allAfter))} after its program's first run.${AG && SUM.dropped ? ` Counting tokens, ${plural(SUM.programs_token, "program")} had two or more runners; ${fmt(SUM.dropped)} of them ${SUM.dropped === 1 ? "was" : "were"} run by tokens of one agent only, so ${SUM.dropped === 1 ? "it is" : "they are"} not listed here (${plural(SUM.inside_one_agent, "adoption")} moved inside one agent).` : ""}</p>`
      : `<p class="lead">No program was run by more than one ${AG ? "estimated agent" : "named actor"}, so no code is seen moving between ${AG ? "agents" : "actors"}.${AG && SUM.dropped ? ` ${plural(SUM.dropped, "program")} ran under two or more tokens, all of one agent.` : ""}</p>`}
    <p class="muted small spdef">A ${term("program", "program")} is identical code once ids, numbers and hashes are masked (only actions count). It is listed here when two or more ${AG ? `${term("agent", "estimated agents")} (the Agents tab's merged tokens, counted once)` : term("named", "named actors")} ran it; code that only ${term("run", "anonymous runs")} or a single ${AG ? "agent" : "named actor"} ran is not listed, so the Inspector, which counts every copy, can show more copies of some code. The data shows the same program appearing later under another ${AG ? "agent" : "actor"}; it does not show who passed it to whom. The cascade below joins each later run to the earlier runner it had read a message from, when there is one (a likely path, not proof), or you can join every run to the first.</p>
    <div class="kpis">
      ${AG ? kpi(`${term("agent", "estimated agents")} ${estMark()}`, fmt(actors.size), `${SUM.tokens !== actors.size ? `of ${fmt(SUM.tokens)} tokens; ` : ""}${fmt(adopterSet.size)} reused another's program; ${fmt(startOnly)} only started one`)
        : kpi(term("named", "named actors"), fmt(actors.size), `${fmt(adopterSet.size)} reused another's program; ${fmt(startOnly)} only started one`)}
      ${kpi(term("program", "programs listed"), fmt(progs.length), AG ? `run by 2+ agents${SUM.dropped ? ` (${fmt(SUM.programs_token)} counting tokens)` : ""}` : "run by 2+ named actors")}
      ${kpi("adoptions", fmt(adoptions), AG ? `a program reaching one more agent${SUM.adoptions_token !== adoptions ? ` (${fmt(SUM.adoptions_token)} counting tokens)` : ""}` : "a program reaching one more actor")}
      ${kpi("median time to reuse", hoursWord(med(allAfter)), `after the first run; the first reuse of each program: median ${hoursWord(med(firsts))}`)}
      ${kpi(term("seen_used", "tokens seen, then used"), fmt(stuRows.length), `${plural(carRows.length, "carried token")}`)}
    </div>
    ${progs.length ? card("Program explorer", `
      <div class="spbar"><input id="spQ" placeholder="Filter by what it does, a host or an ${U}" value="${esc(ST.q)}">
        <label class="small muted">sort <select id="spSort">${[["reach", "widest reach"], ["early", "earliest first run"], ["fast", "fastest spread"], ["copies", "most copies"]].map(([v, l]) => `<option value="${v}"${ST.sort === v ? " selected" : ""}>${l}</option>`).join("")}</select></label>
        <span id="spCount" class="small muted"></span></div>
      <div id="spKey" class="legend spkey"></div>
      <div class="sprow sphdr"><span></span><div>what it does · hosts it calls · first run by</div><div class="spreach">${U}s</div><div class="spafter" title="time from the first run to the last actor's first run">last reuse</div></div>
      <div id="spList" class="splist"></div>
      <div id="spDetail" class="spdetail"></div>`, { sub: `Every listed program. Pick one to see who ran it, in what order, and what the code does. ${AG ? 'Agents' : 'Actors'}: the first + those who reused it.` }) : ""}
    ${progs.length ? card("How fast programs were reused", `<div id="spSpeed"></div>`, { sub: `Every adoption (${AG ? "an estimated agent's" : "a named actor's"} first run of another ${U}'s program) by how long after the program's first run it came; the darker part of each bar is the first reuse of each program. Log-spaced bins, so a minute and a day both fit.` }) : ""}
    ${progs.length ? card("Adoption over time", `<div id="spCurve"></div><div id="spReach"></div><div class="grid2 spbusy"><div><h4>Whose programs were reused most <span class="muted small">(adoptions of its programs)</span></h4><div id="spSources"></div></div><div><h4>Who reused others' programs most <span class="muted small">(programs reused)</span></h4><div id="spAdopters"></div></div></div><p id="spBusyNote" class="small muted"></p>`,
      { sub: `An adoption is a program reaching one more ${AG ? "estimated agent" : "named actor"}. Top: adoptions so far (line, left scale) and adoptions in each hour (bars, right scale). Below: how many different ${U}s had reused someone else's program by then.` }) : ""}
    ${progs.length ? card("Who ran which program", `<div class="small spmctl"><label><input type="checkbox" id="spAllProgs"${ST.matrixAll ? " checked" : ""}> all ${fmt(progs.length)} programs</label> <span class="muted">(otherwise the ${fmt(progs.filter((x) => x.actors >= 3).length)} run by 3 or more ${U}s)</span></div><div id="spMatrix" class="spmatrix"></div>`,
      { sub: `Rows are ${U}s, columns are programs, ordered so ${U}s that ran the same programs sit together. Dark square: the ${U} ran it first. Light square: it ran it later. Hover a square for the record. By default the grid shows the ${fmt(grid3.size)} ${AG ? "estimated agents" : "named actors"} in programs run by three or more ${U}s; of the ${fmt(actors.size)} ${AG ? "estimated agents" : "named actors"} on this page, ${fmt(adopterSet.size)} reused someone else's program and ${fmt(startOnly)} only started one.` }) : ""}
    ${card("Tokens seen as data, then used", `<div id="spTokens"></div>
      <h4 style="margin-top:12px">One identity carrying another's token</h4><div id="spCarried"></div>
      <details class="spdet"><summary>Table of all ${fmt(stuRows.length)} tokens seen, then used</summary><div id="stuList"></div></details>`,
      { sub: `${term("seen_used", "Seen, then used")}: a token appears inside a record as data (hollow dot) before any record uses it to authenticate (solid dot). Either the token moved (the data does not show who passed it), or the record is the owner's own code holding it in a variable the pack does not follow; the table's sighting column says which it looks like (a heuristic). ${term("carried", "Carried")}: one record authenticates as one identity and holds another's token, so the holder is known. The line is the lead time; "same minute" means seen and used within a minute.` })}`;

    if (progs.length) {
      const list = $("spList");
      const drawList = () => {
        const q = ST.q.toLowerCase().replace(/\bcred (\d+)/g, "[credential $1]");
        let xs = progs.filter((x) => !q || (whatLine(x.what) + " " + callLine(x.what) + " " + x.source + " " + x.adopters.map((a) => a.actor).join(" ") + " " + x.source_record).toLowerCase().includes(q));
        const sorters = { reach: (a, b) => b.actors - a.actors || b.copies - a.copies, early: (a, b) => a.t - b.t, fast: (a, b) => (b.adopters.length >= 2) - (a.adopters.length >= 2) || a.last - b.last, copies: (a, b) => b.copies - a.copies };
        xs = xs.sort(sorters[ST.sort]);
        const maxA = Math.max(...progs.map((x) => x.actors));
        const its = [...new Set(progs.map((x) => x.what?.intent || "other"))];
        $("spKey").innerHTML = `<span class="muted small">square: what the code does</span>` + its.map((k) => `<span title="${esc(intentName(k))}"><i style="background:${intentColor(k)}"></i>${esc(human(k))}</span>`).join("");
        $("spCount").textContent = `${fmt(xs.length)} of ${fmt(progs.length)}`;
        list.innerHTML = xs.length ? xs.map((x) => `<div class="sprow${x.i === ST.sel ? " on" : ""}" data-i="${x.i}">
            <span class="spdot" style="background:${intentColor(x.what?.intent)}" title="${esc(intentName(x.what?.intent || "other"))}"></span>
            <div class="spmain"><div class="spwhat" title="${esc(whatLine(x.what))}">${esc(whatLine(x.what))}</div>
              <div class="spsub">${callLine(x.what) ? `<code>${esc(callLine(x.what))}</code> · ` : ""}first run by ${esc(nm(x.source))} · ${esc(x.source_time ? when(tOf(x.source_time)) : "no time")} · ${plural(x.copies, "copy", "copies")}</div></div>
            <div class="spreach" title="${esc(`${x.actors} ${U}s: the first + ${x.reach} who reused it`)}"><span class="meter" style="width:64px"><i style="width:${(100 * x.actors / maxA).toFixed(1)}%;background:${C.program}"></i></span> <b>${x.actors}</b></div>
            <div class="spafter">${hoursWord(x.last)}</div></div>`).join("") : '<p class="muted small" style="padding:8px">No program matches.</p>';
        list.querySelectorAll(".sprow").forEach((r) => r.addEventListener("click", () => { ST.sel = +r.dataset.i; ST.selFamily = progs[ST.sel].family; list.querySelectorAll(".sprow").forEach((x) => x.classList.toggle("on", x === r)); drawDetail(progs[ST.sel]); }));
      };
      let qt = null;
      $("spQ").addEventListener("input", (e) => { clearTimeout(qt); qt = setTimeout(() => { ST.q = e.target.value.trim(); drawList(); }, 150); });
      $("spSort").addEventListener("change", (e) => { ST.sort = e.target.value; drawList(); });
      drawList();
      const on = list.querySelector(".sprow.on"); if (on) list.scrollTop = Math.max(0, on.offsetTop - list.offsetTop - 40);
      drawDetail(progs[ST.sel]);
      drawSpeed($("spSpeed"), progs);
      const curve = () => drawCurve($("spCurve"), progs);
      curve(); onResize($("spCurve"), curve);
      drawBusy(progs);
      const mat = () => drawMatrix($("spMatrix"), progs.filter((x) => ST.matrixAll || x.actors >= 3));
      mat(); onResize($("spMatrix"), mat);
      $("spAllProgs").addEventListener("change", (e) => { ST.matrixAll = e.target.checked; mat(); });
    }
    const tok = () => drawTokens($("spTokens"), stuRows);
    tok(); onResize($("spTokens"), tok);
    drawCarried($("spCarried"), carRows);
    // the class of the first sighting; when a later sighting before the first use is in a reply, a write or another
    // identity's record, the cell says so (the credential view counts such a row as exposed), a heuristic
    const sightingCell = (x) => !x.first_seen_how_label ? "–"
      : esc(x.first_seen_how_label) + (x.before_use_group === "exposed" && x.exposed_record && x.exposed_record !== x.first_seen_id
        ? ` <span class="small muted">· then, before its first use, in ${ent.rec(x.exposed_record)} (${esc(x.before_use_group_label || "exposed")})</span>` : "");
    listView($("stuList"), "seen_then_used", ["token", "first seen as data", "in record", "record kind", "seen by", "sighting", "first used to authenticate", "uses", "lead"],
      (x) => [ent.actor(x.item), `<span class="nowrap">${esc(when(tOf(x.first_seen)))}</span>`, ent.rec(x.first_seen_id), esc(x.first_seen_kind), x.first_seen_actor ? ent.actor(x.first_seen_actor) : "–", sightingCell(x), `<span class="nowrap">${esc(when(tOf(x.first_used)))}</span>`, fmt(x.uses), sameMinute(x) ? '<span class="muted">same minute</span>' : leadWord(x)],
      stuRows, stuRows.length);
  }

  // ------------------------------------------------------------------ one program: cascade, code, adopters
  async function drawDetail(x) {
    const host = $("spDetail");
    if (!host || !x) return;
    const w = x.what || {};
    host.innerHTML = `
      <div class="sphead">
        <div><div class="spwhat big">${ent.intent(w.intent)} ${esc(whatLine(w))}</div>
          ${(w.tags || []).length ? `<div class="chips">${w.tags.map((t) => `<span class="chip" title="${esc(t.what)}">${esc(human(t.tag))}</span>`).join("")}</div>` : ""}
          ${(w.calls || []).length ? `<div class="small muted">calls ${w.calls.map((c) => `<code>${esc(c)}</code>`).join(" ")}</div>` : ""}</div>
        <button type="button" class="primary small" id="spAsk">Ask the AI about this program</button>
      </div>
      <div class="comp">${[[`${U}s: the first + ${x.reach} who reused it`, x.actors], ["copies in all (repeat and anonymous runs too)", x.copies], ["copies with a time", x.dated_copies], ["first reuse after", null, hoursWord(x.first)], ["last reuse after", null, hoursWord(x.last)]].map(([k, v, txt]) => `<div><b>${txt ?? fmt(v)}</b><span>${k}</span></div>`).join("")}</div>
      <div id="spCascade"></div>
      <div class="grid2 spsrc">
        <div><h4>The first run ${ent.rec(x.source_record)}</h4><div id="spSrc" class="muted small">Loading the record…</div></div>
        <div><h4>Who ran it, in order</h4><p class="small muted">Each ${AG_NOW() ? "estimated agent's" : "named actor's"} first run; the other ${fmt(Math.max(0, x.copies - x.actors))} of the ${plural(x.copies, "copy", "copies")} are repeat runs${AG_NOW() ? ", runs by another token of the same agent" : ""} or anonymous runs.${AG_NOW() && x.inside_one_agent ? ` ${plural(x.inside_one_agent, "token")} of an agent that had already run it ${x.inside_one_agent === 1 ? "is" : "are"} not counted as adopters.` : ""}</p>${table(["#", U, ...(AG_NOW() ? ["token that ran it"] : []), "record", orderClock() ? "position in the file (not a time)" : "time (UTC)", "after"], [[0, who(x.source), ...(AG_NOW() ? [ent.actor(x.source_token || x.source)] : []), ent.rec(x.source_record), `<span class="nowrap">${esc(x.source_time ? when(tOf(x.source_time)) : "–")}</span>`, '<span class="muted">first</span>'], ...x.adopters.map((a, k) => [k + 1, who(a.actor), ...(AG_NOW() ? [ent.actor(a.token || a.actor)] : []), ent.rec(a.record), `<span class="nowrap">${esc(a.time ? when(tOf(a.time)) : "–")}</span>`, hoursWord(a.hours_after_source)])])}</div>
      </div>`;
    $("spAsk").addEventListener("click", () => askAbout(x.source_record, `Explain how the program first run in ${x.source_record} by ${x.source}${U === "agent" ? " (an estimated agent: tokens merged by the Agents tab; its busiest token is named)" : ""} spread to ${x.adopters.length} other ${U}s (${x.adopters.map((a) => a.record).slice(0, 8).join(", ")}): what the code does, who ran it in what order, and what that suggests about how information moved. Cite record ids.`));
    const cas = () => drawCascade($("spCascade"), x);
    cas(); onResize($("spCascade"), cas);
    try {
      const t = await cached("/api/event?id=" + encodeURIComponent(x.source_record));
      const src = $("spSrc");
      if (!src || ST.selFamily !== x.family) return;
      const ex = t.explain || {};
      src.className = "";
      src.innerHTML = `<ul class="spwhatlist">${(ex.what || []).map((s) => `<li>${esc(s)}</li>`).join("")}</ul>
        ${(ex.roles || []).length ? `<div class="roles">${ex.roles.map((r) => `<span class="role ${r.role}" title="${esc(r.detail)}">${esc(r.label)}</span>`).join("")}</div>` : ""}
        <pre class="spcode">${esc(t.text.slice(0, 1600))}${t.text.length > 1600 ? "\n…" : ""}</pre>
        <p class="muted small">Text written by the agents, shown as data (${fmt(t.text_length)} chars).</p>`;
    } catch (e) { const src = $("spSrc"); if (src) src.textContent = e.message; }
  }

  // who likely copied whom: each adopter is joined to the earlier runner it had read a message from
  // before its own first run (the latest such message), or, failing that, to the runner just before it
  function copiedFrom(rows) {
    rows.forEach((r, i) => {
      if (r.src) return;
      const t = tOf(r.time);
      const earlier = rows.slice(0, i).filter((q) => { const tq = tOf(q.time); return tq != null && t != null && tq <= t; });
      let best = null, how = "time";
      const heard = ST.heard && ST.heard.get(r.actor);
      if (heard && t != null) {
        earlier.forEach((q) => {
          const ts = (heard.get(q.actor) || []).filter((rt) => rt <= t);
          if (ts.length) { const last = Math.max(...ts); if (!best || last > best.last) best = { q, last }; }
        });
      }
      if (best) { r.parent = rows.indexOf(best.q); how = "message"; r.heardAt = best.last; }
      else r.parent = earlier.length ? rows.indexOf(earlier[earlier.length - 1]) : 0;
      r.how = how;
    });
  }

  function drawCascade(host, x) {
    if (!host) return;
    const rows = [{ actor: x.source, record: x.source_record, time: x.source_time, h: 0, src: true }, ...x.adopters.map((a) => ({ ...a, h: a.hours_after_source }))];
    copiedFrom(rows);
    const W = Math.max(360, host.clientWidth || 700), RH = 24, top = 26, L = 128, R = 64;
    const Hh = top + rows.length * RH + 26;
    const ts = rows.map((r) => tOf(r.time)).filter((t) => t != null);
    if (!ts.length) { host.innerHTML = '<p class="muted small">No dated runs, so no cascade.</p>'; return; }
    let t0 = Math.min(...ts), t1 = Math.max(...ts);
    if (t1 - t0 < H) { t1 = t0 + H; }
    const pad = (t1 - t0) * 0.04; t0 -= pad; t1 += pad;
    const X = (t) => L + (t - t0) / (t1 - t0) * (W - L - R);
    const Y = (i) => top + i * RH + RH / 2;
    let svg = `<svg class="chart" width="${W}" height="${Hh}" viewBox="0 0 ${W} ${Hh}" role="img" aria-label="Who ran the program, in order">`;
    timeTicks(t0, t1, Math.max(3, Math.floor((W - L - R) / 95))).forEach((k) => { svg += `<line x1="${X(k.t)}" x2="${X(k.t)}" y1="${top - 6}" y2="${Hh - 22}" stroke="${GRID}"/><text x="${X(k.t)}" y="${Hh - 8}" text-anchor="middle" font-size="10.5" fill="${QUIET}">${esc(k.label)}</text>`; });
    svg += `<text x="${L}" y="12" font-size="10.5" fill="${QUIET}">first run</text><text x="${W - 4}" y="12" font-size="10.5" fill="${QUIET}" text-anchor="end">after</text>`;
    const sx = X(tOf(x.source_time)), sy = Y(0);
    rows.forEach((r, i) => {
      const y = Y(i), t = tOf(r.time);
      if (i % 2 === 0) svg += `<rect x="0" y="${y - RH / 2}" width="${W}" height="${RH}" fill="#f8fafc"/>`;
      svg += `<text x="6" y="${y + 4}" font-size="11.5" fill="${r.src ? INK : "#3d4a58"}" font-weight="${r.src ? 650 : 400}" ${nodeAttr(r.actor)} class="node">${esc(fitName(nm(r.actor), L - 14, "11.5px -apple-system, system-ui, sans-serif"))}</text>`;
      if (t == null) { svg += `<text x="${L}" y="${y + 4}" font-size="10.5" fill="${QUIET}">no time</text>`; return; }
      const xx = X(t);
      if (!r.src) {
        const p = ST.tree ? rows[r.parent] : rows[0], pt = tOf(p.time);
        const px = pt != null ? X(pt) : sx, py = Y(rows.indexOf(p));
        const d = xx - px > 8 ? `M${px},${py + 6} L${px},${y - 6} Q${px},${y} ${px + 6},${y} L${xx},${y}` : `M${px},${py + 6} L${xx},${y}`;
        const viaMsg = ST.tree && r.how === "message";
        svg += `<path d="${d}" fill="none" stroke="${C.program}" stroke-opacity="${viaMsg ? 0.8 : 0.45}" stroke-width="${viaMsg ? 1.8 : 1.4}"${ST.tree && !viaMsg ? ' stroke-dasharray="3 3"' : ""}><title>${esc(nm(r.actor))} ${ST.tree ? (viaMsg ? `had read a message from ${esc(nm(p.actor))} (${esc(when(r.heardAt))}) before its first run` : `ran it after ${esc(nm(p.actor))}, the closest earlier run; no message between them seen first`) : `ran it ${esc(hoursWord(r.h))} after the first run`}</title></path>`;
        svg += `<text x="${W - 4}" y="${y + 4}" font-size="11" fill="${QUIET}" text-anchor="end">+${esc(hoursWord(r.h))}</text>`;
      }
      svg += `<circle class="node" data-id="${esc(r.record)}" cx="${xx}" cy="${y}" r="${r.src ? 6.5 : 5}" fill="${r.src ? INK : C.program}" stroke="#fff" stroke-width="1.5"/>`;
    });
    const nMsg = rows.filter((r) => r.how === "message").length;
    host.innerHTML = `<div class="small spmctl"><label><input type="radio" name="spTree" value="tree"${ST.tree ? " checked" : ""}> who likely copied whom</label> <label><input type="radio" name="spTree" value="src"${ST.tree ? "" : " checked"}> each run joined to the first</label></div>` + svg + "</svg>" +
      (ST.tree ? `<p class="small muted">Solid line: the adopter had read a message from that earlier runner before its own first run (${fmt(nMsg)} of ${fmt(rows.length - 1)}). Dashed: no such message, so it is joined to the closest earlier run by time. Either way it is a likely path, not proof of copying.</p>` : "");
    host.querySelectorAll('input[name="spTree"]').forEach((b) => b.addEventListener("change", () => { ST.tree = b.value === "tree"; drawCascade(host, x); }));
  }

  // ------------------------------------------------------------------ adoption speed, as a distribution
  function drawSpeed(host, progs) {
    if (!host) return;
    const all = progs.flatMap((x) => x.adopters.map((a) => a.hours_after_source)).filter((h) => h != null);
    if (!all.length) { host.innerHTML = '<p class="muted small">No dated adoptions.</p>'; return; }
    const firsts = progs.map((x) => x.first).filter(Number.isFinite);
    const edges = [0, 5 / 60, 0.25, 1, 3, 6, 12, 24, 48, Infinity];
    const labels = ["<5m", "5–15m", "15–60m", "1–3h", "3–6h", "6–12h", "12–24h", "1–2d", "2d+"];
    const bin = (h) => edges.findIndex((e, k) => h >= e && h < edges[k + 1]);
    const n = labels.map(() => 0), f = labels.map(() => 0);
    all.forEach((h) => { const i = bin(h); if (i >= 0) n[i]++; });
    firsts.forEach((h) => { const i = bin(h); if (i >= 0) f[i]++; });
    const W = Math.max(360, host.clientWidth || 640), Hh = 190, L = 44, R = 10, T = 14, B = 150;
    const mx = Math.max(1, ...n), bw = (W - L - R) / labels.length;
    const q = (xs, p) => { const a = xs.slice().sort((u, v) => u - v); return a[Math.min(a.length - 1, Math.floor(a.length * p))]; };
    let svg = `<svg class="chart" width="${W}" height="${Hh}" viewBox="0 0 ${W} ${Hh}" role="img" aria-label="How long after a program's first run each reuse came">`;
    [0, 0.5, 1].forEach((fr) => { const v = Math.round(mx * fr), y = B - (v / mx) * (B - T); svg += `<line x1="${L}" x2="${W - R}" y1="${y}" y2="${y}" stroke="${GRID}"/><text x="${L - 5}" y="${y + 3.5}" text-anchor="end" font-size="10" fill="${QUIET}">${fmt(v)}</text>`; });
    labels.forEach((lb, i) => {
      const x = L + i * bw + 4, w = bw - 8, h = (n[i] / mx) * (B - T), hf = (f[i] / mx) * (B - T);
      svg += `<g><title>${lb}: ${plural(n[i], "adoption")}, of which ${fmt(f[i])} the first reuse of a program</title><rect x="${x}" y="${B - h}" width="${w}" height="${h}" fill="${C.program}" opacity=".35"/><rect x="${x}" y="${B - hf}" width="${w}" height="${hf}" fill="${C.program}"/></g>`;
      svg += `<text x="${x + w / 2}" y="${B + 13}" text-anchor="middle" font-size="9.5" fill="${QUIET}">${lb}</text>`;
      if (n[i]) svg += `<text x="${x + w / 2}" y="${B - h - 3}" text-anchor="middle" font-size="9.5" fill="${INK}">${fmt(n[i])}</text>`;
    });
    svg += `<line x1="${L}" x2="${W - R}" y1="${B}" y2="${B}" stroke="${AXIS}"/><text x="${(L + W - R) / 2}" y="${Hh - 6}" text-anchor="middle" font-size="10.5" fill="${QUIET}">time from the program's first run to the reuse</text></svg>`;
    host.innerHTML = svg + `<div class="legend"><span><i style="background:${C.program};opacity:.35"></i>every adoption (${fmt(all.length)})</span><span><i style="background:${C.program}"></i>first reuse of each program (${fmt(firsts.length)})</span></div>
      <p class="small">A quarter of all reuses came within <b>${hoursWord(q(all, 0.25))}</b>, half within <b>${hoursWord(q(all, 0.5))}</b>, 90% within <b>${hoursWord(q(all, 0.9))}</b>. The first reuse of a program: half within <b>${hoursWord(q(firsts, 0.5))}</b>.</p>`;
  }

  // ------------------------------------------------------------------ adoption over time
  // two charts on one time axis: adoptions (cumulative line, left scale; per hour, bars, right scale)
  // and how many different actors had reused someone else's program by then
  function drawCurve(host, progs) {
    if (!host) return;
    const ev = [];
    progs.forEach((x) => x.adopters.forEach((a) => { const t = tOf(a.time); if (t != null) ev.push({ t, actor: a.actor }); }));
    const starts = progs.map((x) => x.t).filter((t) => t != null);
    if (!ev.length) { host.innerHTML = '<p class="muted small">No dated adoptions.</p>'; if ($("spReach")) $("spReach").innerHTML = ""; return; }
    ev.sort((a, b) => a.t - b.t);
    const W = Math.max(360, host.clientWidth || 700), Hh = 190, x0 = 48, x1 = W - 48, yT = 16, yB = Hh - 26;
    const t0 = Math.floor(Math.min(...starts, ev[0].t) / H) * H, t1 = Math.ceil((ev.at(-1).t + 1) / H) * H;
    const X = (t) => x0 + (t - t0) / (t1 - t0) * (x1 - x0);
    const perH = new Map(); ev.forEach((e) => { const k = Math.floor(e.t / H) * H; perH.set(k, (perH.get(k) || 0) + 1); });
    const mxH = Math.max(...perH.values());
    const cum = [], reached = [], seen = new Set();
    ev.forEach((e, i) => { seen.add(e.actor); cum.push([e.t, i + 1]); reached.push([e.t, seen.size]); });
    const total = ev.length, nAct = seen.size;
    const Yc = (v) => yB - v / total * (yB - yT), Yb = (v) => yB - v / mxH * (yB - yT);
    const bw = Math.max(1, (x1 - x0) / ((t1 - t0) / H) - 1);
    const ticks = () => timeTicks(t0, t1, Math.max(3, Math.floor((x1 - x0) / 90)));
    const step = (pts, Yf, yBase) => pts.map(([t, v], i) => `${i ? `L${X(t).toFixed(1)},${Yf(pts[i - 1][1]).toFixed(1)} ` : `M${X(t).toFixed(1)},${yBase} `}L${X(t).toFixed(1)},${Yf(v).toFixed(1)}`).join(" ") + ` L${x1},${Yf(pts.at(-1)[1]).toFixed(1)}`;
    let svg = `<svg class="chart" width="${W}" height="${Hh}" viewBox="0 0 ${W} ${Hh}" role="img" aria-label="Adoptions of listed programs over time">`;
    svg += `<text x="${x0 - 6}" y="10" text-anchor="end" font-size="10" fill="${C.program}">so far</text><text x="${x1 + 6}" y="10" font-size="10" fill="${QUIET}">per hour</text>`;
    [0, 0.5, 1].forEach((f) => { svg += `<line x1="${x0}" x2="${x1}" y1="${Yc(total * f)}" y2="${Yc(total * f)}" stroke="${GRID}"/><text x="${x0 - 6}" y="${Yc(total * f) + 4}" text-anchor="end" font-size="10.5" fill="${C.program}">${fmt(Math.round(total * f))}</text><text x="${x1 + 6}" y="${Yb(mxH * f) + 4}" font-size="10.5" fill="${QUIET}">${fmt(Math.round(mxH * f))}</text>`; });
    perH.forEach((v, k) => { svg += `<rect x="${X(k)}" y="${Yb(v)}" width="${bw}" height="${yB - Yb(v)}" fill="#b9c4cf" opacity=".55"><title>${esc(when(k))}–${esc(clock(k + H))}: ${plural(v, "adoption")}</title></rect>`; });
    svg += `<path d="${step(cum, Yc, yB)}" fill="none" stroke="${C.program}" stroke-width="2.2"/>`;
    svg += `<line x1="${x0}" x2="${x1}" y1="${yB}" y2="${yB}" stroke="${AXIS}"/>`;
    ticks().forEach((k) => { svg += `<line x1="${X(k.t)}" x2="${X(k.t)}" y1="${yB}" y2="${yB + 4}" stroke="${AXIS}"/><text x="${X(k.t)}" y="${yB + 17}" text-anchor="middle" font-size="10.5" fill="${QUIET}">${esc(k.label)}</text>`; });
    // the moment half of all adoptions had happened, labelled on the side with more room
    const half = cum[Math.floor(total / 2)];
    if (half) {
      const hx = X(half[0]), lbl = `half of all adoptions had happened by ${when(half[0])}`, lw = textWidth(lbl, "10.5px -apple-system, system-ui, sans-serif");
      const right = hx + 6 + lw < x1;
      svg += `<line x1="${hx}" x2="${hx}" y1="${yT}" y2="${yB}" stroke="${C.program}" stroke-dasharray="3 3" stroke-opacity=".6"/><text x="${right ? hx + 6 : hx - 6}" y="${yB - 8}" text-anchor="${right ? "start" : "end"}" font-size="10.5" fill="${C.program}" paint-order="stroke" stroke="#fff" stroke-width="3">${esc(lbl)}</text>`;
    }
    host.innerHTML = svg + `</svg><div class="legend"><span><i style="background:${C.program}"></i>adoptions so far <b>${fmt(total)}</b> (left scale)</span><span><i style="background:#b9c4cf"></i>adoptions in each hour (right scale, most ${fmt(mxH)})</span></div>`;
    // second chart: different actors who had reused someone else's program
    const rh = $("spReach");
    if (!rh) return;
    const H2 = 110, yT2 = 12, yB2 = H2 - 24, Ya = (v) => yB2 - v / nAct * (yB2 - yT2);
    let s2 = `<svg class="chart" width="${W}" height="${H2}" viewBox="0 0 ${W} ${H2}" role="img" aria-label="Different ${U}s who had reused another actor's program">`;
    [0, 1].forEach((f) => { s2 += `<line x1="${x0}" x2="${x1}" y1="${Ya(nAct * f)}" y2="${Ya(nAct * f)}" stroke="${GRID}"/><text x="${x0 - 6}" y="${Ya(nAct * f) + 4}" text-anchor="end" font-size="10.5" fill="${C.actor}">${fmt(Math.round(nAct * f))}</text>`; });
    s2 += `<path d="${step(reached, Ya, yB2)}" fill="none" stroke="${C.actor}" stroke-width="2"/><line x1="${x0}" x2="${x1}" y1="${yB2}" y2="${yB2}" stroke="${AXIS}"/>`;
    ticks().forEach((k) => { s2 += `<text x="${X(k.t)}" y="${yB2 + 16}" text-anchor="middle" font-size="10.5" fill="${QUIET}">${esc(k.label)}</text>`; });
    rh.innerHTML = s2 + `</svg><div class="legend"><span><i style="background:${C.actor}"></i>different ${AG_NOW() ? "estimated agents" : "named actors"} who had reused someone else's program <b>${fmt(nAct)}</b> by the end</span></div>`;
  }

  function drawBusy(progs) {
    const src = new Map(), started = new Map(), ad = new Map();
    progs.forEach((x) => {
      src.set(x.source, (src.get(x.source) || 0) + x.adopters.length);
      started.set(x.source, (started.get(x.source) || 0) + 1);
      x.adopters.forEach((a) => ad.set(a.actor, (ad.get(a.actor) || 0) + 1));
    });
    const top = (m) => [...m.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8);
    const ts = top(src);
    $("spSources").innerHTML = hbars(ts.map(([a, n]) => ({ label: who(a), value: n, color: INK, title: `${nm(a)} first ran ${started.get(a)} listed programs; other ${U}s adopted them ${n} times` })));
    $("spAdopters").innerHTML = hbars(top(ad).map(([a, n]) => ({ label: who(a), value: n, color: C.program, title: `${nm(a)} reused ${n} programs another ${U} ran first` })));
    if (ts.length && $("spBusyNote")) {
      const [a, n] = ts[0];
      $("spBusyNote").innerHTML = `Left: adoptions, one per program and per other ${U} who ran it. For example ${who(a)} first ran ${plural(started.get(a), "listed program")}, and other ${U}s adopted them ${plural(n, "time")}. Right: programs each ${U} reused after another ${U} ran them first.`;
    }
  }

  // ------------------------------------------------------------------ actor x program matrix
  function drawMatrix(host, progs) {
    if (!host) return;
    if (!progs.length) { host.innerHTML = `<p class="muted small">No program was run by three or more ${U}s. Tick "all programs" to see the rest.</p>`; return; }
    const cells = new Map();   // actor -> Map(progIndex -> {src, record, time})
    progs.forEach((x, j) => {
      const put = (a, v) => { if (!cells.has(a)) cells.set(a, new Map()); if (!cells.get(a).has(j)) cells.get(a).set(j, v); };
      put(x.source, { src: true, record: x.source_record, time: x.source_time });
      x.adopters.forEach((a) => put(a.actor, { src: false, record: a.record, time: a.time }));
    });
    let rows = [...cells.keys()], cols = progs.map((_, j) => j);
    // barycentre ordering: rows by the mean position of their columns, columns by the mean of their rows
    let rpos = new Map(rows.map((r, i) => [r, i])), cpos = new Map(cols.map((c, i) => [c, i]));
    const colRows = new Map(cols.map((j) => [j, rows.filter((r) => cells.get(r).has(j))]));
    rows.sort((a, b) => cells.get(b).size - cells.get(a).size); rpos = new Map(rows.map((r, i) => [r, i]));
    for (let it = 0; it < 12; it++) {
      const cm = (j) => { const rs = colRows.get(j); return rs.reduce((s, r) => s + rpos.get(r), 0) / rs.length; };
      cols.sort((a, b) => cm(a) - cm(b)); cpos = new Map(cols.map((c, i) => [c, i]));
      const rm = (r) => { const js = [...cells.get(r).keys()]; return js.reduce((s, j) => s + cpos.get(j), 0) / js.length; };
      rows.sort((a, b) => rm(a) - rm(b)); rpos = new Map(rows.map((r, i) => [r, i]));
    }
    const W = Math.max(360, host.clientWidth || 700), L = 108, top = 8;
    const cs = Math.max(6, Math.min(16, Math.floor((W - L - 8) / cols.length))), rh = Math.max(15, cs);
    const Wd = L + cols.length * cs + 8, Hh = top + rows.length * rh + 22;
    let svg = `<svg class="chart" width="${Wd}" height="${Hh}" viewBox="0 0 ${Wd} ${Hh}" role="img" aria-label="Which ${U} ran which shared program">`;
    rows.forEach((r, i) => {
      const y = top + i * rh;
      if (i % 2 === 0) svg += `<rect x="${L}" y="${y}" width="${cols.length * cs}" height="${rh}" fill="#f6f8fa"/>`;
      svg += `<text class="node" ${nodeAttr(r)} x="${L - 6}" y="${y + rh / 2 + 3.5}" text-anchor="end" font-size="11" fill="#3d4a58">${esc(fitName(nm(r), L - 10, "11px -apple-system, system-ui, sans-serif"))}</text>`;
    });
    cols.forEach((j, ci) => {
      const x = L + ci * cs, p = progs[j];
      rows.forEach((r, ri) => {
        const c = cells.get(r).get(j);
        if (!c) return;
        svg += `<rect class="node" data-id="${esc(c.record)}" x="${x + 1}" y="${top + ri * rh + 2}" width="${cs - 2}" height="${rh - 4}" rx="2" fill="${c.src ? INK : C.program}" fill-opacity="${c.src ? 0.9 : 0.55}"><title>${esc(nm(r))} ${c.src ? "ran it first" : "ran it later"} (${esc(c.record)}, ${esc(c.time || "no time")}) · ${esc(whatLine(p.what))}</title></rect>`;
      });
    });
    svg += `<text x="${L}" y="${Hh - 6}" font-size="10.5" fill="${QUIET}">${plural(cols.length, "program")} × ${plural(rows.length, U)}</text>`;
    host.innerHTML = svg + "</svg>";
  }

  // ------------------------------------------------------------------ tokens
  function drawTokens(host, rows) {
    if (!host) return;
    if (!rows.length) { host.innerHTML = '<p class="muted small">No token was seen as data before its first use as an identity.</p>'; return; }
    const xs = rows.map((r) => ({ ...r, a: tOf(r.first_seen), b: tOf(r.first_used) })).filter((r) => r.a != null && r.b != null).sort((p, q) => p.b - q.b);
    const W = Math.max(360, host.clientWidth || 700), RH = 17, top = 8, L = 104, R = 120;
    const Hh = top + xs.length * RH + 26;
    const t0 = Math.floor(Math.min(...xs.map((r) => r.a)) / H) * H, t1 = Math.ceil((Math.max(...xs.map((r) => r.b)) + 1) / H) * H;
    const X = (t) => L + (t - t0) / Math.max(1, t1 - t0) * (W - L - R);
    let svg = `<svg class="chart" width="${W}" height="${Hh}" viewBox="0 0 ${W} ${Hh}" role="img" aria-label="Tokens seen as data, then used as identities">`;
    const days = Math.ceil((t1 - t0) / (24 * H));
    timeTicks(t0, t1, Math.min(Math.max(3, days + 1), Math.max(3, Math.floor((W - L - R) / 48)))).forEach((k) => { svg += `<line x1="${X(k.t)}" x2="${X(k.t)}" y1="${top}" y2="${Hh - 22}" stroke="${GRID}"/><text x="${X(k.t)}" y="${Hh - 8}" text-anchor="middle" font-size="10.5" fill="${QUIET}">${esc(k.label)}</text>`; });
    xs.forEach((r, i) => {
      const y = top + i * RH + RH / 2, xa = X(r.a), xb = X(r.b);
      svg += `<text class="node" data-actor="${esc(r.item)}" x="${L - 8}" y="${y + 3.5}" text-anchor="end" font-size="11" fill="#3d4a58">${esc(fitName(short(r.item), L - 12, "11px -apple-system, system-ui, sans-serif"))}</text>`;
      svg += `<line x1="${xa}" x2="${xb}" y1="${y}" y2="${y}" stroke="${C.place}" stroke-opacity=".5" stroke-width="2"/>`;
      svg += `<circle class="node" data-id="${esc(r.first_seen_id)}" cx="${xa}" cy="${y}" r="4" fill="#fff" stroke="${C.place}" stroke-width="1.6"><title>${esc(short(r.item))} first seen as data in ${esc(r.first_seen_id)} (a ${esc(r.first_seen_kind)} record${r.first_seen_actor ? " by " + esc(short(r.first_seen_actor)) : ""}), ${esc(r.first_seen)} ${utcWord()}</title></circle>`;
      svg += `<circle class="node" data-actor="${esc(r.item)}" cx="${xb}" cy="${y}" r="4.2" fill="${C.place}"><title>${esc(short(r.item))} first used as an identity ${esc(r.first_used)}; ${fmt(r.uses)} uses</title></circle>`;
      svg += `<text x="${W - R + 8}" y="${y + 3.5}" font-size="10.5" fill="${QUIET}">${esc(sameMinute(r) ? "same minute" : leadWord(r) + " lead")} · ${plural(r.uses, "use")}</text>`;
    });
    host.innerHTML = svg + `</svg><div class="legend"><span><i style="background:#fff;border:1.5px solid ${C.place};border-radius:50%"></i>first seen as data (hover for the record)</span><span><i style="background:${C.place};border-radius:50%"></i>first used to authenticate</span><span class="muted">${fmt(xs.filter(sameMinute).length)} of ${fmt(xs.length)} were seen and used within the same minute</span></div>`;
  }

  function drawCarried(host, rows) {
    if (!host) return;
    if (!rows.length) { host.innerHTML = '<p class="muted small">No record authenticates as one identity while holding another identity\'s token before that token\'s first use.</p>'; return; }
    host.innerHTML = `<p class="muted small">A record that authenticates as one identity and also holds another identity's token, before that token's own first use: the left actor is the holder.</p>
      <div class="spflows">${rows.map((c) => `<div class="spflow">${ent.actor(c.from)}<span class="sparrow"><span>carries</span></span>${ent.actor(c.to)}<span class="muted small">${plural(c.records, "record")}: ${(c.evidence || []).map((id) => ent.rec(id)).join(" ")}</span></div>`).join("")}</div>`;
  }

  VIEWS.spread = view;
})();
