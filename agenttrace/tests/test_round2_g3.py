"""The second fix round, server and app: what the eight checkers of the merged tree found in the server, the app's
pages, the order-clock sentences and the static export.

The app's behaviour in a browser is checked by tools/interact.py (state_checks: what one load keeps and another
resets, the top bar on a phone, the order-clock marks); here the pieces that run without a browser are run (under
node where it is installed), and for the rest the source is checked for the lines the fixes rest on."""
import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

from agenttrace import ai, casework, report, routeindex, server
from agenttrace.session import Session
from agenttrace.tests import test_tester_open as T
from agenttrace.tools import export_static as X
from agenttrace.tools import interact

PKG = os.path.dirname(os.path.abspath(server.__file__))
ROOT = os.path.dirname(PKG)
APP = os.path.join(PKG, "app")
DEMO = os.path.join(PKG, "samples", "demo_swarm")
NODE = shutil.which("node")


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


def between(text, start, end):
    a = text.index(start)
    return text[a:text.index(end, a)]


def node(script, d):
    p = os.path.join(d, "t.js")
    with open(p, "w", encoding="utf-8") as f:
        f.write(script)
    r = subprocess.run([NODE, p], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr[-2000:])
    return json.loads(r.stdout)


# ---------------------------------------------------------------------- the server

class RefusedUploadTests(T.Served):
    def fake(self, length, reader):
        h = server.Handler.__new__(server.Handler)

        class Conn:
            def gettimeout(self):
                return None

            def settimeout(self, v):
                pass

        h.headers, h.connection, h.rfile, h.close_connection, h.sent = {"Content-Length": str(length)}, Conn(), reader, False, []
        h.send_json = lambda obj, code=200: h.sent.append((code, obj))
        return h

    def test_an_upload_during_an_analysis_is_read_before_it_is_refused(self):
        """Answered before its body was read, the sender of a large file saw a broken connection and never the
        sentence (4 of 4 uploads of 50 MB in the checker's run). The body is read and dropped first, as the cap's
        refusal does, nothing of it is stored, and the connection is closed after the answer."""
        before = set(os.listdir(server.UPLOAD_DIR))
        self.assertTrue(server.STATE["lock"].acquire(blocking=False))
        try:
            body = io.BytesIO(b"x" * 70000)
            h = self.fake(70000, body)
            h.upload({"filename": "big.jsonl", "pack": "code_traces.json"})
            self.assertEqual(h.sent, [(409, {"error": "An analysis is already running."})])
            self.assertEqual((body.tell(), h.close_connection), (70000, True))
            h = self.fake("not a number", io.BytesIO(b"abc"))             # a length that is no number: nothing to read, same answer
            h.upload({"filename": "big.jsonl"})
            self.assertEqual((h.sent[0][0], h.rfile.tell(), h.close_connection), (409, 0, True))
            # over a real connection the sender gets the sentence
            code, out = self.post("/api/upload?filename=x.jsonl&pack=code_traces.json", b"y" * 300000)
            self.assertEqual((code, out["error"]), (409, "An analysis is already running."))
        finally:
            server.STATE["lock"].release()
        self.assertEqual(set(os.listdir(server.UPLOAD_DIR)), before)

    def test_the_upload_limit_is_the_variable_the_docs_name(self):
        doc = read(ROOT, "docs", "cli.md")
        self.assertNotIn("SWARM_TRACER_MAX_UPLOAD_MB", doc)
        self.assertIn("`SWARM_TRACER_MAX_UPLOAD`, in bytes, default 2 GB", doc)
        self.assertEqual(server.MAX_UPLOAD, 2 * 1024 ** 3)
        r = subprocess.run([sys.executable, "-c", "from agenttrace import server; print(server.MAX_UPLOAD)"], capture_output=True, text=True, timeout=120,
                           cwd=ROOT, env=dict(os.environ, SWARM_TRACER_MAX_UPLOAD="1048576", SWARM_TRACER_MAX_UPLOAD_MB="1"))
        self.assertEqual(r.stdout.strip(), "1048576", r.stderr[-500:])
        # what the cap on bodies arriving at once means for a slow sender, and the two stops, are said where the cap is
        self.assertIn("A slow sender holds its place for as long as it keeps sending", doc)
        self.assertIn("`kill -9` cannot be caught", doc)
        self.assertIn("/api/list?name=seen_then_used", read(ROOT, "docs", "forensics.md"))
        self.assertNotIn("/api/list?kind=", read(ROOT, "docs", "forensics.md"))


@unittest.skipUnless(os.name == "posix", "SIGTERM as a plain kill is a POSIX matter")
class SigtermTests(unittest.TestCase):
    def test_a_killed_server_removes_its_upload_folder(self):
        """`kill PID` ended the server without its clean-up: the swarmtracer-* folder stayed in the temp directory,
        with any staged file, until a later start found it a day old."""
        d = tempfile.mkdtemp()
        tmp = os.path.join(d, "tmp")
        os.makedirs(tmp)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        env = dict(os.environ, TMPDIR=tmp, SWARM_TRACER_HOME=os.path.join(d, "home"), SWARM_TRACER_NO_CACHE="1", PYTHONUNBUFFERED="1")
        p = subprocess.Popen([sys.executable, "-m", "agenttrace", "serve", "--port", str(port)], cwd=ROOT, env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        try:
            deadline, up = time.time() + 60, False
            while time.time() < deadline and not up:
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/packs", timeout=2) as r:
                        up = r.status == 200
                except OSError:
                    time.sleep(0.2)
            self.assertTrue(up, "the server did not start")
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/stage?batch=b1&filename=f.jsonl", data=b'{"id": "a"}\n', method="POST")
            with urllib.request.urlopen(req, timeout=20) as r:
                self.assertEqual(json.loads(r.read())["staged"], "f.jsonl")
            folders = [x for x in os.listdir(tmp) if x.startswith(server.UPLOAD_PREFIX)]
            self.assertEqual(len(folders), 1)
            self.assertTrue(os.path.isfile(os.path.join(tmp, folders[0], "batch-b1", "f.jsonl")))
            p.send_signal(signal.SIGTERM)
            self.assertEqual(p.wait(timeout=30), 128 + signal.SIGTERM)          # 143, as a shell reports it
            self.assertEqual([x for x in os.listdir(tmp) if x.startswith(server.UPLOAD_PREFIX)], [])
        finally:
            if p.poll() is None:
                p.kill()
                p.wait(timeout=10)
            p.stdout.close()
            shutil.rmtree(d, ignore_errors=True)

    def test_the_handler_is_left_out_where_it_cannot_be_set(self):
        got = []
        t = threading.Thread(target=lambda: got.append(server._exit_on_sigterm()))      # not the main thread: signal.signal refuses
        t.start()
        t.join()
        self.assertEqual(got, [False])


class BareCallTests(T.Served):
    """The route index says which refusals name what is missing. The statuses are as they were; the statement is
    held to the server here, on the bundled demo swarm."""
    def setUp(self):
        super().setUp()
        s = Session()
        s.load(DEMO, "code_traces.json", {}, "demo_swarm")
        server.STATE["session"] = s

    def get(self, path):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=60) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_what_a_call_without_its_parameter_is_told(self):
        for path in routeindex.BARE_SAYS:
            code, out = self.get(path)
            self.assertEqual(code, 400, (path, out))
            self.assertRegex(out["error"], r"\b(give|type|required|must be)\b", path)
        for path in routeindex.BARE_AS_NOT_FOUND:
            code, out = self.get(path)
            self.assertEqual(code, 404 if path == "/api/event" else 409, (path, out))
            self.assertRegex(out["error"], r"^(not found|no (actor|place|list) named |no record )$", path)
        code, out = self.get("/api/x/sensitivity_gap")
        self.assertEqual(code, 409)
        self.assertIn("choose one of", out["error"])
        # every GET route that refuses a bare call is in one of the three groups the statement names
        named = set(routeindex.BARE_SAYS) | set(routeindex.BARE_AS_NOT_FOUND) | {"/api/x/sensitivity_gap"}
        params = {p for (m, p), d in routeindex.ROUTES.items() if m == "GET" and d[1]}
        self.assertLessEqual(named, params)
        refused = set()
        for path in sorted(params - named):
            if path in ("/api/x/fx_export", "/api/x/case_export") or routeindex.ROUTES[("GET", path)][0] in ("Live mode and alert rules", "Compare two swarms", "Gaps and validation"):
                continue                                              # exports and routes that start or watch something: not called here
            code, _ = self.get(path)
            if code >= 400:
                refused.add(path)
        self.assertEqual(refused, set())
        note = routeindex.listing()["notes"]["parameters"]
        for path in named:
            self.assertIn(path, note)
        self.assertIn("not every refusal names the parameter", note)


# ---------------------------------------------------------------------- the case file goes by the file name

class CaseOfAnotherFileTests(T.Base):
    def load(self, rs):
        s = Session()
        s.load(self.trace(rs, "trace.jsonl"), "code_traces.json", {}, "trace.jsonl")
        return s

    def test_the_case_reply_lists_the_pins_the_loaded_dataset_does_not_hold(self):
        a = self.load(T.rows())
        actor = next(x for x in a.by_actor if not x.startswith("run:"))
        place = next(iter(a.ops_by_channel))
        items = [{"kind": "record", "key": "R3"}, {"kind": "actor", "key": actor}, {"kind": "place", "key": place},
                 {"kind": "conversation", "key": "x|y"}]
        out = casework.post_case({"session": a}, {}, json.dumps({"items": items, "notes": "about the first file"}).encode())
        self.assertEqual(out["missing"], [])
        self.assertIn("file name", out["kept_by"])
        # a second, different file of the same name: one record, another credential, no place
        b = self.load([{"id": "R0", "kind": "payload", "parent": None, "time": "2026-07-09 12:00", "text": "print('[CREDENTIAL 9]')"}])
        got = casework.get_case({"session": b}, {})
        self.assertEqual(casework.case_path(a), casework.case_path(b))                  # no storage change: still by the name
        self.assertEqual(got["case"]["notes"], "about the first file")
        self.assertEqual(got["missing"], [{"kind": "record", "key": "R3"}, {"kind": "actor", "key": actor}, {"kind": "place", "key": place}])
        # the same three are the ones the export marks
        marked = [(it["kind"], it["key"]) for it in casework.dossier(b)["items"] if it["facts"].get("missing")]
        self.assertEqual(marked, [(m["kind"], m["key"]) for m in got["missing"]])
        self.assertEqual(casework.get_case({"session": a}, {})["missing"], [])

    def test_the_drawer_marks_them_and_says_why(self):
        js = read(APP, "views", "casework.js")
        self.assertIn("noteMissing(r)", between(js, "async function ensure()", "function mirror()"))
        self.assertIn("noteMissing(r)", between(js, "function save(now)", "function count()"))
        self.assertIn("${missingNote(c)}", js)
        note = between(js, "function missingNote(c)", "function itemRow(it)")
        self.assertIn("not in the dataset now loaded", note)
        self.assertIn("kept under the file name", note)
        self.assertRegex(note, r"\$\{fmt\(n\)\} of \$\{plural\(c\.items\.length")                     # "X of Y"
        self.assertIn("not in the loaded dataset", between(js, "function itemRow(it)", "async function exportCase"))
        self.assertIn("another file of the same name", routeindex.ROUTES[("GET", "/api/x/case")][2])
        self.assertEqual(set(routeindex.FIELDS[("GET", "/api/x/case")]), {"missing", "kept_by"})


# ---------------------------------------------------------------------- the order-only clock, in sentences

class ClockSentenceTests(T.OrderClockExportTests):
    def test_exports_say_the_times_are_not_real(self):          # the parent's own tests are not run a second time here
        pass

    test_a_record_under_the_order_clock_says_so = test_a_dated_trace_is_not_marked = test_exports_say_the_times_are_not_real

    def test_the_report_and_the_brief_do_not_say_the_records_have_a_time(self):
        s = self.session(dated=False)
        self.assertTrue(s.order_clock)
        self.assertEqual(s.summary()["time_test"]["source"], {"time_field": 4})          # the reported key itself is left as it is
        html_ = report.render(s.res, s.pack.name, "t", None, s.rec, "NOTE")
        self.assertIn("4 of 4 records were placed by their position in the file; none carries a time. ", html_)
        self.assertNotIn("records have a time", html_)
        self.assertIn("(positions in the file, not times)", html_)
        brief = ai.brief(s)
        self.assertIn("TIME: 4 of 4 records were placed by their position in the file; none carries a time.", brief)
        self.assertNotIn("records timed", brief)
        self.assertNotIn("'time_field'", brief.split("TIME BLOCKS:")[0])

    def test_a_trace_with_times_reads_as_before(self):
        s = self.session(dated=True)
        html_ = report.render(s.res, s.pack.name, "t", None, s.rec)
        self.assertIn("4 of 4 records have a time (time field 4). ", html_)
        self.assertNotIn("placed by their position", html_)
        brief = ai.brief(s)
        self.assertIn("TIME: 4 records timed; span ", brief)
        self.assertIn("sources {'time_field': 4}.", brief)

    def test_the_overview_sentence(self):
        js = read(APP, "views", "overview.js")
        self.assertIn("${orderClock() ? `${fmt(s.timed)} of ${fmt(s.records)} records were placed by their position in the file; none carries a time. ` : "
                      "`${fmt(s.timed)} of ${fmt(s.records)} records have a time (", js)


@unittest.skipUnless(NODE, "node is not installed")
class ClockInThePageTests(unittest.TestCase):
    """core.js's own code, run outside a browser with the few helpers it calls replaced by plain ones."""
    STUBS = """
const S = { summary: { order_clock: process.argv[2] === "clock" } };
const esc = (s) => String(s ?? ""), short = (s) => String(s), fmt = (n) => String(n), human = (s) => String(s), pct = (x) => Math.round(100 * x) + "%";
const spark = () => "", stackbar = () => "", meter = () => "", intentColor = () => "", when = (t) => "W" + t, toTime = (s) => s;
const C = {}, FAMILY = {}, HARM = "", placeLabel = (s) => s, placeType = (s) => s, ent = { actor: (a) => a, intent: (i) => i };
"""

    def run_cards(self, mode):
        core = read(APP, "core.js")
        code = (self.STUBS + between(core, "const orderClock = () =>", "// One line above every tab's pane")
                + between(core, "function actorCard(p) {", 'document.addEventListener("mouseover"') + """
const rec = recordCard({ id: "R1", kind: "payload", time: "2000-01-01 00:05", actor: "a", intent: "i", explain: { harm_share_after: 0.5 }, messages_in: [], messages_out: [], channel_ops: [], same_program_total: 0 });
const act = actorCard({ actor: "a", kind: "token", intents: [], hourly: [], first: "F", last: "L", actions: 5, timed_actions: 5, harmful: 1, places_total: 1, sent: 0, received: 0, partners: 0, signals: [{ name: "sign", time: "2000-01-01 00:07", family: "single" }] });
const phases = phasesShown([{ key: "first", name: "First timed action", time: "t0" }, { key: "surge", name: "Main surge begins", time: "t0", why: "the next 6 hours hold 360 actions, 360.0x the 6 before" },
  { key: "peak", name: "Busiest hour", time: "t0", why: "60 timed actions" }, { key: "last", name: "Last timed action", time: "t9" }]);
console.log(JSON.stringify({ rec, act, phases, utc: utcWord() }));
""")
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "cards.js")
            with open(p, "w", encoding="utf-8") as f:
                f.write(code)
            r = subprocess.run([NODE, p, mode], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr[-1500:])
            return json.loads(r.stdout)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_hover_cards_and_phases_under_the_order_clock(self):
        got = self.run_cards("clock")
        self.assertIn("payload · 2000-01-01 00:05 (file position, not a time)</span>", got["rec"])
        self.assertIn("of the harmful actions stand after it in the file", got["rec"])
        self.assertNotIn("dated", got["rec"])
        self.assertIn("first and last (file position, not a time)", got["act"])
        self.assertIn("5 placed by file position)", got["act"])
        self.assertIn("2000-01-01 00:07 (file position, not a time)</span>", got["act"])
        self.assertNotIn("dated", got["act"])
        # the surge and the busiest hour are made by the clock (60 records an "hour"): only the two ends are drawn
        self.assertEqual([(p["key"], p["name"], p["why"]) for p in got["phases"]],
                         [("first", "First record in the file", "a position in the file, not a time"), ("last", "Last record in the file", "a position in the file, not a time")])

    def test_hover_cards_and_phases_of_a_trace_with_times_are_as_they_were(self):
        got = self.run_cards("dated")
        self.assertIn("payload · 2000-01-01 00:05</span>", got["rec"])
        self.assertIn("of the dated harm came after it", got["rec"])
        self.assertIn("5 dated)", got["act"])
        self.assertIn('<span class="muted">2000-01-01 00:07</span>', got["act"])
        self.assertNotIn("file position", got["rec"] + got["act"])
        self.assertEqual([p["key"] for p in got["phases"]], ["first", "surge", "peak", "last"])
        self.assertEqual(got["phases"][1]["name"], "Main surge begins")

    def test_the_views_draw_the_phases_through_it(self):
        for name, n in (("early.js", 1), ("events.js", 1), ("overview.js", 1), ("timeline.js", 3)):
            js = read(APP, "views", name)
            self.assertEqual(js.count("phasesShown("), n, name)
            self.assertNotRegex(js, r"\(\s*(s|S\.summary\?|D\.sim)\.phases \|\| \[\]\)", name)

    def test_the_guide_and_the_top_bar(self):
        guide = read(APP, "views", "guide.js")
        self.assertIn('s.order_clock ? "none of them dated (the times shown are positions in the file: order-only clock)"', guide)
        core = read(APP, "core.js")
        self.assertIn('${i === 0 && s.order_clock ? " rbclock" : ""}', between(core, "function drawRibbon(", "// the note in the top bar"))
        units = read(APP, "views", "units.css")
        self.assertIn("@media (max-width:1100px){.ribbon>span.rb:not(.rbkey):not(.rbclock){display:none}.ribbon>span.rb.rbkey,.ribbon>span.rb.rbclock{display:flex}}", units)


# ---------------------------------------------------------------------- one load's state

@unittest.skipUnless(NODE, "node is not installed")
class SetSummaryTests(unittest.TestCase):
    """setSummary itself, run under node: a refresh of the same load keeps the Events filter, the open conversation
    and the Inspector; another dataset resets them, with the selected record and the search box."""
    HARNESS = """
const els = {};
const mk = (id) => ({ id, innerHTML: "", textContent: "", value: "", hidden: false, seen: [], dispatchEvent(e) { this.seen.push(e.type); },
  insertAdjacentHTML(pos, html) { this.innerHTML += html; if (html.includes('id="insStale"')) els.insStale = mk("insStale"); }, addEventListener() {} });
const $ = (id) => (id === "insStale" ? els.insStale || null : els[id] || (els[id] = mk(id)));
const fired = [];
globalThis.document = { dispatchEvent(e) { fired.push(e.type); } };
globalThis.location = { hash: "#tab=events&rec=R1" };
globalThis.history = { replaceState(a, b, h) { location.hash = h; } };
const S = { summary: null, tab: "events", selected: null, cache: new Map(), scroll: {}, ev: { q: "", kind: "", intent: "", tag: "", actor: "", hour: "", channels: false, offset: 0 } };
const INS = { stack: [] };
const esc = (s) => String(s ?? ""), fmt = (n) => String(n);
const loadUnits = () => new Promise(() => {}), drawRibbon = () => {}, tabCounts = () => {}, render = () => {};
const selectEvent = () => {}, inspectActor = () => {}, inspectPlace = () => {};
SET_SUMMARY
const set = () => { S.ev.q = "cred"; S.ev.offset = 100; S.conv = { a: "x", b: "y" }; S.selected = "R1"; INS.stack = [{ kind: "record", key: "R1" }]; INS.seq = 7;
  $("trace").innerHTML = "BODY"; $("traceid").textContent = "record R1"; $("traceid").innerHTML = "record R1"; $("omni").value = "R1"; S.scroll = { events: 40 }; };
const look = () => ({ q: S.ev.q, offset: S.ev.offset, conv: S.conv, selected: S.selected, stack: INS.stack.length, seq: INS.seq, body: $("trace").innerHTML, head: $("traceid").innerHTML,
  again: !!els.insStale, omni: $("omni").value, omniEvents: $("omni").seen.slice(), fired: fired.slice(), hash: location.hash, scroll: S.scroll, cache: S.cache.size });
const out = {};
setSummary({ name: "trace.jsonl", load_id: 1, records: 300 });
out.first = look();
set(); S.cache.set("k", 1);
setSummary({ name: "trace.jsonl", load_id: 1, records: 600 });
out.grown = look();
setSummary({ name: "trace.jsonl", load_id: 1, records: 900 });
out.grownTwice = ($("traceid").innerHTML.match(/insStale/g) || []).length;
setSummary({ name: "trace.jsonl", load_id: 2, records: 956 });
out.other = look();
set();
setSummary({ name: "other.jsonl", records: 956 });
out.renamed = look();
console.log(JSON.stringify(out));
"""

    def test_a_refresh_of_the_same_load_keeps_what_another_dataset_resets(self):
        core = read(APP, "core.js")
        fn = between(core, "function setSummary(s) {", "// one search box for records")
        d = tempfile.mkdtemp()
        try:
            got = node(self.HARNESS.replace("SET_SUMMARY", fn), d)
        finally:
            shutil.rmtree(d, ignore_errors=True)
        self.assertEqual(got["first"]["fired"], [])                                    # the first load of a page resets nothing
        g = got["grown"]
        self.assertEqual((g["q"], g["offset"], g["conv"], g["selected"], g["stack"], g["seq"], g["body"], g["omni"]),
                         ("cred", 100, {"a": "x", "b": "y"}, "R1", 1, 7, "BODY", "R1"))
        self.assertEqual((g["fired"], g["hash"], g["scroll"], g["cache"]), ([], "#tab=events&rec=R1", {"events": 40}, 0))
        self.assertTrue(g["again"])                                                    # the Inspector offers to read its item again
        self.assertIn("trace grew: read again", g["head"])
        self.assertEqual(got["grownTwice"], 1)                                         # and offers it once
        o = got["other"]
        self.assertEqual((o["q"], o["offset"], o["conv"], o["selected"], o["stack"], o["seq"], o["omni"]), ("", 0, None, None, 0, 8, ""))
        self.assertIn("Hover any record id", o["body"])
        self.assertEqual((o["fired"], o["omniEvents"], o["hash"], o["scroll"]), (["datasetchange"], ["input"], "#tab=events", {}))
        r = got["renamed"]                                                             # a summary without a load number is told by its name
        self.assertEqual((r["q"], r["selected"], r["stack"], r["fired"]), ("", None, 0, ["datasetchange", "datasetchange"]))


class ViewResetTests(unittest.TestCase):
    """Views that keep a choice between visits drop it when another dataset is loaded (the behaviour is checked in a
    browser by interact.state_checks; here: that each has its listener and what it resets)."""
    def listener(self, name, state):
        js = read(APP, "views", name)
        at = js.index(state)
        a = js.find('document.addEventListener("datasetchange", () =>', at)
        self.assertTrue(0 <= a - at < 1500, name)                     # right after the state it resets
        line = js[a:js.index("\n", a)]
        return line if "});" in line or line.rstrip().endswith("));") else js[a:js.index("\n});", a) + 4]

    def test_each_view_resets_what_names_something_in_the_dataset(self):
        net = self.listener("network.js", "const NW = {")
        self.assertIn('Object.assign(NW, { mode: "named", T: null, F: null, playing: false, focus: null, hops: 1 });', net)
        self.assertIn("ST, { i: null, playing: false, timer: null, data: null }", self.listener("early.js", "const ST = { i: null"))
        self.assertIn("Object.assign(EV, { id: null, sel: null, all: false })", self.listener("fx_behavior.js", "const EV = {"))
        self.assertIn('AN.only = "";', self.listener("fx_behavior.js", "const AN = {"))
        self.assertIn('WI.rule = "estimate";', self.listener("fx_whatif.js", "const WI = {"))
        self.assertIn("ST.pair = null;", self.listener("fx_coord.js", "const ST = { pair: null };"))
        self.assertIn("ST.item = null; ST.pair = null;", self.listener("fx_spreadmap.js", "const ST = { kinds:"))
        self.assertIn('G.forKey = "";', self.listener("guide.js", "const G = {"))

    def test_the_interaction_test_checks_both(self):
        src = read(PKG, "tools", "interact.py")
        body = between(src, "def state_checks(", "def totals(")
        for name in ("the same load refreshed (a live trace that grows): the Events filter, the open conversation and the Inspector are kept",
                     "another dataset: the Events filter, the conversation, the selected record, the Inspector and the search box start empty",
                     "another dataset: the Network window, the Early flag replay and the What-if rule start as on a fresh load",
                     'topbar("the demo swarm (no mark)", False, False, narrow_whole=True)',
                     "order-only clock: the top bar says so at {w}x{h}",
                     "order-only clock: a record's hover card says its time is a file position"):
            self.assertIn(name, body)
        self.assertNotIn("pack_save", body)
        self.assertEqual(interact.WINDOWS, ((1280, 800), (390, 844)))

    def test_the_guide_and_the_integrity_page_say_what_is_reset_and_checked(self):
        guide = read(ROOT, "docs", "user-guide.md")
        self.assertIn("**What another dataset resets.**", guide)
        self.assertIn("A live trace that grows is the same dataset", guide)
        self.assertIn("kept under the file's name and not under the load", guide)
        self.assertNotIn("keeps its filters.", guide)
        page = read(ROOT, "docs", "integrity.md")
        self.assertIn("`state_checks` in the code", page)
        self.assertIn('pass `--json ""` to write nothing', page)
        self.assertIn("reports/integrity/interact.json", page)


class TopBarTests(unittest.TestCase):
    def test_the_bar_wraps_on_a_phone_with_or_without_a_mark(self):
        css = read(APP, "app.css")
        self.assertIn("@media (max-width:760px){.ribbon{flex-wrap:wrap;row-gap:3px}", css)
        self.assertLess(css.index(".ribbon.marked{flex-wrap:wrap;row-gap:3px}"), css.index("@media (max-width:760px){.ribbon{flex-wrap:wrap"))

    def test_the_last_write_back_column_may_wrap(self):
        js = read(APP, "views", "gaps.js")
        self.assertIn('o.read_seen === "name" ? "through a name" : "in the call"]), true)', js)
        self.assertNotIn('`<span style="white-space:nowrap">${o.read_seen', js)


# ---------------------------------------------------------------------- the static export

class ExportTests(unittest.TestCase):
    def test_the_agent_map_is_written_in_one_order(self):
        """Its own order follows the hash seed: two exports of one tree differed in records-index.json."""
        with mock.patch.dict(os.environ, {"SWARM_TRACER_NO_CACHE": "1"}):
            s = Session()
            s.load(DEMO, "code_traces.json", {}, "demo_swarm")
            idx = X.build_index(s)
        self.assertGreater(len(idx["agent_of"]), 10)
        self.assertEqual(list(idx["agent_of"]), sorted(idx["agent_of"]))
        from agenttrace import units
        self.assertEqual(idx["agent_of"], dict(units.agents(s)[1]))                    # the same map, only ordered

    def test_drill_downs_that_saved_lists_link_to(self):
        responses = {
            ("/api/x/fx_c2", "/api/x/fx_c2?"): {"places": [{"channel": "board:a"}, {"channel": "board:b"}, {"records": 3}]},
            ("/api/x/spreadmap", "/api/x/spreadmap?kind=credential"): {"items": [{"item": "x1"}, {"item": ""}]},
            ("/api/x/trace_path", "/api/x/trace_path?q=R1"): {"harm_link": "R9"},
            ("/api/x/trace_path", "/api/x/trace_path?q=R2"): {"harm_link": None},
            ("/api/x/fx_credentials", "/api/x/fx_credentials?"): {"tokens": [{"token": "[CREDENTIAL 1]"}]},
            ("/api/x/fx_credentials", "/api/x/fx_credentials?x=1"): {"$error": "no"},
            ("/api/list", "/api/list?name=x"): [1, 2],
        }
        self.assertEqual(X.follow_ups(responses), [
            ("/api/x/fx_c2_place", {"ch": "board:a"}), ("/api/x/fx_c2_place", {"ch": "board:b"}),
            ("/api/x/spreadmap_item", {"q": "x1"}), ("/api/x/trace_harm", {"rec": "R9"}),
            ("/api/x/fx_trace", {"q": "[CREDENTIAL 1]"}), ("/api/actor", {"a": "[CREDENTIAL 1]"})])
        self.assertEqual(X.follow_ups({}), [])
        src = read(PKG, "tools", "export_static.py")
        body = between(src, "def export(dataset, out", "def follow_ups(")
        self.assertIn("fetch(todo)", body)
        self.assertIn("more = follow_ups(responses)", body)
        self.assertIn("fetch(more)", body)
        # the requests are the ones the page makes
        self.assertIn('cached("/api/x/fx_c2_place?ch=" + enc(ch))', read(APP, "views", "fx_lineage.js"))
        self.assertIn('api("/api/x/spreadmap_item?q=" + encodeURIComponent(name))', read(APP, "views", "fx_spreadmap.js"))
        self.assertIn('cached("/api/x/trace_harm?rec=" + enc(TRC.harm))', read(APP, "views", "trace.js"))

    def test_the_export_says_which_validation_summary_it_publishes(self):
        responses = {
            ("/api/x/validation_summary", "/api/x/validation_summary?which=quick"): {"available": True, "file": "~/.swarm-tracer/validation/quick/summary.json", "generated": "2026-12-25T16:51:17Z"},
            ("/api/x/validation_summary", "/api/x/validation_summary?"): {"available": False, "why": "No validation summary saved yet."},
            ("/api/state", "/api/state?"): {"loaded": True},
        }
        self.assertEqual(X.validation_published(responses), [
            "validation summary published (default): none (no such run was found on this machine)",
            "validation summary published (quick): file ~/.swarm-tracer/validation/quick/summary.json, generated 2026-12-25T16:51:17Z"])
        self.assertEqual(X.validation_published({("/api/state", "/api/state?"): {}}), [])
        body = between(read(PKG, "tools", "export_static.py"), "def export(dataset, out", "def follow_ups(")
        self.assertIn("published = validation_published(responses)", body)
        self.assertIn("validation_published=published", body)

    def test_the_spread_map_asks_in_the_order_of_its_boxes_and_puts_a_box_back(self):
        js = read(APP, "views", "fx_spreadmap.js")
        self.assertIn('const kinds = Object.keys(KIND).filter((k) => ST.kinds.has(k)).join(",") || "none";', js)
        self.assertNotIn('[...ST.kinds].join(",")', js)
        # the order of the boxes is the order the export saves the opening request in
        kind = between(js, "const KIND = {", "};")
        self.assertEqual(re.findall(r"(\w+): \"", kind)[:6], X.SPREAD_KINDS.split(","))
        handler = between(js, '$("fxsKinds").addEventListener("change"', "const first = r.items.find")
        self.assertIn("const before = new Set(ST.kinds), box = e.target;", handler)
        self.assertIn("renderMap(host).catch((err) => {", handler)
        self.assertIn("ST.kinds = before;", handler)
        self.assertIn("box.checked = before.has(k);", handler)
        self.assertIn("The list was not changed and the box was put back: ${err.message}", handler)
        verify = between(read(PKG, "tools", "export_static.py"), "def verify(url", "def serve_folder(")
        self.assertIn("the Spread map, after a kind was unticked", verify)
        self.assertIn("a drill-down linked from a saved list is not saved as the server answers it", verify)

    def test_the_reference_section_posts_nothing_in_the_hosted_demo(self):
        js = read(APP, "views", "fx_whatif.js")
        self.assertIn("r.default_available && !renderReference.tried && !STATIC) {", js)


if __name__ == "__main__":
    unittest.main()
