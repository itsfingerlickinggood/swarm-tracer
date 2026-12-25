"""Interaction test: hover, click and type on every kind of control in every tab, in headless Chrome.

    python3 -m agenttrace.tools.interact --quick                 # the demo swarm on its own server: each tab, about 2 minutes
    python3 -m agenttrace.tools.interact                         # every tab and Forensics section, two of each kind of control;
                                                                 # the demo swarm, then the release on :8010 if it answers
    python3 -m agenttrace.tools.interact --deep                  # the first and last of every signature (slow)
    python3 -m agenttrace.tools.interact --base http://127.0.0.1:8023 --big http://127.0.0.1:8010
    python3 -m agenttrace.tools.interact --only big --tabs network forensics:whatif

The smoke test loads every tab; this one uses them. On each tab (and each Forensics section, the top bar and the
Inspector) it lists every interactive element by kind: buttons, the Count-by switch, record / actor / place / agent
chips, glossary terms, table rows with a handler, SVG marks with a handler or a pointer cursor, SVG marks and HTML
elements that only carry a title, toggles, selects, text inputs, sliders, links, <summary> and anything else with a
click handler or cursor:pointer. It then exercises a sample of each kind with real input events (CDP
Input.dispatchMouseEvent / dispatchKeyEvent / insertText) and asserts something observable:

  record / actor / place chip   hover shows a card with text; click puts that id in the Inspector
  agent chip, glossary term     click opens the card / the glossary; Escape closes it
  toggle                        the box flips, the view changes, and a second click restores the same numbers
  everything clickable          the click has an effect (DOM, hash, Inspector, a panel, a request, a download, the
                                clipboard, a dialog); a control with cursor:pointer or a handler and no effect is dead
  marks with a hover handler    something visible changes on hover (a tooltip, a highlight) or the mark has a title
  every step                    no console error or exception, no "undefined" / "NaN" / "[object Object]" in visible text

and, once per run, on a server of its own that takes real uploads (state_checks): two different files of one name loaded
one after the other (the Forensics filters of the first are gone for the second; a refresh of the same load keeps
them), the top bar at 1280x800 and 390x844 with the pack coverage mark and with both marks (the page no wider than the
window, Load data inside it, the first counted item whole), and an undated trace under the order-only clock (every
tab and Forensics section says so above its pane, none says UTC beside a time of the trace, the Events CSV does not
head its column time_utc; a trace with times shows none of it);

and, once per dataset: what the testers found and a later round fixed (tester_checks: Forensics filters and a late
Inspector answer after another dataset is loaded, a resize followed by a tab change, a unit in the address, the note
in the top bar, the pack coverage mark in the top bar); the tab bar sets #tab= and browser back / forward restore the tab; Forensics sections set
fx= and back restores the section; the search box finds a record and Enter opens it; Escape closes every panel;
arrow keys move along the tab bar and Tab moves a visible focus; the Inspector's back button; and the Count-by
switch on every tab: ribbon and tab badges move in the direction /api/x/units_summary and /api/x/units_map give,
agent-level counts never exceed token-level ones, a trace with no merges shows the same numbers either way, and
switching back restores the first numbers.

Keyboard access, once per dataset (also on its own: --keyboard, about 20 seconds on the demo swarm): with real key
events only, one press of Tab lands on a record chip, an actor chip, a place chip, an agent chip, a glossary term
and a clickable table row (each from the stop before it), and the focused element shows an outline; Enter or
Space does what a click does (a chip opens in the Inspector and focus moves there, a row opens its record, an
agent chip opens its card, a term opens the glossary); a focused chip shows the hover card a pointer would; the
search box is reached with Tab, its results with the arrow keys (they are a listbox: the box keeps the focus and
names the active result), Enter opens the active one, Escape or Tab closes the list; the Inspector's own controls,
its back button included, are reached with Tab; Escape closes the hover card, the agent card and the glossary and
the focus is not lost; a sweep of 40 Tab presses finds an outline on every stop.

Nothing is written to the server under test: every request that is not a GET is answered inside the page (and
counted as the control's effect), confirm() / prompt() decline, downloads and window.open are counted, not done.
Native title tooltips cannot be seen in headless Chrome; for those the title text itself is checked.

Prints one table per dataset (page x found / exercised / passed / failed / skipped) and writes
reports/integrity/interact.json. Exits 1 when any check fails. Needs Google Chrome (or CHROME=/path/to/chrome).
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.parse

from .smoke import BUSY_JS, PKG, ROOT, TABS, Browser, Server, find_chrome, free_port, http  # noqa: F401 (find_chrome: for callers that skip without Chrome)

BIG_DEFAULT = "http://127.0.0.1:8010"
BLOCK_NOTE = "write blocked by the interaction test"
CLICK_KINDS = ("button", "count-by", "record-chip", "actor-chip", "place-chip", "agent-chip", "term", "row", "svg-mark",
               "toggle", "summary", "link", "pointer")
PASSIVE_KINDS = ("svg-title", "title-tip")
KIND_ORDER = CLICK_KINDS + ("select", "input", "range") + PASSIVE_KINDS + ("file-input", "disabled")

# Runs before any page script: remembers which elements got listeners, keeps every write inside the page and counts
# the side effects a click can have that leave no trace in the DOM.
INIT_JS = r"""(() => {
  if (window.__ix) return;
  const L = new WeakMap();
  const ix = window.__ix = { net: 0, writes: 0, downloads: 0, clip: 0, dialogs: 0, opens: 0, L, lastWrite: '', hold: null, held: 0 };
  const add = EventTarget.prototype.addEventListener;
  EventTarget.prototype.addEventListener = function (type, fn, o) {
    try { if (this instanceof Element) { let s = L.get(this); if (!s) L.set(this, s = new Set()); s.add(type); } } catch (e) { /* keep going */ }
    return add.call(this, type, fn, o);
  };
  const f = window.fetch;
  window.fetch = function (input, init) {
    const m = String((init && init.method) || (input && input.method) || 'GET').toUpperCase();
    ix.net++;
    if (m !== 'GET' && m !== 'HEAD') {
      ix.writes++; ix.lastWrite = m + ' ' + String((input && input.url) || input).split('?')[0];
      return Promise.resolve(new Response(JSON.stringify({ error: '__BLOCK__' }), { status: 409, headers: { 'Content-Type': 'application/json' } }));
    }
    // tester_checks: hold one kind of answer back ({ match, ms }), as a slow route on a large trace would
    if (ix.hold && String((input && input.url) || input).includes(ix.hold.match)) { const t = this, a = arguments; return new Promise((r) => setTimeout(r, ix.hold.ms)).then(() => f.apply(t, a)).finally(() => { setTimeout(() => ix.held++, 0); }); }
    return f.apply(this, arguments);
  };
  // tester_checks: which elements a view watches for a resize
  try { const ob = ResizeObserver.prototype.observe; ix.observed = []; ResizeObserver.prototype.observe = function (el) { ix.observed.push(el); return ob.apply(this, arguments); }; } catch (e) { /* no ResizeObserver */ }
  window.confirm = () => { ix.dialogs++; return false; };
  window.prompt = () => { ix.dialogs++; return null; };
  window.alert = () => { ix.dialogs++; };
  window.open = () => { ix.opens++; return null; };
  const cu = URL.createObjectURL;
  URL.createObjectURL = function (b) { ix.downloads++; return cu.call(URL, b); };
  try { if (navigator.clipboard) navigator.clipboard.writeText = () => { ix.clip++; return Promise.resolve(); }; } catch (e) { /* no clipboard */ }
  try { localStorage.setItem('swarm-tracer-guide-dismissed', '1'); } catch (e) { /* storage blocked */ }
})();""".replace("__BLOCK__", BLOCK_NOTE)

# Helpers shared by the page-side snippets below (installed once per document as window.__ixh).
LIB_JS = r"""(() => {
  if (window.__ixh) return true;
  const ix = window.__ix || (window.__ix = { net: 0, writes: 0, downloads: 0, clip: 0, dialogs: 0, opens: 0, L: new WeakMap() });
  const H = window.__ixh = {};
  const hash = (s) => { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return (h >>> 0).toString(36) + ':' + s.length; };
  const listens = (e, types) => { const s = ix.L.get(e); return !!s && types.some((t) => s.has(t)); };
  const CLICKS = ['click', 'mousedown', 'mouseup', 'pointerdown', 'pointerup', 'dblclick'];
  const HOVERS = ['mouseenter', 'mouseover', 'mousemove', 'pointerenter', 'pointermove', 'pointerover'];
  const vis = (e) => { const r = e.getBoundingClientRect(); if (!r.width && !r.height) return false; const cs = getComputedStyle(e); return cs.visibility !== 'hidden' && cs.display !== 'none' && !e.closest('[hidden]'); };
  const DATA = ['id', 'ev', 'actor', 'place', 'agent', 'term'];
  const hasData = (e) => DATA.some((k) => e.dataset && e.dataset[k] != null);
  const pointer = (e) => getComputedStyle(e).cursor === 'pointer' && !(e.parentElement && getComputedStyle(e.parentElement).cursor === 'pointer');
  H.roots = (scope) => scope === 'top' ? [document.querySelector('header.top')] : scope === 'inspector' ? [document.querySelector('section.rtop')]
    : scope === 'overlay' ? H.overlayEls() : [document.getElementById('left')];
  H.overlayEls = () => [...document.body.children].filter((e) => !['HEADER', 'MAIN', 'SCRIPT', 'STYLE', 'LINK'].includes(e.tagName) && !e.classList.contains('hovercard') && !e.hidden && vis(e));
  function kindOf(e, scope) {
    const tag = e.tagName.toLowerCase();
    if (e instanceof SVGElement) {
      if (tag === 'svg' || tag === 'title' || tag === 'defs' || e.closest('button,a,.ent')) return null;
      if (e.closest('defs')) return null;
      const own = hasData(e) || listens(e, CLICKS) || e.onclick || pointer(e);
      if (own) return 'svg-mark';
      if (listens(e, HOVERS)) return 'svg-mark';
      const t = [...e.children].find((c) => c.tagName.toLowerCase() === 'title');
      if (t && !e.parentElement.closest('[data-id],[data-ev],[data-actor],[data-place],[data-agent]')) return 'svg-title';
      return null;
    }
    if (scope === 'top' && e.closest('#tabs')) return null;
    if (tag === 'button' || e.getAttribute('role') === 'button' || (tag === 'input' && ['button', 'submit', 'reset'].includes(e.type))) {
      if (e.disabled || e.getAttribute('aria-disabled') === 'true') return 'disabled';
      return e.dataset.setunit ? 'count-by' : 'button';
    }
    if (tag === 'input') {
      if (e.type === 'hidden') return null;
      if (e.type === 'file') return 'file-input';
      if (e.disabled) return 'disabled';
      if (e.type === 'checkbox' || e.type === 'radio') return 'toggle';
      if (e.type === 'range') return 'range';
      return 'input';
    }
    if (tag === 'select') return e.disabled ? 'disabled' : 'select';
    if (tag === 'textarea') return 'input';
    if (tag === 'summary') return 'summary';
    if (tag === 'a' && e.hasAttribute('href')) return 'link';
    if (e.closest('button,a[href],summary')) return null;
    if (e.dataset.id != null || e.dataset.ev != null) return 'record-chip';
    if (e.dataset.actor != null) return 'actor-chip';
    if (e.dataset.place != null) return 'place-chip';
    if (e.dataset.agent != null) return 'agent-chip';
    if (e.dataset.term != null) return 'term';
    if (tag === 'tr' && (e.classList.contains('click') || listens(e, CLICKS) || e.onclick || pointer(e))) return 'row';
    if (tag === 'label' && e.querySelector('input,select,textarea')) return null;
    // a listener on a container that holds its own buttons is delegation, not a control
    if (listens(e, CLICKS) || e.onclick) return !pointer(e) && (e.children.length > 3 || e.querySelector('button,a[href],input,select,[data-id],[data-actor],[data-place]')) ? null : 'pointer';
    if (pointer(e) && !e.closest('label,[data-id],[data-ev],[data-actor],[data-place],[data-agent],[data-term],tr.click')) return 'pointer';
    if (e.title && e.title.trim() && !e.closest('.ent')) return 'title-tip';
    return null;
  }
  const STATE = /^(on|off|active|sel|selected|open|hover|focus|cur|current|dim|faded|hi|lit)$/;
  function sig(e, kind) {
    const cls = (e.getAttribute('class') || '').trim().split(/\s+/).filter((c) => c && !STATE.test(c)).slice(0, 2).join('.');
    const data = Object.keys(e.dataset || {}).filter((k) => !/^(i|n|idx|index)$/.test(k)).sort().join(',');
    const type = e.tagName.toLowerCase() === 'input' ? ':' + e.type : '';
    const sv = e.ownerSVGElement ? '@' + ((e.ownerSVGElement.getAttribute('class') || e.ownerSVGElement.id || 'svg').trim().split(/\s+/)[0]) : '';
    return `${kind}|${e.tagName.toLowerCase()}${type}${cls ? '.' + cls : ''}${data ? '[' + data + ']' : ''}${sv}`;
  }
  H.scan = (scope) => {
    const out = [];
    for (const root of H.roots(scope)) {
      if (!root) continue;
      for (const e of root.querySelectorAll('*')) {
        if (e.closest('.hovercard') || (scope === 'left' && e.closest('.fxnav'))) continue;      // the Forensics menu has its own check
        let k; try { k = kindOf(e, scope); } catch (err) { k = null; }
        if (!k || !vis(e)) continue;
        out.push({ e, kind: k, sig: sig(e, k) });
      }
    }
    return out;
  };
  H.discover = (scope) => { const seen = {}; return H.scan(scope).map((x) => { const n = seen[x.sig] = (seen[x.sig] || 0) + 1; return { kind: x.kind, sig: x.sig, n: n - 1 }; }); };
  const label = (e) => ((e.getAttribute('aria-label') || e.innerText || e.textContent || e.value || e.getAttribute('title') || e.getAttribute('placeholder') || '') + '').replace(/\s+/g, ' ').trim().slice(0, 60);
  function point(e) {
    const tryEl = (el) => {
      const r = el.getBoundingClientRect();
      if (!r.width && !r.height) return null;
      const c = [[.5, .5], [.25, .5], [.75, .5], [.5, .25], [.5, .75], [.08, .5], [.92, .5], [.15, .2], [.85, .8]].map(([a, b]) => [r.left + r.width * a, r.top + r.height * b]);
      if (el instanceof SVGGeometryElement) { try { const len = el.getTotalLength(), m = el.getScreenCTM(); for (const f of [.5, .3, .7, .1, .9]) { const p = el.getPointAtLength(len * f); c.push([p.x * m.a + p.y * m.c + m.e, p.x * m.b + p.y * m.d + m.f]); } } catch (err) { /* not laid out */ } }
      for (const [fx, fy] of c) {
        const x = Math.round(fx), y = Math.round(fy);      // mouse events carry whole pixels
        if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) continue;
        const h = document.elementFromPoint(x, y);
        if (h && (h === e || e.contains(h) || (e.tagName === 'INPUT' && e.closest('label') && e.closest('label').contains(h)))) return [x, y];
      }
      return null;
    };
    let p = tryEl(e);
    if (!p && e instanceof SVGElement) for (const c of [...e.querySelectorAll('*')].slice(0, 12)) { p = tryEl(c); if (p) break; }
    return p;
  }
  H.locate = (scope, s, n) => {
    const all = H.scan(scope).filter((x) => x.sig === s);
    const x = all[n];
    if (!x) return { miss: all.length ? 'fewer' : 'gone' };
    const e = x.e;
    ix.cur = e;
    e.scrollIntoView({ block: 'center', inline: 'center' });
    const p = point(e);
    const d = e.dataset || {};
    const svgTitle = e instanceof SVGElement ? ([...e.children].find((c) => c.tagName.toLowerCase() === 'title') || {}).textContent : null;
    const up = e instanceof SVGElement ? e.closest('[data-id],[data-ev],[data-actor],[data-place],[data-agent]') : null;
    const dd = d.id != null || d.ev != null || d.actor != null || d.place != null || d.agent != null || d.term != null ? d : (up ? up.dataset : d);
    return { p, kind: x.kind, label: label(e), tag: e.tagName.toLowerCase(), type: e.type || '',
      expect: d.noclick != null ? null : dd.term != null && e === (e.closest('[data-term]')) ? { term: dd.term } : dd.agent != null ? { agent: dd.agent } : dd.actor != null ? { actor: dd.actor }
        : dd.place != null ? { place: dd.place } : (dd.id != null || dd.ev != null) ? { record: dd.id || dd.ev } : null,
      card: !!(e.closest('[data-term],[data-actor],[data-place],[data-id],[data-ev]')) && d.nocard == null,
      title: (e.getAttribute('title') || svgTitle || e.getAttribute('aria-label') || '').trim(),
      hoverL: listens(e, HOVERS), clickL: listens(e, CLICKS) || !!e.onclick,
      checked: e.checked === true, open: e.parentElement && e.parentElement.open === true, value: e.value == null ? null : String(e.value), href: e.getAttribute && e.getAttribute('href'),
      options: e.tagName === 'SELECT' ? e.options.length : 0, external: e.tagName === 'A' && /^(https?:|mailto:)/.test(e.getAttribute('href') || '') && e.host !== location.host,
      download: e.tagName === 'A' && e.hasAttribute('download'), noclick: d.noclick != null, cursor: getComputedStyle(e).cursor };
  };
  H.cur = () => { const e = ix.cur; return !e ? null : { connected: e.isConnected, checked: e.checked === true, value: e.value == null ? null : String(e.value), cls: e.getAttribute('class') || '', open: e.parentElement && e.parentElement.open === true, pressed: e.getAttribute('aria-pressed'), expanded: e.getAttribute('aria-expanded') }; };
  const nums = (t) => (t.match(/\d[\d,]*(\.\d+)?/g) || []).join(' ');
  H.snap = () => {
    const left = document.getElementById('left'), trace = document.getElementById('trace'), head = document.querySelector('header.top');
    const forms = [...document.querySelectorAll('input,select,textarea')].filter((e) => e !== ix.cur && e.type !== 'password').map((e) => (e.type === 'checkbox' || e.type === 'radio' ? (e.checked ? 1 : 0) : e.value)).join('\u0001');
    const scrolls = [...document.querySelectorAll('#left, #left *, #trace')].filter((e) => e.scrollTop || e.scrollLeft).map((e) => e.scrollTop + ',' + e.scrollLeft).join(';');
    return {
      hash: location.hash, tab: (typeof S !== 'undefined' && S.tab) || '', unit: (typeof S !== 'undefined' && S.unit) || '',
      left: hash(left ? left.innerHTML : ''), trace: hash(trace ? trace.innerHTML : ''), traceid: (document.getElementById('traceid') || {}).innerText || '',
      ai: hash((document.querySelector('section.rbot') || { innerHTML: '' }).innerHTML), head: hash(head ? head.innerHTML : ''), headHidden: [...(head ? head.querySelectorAll('[hidden]') : [])].map((e) => e.id).join(','),
      overlays: H.overlayEls().map((e) => (e.id || e.className) + '=' + hash(e.innerHTML)).join('|'), bodyClass: document.body.className,
      forms: hash(forms), scrolls, net: ix.net, writes: ix.writes, downloads: ix.downloads, clip: ix.clip, dialogs: ix.dialogs, opens: ix.opens,
      nums: hash(nums(left ? left.innerText : '')), fx: (document.querySelector('.fxnav button.on') || { dataset: {} }).dataset.fx || '',
    };
  };
  H.nums = (sel) => { const e = document.querySelector(sel); return e ? nums(e.innerText) : ''; };
  // what a hover shows: the shared hover card, or anything else that became visible
  H.tips = () => {
    const hc = document.querySelector('.hovercard');
    return { card: hc && !hc.hidden ? (hc.innerText || '').trim().slice(0, 300) : null };
  };
  const BAD = /\bundefined\b|\bNaN\b|\[object Object\]/;
  H.badText = () => {
    const out = [];
    const roots = [document.querySelector('header.top'), document.getElementById('left'), document.querySelector('section.rtop'), ...document.querySelectorAll('.hovercard'), ...H.overlayEls()].filter(Boolean);
    for (const root of roots) {
      if (root.hidden) continue;
      const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      for (let n = w.nextNode(); n; n = w.nextNode()) {
        const t = n.nodeValue;
        if (!BAD.test(t)) continue;
        const p = n.parentElement;
        if (!p || p.closest('pre,code,textarea,script,style,.raw,.code,.src,.codeview,mark') || !vis(p)) continue;
        out.push(((root.id || root.className || root.tagName) + ': ' + t.replace(/\s+/g, ' ').trim()).slice(0, 160));
        if (out.length >= 4) return out;
      }
      for (const e of root.querySelectorAll('[title]')) { if (BAD.test(e.getAttribute('title')) && !e.closest('pre,code,.ent.place')) { out.push(('title: ' + e.getAttribute('title')).slice(0, 160)); if (out.length >= 4) return out; } }
    }
    return out;
  };
  return true;
})()"""


# Page-side helpers of the keyboard-access pass (window.__kb). Tab order is document order here: the app uses no
# positive tabindex.
KB_JS = r"""(() => {
  if (window.__kb) return true;
  const K = window.__kb = { t: null };
  const vis = (e) => { const r = e.getBoundingClientRect(); if (!r.width && !r.height) return false; const cs = getComputedStyle(e); return cs.visibility !== 'hidden' && cs.display !== 'none' && !e.closest('[hidden],[inert]'); };
  const STOPS = 'a[href],button,input,select,textarea,summary,[tabindex]';
  K.stops = () => [...document.querySelectorAll(STOPS)].filter((e) => e.tabIndex >= 0 && !e.disabled && e.type !== 'hidden' && vis(e));
  K.kind = (e) => !e || e === document.body ? null : e.matches('tr.click') ? 'row' : e.dataset.term != null ? 'term' : e.dataset.agent != null ? 'agent-chip'
    : e.dataset.actor != null ? 'actor-chip' : e.dataset.place != null ? 'place-chip' : (e.dataset.id != null || e.dataset.ev != null) ? 'record-chip' : e.tagName.toLowerCase();
  K.ring = (e) => { const cs = getComputedStyle(e); return (cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) > 0) || cs.boxShadow !== 'none'; };
  K.find = (sel, root) => { const r = document.querySelector(root); return (r ? [...r.querySelectorAll(sel)] : []).find((e) => vis(e) && !e.closest('.hovercard,.oi') && e.dataset.noclick == null) || null; };
  // put the focus on the stop before the first visible match, so that one real Tab press should land on the match
  K.aim = (sel, root) => {
    const t = K.t = K.find(sel, root);
    if (!t) return { found: false };
    t.scrollIntoView({ block: 'center', inline: 'nearest' });
    const stops = K.stops(), i = stops.indexOf(t);
    if (i > 0) stops[i - 1].focus({ preventScroll: true }); else if (document.activeElement) document.activeElement.blur();
    return { found: true, stop: i >= 0, tabindex: t.getAttribute('tabindex'), role: t.getAttribute('role') || '', label: (t.innerText || t.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ').slice(0, 50),
      data: { id: t.dataset.id || t.dataset.ev || null, actor: t.dataset.actor || null, place: t.dataset.place || null, agent: t.dataset.agent || null, term: t.dataset.term || null } };
  };
  K.at = () => {
    const e = document.activeElement, hc = document.querySelector('.hovercard'), ac = document.getElementById('agentcard'), g = document.getElementById('glossary'), out = document.getElementById('omniout');
    const on = e && e !== document.body;
    return { on: !!K.t && e === K.t, kind: K.kind(e), ring: on ? K.ring(e) : false, visible: on ? e.matches(':focus-visible') : false, id: on ? e.id : '', lost: !on,
      inTrace: !!(on && e.closest('section.rtop')), card: hc && !hc.hidden ? (hc.innerText || '').trim().slice(0, 80) : null,
      agentcard: !!ac && !ac.hidden, glossary: !!g && !g.hidden, omni: !!out && !out.hidden, traceid: (document.getElementById('traceid') || {}).innerText || '' };
  };
  K.omni = () => {
    const box = document.getElementById('omni'), out = document.getElementById('omniout'), o = [...out.querySelectorAll('.oi')], on = o.filter((x) => x.classList.contains('on'));
    const bg = (x) => getComputedStyle(x).backgroundColor, off = o.find((x) => !x.classList.contains('on'));
    return { shown: !out.hidden, options: o.length, active: on.length, activeId: on[0] ? on[0].id : '', named: box.getAttribute('aria-activedescendant') || '', selected: on[0] ? on[0].getAttribute('aria-selected') : '',
      marked: !!on[0] && (!off || bg(on[0]) !== bg(off)), role: on[0] ? on[0].getAttribute('role') : '', boxFocused: document.activeElement === box, expanded: box.getAttribute('aria-expanded'),
      data: on[0] ? { id: on[0].dataset.id || null, actor: on[0].dataset.actor || null, place: on[0].dataset.place || null } : null };
  };
  return true;
})()"""

# what the keyboard pass looks for in the left pane: (name, selector, what Enter or Space should do)
KB_TARGETS = (("a record chip", ".ent[data-id], .ent[data-ev]", "record"), ("an actor chip", ".ent[data-actor]:not([data-agent])", "actor"),
              ("a place chip", ".ent[data-place]", "place"), ("an agent chip", ".ent[data-agent]", "agent"), ("a glossary term", "[data-term]", "term"),
              ("a table row", "tr.click", "row"))
KB_TABS = ("events", "overview", "network", "channels", "agents", "spread", "early", "timeline", "gaps")


def _key(br, key, code=None, vk=0, text=None, modifiers=0):
    # no nativeVirtualKeyCode: on macOS a native code makes Chrome hold later mouse events for five seconds
    p = {"key": key, "code": code or key, "windowsVirtualKeyCode": vk, "modifiers": modifiers}
    down = dict(p, type="keyDown" if text else "rawKeyDown")
    if text:
        down["text"] = text
    br.call("Input.dispatchKeyEvent", down)
    br.call("Input.dispatchKeyEvent", dict(p, type="keyUp"))


KEYS = {"Escape": 27, "Enter": 13, "Tab": 9, "ArrowLeft": 37, "ArrowUp": 38, "ArrowRight": 39, "ArrowDown": 40, "Home": 36, "End": 35, "Space": 32}


def diff_snap(a, b):
    """Names of the snapshot fields that differ: what a click changed."""
    return sorted(k for k in a if a.get(k) != b.get(k))


def sample_plan(items, per_sig=1, per_kind=None, max_sigs=None):
    """Pick what to exercise from a discovery list [{kind, sig, n}]: up to per_sig elements of each signature (the
    first, the last, then the middle), at most max_sigs signatures and per_kind elements of each kind."""
    by_sig = {}
    for it in items:
        by_sig.setdefault((it["kind"], it["sig"]), []).append(it["n"])
    plan, used, sigs = [], {}, {}
    for (kind, sig), ns in by_sig.items():
        if kind in ("file-input", "disabled"):
            continue
        if max_sigs is not None and sigs.get(kind, 0) >= max_sigs:
            continue
        sigs[kind] = sigs.get(kind, 0) + 1
        order = []
        for n in (ns[0], ns[-1], ns[len(ns) // 2]) + tuple(ns):
            if n not in order:
                order.append(n)
        for n in order[:per_sig]:
            if per_kind is not None and used.get(kind, 0) >= per_kind:
                break
            used[kind] = used.get(kind, 0) + 1
            plan.append({"kind": kind, "sig": sig, "n": n})
    return plan


class Page:
    """One tab, one Forensics section, the top bar or the Inspector: where to go and where to look."""

    def __init__(self, name, hash_, scope="left"):
        self.name, self.hash, self.scope = name, hash_, scope


class Runner:
    def __init__(self, br, base, label, quick=False, verbose=False, slow=1.0):
        self.br, self.base, self.label, self.quick, self.verbose = br, base.rstrip("/"), label, quick, verbose
        self.slow = slow                  # the release answers slower than the demo swarm
        self.rows = []                    # one per page
        self.checks = []                  # scripted checks: {name, ok, note}
        self.ignored = 0
        self.t0 = time.time()

    # ---- plumbing
    def js(self, expr, timeout=60):
        return self.br.eval(expr, timeout=timeout)

    def lib(self):
        self.js(LIB_JS)

    def settle(self, quiet=0.18, timeout=None):
        self.br.settle(quiet=quiet, timeout=timeout or 20 * self.slow, busy_expr=BUSY_JS)

    def goto(self, hash_, hard=True):
        if hard:
            self.br.navigate("about:blank")
            # Chrome does not always report the end of a request the navigation killed; left in the list it would make
            # every later settle() wait out its whole timeout
            self.br.pump(0.05)
            self.br.inflight.clear()
            self.br.navigate(f"{self.base}/#{hash_}")
        else:
            self.js(f"location.hash = {json.dumps(hash_)}")
        self.br.wait_until("typeof S !== 'undefined' && !!S.summary && !!window.__ix", timeout=90 * self.slow)
        self.settle(quiet=0.5, timeout=60 * self.slow)
        self.lib()

    def move(self, x, y):
        self.br.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})

    def click(self, x, y):
        self.br.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "buttons": 1, "clickCount": 1})
        self.br.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})

    def key(self, name, shift=False):
        if name == "Space":
            _key(self.br, " ", code="Space", vk=32, text=" ")
        else:
            _key(self.br, name, vk=KEYS.get(name, 0), text="\r" if name == "Enter" else None, modifiers=8 if shift else 0)

    def locate(self, scope, item):
        """Scroll the element into view, let the scroll events pass (the app drops hover cards on scroll), then find
        the point to hit."""
        expr = f"__ixh.locate({json.dumps(scope)}, {json.dumps(item['sig'])}, {item['n']})"
        loc = self.js(expr)
        if loc.get("miss"):
            return loc
        self.br.eval("new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(r, 20))))", await_promise=True)
        return self.js(expr)

    def away(self):
        self.move(3, 3)

    def errors(self):
        """Console errors and exceptions since the last mark, without the ones the blocked writes cause."""
        self.br.pump(0.05)
        out = []
        for kind, text in self.br.events:
            if BLOCK_NOTE in text or kind == "netfail":
                self.ignored += 1
                continue
            out.append(f"{kind}: {text}"[:200])
        return out

    def snap(self):
        return self.js("__ixh.snap()")

    def wait_change(self, before, timeout=1.5, ignore=()):
        end = time.time() + timeout
        while time.time() < end:
            now = self.snap()
            d = [k for k in diff_snap(before, now) if k not in ignore]
            if d:
                return now, d
            self.br.pump(0.08)
        return self.snap(), []

    # ---- one element
    def exercise(self, page, item):
        """Hover and use one element; returns {status: pass|fail|skip, note, ...}."""
        br, scope = self.br, page.scope
        res = dict(item, status="pass", note="", label="")
        loc = self.locate(scope, item)
        if loc.get("miss"):
            return dict(res, status="skip", note="no longer on the page")
        res["label"] = loc["label"]
        kind = loc["kind"]
        fails, notes = [], []
        if kind in PASSIVE_KINDS:
            # a native tooltip never renders in headless Chrome: check the text it would show
            if not loc["title"]:
                fails.append("empty title")
            if loc["p"]:
                self.move(*loc["p"])
                br.pump(0.05)
            bad = self.js("__ixh.badText()")
            if bad:
                fails.append("bad text: " + "; ".join(bad))
            self.away()
            return dict(res, status="fail" if fails else "pass", note="; ".join(fails) or "title: " + loc["title"][:50])
        if not loc["p"]:
            return dict(res, status="skip", note="not reachable with the pointer (covered or outside the window)")
        if kind == "toggle" and loc["type"] == "radio" and loc["checked"]:
            # the selected radio does nothing by design: use the next one of its kind that is not selected
            for n in range(item["n"] + 1, item["n"] + 6):
                nxt = self.locate(scope, dict(item, n=n))
                if nxt.get("miss"):
                    break
                if not nxt["checked"] and nxt.get("p"):
                    loc, item = nxt, dict(item, n=n)
                    break
            else:
                nxt = None
            if loc["checked"]:
                return dict(res, status="skip", note="the only radio of its kind, already selected")
        x, y = loc["p"]
        before = self.snap()
        br.mark()
        # hover
        self.move(x - 2, y - 1)
        self.move(x, y)
        if loc["card"]:
            ok = br.wait_until("(() => { const t = __ixh.tips().card; return !!t && t !== '…'; })()", timeout=4 * self.slow, poll=0.06)
            tip = self.js("__ixh.tips().card")
            if not ok or not tip:      # a mark that was still moving (a graph settling): once more, from outside
                self.away()
                br.pump(0.3)
                again = self.locate(scope, item)
                if again.get("p"):
                    x, y = again["p"]
                    self.move(x - 2, y - 1)
                    self.move(x, y)
                    ok = br.wait_until("(() => { const t = __ixh.tips().card; return !!t && t !== '…'; })()", timeout=4 * self.slow, poll=0.06)
                    tip = self.js("__ixh.tips().card")
                    if ok and tip:
                        notes.append("second hover")
            if not ok or not tip:
                fails.append("no hover card" if not tip else "hover card never filled in")
            else:
                notes.append("card")
        elif loc["hoverL"]:
            _, d = self.wait_change(before, timeout=0.9, ignore=("net",))
            if not d and not loc["title"]:
                fails.append("hover handler shows nothing")
            elif d:
                notes.append("hover: " + ",".join(d))
        else:
            br.pump(0.12)
        bad = self.js("__ixh.badText()")
        if bad:
            fails.append("bad text on hover: " + "; ".join(bad))
        # use it
        if kind == "link" and (loc["external"] or loc["download"]):
            if not (loc["href"] or "").strip():
                fails.append("empty href")
            self.away()
            return dict(res, status="fail" if fails else "pass", note="; ".join(fails) or "external link, href checked, not followed")
        after = None
        if kind == "select":
            if loc["options"] < 2:
                self.away()
                return dict(res, status="skip", note="one option only")
            self.js("(() => { const e = __ix.cur; e.focus(); e.selectedIndex = (e.selectedIndex + 1) % e.options.length; e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); })()")
            notes.append("change event (not a real pointer pick)")
        elif kind == "input":
            self.click(x, y)
            br.pump(0.05)
            if not self.js("document.activeElement === __ix.cur"):
                fails.append("click does not focus it")
                self.js("__ix.cur.focus()")
            text = "1" if loc["type"] == "number" else "a"
            br.call("Input.insertText", {"text": text})
            br.pump(0.45)
            self.settle()
            after, d = self.wait_change(before, timeout=0.3, ignore=("scrolls", "net"))
            if not d:
                self.key("Enter")
        elif kind == "range":
            self.click(x, y)
            self.key("ArrowRight")
        else:
            self.click(x, y)
        br.pump(0.08)
        self.settle()
        self.away()
        # "net" is not evidence: the app re-checks /api/state whenever the window gets focus
        after, d = self.wait_change(before, timeout=1.2 if not self.quick else 0.7, ignore=("net",))
        cur = self.js("__ixh.cur()") or {}
        own = (cur.get("checked") != loc["checked"]) or (loc.get("open") is not None and cur.get("open") != loc.get("open")) or (cur.get("value") != loc["value"]) or not cur.get("connected", True)
        if kind == "summary" and not own and not [k for k in d if k not in ("scrolls", "net")]:
            # the page can still be settling (late layout moves the summary between locating and clicking): once more
            l2 = self.locate(scope, item)
            if l2.get("p"):
                self.click(*l2["p"])
                br.pump(0.08)
                self.settle()
                self.away()
                after, d = self.wait_change(before, timeout=1.2, ignore=("net",))
                cur = self.js("__ixh.cur()") or {}
                own = (l2.get("open") is not None and cur.get("open") != l2.get("open")) or not cur.get("connected", True)
        exp = loc.get("expect") if kind != "input" else None
        if loc.get("noclick"):
            # the chip for the item already open: no click by design, so it must not look clickable
            if loc["cursor"] == "pointer":
                fails.append("marked not clickable, but shows a pointer cursor")
            self.key("Escape")
            br.mark()
            return dict(res, status="fail" if fails else "pass", note="; ".join(fails) or "not clickable by design (the item already open); hover only")
        if exp and "record" in exp:
            if not br.wait_until(f"(document.getElementById('traceid').innerText || '').includes({json.dumps(exp['record'])})", timeout=8 * self.slow):
                fails.append(f"Inspector does not show {exp['record']} (shows {after.get('traceid', '')[:40]!r})")
            else:
                notes.append("Inspector: record")
        elif exp and ("actor" in exp or "place" in exp):
            word = "actor" if "actor" in exp else "place"
            if not br.wait_until(f"/^\\s*(← back\\s*)?{word}\\b/i.test(document.getElementById('traceid').innerText || '')", timeout=(1.5 if d else 8) * self.slow):
                if d:
                    notes.append("handled by the view: " + ",".join(d))
                else:
                    fails.append(f"Inspector does not show the {word}")
            else:
                notes.append("Inspector: " + word)
        elif exp and "agent" in exp:
            if not self.js("(() => { const c = document.getElementById('agentcard'); return !!c && !c.hidden && c.innerText.trim().length > 20; })()"):
                if d:
                    notes.append("handled by the view: " + ",".join(d))
                else:
                    fails.append("agent card did not open")
            else:
                self.key("Escape")
                if not self.js("document.getElementById('agentcard').hidden"):
                    fails.append("Escape does not close the agent card")
                notes.append("agent card, Escape closes")
        elif exp and "term" in exp:
            if not self.js("(() => { const g = document.getElementById('glossary'); return !!g && !g.hidden; })()"):
                fails.append("glossary did not open")
            else:
                self.key("Escape")
                if not self.js("document.getElementById('glossary').hidden"):
                    fails.append("Escape does not close the glossary")
                notes.append("glossary, Escape closes")
        elif kind == "toggle":
            if cur.get("connected", True) and cur.get("checked") == loc["checked"]:
                fails.append("the box did not flip")
            if not [k for k in d if k not in ("scrolls",)]:
                notes.append("flips; nothing else on the page changes (a mode switch)")
            elif loc["type"] == "checkbox" and "tab" not in d and "hash" not in d:
                # and back: the same numbers as before
                l2 = self.locate(scope, item)
                if l2.get("p"):
                    self.click(*l2["p"])
                    br.pump(0.08)
                    self.settle()
                    self.away()
                    back = self.snap()
                    if back["nums"] != before["nums"]:
                        end = time.time() + 1.5
                        while time.time() < end and back["nums"] != before["nums"]:
                            br.pump(0.1)
                            back = self.snap()
                    if back["nums"] != before["nums"]:
                        fails.append("toggling back does not restore the numbers")
                    else:
                        notes.append("round trip ok" + (" (numbers changed in between)" if after["nums"] != before["nums"] else ""))
        else:
            real = [k for k in d if k != "scrolls" or kind in ("button", "pointer", "svg-mark", "row", "link")]
            if not real and not own:
                fails.append("dead: no effect")
            else:
                if after["writes"] != before["writes"]:
                    notes.append("write kept in the page (" + (self.js("__ix.lastWrite") or "") + ")")
                if after["dialogs"] != before["dialogs"]:
                    notes.append("asked to confirm (declined)")
                if after["downloads"] != before["downloads"]:
                    notes.append("download")
                if after["clip"] != before["clip"]:
                    notes.append("clipboard")
                if not notes:
                    notes.append(",".join(real or ["own state"]))
        bad = self.js("__ixh.badText()")
        if bad:
            fails.append("bad text: " + "; ".join(bad))
        errs = self.errors()
        if errs:
            fails.append("console: " + " | ".join(errs[:3]))
        res["changed"] = d
        # clean up: close what opened, clear what was typed
        if kind == "input":
            self.js("(() => { const e = __ix.cur; if (e && e.isConnected && e.value) { e.value = ''; e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); } })()")
            br.pump(0.35)
            self.settle()
        self.key("Escape")
        self.js("document.activeElement && document.activeElement.blur && document.activeElement.blur()")
        br.mark()
        return dict(res, status="fail" if fails else "pass", note="; ".join(fails or notes)[:400])

    def reset(self, page, start):
        """Back to the page under test after a click led away: a hard reload when a panel is still open or the
        section changed, otherwise the app's own tab switch (a clean-up step, so not a real click)."""
        now = self.snap()
        if now["fx"] != start["fx"] or now["unit"] != start["unit"] or bool(now["overlays"]) != bool(start["overlays"]) \
                or now["headHidden"] != start["headHidden"] or now["bodyClass"] != start["bodyClass"]:
            self.open_page(page)
        elif now["tab"] != start["tab"]:
            self.js(f"goTab({json.dumps(start['tab'])})")
            self.br.pump(0.05)
            self.settle(quiet=0.3)
            self.br.mark()

    def open_page(self, page):
        self.goto(page.hash)
        if page.scope == "inspector":
            self.js(f"selectEvent({json.dumps(self.record_id)})")
            self.br.wait_until("!!document.querySelector('#trace .dhead, #trace .dsec')", timeout=20 * self.slow)
            self.settle()
        elif page.name == "live drawer":
            self.js("document.getElementById('livebtn').click()")
            self.settle()
        elif page.name == "case file":
            self.js("document.getElementById('casebtn').click()")
            self.settle()
        elif page.name == "glossary":
            self.js("document.getElementById('glossbtn').click()")
            self.settle()
        elif page.name == "load panel":
            self.js("document.getElementById('loadbtn').click()")
            self.settle()
        self.br.mark()

    def run_page(self, page, per_sig, per_kind, max_sigs):
        t0 = time.time()
        row = {"page": page.name, "hash": page.hash, "found": {}, "exercised": {}, "passed": {}, "failed": [], "skipped": [], "load": []}
        self.br.mark()
        try:
            self.open_page(page)
        except Exception as e:      # a page that never loads is one failure, not a crash
            row["failed"].append({"kind": "page", "sig": "load", "note": f"{type(e).__name__}: {e}"[:300], "label": ""})
            self.rows.append(row)
            return row
        errs = self.errors()
        bad = self.js("__ixh.badText()")
        if errs or bad:
            row["load"] = errs + ["bad text: " + b for b in bad]
            row["failed"].append({"kind": "page", "sig": "load", "note": "; ".join(row["load"])[:400], "label": ""})
        items = self.js(f"__ixh.discover({json.dumps(page.scope)})")
        for it in items:
            row["found"][it["kind"]] = row["found"].get(it["kind"], 0) + 1
        plan = sample_plan(items, per_sig=per_sig, per_kind=per_kind, max_sigs=max_sigs)
        counts = {}
        for it in items:
            counts[it["sig"]] = counts.get(it["sig"], 0) + 1
        start = self.snap()
        for it in plan:
            t1 = time.time()
            try:
                r = self.exercise(page, it)
                if r["status"] == "skip" and r["note"].startswith("no longer"):
                    self.open_page(page)
                    r = self.exercise(page, it)
            except Exception as e:
                r = dict(it, status="fail", note=f"{type(e).__name__}: {e}"[:300], label="")
            if r["status"] == "fail" and r["note"].startswith("dead") and counts.get(it["sig"], 0) > 1:
                # the first of its kind may be the one already selected (the row whose detail is open): try its neighbour
                try:
                    self.reset(page, start)
                    n2 = it["n"] + 1 if it["n"] + 1 < counts[it["sig"]] else it["n"] - 1
                    r2 = self.exercise(page, dict(it, n=n2))
                    if r2["status"] == "pass":
                        r = dict(r2, n=it["n"], note="no change on this one (already selected); its neighbour: " + r2["note"])
                except Exception:
                    pass
            k = it["kind"]
            r["s"] = round(time.time() - t1, 1)
            if r["status"] == "skip":
                row["skipped"].append({"kind": k, "sig": it["sig"], "note": r["note"], "label": r.get("label", "")})
            else:
                row["exercised"][k] = row["exercised"].get(k, 0) + 1
                if r["status"] == "pass":
                    row["passed"][k] = row["passed"].get(k, 0) + 1
                else:
                    row["failed"].append({"kind": k, "sig": it["sig"], "n": it["n"], "note": r["note"], "label": r.get("label", "")})
            if self.verbose:
                sys.stdout.write(f"    {r['status']:4} {page.name:24} {it['sig'][:60]:60} #{it['n']:<3} {r.get('label', '')[:28]!r:30} {r['note'][:110]} ({r['s']} s)\n")
                sys.stdout.flush()
            try:
                self.reset(page, start)
            except Exception:
                self.open_page(page)
        row["seconds"] = round(time.time() - t0, 1)
        self.rows.append(row)
        return row

    # ---- scripted checks, once per dataset
    def check(self, name, ok, note=""):
        self.checks.append({"name": name, "ok": bool(ok), "note": str(note)[:400]})
        if self.verbose or not ok:
            sys.stdout.write(f"    {'pass' if ok else 'FAIL'} [{self.label}] {name}: {str(note)[:200]}\n")
            sys.stdout.flush()

    def click_sel(self, selector):
        """A real click on the first visible element matching the selector; False when there is none to hit."""
        p = self.js(f"""(() => {{ const e = [...document.querySelectorAll({json.dumps(selector)})].find((x) => x.getBoundingClientRect().width > 0 && !x.closest('[hidden]')); if (!e) return null;
            e.scrollIntoView({{ block: 'nearest', inline: 'nearest' }}); const r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }})()""")
        if not p:
            return False
        self.move(*p)
        self.click(*p)
        self.br.pump(0.08)
        return True

    def behaviour_checks(self):
        """Forensics > Behaviour changes, as the review of the app found it: the two text columns crushed to one
        character per line, the lead stating the first floor's rule under another floor, and the chosen floor carried
        over to another dataset. Each check fails on the code before its fix."""
        br = self.br
        self.goto("tab=forensics&fx=changes")
        br.mark()
        br.wait_until("!!document.querySelector('#fxsec .fxbfilter [data-h]') || !!document.querySelector('#fxsec p.muted')", timeout=20 * self.slow)
        self.settle()
        floors = self.js("[...document.querySelectorAll('#fxsec .fxbfilter [data-h]')].map((b) => ({ h: b.dataset.h, label: b.innerText.trim(), on: b.classList.contains('on') }))") or []
        if len(floors) < 2 or not self.js("!!document.querySelector('#fxsec table tbody tr')"):
            sys.stdout.write(f"    note [{self.label}] no behaviour change in this dataset: the Behaviour-changes checks were not run\n")
            return
        size = self.js("""(() => { const t = document.querySelector('#fxsec table'); const th = [...t.querySelectorAll('thead th')];
            const w = (name) => (th.find((x) => x.innerText.trim() === name) || { offsetWidth: 0 }).offsetWidth;
            return { history: w('history'), rows: Math.max(...[...t.querySelectorAll('tbody tr')].slice(0, 40).map((r) => r.offsetHeight)), win: innerWidth }; })()""")
        self.check("Behaviour changes: the history column keeps a width and no row is a column of single letters",
                   size["history"] >= 90 and size["rows"] <= 200, f"window {size['win']} px: history column {size['history']} px, tallest of the first rows {size['rows']} px")
        second = floors[1]
        self.click_sel(f'#fxsec .fxbfilter [data-h="{second["h"]}"]')
        br.wait_until(f"(document.querySelector('#fxsec .fxbfilter button.on') || {{ dataset: {{}} }}).dataset.h === {json.dumps(second['h'])}", timeout=10 * self.slow)
        self.settle()
        lead = self.js("(document.querySelector('#fxsec .lead') || {}).innerText || ''")
        self.check("Behaviour changes: the lead states the rule of the selected floor",
                   f"at least {second['label']}" in lead and f"at least {floors[0]['label']}" not in lead, f"picked {second['label']!r}; lead: {lead[:230]!r}")
        other = "Object.assign({}, S.summary, { name: S.summary.name + ' (another trace)' })"
        self.js(f"setSummary({other})")
        self.settle(quiet=0.4)
        br.wait_until("!!document.querySelector('#fxsec .fxbfilter button.on')", timeout=10 * self.slow)
        on = self.js("(document.querySelector('#fxsec .fxbfilter button.on') || { dataset: {} }).dataset.h")
        self.check("another dataset: the Behaviour-changes floor starts at the first one", on == floors[0]["h"], f"picked {second['label']!r}; after the change the selected floor is {on!r} (first is {floors[0]['h']!r})")
        errs = self.errors()
        self.check("no console errors on Behaviour changes", not errs, " | ".join(errs[:3]))

    def tab_state(self):
        return self.js("({ tab: S.tab, on: (document.querySelector('#tabs button.on') || { dataset: {} }).dataset.tab, hash: location.hash, fx: (document.querySelector('.fxnav button.on') || { dataset: {} }).dataset.fx || '' })")

    def history_checks(self):
        br = self.br
        self.goto("tab=overview")
        br.mark()
        self.click_sel('#tabs button[data-tab="network"]')
        self.settle()
        s1 = self.tab_state()
        self.check("tab click sets #tab=", s1["tab"] == "network" and "tab=network" in s1["hash"], f"S.tab={s1['tab']} hash={s1['hash']!r}")
        self.click_sel('#tabs button[data-tab="channels"]')
        self.settle()
        self.js("history.back()")
        br.pump(0.3)
        self.settle()
        s2 = self.tab_state()
        self.check("browser back restores the previous tab", s2["tab"] == "network" and s2["on"] == "network", f"after back: S.tab={s2['tab']} selected={s2['on']} hash={s2['hash']!r}")
        self.js("history.forward()")
        br.pump(0.3)
        self.settle()
        s3 = self.tab_state()
        self.check("browser forward goes on again", s3["tab"] == "channels" and s3["on"] == "channels", f"after forward: S.tab={s3['tab']} selected={s3['on']} hash={s3['hash']!r}")
        # Forensics: the section menu
        self.goto("tab=forensics")
        ids = self.js("(window.FX_SECTIONS || []).map((x) => x.id)") or []
        if len(ids) >= 3:
            a, b = ids[1], ids[2]
            self.click_sel(f'.fxnav button[data-fx="{a}"]')
            self.settle()
            sa = self.tab_state()
            self.check("Forensics section click sets fx=", sa["fx"] == a and f"fx={a}" in sa["hash"], f"section={sa['fx']} hash={sa['hash']!r}")
            self.click_sel(f'.fxnav button[data-fx="{b}"]')
            self.settle()
            self.js("history.back()")
            br.pump(0.3)
            self.settle()
            sb = self.tab_state()
            self.check("browser back restores the previous Forensics section", sb["tab"] == "forensics" and sb["fx"] == a, f"wanted {a}; section={sb['fx']} tab={sb['tab']} hash={sb['hash']!r}")
            self.click_sel('#tabs button[data-tab="overview"]')
            self.settle()
            self.click_sel('#tabs button[data-tab="forensics"]')
            self.settle()
            sc = self.tab_state()
            self.check("leaving Forensics and coming back keeps the section", sc["fx"] == a, f"wanted {a}; section={sc['fx']}")
            # every section of the menu: a real click shows that section's heading
            wrong = []
            for i in (ids[:6] if self.quick else ids):
                br.mark()
                self.click_sel(f'.fxnav button[data-fx="{i}"]')
                br.wait_until(f"(document.querySelector('.fxnav button.on') || {{ dataset: {{}} }}).dataset.fx === {json.dumps(i)}", timeout=5)
                self.settle()
                st = self.js("({ on: (document.querySelector('.fxnav button.on') || { dataset: {} }).dataset.fx, btn: (document.querySelector('.fxnav button.on') || {}).innerText || '', h: (document.querySelector('#fxbody h2') || {}).innerText || '', hash: location.hash, warn: [...document.querySelectorAll('#fxsec > .warn')].map((e) => e.innerText).join(' ') })")
                errs = [e for e in self.errors() if "http: 4" not in e or "/api/x/" not in e]
                if st["on"] != i or st["btn"].strip() != st["h"].strip() or f"fx={i}" not in st["hash"] or errs:
                    wrong.append(f"{i}: selected {st['on']}, heading {st['h']!r}, hash {st['hash']!r} {' | '.join(errs[:1])}")
            self.check(f"Forensics menu: each of {len(ids[:6] if self.quick else ids)} sections opens with its heading and fx=", not wrong, "; ".join(wrong[:4]))
        # a record opened from a deep link survives a reload of that link
        self.goto(f"tab=events&rec={urllib.parse.quote(self.record_id)}")
        self.check("deep link #tab=events&rec= opens the record", br.wait_until(f"(document.getElementById('traceid').innerText || '').includes({json.dumps(self.record_id)})", timeout=15 * self.slow), self.record_id)
        errs = self.errors()
        self.check("no console errors during history navigation", not errs, " | ".join(errs[:3]))

    def tester_checks(self):
        """What the testers found in the app and a later round fixed (docs/known-issues.md). Each check fails on the
        code before its fix. Another dataset is loaded inside the page only (setSummary with another name, which is
        what the app does when a load ends), so nothing is written to the server."""
        br = self.br
        other = "Object.assign({}, S.summary, { name: S.summary.name + ' (another trace)' })"
        # Forensics: a filter typed for one dataset is gone when another is loaded
        self.goto("tab=forensics&fx=credentials")
        br.mark()
        if self.js("!!document.getElementById('crq')"):
            self.click_sel("#crq")
            br.call("Input.insertText", {"text": "zzz-no-such-token"})
            br.wait_until("/^0 of /.test(document.getElementById('crn').textContent)", timeout=5)
            typed = self.js("({ q: document.getElementById('crq').value, n: document.getElementById('crn').textContent })")
            self.js(f"setSummary({other})")
            self.settle(quiet=0.4)
            br.wait_until("!!document.getElementById('crq') && !!document.getElementById('crn').textContent", timeout=10 * self.slow)
            after = self.js("({ q: document.getElementById('crq').value, n: document.getElementById('crn').textContent })")
            self.check("another dataset: the Credential-lifecycle filter starts empty", typed["n"].startswith("0 of") and after["q"] == "" and not after["n"].startswith("0 of"),
                       f"typed {typed['q']!r} ({typed['n']}); after the change {after['q']!r} ({after['n']})")
        else:
            sys.stdout.write(f"    note [{self.label}] no credential in this dataset: the Credential-lifecycle filter was not checked\n")
        self.goto("tab=forensics&fx=drops")
        br.mark()
        if self.click_sel('.fxst[data-st="never"]'):
            br.pump(0.2)
            on = "(() => { const b = document.querySelector('.fxst.on'); return b ? { st: b.dataset.st, n: (document.getElementById('drn') || {}).textContent || '' } : null; })()"
            picked = self.js(on)
            self.js(f"setSummary({other})")
            self.settle(quiet=0.4)
            br.wait_until("!!document.querySelector('.fxst.on')", timeout=10 * self.slow)
            after = self.js(on) or {"st": None, "n": ""}
            self.check("another dataset: the Dead-drop status filter starts at all", bool(picked) and picked["st"] == "never" and after["st"] == "",
                       f"picked {picked and picked['st']!r} ({picked and picked['n']}); after the change {after['st']!r} ({after['n']})")
        else:
            sys.stdout.write(f"    note [{self.label}] no dead drop in this dataset: the Dead-drop status filter was not checked\n")
        # the Inspector: an answer that arrives after another dataset was loaded is not shown under it
        self.goto("tab=events")
        br.mark()
        self.js("__ix.hold = { match: '/api/event?', ms: 1500 }")
        self.js(f"selectEvent({json.dumps(self.record_id)})")
        br.pump(0.25)
        self.js(f"setSummary({other})")
        came = br.wait_until("__ix.held >= 1", timeout=30 * self.slow)      # the held answer is back
        br.pump(0.3)
        self.settle()
        st = self.js("({ head: document.getElementById('traceid').textContent, body: document.getElementById('trace').textContent.replace(/\\s+/g, ' ').slice(0, 90) })")
        self.js("__ix.hold = null")
        self.check("another dataset: a late Inspector answer for the previous one is dropped", came and st["head"].startswith("select a record") and self.record_id not in st["body"] and "Hover any record" in st["body"],
                   f"asked for {self.record_id}, answer held 1.5 s{'' if came else ' and never seen to arrive'}; Inspector then: {st['head']!r} / {st['body']!r}")
        # a redraw that waits out a resize must not draw into a view the reader has left. The views redraw a moment after
        # a resize (onResize in core.js); that timer is caught here and run once the other tab is up, so the check does
        # not depend on which of the two happens to be faster
        for tab, part in (("overview", "glance"), ("network", "nwGraph")):
            self.goto(f"tab={tab}")
            br.mark()
            if not self.js(f"!!document.getElementById({json.dumps(part)})"):
                sys.stdout.write(f"    note [{self.label}] {tab} draws no #{part} for this dataset: the resize check was not run on it\n")
                continue
            w0 = self.js("document.getElementById('left').clientWidth")
            # the elements this view watches for a resize, and how wide each is now
            self.js("window.__ixw = (window.__ix.observed || []).filter((e) => e.isConnected && document.getElementById('left').contains(e)).map((e) => [e, e.clientWidth])")
            self.js("(() => { const st = window.setTimeout; window.__ixst = st; window.__ixheld = []; window.setTimeout = function (fn, ms) { "
                    "if (typeof fn === 'function' && ms >= 100 && ms <= 300) { window.__ixheld.push(fn); return 0; } return st.apply(this, arguments); }; })()")
            br.call("Emulation.setDeviceMetricsOverride", {"width": 1000, "height": 900, "deviceScaleFactor": 1, "mobile": False})
            waiting = br.wait_until("window.__ixheld.length > 0", timeout=5)
            w1 = self.js("window.setTimeout = window.__ixst, document.getElementById('left').clientWidth")
            if not waiting and not self.js("window.__ixw.some(([e, w]) => Math.abs(e.clientWidth - w) > 24)"):
                # nothing on this view is redrawn after a resize for this dataset (a trace with no message has no graph to redraw)
                br.call("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
                sys.stdout.write(f"    note [{self.label}] {tab}: no part of the view changes width with the window for this dataset, so the resize check was not run on it\n")
                continue
            self.js("goTab('events')")
            gone = br.wait_until(f"S.tab === 'events' && !document.getElementById({json.dumps(part)})", timeout=20 * self.slow)
            self.settle()
            thrown = self.js("window.__ixheld.map((fn) => { try { fn(); return null; } catch (e) { return String(e && e.stack || e).split('\\n').slice(0, 2).join(' '); } }).filter(Boolean)")
            br.pump(0.4)
            errs = thrown + self.errors()
            br.call("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
            br.pump(0.3)
            self.check(f"resize on {tab}, then another tab before the delayed redraw: no error", waiting and gone and not errs,
                       " | ".join(str(e)[:160] for e in errs[:2]) or (f"width {w0} to {w1}; the redraw ran after the tab was left" if waiting and gone
                                                                      else f"not checked as meant: delayed redraw seen {bool(waiting)}, {tab} left {bool(gone)}"))
        # a unit named in the address is applied once: Back does not bring it back over the reader's choice
        self.goto("tab=overview&unit=token")
        br.mark()
        s0 = self.js("({ unit: S.unit, hash: location.hash })")
        self.click_sel('[data-setunit="agent"]')
        self.settle()
        self.click_sel('#tabs button[data-tab="network"]')
        self.settle()
        self.js("history.back()")
        br.pump(0.3)
        self.settle()
        s1 = self.js("({ unit: S.unit, hash: location.hash, tab: S.tab, stored: (() => { try { return localStorage.getItem('st.unit'); } catch (e) { return null; } })() })")
        self.check("a unit in the address is applied once: Back keeps the unit chosen since",
                   s0["unit"] == "token" and "unit=" not in s0["hash"] and s1["unit"] == "agent" and s1["tab"] == "overview" and s1["stored"] in ("agent", None),
                   f"opened #tab=overview&unit=token: unit {s0['unit']}, address {s0['hash']!r}; chose agent, changed tab, went back: unit {s1['unit']}, tab {s1['tab']}, address {s1['hash']!r}, kept {s1['stored']!r}")
        # the top bar's note on how the trace was read does not move the items read by position (unit_checks reads them)
        self.goto("tab=network")
        br.mark()
        rb = "[...document.querySelectorAll('#ribbon .rb')].map((e) => e.innerText.replace(/\\s+/g, ' '))"
        plain = self.js(rb)
        self.js("drawRibbon(Object.assign({}, S.summary, { warnings: (S.summary.warnings || []).concat(['A note for the interaction test.']) }))")
        noted = self.js(rb)
        n = self.js("document.querySelectorAll('#ribbon .rbnote [data-gonotes]').length")
        went = self.click_sel("#ribbon [data-gonotes]")
        self.settle()
        tab = self.js("S.tab")
        self.js("drawRibbon(S.summary)")
        errs = self.errors()
        self.check("top bar: the note on how the trace was read sits beside the counts, not among them, and opens the Overview",
                   n == 1 and noted == plain and went and tab == "overview" and not errs, f"{len(plain)} counted items before and {len(noted)} with a note; note buttons {n}; click led to {tab}" + (" | " + errs[0] if errs else ""))
        # pack coverage (agenttrace/coverage.py): no mark unless the level is poor; a poor summary shows the mark beside the
        # counts, not among them, and the click opens the checks in the Overview's "How the data was read"
        self.goto("tab=network")
        br.mark()
        level = self.js("(S.summary.coverage || {}).level || ''")
        shown = self.js("document.querySelectorAll('#ribbon .rbcover').length")
        self.js("S.summary = Object.assign({}, S.summary, { coverage: Object.assign({}, S.summary.coverage, { level: 'poor', note: 'A note for the interaction test.' }) }); drawRibbon(S.summary)")
        marked = self.js(rb)
        n = self.js("document.querySelectorAll('#ribbon .rbcover [data-gocover]').length")
        went = self.click_sel("#ribbon [data-gocover]")
        self.settle()
        br.pump(0.3)
        st = self.js("({ tab: S.tab, open: !!(document.querySelector('#left .ovmethod') || {}).open, banner: document.querySelectorAll('#left .ovcover').length, head: !!document.getElementById('ovcoverage') })")
        errs = self.errors()
        self.check("top bar: the pack coverage mark shows only when the level is poor, sits beside the counts and opens the checks on the Overview",
                   (shown == 1) == (level == "poor") and n == 1 and marked == plain and went and st["tab"] == "overview" and st["open"] and st["banner"] == 1 and st["head"] and not errs,
                   f"level {level or 'absent'}: marks {shown}; made poor: marks {n}, {len(marked)} counted items (before {len(plain)}); click led to {st['tab']}, checks open {st['open']}, banner {st['banner']}" + (" | " + errs[0] if errs else ""))

    def keyboard_checks(self):
        br = self.br
        self.goto("tab=overview")
        br.mark()
        # every panel: open with a real click, close with Escape
        for btn, panel in (("loadbtn", "loadpanel"), ("glossbtn", "glossary"), ("aiset", "aisettings")):
            opened = self.click_sel("#" + btn) and br.wait_until(f"(() => {{ const e = document.getElementById('{panel}'); return !!e && !e.hidden; }})()", timeout=3)
            self.key("Escape")
            closed = self.js(f"(() => {{ const e = document.getElementById('{panel}'); return !e || e.hidden; }})()")
            self.check(f"#{btn} opens #{panel}; Escape closes it", opened and closed, f"opened={bool(opened)} closed={bool(closed)}")
        for btn, name in (("livebtn", "Live drawer"), ("casebtn", "Case file"), ("guidebtn", "Start here guide")):
            before = self.js("__ixh.snap()")
            self.click_sel("#" + btn)
            self.settle()
            mid, d = self.wait_change(before, timeout=2, ignore=("net", "scrolls"))
            self.key("Escape")
            br.pump(0.25)
            end = self.snap()
            still = [k for k in diff_snap(before, end) if k in ("overlays", "bodyClass", "headHidden", "left")]
            self.check(f"#{btn} opens the {name}", bool(d), ",".join(d) or "no change")
            self.check(f"Escape closes the {name}", bool(d) and not still, "still different: " + ",".join(still) if still else "closed")
            if still:
                self.goto("tab=overview")
        # the search box
        self.goto("tab=overview")
        self.click_sel("#omni")
        focused = self.js("document.activeElement && document.activeElement.id === 'omni'")
        br.call("Input.insertText", {"text": self.record_id})
        shown = br.wait_until("!document.getElementById('omniout').hidden && document.querySelectorAll('#omniout .oi').length > 0", timeout=10 * self.slow)
        n = self.js("document.querySelectorAll('#omniout .oi[data-id]').length")
        self.check("search box lists the record typed", focused and shown and n >= 1, f"focused={focused} results shown={shown} record rows={n}")
        self.key("Escape")
        self.check("Escape closes the search results", self.js("document.getElementById('omniout').hidden"), "")
        self.js("(() => { const b = document.getElementById('omni'); b.value = ''; })()")
        self.click_sel("#omni")
        br.call("Input.insertText", {"text": self.record_id})
        br.wait_until("!document.getElementById('omniout').hidden && document.querySelectorAll('#omniout .oi').length > 0", timeout=10 * self.slow)
        self.key("Enter")
        ok = br.wait_until(f"(document.getElementById('traceid').innerText || '').includes({json.dumps(self.record_id)})", timeout=10 * self.slow)
        self.check("Enter in the search box opens the first result in the Inspector", ok, self.js("document.getElementById('traceid').innerText")[:60])
        self.js("document.getElementById('omni').value = ''; document.activeElement.blur()")
        # Inspector: a second item, then its back button
        if self.actor_id:
            self.js(f"inspectActor({json.dumps(self.actor_id)})")
            br.wait_until("/actor/.test(document.getElementById('traceid').innerText)", timeout=10 * self.slow)
            self.settle()
            has = self.click_sel("#insBack")
            ok = has and br.wait_until(f"(document.getElementById('traceid').innerText || '').includes({json.dumps(self.record_id)})", timeout=10 * self.slow)
            self.check("Inspector ← back returns to the previous item", ok, self.js("document.getElementById('traceid').innerText")[:60])
        # the tab bar from the keyboard
        self.goto("tab=overview")
        self.js("document.querySelector('#tabs button.on').focus()")
        self.key("ArrowRight")
        self.settle()
        s = self.tab_state()
        self.check("ArrowRight on the tab bar moves to the next tab", s["tab"] == "network" and self.js("document.activeElement.dataset.tab") == "network", f"S.tab={s['tab']}")
        self.key("ArrowLeft")
        self.settle()
        self.check("ArrowLeft moves back", self.tab_state()["tab"] == "overview", self.tab_state()["tab"])
        # Tab moves a visible focus through the view
        seen, rings = [], 0
        self.js("document.querySelector('#tabs button.on').focus()")
        for _ in range(8):
            self.key("Tab")
            br.pump(0.03)
            f = self.js("""(() => { const e = document.activeElement; if (!e || e === document.body) return null; const cs = getComputedStyle(e);
                __ix.ids = __ix.ids || new WeakMap(); if (!__ix.ids.has(e)) __ix.ids.set(e, (__ix.nid = (__ix.nid || 0) + 1));
                return { d: e.tagName + '#' + e.id + '.' + (e.getAttribute('class') || '') + '@' + __ix.ids.get(e), ring: (cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) > 0) || cs.boxShadow !== 'none' }; })()""")
            if f:
                seen.append(f["d"])
                rings += 1 if f["ring"] else 0
        self.check("Tab moves focus through the view", len(set(seen)) >= 4, f"{len(set(seen))} different stops in 8 presses")
        self.check("focused controls show a focus ring", seen and rings == len(seen), f"{rings}/{len(seen)} stops with an outline or shadow")
        errs = self.errors()
        self.check("no console errors during keyboard checks", not errs, " | ".join(errs[:3]))

    # ---- keyboard access: everything below uses real key events only (no mouse, no element.click())
    def kb(self):
        self.js(KB_JS)
        return self.js("__kb.at()")

    def kb_tab_to(self, name, sel, root="#left"):
        """One real Tab press from the stop before the first visible match must land on it, with a visible focus.
        Returns (what was aimed at, where the focus is), or (None, None) when the page has no such element."""
        self.js(KB_JS)
        aim = self.js(f"__kb.aim({json.dumps(sel)}, {json.dumps(root)})")
        if not aim.get("found"):
            return None, None
        self.br.pump(0.05)
        self.key("Tab")
        self.br.pump(0.08)
        at = self.kb()
        self.check(f"Tab reaches {name}", aim["stop"] and at["on"],
                   f"{aim['label']!r}: tabindex={aim['tabindex']} role={aim['role']!r}; focus is on {at['kind']}" + ("" if aim["stop"] else " (not a tab stop)"))
        self.check(f"{name} shows its focus", at["on"] and at["ring"] and at["visible"], f"outline or shadow={at['ring']} :focus-visible={at['visible']}")
        return aim, at

    def kb_where(self):
        """{target name: tab} for the first tab whose left pane shows each kind of target."""
        where = {}
        for tab in KB_TABS:
            if len(where) == len(KB_TARGETS):
                break
            self.goto(f"tab={tab}", hard=False)
            self.js(KB_JS)
            for name, sel, _what in KB_TARGETS:
                if name not in where and self.js(f"!!__kb.find({json.dumps(sel)}, '#left')"):
                    where[name] = tab
        return where

    def keyboard_access_checks(self):
        br = self.br
        self.goto("tab=overview")
        br.mark()
        where = self.kb_where()
        missing = [n for n, _s, _w in KB_TARGETS if n not in where]
        self.check("the keyboard pass found every kind of target", len(where) >= 4 and "a record chip" in where and "a table row" in where,
                   "; ".join(f"{n}: {t}" for n, t in where.items()) + (f"; none on any tab: {', '.join(missing)}" if missing else ""))
        for name, sel, what in KB_TARGETS:
            if name not in where:
                continue
            self.goto(f"tab={where[name]}", hard=False)
            self.settle()
            aim, at = self.kb_tab_to(name, sel)
            if not aim or not at["on"]:
                continue
            before = self.snap()
            if what in ("record", "actor", "place"):
                if what == "record":
                    # the keyboard's hover card: the same card a pointer gets, while the chip has the focus
                    card = br.wait_until("!!__kb.at().card", timeout=4 * self.slow)
                    self.check("a focused chip shows its hover card", card, (self.kb()["card"] or "no card")[:60])
                    self.key("Escape")
                    br.pump(0.1)
                    k = self.kb()
                    self.check("Escape closes the hover card and the chip keeps the focus", not k["card"] and k["on"], f"card={bool(k['card'])} focus on {k['kind']}")
                self.key("Space" if what == "actor" else "Enter")
                want = aim["data"]["id"] if what == "record" else what       # the Inspector's heading: the record id, or ACTOR / PLACE
                ok = br.wait_until(f"(document.getElementById('traceid').innerText || '').toLowerCase().includes({json.dumps(want.lower())})", timeout=10 * self.slow)
                self.settle()
                br.pump(0.15)
                k = self.kb()
                press = "Space" if what == "actor" else "Enter"
                self.check(f"{press} on {name} opens it in the Inspector", ok, k["traceid"][:60])
                self.check(f"after {press} on {name} the focus is in the Inspector", k["inTrace"], f"focus on {k['kind']}#{k['id']}")
                if what == "record":
                    self.key("Tab")
                    br.pump(0.08)
                    k2 = self.kb()
                    self.check("Tab goes on inside the Inspector", k2["inTrace"] and k2["ring"], f"focus on {k2['kind']}#{k2['id']} in the Inspector={k2['inTrace']} outline={k2['ring']}")
            elif what == "agent":
                self.key("Enter")
                opened = br.wait_until("__kb.at().agentcard", timeout=3)
                self.key("Escape")
                br.pump(0.1)
                k = self.kb()
                self.check("Enter on an agent chip opens its card; Escape closes it", opened and not k["agentcard"], f"opened={bool(opened)} still open={k['agentcard']}")
                self.check("after Escape the agent chip still has the focus", k["on"], f"focus on {k['kind']}")
            elif what == "term":
                self.key("Enter")
                opened = br.wait_until("__kb.at().glossary", timeout=3)
                br.pump(0.15)
                inside = self.js("!!document.activeElement.closest('#glossary')")
                self.key("Escape")
                br.pump(0.15)
                k = self.kb()
                self.check("Enter on a glossary term opens the glossary; Escape closes it", opened and not k["glossary"], f"opened={bool(opened)} still open={k['glossary']}")
                self.check("the glossary takes the focus and gives it back to the term", inside and k["on"], f"focus went inside={inside}; after Escape on {k['kind']}#{k['id']}")
            else:   # a clickable table row: the key must do what the click does
                self.key("Enter")
                _now, d = self.wait_change(before, timeout=3 * self.slow, ignore=("net", "scrolls"))
                self.settle()
                self.check("Enter on a table row does what a click does", bool(d), "changed: " + (",".join(d) or "nothing"))
        # Shift+Tab goes back
        self.goto(f"tab={where.get('a record chip', 'overview')}", hard=False)
        aim, at = None, None
        self.js(KB_JS)
        aim = self.js("__kb.aim('.ent[data-id], .ent[data-ev]', '#left')")
        if aim.get("found"):
            self.key("Tab")
            br.pump(0.05)
            self.key("Tab")
            br.pump(0.05)
            self.key("Tab", shift=True)
            br.pump(0.08)
            self.check("Shift+Tab moves back to the stop before", self.kb()["on"], f"focus on {self.kb()['kind']}")
        # the Inspector: its back button from the keyboard (two items so that there is one)
        self.js(f"selectEvent({json.dumps(self.record_id)})")
        br.wait_until(f"(document.getElementById('traceid').innerText || '').includes({json.dumps(self.record_id)})", timeout=10 * self.slow)
        if self.actor_id:
            self.js(f"inspectActor({json.dumps(self.actor_id)})")
            br.wait_until("/actor/.test(document.getElementById('traceid').innerText)", timeout=10 * self.slow)
            self.settle()
            aim, at = self.kb_tab_to("the Inspector's back button", "#insBack", "section.rtop")
            if aim and at["on"]:
                self.key("Enter")
                ok = br.wait_until(f"(document.getElementById('traceid').innerText || '').includes({json.dumps(self.record_id)})", timeout=10 * self.slow)
                self.check("Enter on the Inspector's back button returns to the item before", ok, self.kb()["traceid"][:60])
            elif not aim:
                self.check("Tab reaches the Inspector's back button", False, "no #insBack with two items in the Inspector")
        # the search box and its results (the Inspector shows an actor first, so that opening the record is a change)
        self.goto("tab=overview", hard=False)
        if self.actor_id:
            self.js(f"inspectActor({json.dumps(self.actor_id)})")
            br.wait_until("/actor/i.test(document.getElementById('traceid').innerText)", timeout=10 * self.slow)
            self.settle()
        aim, at = self.kb_tab_to("the search box", "#omni", "header.top")
        if aim and at["on"]:
            shown = lambda: br.wait_until("__kb.omni().shown && __kb.omni().options > 0", timeout=10 * self.slow)
            br.call("Input.insertText", {"text": self.record_id})
            listed = shown()
            self.key("ArrowDown")
            br.pump(0.08)
            o = self.js("__kb.omni()")
            self.check("ArrowDown reaches the search results", listed and o["active"] == 1 and o["boxFocused"],
                       f"listed={bool(listed)} options={o['options']} active={o['active']} box keeps focus={o['boxFocused']}")
            self.check("the active search result is marked and named to assistive technology",
                       o["marked"] and o["named"] == o["activeId"] != "" and o["selected"] == "true" and o["role"] == "option" and o["expanded"] == "true",
                       f"highlighted={o['marked']} aria-activedescendant={o['named']!r} aria-selected={o['selected']!r} role={o['role']!r} aria-expanded={o['expanded']!r}")
            self.key("ArrowDown")
            self.key("ArrowUp")
            br.pump(0.08)
            o2 = self.js("__kb.omni()")
            self.check("ArrowUp moves back to the result before", o2["activeId"] == o["activeId"] and o2["active"] == 1, f"{o['activeId']} -> {o2['activeId']}")
            want = (o2["data"] or {}).get("id") or ("actor" if (o2["data"] or {}).get("actor") else "place")
            self.key("Enter")
            ok = br.wait_until(f"(document.getElementById('traceid').innerText || '').toLowerCase().includes({json.dumps(want.lower())})", timeout=10 * self.slow)
            br.pump(0.1)
            still = self.js("__kb.omni().shown")
            self.check("Enter opens the active search result in the Inspector", ok and not still,
                       f"{self.kb()['traceid'][:40]!r}; results still shown={still}")
            for press, why in (("Escape", "Escape closes the search results and the box keeps the focus"), ("Tab", "Tab leaves the search box and closes its results")):
                self.js("(() => { const b = document.getElementById('omni'); b.value = ''; b.focus(); })()")
                br.call("Input.insertText", {"text": self.record_id})
                listed = shown()
                self.key(press)
                br.pump(0.12)
                o = self.js("__kb.omni()")
                good = listed and not o["shown"] and o["expanded"] == "false" and (o["boxFocused"] if press == "Escape" else not o["boxFocused"])
                self.check(why, good, f"listed={bool(listed)} still shown={o['shown']} aria-expanded={o['expanded']!r} box focused={o['boxFocused']}")
            self.js("(() => { const b = document.getElementById('omni'); b.value = ''; if (document.activeElement) document.activeElement.blur(); })()")
        # a sweep: every stop the Tab key makes in the view shows where the focus is
        self.goto("tab=overview", hard=False)
        self.js(KB_JS)
        self.js("document.querySelector('#tabs button.on').focus()")
        stops, bare, kinds = 0, [], {}
        for _ in range(40):
            self.key("Tab")
            br.pump(0.03)
            k = self.kb()
            if k["lost"]:
                continue
            stops += 1
            kinds[k["kind"]] = kinds.get(k["kind"], 0) + 1
            if not (k["ring"] and k["visible"]):
                bare.append(f"{k['kind']}#{k['id']}")
        self.key("Escape")
        self.check("40 Tab presses: every stop shows a focus outline", stops >= 30 and not bare,
                   f"{stops} stops ({', '.join(f'{n} {k}' for k, n in sorted(kinds.items()))})" + (f"; no outline on {', '.join(bare[:5])}" if bare else ""))
        errs = self.errors()
        self.check("no console errors during the keyboard-access pass", not errs, " | ".join(errs[:3]))

    def unit_checks(self, tabs):
        """The Count-by switch on every tab, against /api/x/units_map and /api/x/units_summary."""
        br = self.br
        code, um, _ = http(self.base, "/api/x/units_map")
        code2, us, _ = http(self.base, "/api/x/units_summary?unit=agent")
        if code != 200 or code2 != 200 or not isinstance(um, dict) or not isinstance(us, dict):
            self.check("Count-by: /api/x/units_map and units_summary answer", False, f"HTTP {code} / {code2}")
            return
        merges = not um.get("no_merges")
        sign = lambda a, b: (a > b) - (a < b)      # noqa: E731
        want = {"units": sign(us["agents"], us["tokens"]), "messages": sign(us["messages"], um["messages"]["token"]), "pairs": sign(us["pairs"], um["pairs"]["token"])}
        self.check("Count-by: units_summary agrees with units_map", us["agents"] == um["agents"] and us["tokens"] == um["tokens"] and us["messages"] == um["messages"]["agent"] and us["pairs"] == um["pairs"]["agent"],
                   f"summary {us['agents']}/{us['tokens']} agents/tokens, {us['messages']} messages, {us['pairs']} pairs; map {um['agents']}/{um['tokens']}, {um['messages']}, {um['pairs']}")
        # the two counts this check reads carry the class rbkey (units, then messages): read by class, not by position,
        # so a bar with fewer items (the order-only clock shows no dated share) or with the note in front reads the same
        read = r"""(() => { const rb = [...document.querySelectorAll('#ribbon .rb.rbkey')].map((e) => ({ n: +(e.querySelector('b').innerText.replace(/[^\d.]/g, '')), t: e.innerText.replace(/\s+/g, ' ') }));
            const txt = document.getElementById('left').innerText;
            const grab = (re) => [...txt.matchAll(re)].map((m) => +m[1].replace(/,/g, ''));
            return { unit: S.unit, ribbon: rb, badge: (document.querySelector('#tabs button[data-tab="network"] .cnt') || {}).innerText || '',
              agents: grab(/(\d[\d,]*) estimated agents?\b/g), actors: grab(/(\d[\d,]*) (?:named actors?|tokens?)\b/g), nums: __ixh.nums('#left'), len: txt.length,
              messages: grab(/(\d[\d,]*) (?:[a-z-]+ ){0,2}messages?\b/g), pairs: grab(/(\d[\d,]*) (?:[a-z-]+ ){0,2}pairs?\b/g),
              est: document.querySelectorAll('#left .est').length, pressed: (document.querySelector('[data-setunit][aria-pressed="true"]') || { dataset: {} }).dataset.setunit }; })()"""
        self.goto("tab=overview")
        if self.js("S.unit") != "agent":
            self.click_sel('[data-setunit="agent"]')
            self.settle()
        for tab in tabs:
            name = tab.name
            self.goto(tab.hash)
            br.mark()
            a = self.js(read)
            ok_click = self.click_sel('[data-setunit="token"]')
            self.settle(quiet=0.4)
            t = self.js(read)
            self.click_sel('[data-setunit="agent"]')
            self.settle(quiet=0.4)
            a2 = self.js(read)
            if a2["nums"] != a["nums"]:      # a late request may still be painting
                br.pump(0.8)
                self.settle(quiet=0.5)
                a2 = self.js(read)
            probs = []
            if not ok_click or t["unit"] != "token" or t["pressed"] != "token" or a2["unit"] != "agent":
                probs.append(f"the switch did not take (unit {t['unit']}, pressed {t['pressed']})")
            ra, rt = a["ribbon"], t["ribbon"]
            if len(ra) == 2 and len(rt) == 2:
                if ra[0]["n"] != um["agents"]:
                    probs.append(f"ribbon shows {ra[0]['n']} estimated agents, API {um['agents']}")
                if ra[1]["n"] != um["messages"]["agent"]:
                    probs.append(f"ribbon shows {ra[1]['n']} messages between agents, API {um['messages']['agent']}")
                if sign(ra[0]["n"], rt[0]["n"]) != want["units"]:
                    probs.append(f"ribbon agents {ra[0]['n']} vs tokens {rt[0]['n']}: API says {us['agents']} vs {us['tokens']}")
                if sign(ra[1]["n"], rt[1]["n"]) != want["messages"]:
                    probs.append(f"ribbon messages {ra[1]['n']} (agent) vs {rt[1]['n']} (token): API says {us['messages']} vs {um['messages']['token']}")
            else:
                probs.append("ribbon not drawn")
            num = lambda s: int("".join(c for c in s if c.isdigit()) or 0)      # noqa: E731
            if a["badge"] and t["badge"] and sign(num(a["badge"]), num(t["badge"])) != want["pairs"]:
                probs.append(f"pairs badge {a['badge']} (agent) vs {t['badge']} (token): API says {us['pairs']} vs {um['pairs']['token']}")
            if a["agents"] and t["actors"] and max(a["agents"]) > max(t["actors"]) and max(a["agents"]) > um["tokens"]:
                probs.append(f"by agent the view counts up to {max(a['agents'])} estimated agents, more than the {um['tokens']} tokens")
            if a["agents"] and max(a["agents"]) > um["agents"]:
                probs.append(f"view says {max(a['agents'])} estimated agents, API has {um['agents']} in all")
            for noun in ("messages", "pairs"):
                # the lead count of messages and of pairs: the same with no merges, never larger by agent
                if not a[noun] or not t[noun]:
                    continue
                if not merges and a[noun][0] != t[noun][0]:
                    probs.append(f"no tokens are merged, yet the view leads with {a[noun][0]} {noun} by agent and {t[noun][0]} by token")
                if merges and a[noun][0] > t[noun][0] and want[noun] <= 0:
                    probs.append(f"the view leads with {a[noun][0]} {noun} by agent and {t[noun][0]} by token; the API says {us[noun]} and {um[noun]['token']}")
            if not merges and sorted(a["agents"]) != sorted(t["actors"]) and a["agents"] and t["actors"] and max(a["agents"]) != max(t["actors"]):
                probs.append(f"no tokens are merged, yet the largest count is {max(a['agents'])} estimated agents and {max(t['actors'])} named actors")
            if a2["nums"] != a["nums"]:
                da, dt = a["nums"].split(), a2["nums"].split()
                i = next((i for i, (p, q) in enumerate(zip(da, dt)) if p != q), min(len(da), len(dt)))
                probs.append(f"switching back to agents does not restore the numbers (first difference: {' '.join(da[i:i + 3])} then {' '.join(dt[i:i + 3])})")
            bad = self.js("__ixh.badText()")
            if bad:
                probs.append("bad text: " + "; ".join(bad))
            errs = self.errors()
            if errs:
                probs.append("console: " + " | ".join(errs[:2]))
            note = "; ".join(probs) if probs else (f"ribbon {ra[0]['n']}→{rt[0]['n']} units, {ra[1]['n']}→{rt[1]['n']} messages; view numbers "
                                                    f"{'change' if a['nums'] != t['nums'] else 'the same'} and come back")
            self.check(f"Count-by on {name}", not probs, note)

    def pick_ids(self):
        code, ev, _ = http(self.base, "/api/events?limit=5")
        rows = (ev.get("events") or ev.get("rows") or []) if isinstance(ev, dict) else []
        self.record_id = rows[0]["id"] if rows else None
        named = [r["actor"] for r in rows if r.get("actor") and not str(r["actor"]).startswith("run:")]
        self.actor_id = named[0] if named else None
        if not self.record_id:
            raise RuntimeError("no record id to test with (GET /api/events?limit=5)")


def pages_for(br_runner, tabs, sections=True):
    out = []
    for t in tabs:
        if ":" in t:
            tab, fx = t.split(":", 1)
            out.append(Page(f"forensics › {fx}", f"tab=forensics&fx={fx}"))
        elif t == "forensics" and sections:
            br_runner.goto("tab=forensics")
            ids = br_runner.js("(window.FX_SECTIONS || []).map((x) => x.id)") or []
            out += [Page(f"forensics › {i}", f"tab=forensics&fx={i}") for i in ids] or [Page("forensics", "tab=forensics")]
        elif t == "top":
            out.append(Page("top bar", "tab=overview", "top"))
        elif t == "inspector":
            out.append(Page("inspector", "tab=overview", "inspector"))
        elif t in ("live drawer", "case file", "glossary", "load panel"):
            out.append(Page(t, "tab=overview", "overlay" if t != "load panel" else "top"))
        else:
            out.append(Page(t, f"tab={t}"))
    return out


EXTRA = ["top", "inspector", "live drawer", "case file", "glossary"]


MODES = {   # per_sig, per_kind, max_sigs: how many elements of each signature and kind, and signatures per kind, a page gets
    "quick": (1, 1, 1),        # one element of each kind per page; Forensics as one page; the Count-by check on six tabs
    "sample": (1, 2, 2),       # two of each kind per page, every Forensics section
    "deep": (2, 14, None),     # first and last of every signature
}
UNIT_TABS_QUICK = ("overview", "network", "timeline", "spread", "early", "agents")


def run_dataset(label, base, mode="sample", tabs=None, verbose=False, slow=1.0, scripted=True, budget=None, keyboard_only=False):
    quick = mode == "quick"
    br = Browser(width=1440, height=900)
    t0 = time.time()
    try:
        br.call("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
        br.call("Page.addScriptToEvaluateOnNewDocument", {"source": INIT_JS})
        try:
            br.call("Browser.setDownloadBehavior", {"behavior": "deny"})
        except Exception:
            pass
        r = Runner(br, base, label, quick=quick, verbose=verbose, slow=slow)
        r.pick_ids()
        if keyboard_only:
            try:
                r.keyboard_access_checks()
            except Exception as e:
                r.check("keyboard access checks ran", False, f"{type(e).__name__}: {e}")
            return {"dataset": label, "base": base, "mode": "keyboard", "pages": [], "checks": r.checks, "seconds": round(time.time() - t0, 1),
                    "console_lines_ignored_from_blocked_writes": r.ignored}
        pages = pages_for(r, tabs or (TABS + (["top", "inspector"] if quick else EXTRA)), sections=not quick)
        per_sig, per_kind, max_sigs = MODES[mode]
        for p in pages:
            if budget and time.time() - t0 > budget:
                r.rows.append({"page": p.name, "hash": p.hash, "found": {}, "exercised": {}, "passed": {}, "failed": [],
                               "skipped": [{"kind": "page", "sig": "budget", "note": f"time budget of {budget} s used up", "label": ""}], "load": []})
                continue
            row = r.run_page(p, per_sig, per_kind, max_sigs)
            f, e, ok = sum(row["found"].values()), sum(row["exercised"].values()), sum(row["passed"].values())
            sys.stdout.write(f"  {label}: {p.name:28} found {f:5}  exercised {e:3}  passed {ok:3}  failed {len(row['failed']):2}  skipped {len(row['skipped']):2}  ({row.get('seconds', 0)} s)\n")
            sys.stdout.flush()
        if scripted:
            for name, fn in (("history", r.history_checks), ("tester findings", r.tester_checks), ("behaviour changes", r.behaviour_checks), ("keyboard", r.keyboard_checks), ("keyboard access", r.keyboard_access_checks),
                             ("units", lambda: r.unit_checks([p for p in pages if p.scope == "left" and (not quick or p.name in UNIT_TABS_QUICK)]))):
                try:
                    fn()
                except Exception as e:
                    r.check(f"{name} checks ran", False, f"{type(e).__name__}: {e}")
        return {"dataset": label, "base": base, "mode": mode, "pages": r.rows, "checks": r.checks, "seconds": round(time.time() - t0, 1),
                "console_lines_ignored_from_blocked_writes": r.ignored}
    finally:
        br.close()


# ---------------------------------------------------------------------- loads, the top bar and the order-only clock

RUN3_WORLD = os.path.join(ROOT, "reports", "harness", "incident-replica", "run-3", "worlds", "w-88cd", "trace.jsonl")
EPOCH_RX = re.compile(r"\b1[5-9]\d{8}(\d{3})?\b")      # a Unix time in a record's text, in seconds or milliseconds
# Under the order-only clock no pane may say UTC beside a time of the trace. In these Forensics sections the word
# stands beside a real time of this machine (when the input file was changed or loaded, when a report was made) or in
# advice on what to collect, and it stays.
UTC_IS_REAL = {"custody", "validation", "reference", "collect"}
WINDOWS = ((1280, 800), (390, 844))
STATE_SECTIONS_QUICK = ("credentials", "drops", "story", "board", "ew_main", "custody")

TOPBAR_JS = """(() => {
  const inside = (el, box) => { if (!el) return null; const r = el.getBoundingClientRect(); if (!r.width || !r.height) return 0;
    const w = Math.max(0, Math.min(r.right, box.right) - Math.max(r.left, box.left)), h = Math.max(0, Math.min(r.bottom, box.bottom) - Math.max(r.top, box.top));
    return Math.round(100 * w * h / (r.width * r.height)); };
  const rb = document.getElementById('ribbon').getBoundingClientRect();
  const box = { left: Math.max(rb.left, 0), right: Math.min(rb.right, innerWidth), top: Math.max(rb.top, 0), bottom: Math.min(rb.bottom, innerHeight) };
  const lb = document.getElementById('loadbtn').getBoundingClientRect();
  return { wider: document.documentElement.scrollWidth - innerWidth, load_right: Math.round(lb.right), width: innerWidth,
    keys: [...document.querySelectorAll('#ribbon .rb.rbkey')].map((k) => inside(k, box)),
    note: inside(document.querySelector('#ribbon .rbnote'), box), cover: inside(document.querySelector('#ribbon .rbcover'), box) };
})()"""
PANE_JS = """(() => {
  const strip = document.getElementById('clockstrip'), left = document.getElementById('left');
  const shown = !!strip && !strip.hidden && strip.getBoundingClientRect().height > 0;
  const t = left.innerText || '';
  return { strip: shown, words: shown && /order-only clock/i.test(strip.innerText) && /not a real time/i.test(strip.innerText),
    notes: !!left.querySelector('.datanote'), utc: [...t.matchAll(/[^\\n]{0,60}\\bUTC\\b[^\\n]{0,30}/g)].map((m) => m[0].trim()).slice(0, 3) };
})()"""


def undated_copy(src, dst):
    """Write the JSONL trace at src to dst with nothing in it to date a record by: no time field, and every Unix time
    in a record's text set to 0. Returns the number of records. Read with --order-clock, such a trace gets the
    order-only clock."""
    n = 0
    with open(src, encoding="utf-8") as f, open(dst, "w", encoding="utf-8") as out:
        for line in f:
            if not line.strip():
                continue
            r = json.loads(line)
            for k in ("time", "timestamp", "ts", "created_at", "date"):
                r.pop(k, None)
            if isinstance(r.get("text"), str):
                r["text"] = EPOCH_RX.sub("0", r["text"])
            out.write(json.dumps(r) + "\n")
            n += 1
    return n


def state_checks(quick=False, verbose=False):
    """Three things the first round of fixes left open, on a server of its own that this function starts and stops
    (so the uploads below are real ones and reach no other server):

      another dataset   two different files of the same name are loaded one after the other through the app's own
                        Load panel: the Forensics filters typed for the first are gone for the second (the app told
                        "another dataset" by the file name, and every world of a staged run is called trace.jsonl),
                        while a refresh of the same load keeps them
      one load's state  the Events filter, the open conversation and the Inspector are kept while the same load is
                        refreshed (a live trace that grows), where the Inspector then offers to read its item again;
                        another dataset resets them, and with them the Network window and focus, the Early flag
                        replay position, the What-if rule, the selected record and the text in the search box
      the top bar       at 1280x800 and 390x844 the page is never wider than the window, Load data is inside it and
                        the first counted item is whole, with no mark (the demo swarm, where at 390 px both counted
                        items must be whole), with the pack coverage mark (run-3 world w-88cd read with
                        code_traces.json, when the repository holds it) and with both marks (the same trace, undated)
      order-only clock  on an undated trace read with the order-only clock every tab and Forensics section says so
                        above its pane and no pane says UTC beside a time of the trace; the top bar keeps its
                        order-clock item at 1000 px and at 390 px; a record's hover card says its time is a file
                        position; the Events CSV does not head its column time_utc; a trace with times shows none
                        of this
    """
    import shutil
    import tempfile
    t0 = time.time()
    checks = []

    def check(name, ok, note=""):
        checks.append({"name": name, "ok": bool(ok), "note": str(note)[:400]})
        if verbose or not ok:
            sys.stdout.write(f"    {'pass' if ok else 'FAIL'} [loads and layout] {name}: {str(note)[:200]}\n")
            sys.stdout.flush()

    tmp = tempfile.mkdtemp(prefix="st-interact-")
    demo = os.path.join(PKG, "samples", "demo_swarm", "demo_swarm.jsonl")
    for d in ("a", "b", "u", "home"):
        os.makedirs(os.path.join(tmp, d))
    first, second, undated = os.path.join(tmp, "a", "trace.jsonl"), os.path.join(tmp, "b", "trace.jsonl"), os.path.join(tmp, "u", "trace.jsonl")
    with open(demo, encoding="utf-8") as f:
        lines = f.readlines()
    with open(first, "w", encoding="utf-8") as f:
        f.writelines(lines[:len(lines) // 2])                # two different files, one name
    shutil.copyfile(demo, second)
    world = os.path.isfile(RUN3_WORLD)
    undated_copy(RUN3_WORLD if world else demo, undated)
    env = dict(os.environ, SWARM_TRACER_HOME=os.path.join(tmp, "home"), SWARM_TRACER_NO_CACHE="1", SWARM_TRACER_ORDER_CLOCK="1", TMPDIR=tmp)
    srv = Server(free_port(), log_dir=tmp, env=env)
    br = None
    try:
        if not srv.wait(120):
            check("the server for the load checks started", False, srv.output(300))
            return {"dataset": "loads, top bar, order-only clock", "base": srv.base, "mode": "state", "pages": [], "checks": checks, "seconds": round(time.time() - t0, 1)}
        br = Browser(width=1440, height=900)
        br.call("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 900, "deviceScaleFactor": 1, "mobile": False})
        try:
            br.call("Browser.setDownloadBehavior", {"behavior": "deny"})
        except Exception:
            pass
        br.navigate(srv.base + "/")
        br.wait_until("typeof S !== 'undefined' && !!document.getElementById('analyze') && !!document.querySelector('#pack option')", timeout=60)
        js = br.eval

        def settle():
            br.settle(quiet=0.4, timeout=60, busy_expr=BUSY_JS)

        def load(path, pack="auto"):
            """Through the app's own Load panel: choose the file, press Analyze, wait for the new summary."""
            before = js("S.summary ? [S.summary.load_id == null ? null : S.summary.load_id, S.summary.name, S.summary.records] : null")
            js(f"document.getElementById('loadpanel').hidden = false; document.getElementById('pack').value = {json.dumps(pack)}; null")
            root = br.call("DOM.getDocument", {"depth": 0})["root"]["nodeId"]
            node = br.call("DOM.querySelector", {"nodeId": root, "selector": "#file"})["nodeId"]
            br.call("DOM.setFileInputFiles", {"files": [path], "nodeId": node})
            js("document.getElementById('analyze').click(); null")
            br.pump(0.3)
            # the Analyze button is disabled while the upload runs; the summary is the new one once it is enabled again
            ok = br.wait_until("!document.getElementById('analyze').disabled && !!S.summary && document.getElementById('loadpanel').hidden", timeout=180)
            settle()
            return ok, before

        def go(hash_):
            js(f"location.hash = {json.dumps(hash_)}; null")
            br.pump(0.2)
            settle()

        def size(w, h):
            br.call("Emulation.setDeviceMetricsOverride", {"width": w, "height": h, "deviceScaleFactor": 1, "mobile": False})
            br.pump(0.5)

        def topbar(label, want_note, want_cover, narrow_whole=False):
            for w, h in WINDOWS:
                size(w, h)
                m = js(TOPBAR_JS)
                ok = (m["wider"] <= 0 and m["load_right"] <= m["width"] and bool(m["keys"]) and m["keys"][0] == 100
                      and (not want_note or m["note"] == 100) and (not want_cover or m["cover"] == 100)
                      # below 760 px the bar wraps, so no counted item may be cut there (the second was, at 40 %)
                      and (not narrow_whole or w >= 760 or all(k == 100 for k in m["keys"])))
                check(f"top bar at {w}x{h}, {label}: the page is no wider than the window and nothing asked for is cut", ok,
                      f"page wider by {m['wider']} px; Load data ends at {m['load_right']} of {m['width']}; counted key items inside the bar {m['keys']} %; "
                      f"note {m['note']} %, coverage mark {m['cover']} %")
            size(1440, 900)

        # ---- another dataset is told by the load, not by the file's name
        ok, _ = load(first)
        one = js("S.summary && { name: S.summary.name, records: S.summary.records, load: S.summary.load_id == null ? null : S.summary.load_id }") or {}
        go("tab=forensics&fx=credentials")
        has = br.wait_until("!!document.getElementById('crq') && !!document.getElementById('crn').textContent", timeout=30)
        if ok and has:
            js("document.getElementById('crq').focus(); null")
            br.call("Input.insertText", {"text": "zzz-no-such-token"})
            br.wait_until("/^0 of /.test(document.getElementById('crn').textContent)", timeout=5)
            typed = js("({ q: document.getElementById('crq').value, n: document.getElementById('crn').textContent })")
            js("setSummary(Object.assign({}, S.summary)); null")            # the same load again, as when a live trace grows
            settle()
            br.wait_until("!!document.getElementById('crq')", timeout=10)
            same = js("({ q: document.getElementById('crq').value, n: document.getElementById('crn').textContent })")
            ok2, _ = load(second)
            br.wait_until("!!document.getElementById('crq') && !!document.getElementById('crn').textContent", timeout=30)
            two = js("({ name: S.summary.name, records: S.summary.records, load: S.summary.load_id == null ? null : S.summary.load_id, q: document.getElementById('crq').value, n: document.getElementById('crn').textContent, hash: location.hash })")
            check("another dataset of the same file name: the Credential-lifecycle filter starts empty",
                  ok2 and typed["n"].startswith("0 of") and one.get("name") == two["name"] == "trace.jsonl" and one.get("records") != two["records"]
                  and one.get("load") != two["load"] and two["q"] == "" and not two["n"].startswith("0 of"),
                  f"first {one.get('name')} ({one.get('records')} records, load {one.get('load')}): typed {typed['q']!r} ({typed['n']}); "
                  f"second {two['name']} ({two['records']} records, load {two['load']}): filter {two['q']!r} ({two['n']})")
            check("the same load refreshed (a live trace that grows): the filter is kept", same["q"] == "zzz-no-such-token", f"filter after the refresh {same['q']!r} ({same['n']})")
            go("tab=forensics&fx=drops")
            if br.wait_until("!!document.querySelector('.fxst[data-st=\"never\"]')", timeout=15):
                js("document.querySelector('.fxst[data-st=\"never\"]').click(); null")
                br.pump(0.3)
                picked = js("(document.querySelector('.fxst.on') || { dataset: {} }).dataset.st")
                ok3, _ = load(first)
                br.wait_until("!!document.querySelector('.fxst.on')", timeout=30)
                after = js("(document.querySelector('.fxst.on') || { dataset: {} }).dataset.st")
                check("another dataset of the same file name: the Dead-drop status filter starts at all", ok3 and picked == "never" and after == "",
                      f"picked {picked!r}; after the second file of the same name {after!r}")
            else:
                sys.stdout.write("    note [loads and layout] no dead drop in the demo swarm: the Dead-drop status filter was not checked\n")
        else:
            check("another dataset of the same file name: the Credential-lifecycle filter starts empty", False,
                  f"not checked as meant: first load ok {ok}, credential filter there {has}")
        # ---- what belongs to one load: kept while that load is refreshed, gone when another dataset is loaded
        okf, _ = load(first)
        pair = js("((S.summary.flow || {}).top_pairs || [])[0] || null")
        rid = js("(S.summary.flow.first_named_delivery || {}).read_id || ''") if okf else ""
        if okf and pair and rid:
            js(f"goEvents({{ q: 'fetch' }}); selectEvent({json.dumps(rid)}); null")
            settle()
            br.wait_until(f"document.getElementById('traceid').textContent.includes({json.dumps(rid)}) && !/Loading/.test(document.getElementById('trace').innerText)", timeout=20)
            js(f"S.conv = {{ a: {json.dumps(pair['from'])}, b: {json.dumps(pair['to'])} }}; null")
            state_js = ("({ q: S.ev.q, fq: (document.getElementById('fq') || {}).value, conv: S.conv ? S.conv.a + '|' + S.conv.b : null, selected: S.selected, "
                        "ins: document.getElementById('traceid').textContent, again: !!document.getElementById('insStale'), omni: document.getElementById('omni').value, "
                        "body: document.getElementById('trace').innerText.length })")
            before = js(state_js)
            js("setSummary(Object.assign({}, S.summary)); null")            # the same load again, as when a live trace grows
            settle()
            kept = js(state_js)
            check("the same load refreshed (a live trace that grows): the Events filter, the open conversation and the Inspector are kept",
                  kept["q"] == "fetch" and kept["fq"] == "fetch" and kept["conv"] == f"{pair['from']}|{pair['to']}" and kept["selected"] == rid
                  and rid in kept["ins"] and kept["body"] == before["body"] and kept["again"] and not before["again"],
                  f"filter {kept['q']!r} (box {kept['fq']!r}); conversation {kept['conv']!r}; selected {kept['selected']!r}; Inspector {kept['ins'][:60]!r}, "
                  f"its text {before['body']} then {kept['body']} characters; offers to read again {kept['again']}")
            # choices that name a time, a record or a rule of this dataset, in the views that keep them between visits
            go("tab=network")
            if br.wait_until("!!document.getElementById('nwF')", timeout=30):
                js("(() => { for (const [id, v] of [['nwT', 700], ['nwF', 600]]) { const el = document.getElementById(id); el.value = v; el.dispatchEvent(new Event('input', { bubbles: true })); } })(); null")
                br.pump(0.3)
            go("tab=early")
            if br.wait_until("!!document.getElementById('efSlider')", timeout=30):
                js("(() => { const el = document.getElementById('efSlider'); el.value = 1; el.dispatchEvent(new Event('input', { bubbles: true })); })(); null")
                br.pump(0.2)
            go("tab=forensics&fx=whatif")
            if br.wait_until("!!document.querySelector('#left [data-rule=\"accepted\"]')", timeout=30):
                js("document.querySelector('#left [data-rule=\"accepted\"]').click(); null")
                br.wait_until("!!document.querySelector('#left [data-rule=\"accepted\"].on')", timeout=15)
            js("document.getElementById('omni').value = 'R1'; null")
            views_js = ("({ nwF: (document.getElementById('nwF') || {}).value, nwT: (document.getElementById('nwT') || {}).value, "
                        "ef: (() => { const el = document.getElementById('efSlider'); return el ? [el.value, el.max] : null; })(), "
                        "rule: (document.querySelector('#left [data-rule].on') || { dataset: {} }).dataset.rule || null })")
            set_ = {}
            for tab in ("network", "early", "forensics&fx=whatif"):
                go("tab=" + tab)
                br.wait_until("!!document.getElementById('nwF') || !!document.getElementById('efSlider') || !!document.querySelector('#left [data-rule].on')", timeout=30)
                set_.update({k: v for k, v in js(views_js).items() if v is not None})
            ok2, _ = load(second)
            after = js(state_js)
            got = {}
            for tab in ("network", "early", "forensics&fx=whatif"):
                go("tab=" + tab)
                br.wait_until("!!document.getElementById('nwF') || !!document.getElementById('efSlider') || !!document.querySelector('#left [data-rule].on')", timeout=30)
                got.update({k: v for k, v in js(views_js).items() if v is not None})
            was_set = set_.get("nwF") == "600" and (set_.get("ef") or [""])[0] == "1" and set_.get("rule") == "accepted"
            check("another dataset: the Events filter, the conversation, the selected record, the Inspector and the search box start empty",
                  ok2 and after["q"] == "" and after["conv"] is None and after["selected"] is None and rid not in after["ins"] and after["omni"] == "" and not after["again"],
                  f"filter {after['q']!r}; conversation {after['conv']!r}; selected {after['selected']!r}; Inspector {after['ins'][:50]!r}; search box {after['omni']!r}")
            check("another dataset: the Network window, the Early flag replay and the What-if rule start as on a fresh load",
                  ok2 and was_set and got.get("nwF") == "0" and got.get("nwT") == "1000" and got.get("ef") and got["ef"][0] == got["ef"][1] and got.get("rule") == "estimate",
                  f"set on the first: window from {set_.get('nwF')} to {set_.get('nwT')}, replay at {set_.get('ef')}, rule {set_.get('rule')!r}; "
                  f"on the second: window from {got.get('nwF')} to {got.get('nwT')}, replay at {got.get('ef')}, rule {got.get('rule')!r}")
        else:
            check("the same load refreshed (a live trace that grows): the Events filter, the open conversation and the Inspector are kept", False,
                  f"not checked as meant: first load ok {okf}, a pair with messages {bool(pair)}, a first message {rid!r}")
        # ---- a trace with times: none of the order-clock marks, though the server allows the clock
        load(second)
        go("tab=overview")
        if not js("(S.summary.warnings || []).length || (S.summary.coverage || {}).level === 'poor'"):
            topbar("the demo swarm (no mark)", False, False, narrow_whole=True)
        else:
            check("top bar: the demo swarm is drawn with no mark", False, "the demo swarm has a reading note or the coverage mark: the bar without a mark was not checked")
        go("tab=early")
        dated = js(f"Object.assign({PANE_JS}, {{ clock: !!S.summary.order_clock, strip2: !!(document.getElementById('clockstrip2') || {{ hidden: true }}).hidden === false }})")
        check("a trace with times: no order-clock line above the panes, and the Early flag still says its times are UTC",
              not dated["clock"] and not dated["strip"] and not dated["strip2"] and any("Times are UTC" in u for u in dated["utc"]),
              f"order clock {dated['clock']}; strip shown {dated['strip']}; Inspector strip shown {dated['strip2']}; UTC sentences {dated['utc'][:1]}")
        # ---- the top bar with the pack coverage mark (a staged world of run 3), then with both marks
        if world:
            okw, _ = load(RUN3_WORLD, "code_traces.json")
            level = js("(S.summary.coverage || {}).level || ''")
            go("tab=overview")
            if okw and level == "poor":
                topbar("run-3 world w-88cd with code_traces.json (coverage mark)", False, True)
            else:
                check("top bar: run-3 world w-88cd read with code_traces.json shows the pack coverage mark", False, f"loaded {okw}; coverage level {level!r}")
        else:
            sys.stdout.write("    note [loads and layout] reports/harness/incident-replica/run-3 is not in this copy: the top bar was checked on the demo swarm only\n")
        oku, _ = load(undated, "code_traces.json" if world else "auto")
        clock = js("!!S.summary.order_clock")
        if not js("(S.summary.coverage || {}).level === 'poor'"):       # the demo swarm has no poor coverage: draw the mark as tester_checks does
            js("S.summary = Object.assign({}, S.summary, { coverage: Object.assign({}, S.summary.coverage, { level: 'poor', note: 'A note for the interaction test.' }) }); drawRibbon(S.summary); null")
        go("tab=overview")
        check("an undated trace on a server started with the order-only clock is read with it", oku and clock, f"loaded {oku}; summary.order_clock {clock}")
        topbar("an undated trace with the order-only clock (the note and the coverage mark)", True, True)
        # ---- the order-only clock is said in every pane, and no pane says UTC beside a time of the trace
        bad, seen = [], 0
        for tab in TABS:
            go(f"tab={tab}")
            panes = [(tab, None)]
            if tab == "forensics":
                ids = js("[...new Set([...document.querySelectorAll('#left [data-fx]')].map((x) => x.dataset.fx))]") or []
                panes += [(f"forensics:{i}", i) for i in ids if not quick or i in STATE_SECTIONS_QUICK]
            for name, fx in panes:
                if fx:
                    js(f"document.querySelector('#left [data-fx=\"{fx}\"]').click(); null")
                    br.pump(0.2)
                    settle()
                r = js(PANE_JS)
                seen += 1
                said = (r["strip"] and r["words"]) if tab not in ("overview", "timeline") else (r["notes"] and not r["strip"])
                if not said:
                    bad.append(f"{name}: the order-only clock is not said above the pane")
                if r["utc"] and fx not in UTC_IS_REAL:
                    bad.append(f"{name}: says UTC ({r['utc'][0][:80]!r})")
        check("order-only clock: every tab and Forensics section says so, and none says UTC beside a time of the trace", seen >= len(TABS) and not bad,
              f"{seen} panes looked at" + ("; " + "; ".join(bad[:4]) if bad else ""))
        # the top bar's own order-clock item is kept where the other items that are no counts are dropped (below 1100 px)
        go("tab=events")
        for w, h in ((1000, 800), (390, 844)):
            size(w, h)
            m = js("(() => { const el = document.querySelector('#ribbon .rbclock'), rb = document.getElementById('ribbon').getBoundingClientRect(); if (!el) return null; "
                   "const r = el.getBoundingClientRect(); return { shown: r.width > 0 && r.height > 0, inside: r.left >= rb.left - 1 && r.right <= Math.min(rb.right, innerWidth) + 1 && r.bottom <= rb.bottom + 1, "
                   "text: el.innerText.replace(/\\s+/g, ' '), wider: document.documentElement.scrollWidth - innerWidth }; })()")
            check(f"order-only clock: the top bar says so at {w}x{h}", bool(m) and m["shown"] and m["inside"] and "order-only clock" in m["text"].lower() and m["wider"] <= 0,
                  f"the item: {m}")
        size(1440, 900)
        # a hover card stands outside both panes: the time on a record's card is followed by the Inspector's words
        rec = js("(document.querySelector('#left .ent.rec') || { dataset: {} }).dataset.id || ''")
        if rec:
            card = js(f"cached('/api/event?lite=1&id=' + encodeURIComponent({json.dumps(rec)})).then((t) => {{ const d = document.createElement('div'); d.innerHTML = recordCard(t); return d.innerText.replace(/\\s+/g, ' ').slice(0, 200); }})",
                      await_promise=True) or ""
            check("order-only clock: a record's hover card says its time is a file position", "(file position, not a time)" in card, f"card: {card[:120]!r}")
        # the Inspector's line, on an actor card
        go("tab=agents")
        actor = js("(document.querySelector('#left .ent.actor') || { dataset: {} }).dataset.actor || ''")
        if actor:
            js(f"inspectActor({json.dumps(actor)}); null")
            br.wait_until("/active /.test(document.getElementById('trace').innerText)", timeout=20)
            ins = js("({ strip: !!document.getElementById('clockstrip2') && !document.getElementById('clockstrip2').hidden, utc: /\\bUTC\\b/.test(document.getElementById('trace').innerText) })")
            check("order-only clock: the Inspector says so above an actor's card, and the card does not say UTC", ins["strip"] and not ins["utc"], f"line shown {ins['strip']}; UTC in the card {ins['utc']}")
        # the Events CSV: its time column is not headed as a UTC time
        go("tab=events")
        js("window.__csv = []; (() => { const cu = URL.createObjectURL; URL.createObjectURL = function (b) { try { b.text().then((t) => window.__csv.push(t)); } catch (e) { /* not a blob */ } return cu.call(URL, b); }; })(); null")
        if br.wait_until("!!document.getElementById('evCsv')", timeout=20):
            js("document.getElementById('evCsv').click(); null")
            got = br.wait_until("window.__csv.length > 0", timeout=60)
            head = (js("(window.__csv[0] || '').split('\\n').slice(0, 2)") or ["", ""]) if got else ["", ""]
            check("order-only clock: the Events CSV heads its time column as a position in the file and marks every line",
                  got and "position_in_file_not_a_time" in head[0] and "time_utc" not in head[0] and head[0].endswith(",time_source") and head[1].endswith(",order_clock"),
                  f"header {head[0][:120]!r}; first line ends {head[1][-40:]!r}")
        errs = [f"{k}: {t}"[:160] for k, t in br.events if k != "netfail"]
        check("the load, top-bar and order-clock checks raised no error in the page", not errs, " | ".join(errs[:2]))
    except Exception as e:
        check("the load, top-bar and order-clock checks ran", False, f"{type(e).__name__}: {e}")
    finally:
        if br:
            br.close()
        srv.stop()
        shutil.rmtree(tmp, ignore_errors=True)
    return {"dataset": "loads, top bar, order-only clock", "base": srv.base, "mode": "state", "pages": [], "checks": checks, "seconds": round(time.time() - t0, 1)}


def totals(ds):
    kinds = {}
    for row in ds["pages"]:
        for field in ("found", "exercised", "passed"):
            for k, n in row[field].items():
                kinds.setdefault(k, {"found": 0, "exercised": 0, "passed": 0, "failed": 0, "skipped": 0})[field] += n
        for f in row["failed"]:
            kinds.setdefault(f["kind"], {"found": 0, "exercised": 0, "passed": 0, "failed": 0, "skipped": 0})["failed"] += 1
        for f in row["skipped"]:
            kinds.setdefault(f["kind"], {"found": 0, "exercised": 0, "passed": 0, "failed": 0, "skipped": 0})["skipped"] += 1
    return kinds


def print_report(results, out=sys.stdout):
    """Tables per dataset; returns the number of failures."""
    fails = 0
    for ds in results:
        out.write(f"\n== {ds['dataset']} ({ds['base']}, {ds['mode']}, {ds['seconds']} s)\n")
        if not ds["pages"]:                      # state_checks: checks only, no page was walked element by element
            cf = [c for c in ds["checks"] if not c["ok"]]
            out.write(f"scripted checks: {len(ds['checks']) - len(cf)}/{len(ds['checks'])} pass\n")
            for c in cf:
                out.write(f"FAIL check: {c['name']}: {c['note']}\n")
            fails += len(cf)
            continue
        out.write(f"{'page':30} {'found':>6} {'exercised':>9} {'passed':>6} {'failed':>6} {'skipped':>7}  kinds exercised\n")
        tf = te = tp = tx = tsk = 0
        for row in ds["pages"]:
            f, e, ok, bad, sk = sum(row["found"].values()), sum(row["exercised"].values()), sum(row["passed"].values()), len(row["failed"]), len(row["skipped"])
            tf, te, tp, tx, tsk = tf + f, te + e, tp + ok, tx + bad, tsk + sk
            kinds = " ".join(f"{k}:{row['exercised'][k]}/{row['found'].get(k, 0)}" for k in KIND_ORDER if k in row["exercised"])
            out.write(f"{row['page']:30} {f:6} {e:9} {ok:6} {bad:6} {sk:7}  {kinds}\n")
        out.write(f"{'total':30} {tf:6} {te:9} {tp:6} {tx:6} {tsk:7}\n")
        out.write(f"\n{'kind':14} {'found':>6} {'exercised':>9} {'passed':>6} {'failed':>6} {'skipped':>7}\n")
        k = totals(ds)
        for name in [x for x in KIND_ORDER if x in k] + [x for x in k if x not in KIND_ORDER]:
            v = k[name]
            out.write(f"{name:14} {v['found']:6} {v['exercised']:9} {v['passed']:6} {v['failed']:6} {v['skipped']:7}\n")
        cf = [c for c in ds["checks"] if not c["ok"]]
        out.write(f"\nscripted checks: {len(ds['checks']) - len(cf)}/{len(ds['checks'])} pass\n")
        for row in ds["pages"]:
            for f in row["failed"]:
                out.write(f"FAIL {row['page']} [{f['kind']}] {f['sig']} {f.get('label', '')!r}: {f['note']}\n")
        for c in cf:
            out.write(f"FAIL check: {c['name']}: {c['note']}\n")
        fails += tx + len(cf)
    out.write(f"\nINTERACT {'OK' if not fails else f'{fails} failures'}\n")
    return fails


def reachable(base):
    code, st, _ = http(base, "/api/state", timeout=8)
    return code == 200 and isinstance(st, dict) and bool(st.get("loaded"))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--quick", action="store_true", help="the demo swarm only: one element of each kind on each tab, the top bar and the Inspector (about 2 minutes)")
    ap.add_argument("--deep", action="store_true", help="the first and last element of every signature on every page (slow: tens of minutes)")
    ap.add_argument("--base", help="a running server that holds the demo swarm (default: start one on a free port)")
    ap.add_argument("--big", default=BIG_DEFAULT, help=f"a running server that holds the Swarm Traces release (default {BIG_DEFAULT}; skipped when it does not answer)")
    ap.add_argument("--only", choices=["demo", "big"], help="one dataset only")
    ap.add_argument("--tabs", nargs="*", help="pages to visit: tab names, forensics:<section>, top, inspector, 'live drawer', 'case file', glossary")
    ap.add_argument("--no-scripted", action="store_true", help="skip the history, keyboard and Count-by checks")
    ap.add_argument("--keyboard", action="store_true", help="only the keyboard-access pass (Tab, Enter, Space, Escape, focus outline), on the demo swarm")
    ap.add_argument("--json", default=os.path.join(ROOT, "reports", "integrity", "interact.json"),
                    help='where the result is written (default reports/integrity/interact.json, rewritten by every run); "" writes nothing')
    ap.add_argument("-v", "--verbose", action="store_true", help="one line per element exercised")
    a = ap.parse_args(argv)
    results, skipped, srv = [], [], None
    mode = "quick" if a.quick else "deep" if a.deep else "sample"
    try:
        if a.only != "big":
            base = a.base
            if not base:
                srv = Server(free_port(), os.path.join(PKG, "samples", "demo_swarm"))
                if not srv.wait(300):
                    sys.stdout.write("the demo server did not start: " + srv.output(400) + "\n")
                    return 1
                base = srv.base
            results.append(run_dataset("demo swarm", base, mode=mode, tabs=a.tabs, verbose=a.verbose, scripted=not a.no_scripted, keyboard_only=a.keyboard))
            if not (a.keyboard or a.no_scripted or a.tabs):
                # on a server of its own: these checks load files, which the run above keeps inside the page
                results.append(state_checks(quick=a.quick, verbose=a.verbose))
        if not a.keyboard and (a.only == "big" or (not a.quick and a.only != "demo")):
            if reachable(a.big):
                results.append(run_dataset("Swarm Traces release", a.big, mode=mode, tabs=a.tabs, verbose=a.verbose, slow=3.0, scripted=not a.no_scripted))
            else:
                skipped.append(f"Swarm Traces release: no loaded dataset answers at {a.big}; skipped")
                sys.stdout.write(skipped[-1] + "\n")
    finally:
        if srv:
            srv.stop()
    fails = print_report(results)
    if a.keyboard and a.json == ap.get_default("json"):
        a.json = None                    # a keyboard-only run does not replace the report of a whole run
    if a.json:
        os.makedirs(os.path.dirname(os.path.abspath(a.json)), exist_ok=True)     # a bare file name has no folder part
        with open(a.json, "w") as f:
            json.dump({"generated": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "failures": fails, "skipped_datasets": skipped,
                       "datasets": [dict(ds, kinds=totals(ds)) for ds in results]}, f, indent=1)
        sys.stdout.write(f"report: {os.path.relpath(a.json, ROOT)}\n")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
