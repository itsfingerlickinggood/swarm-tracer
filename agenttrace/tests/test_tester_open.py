"""The items the testers left open (docs/known-issues.md, "Found by the testers, open"): the pack_save route, a stalled
upload, an empty input with --pack auto, the order-only clock in the exports and in a record's own answer, and the
app's fixes. The app's behaviour itself is checked in a browser by tools/interact.py (tester_checks); here its source
is only checked for the lines those fixes rest on."""
import contextlib
import csv
import glob
import io
import json
import os
import re
import shutil
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

from agenttrace import ai, casework, cli, fx_behavior, fx_whatif, live, readers, reconstruct, server
from agenttrace.tools import interact
from agenttrace.session import Session

PKG = os.path.dirname(os.path.abspath(server.__file__))
APP = os.path.join(PKG, "app")
BOARD = "https://pkg.example.net/artifactory/github-remote-cache/zzBOARDTEST/team/tasks.txt"


def rows(dated=True):
    out = []
    for i, (tok, write) in enumerate([("[CREDENTIAL 1]", True), ("[CREDENTIAL 2]", False), ("[CREDENTIAL 2]", True), ("[CREDENTIAL 1]", False)]):
        opts = "{method: 'PUT', headers: {'Authorization': 'Bearer %s'}, body: 'task %d'}" % (tok, i) if write \
            else "{headers: {'Authorization': 'Bearer %s'}}" % tok
        r = {"id": f"R{i}", "kind": "payload", "parent": None, "text": f"const res = await fetch('{BOARD}', {opts});\nconsole.log(res.status);"}
        if dated:
            r["time"] = f"2026-07-09 12:{10 * i:02d}"
        out.append(r)
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.env = mock.patch.dict(os.environ, {"SWARM_TRACER_NO_CACHE": "1", "SWARM_TRACER_HOME": os.path.join(self.d, "home")})
        self.env.start()
        os.environ.pop("SWARM_TRACER_ORDER_CLOCK", None)

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.d, ignore_errors=True)

    def trace(self, rs, name="t.jsonl"):
        p = os.path.join(self.d, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rs))
        return p


class PackSaveTests(Base):
    def test_rules_are_counted(self):
        self.assertEqual(readers.pack_rules({"name": "x", "description": "d", "harm": ["a"], "time": {"k": 1}, "action_kinds": ["payload"]}), 0)
        self.assertEqual(readers.pack_rules({"name": "x", "behaviors": [], "intents": []}), 0)
        self.assertEqual(readers.pack_rules({"name": "x", "intents": [{"name": "other", "pattern": "."}]}), 1)
        self.assertEqual(readers.pack_rules({"name": "x", "structural_channels": True}), 1)
        self.assertEqual(readers.pack_rules({"name": "x", "structural_channels": False, "behaviors": "oops"}), 0)

    def test_the_route_refuses_a_pack_with_no_rules_and_writes_nothing(self):
        packs_dir = os.path.join(self.d, "packs")
        os.makedirs(packs_dir)
        with mock.patch("agenttrace.session.PACK_DIR", packs_dir):
            for body in (b'{"name": "only a name"}', b'{"name": "empty lists", "behaviors": [], "intents": [], "harm": ["x"]}',
                         b'{"name": "switched off", "structural_channels": false, "time": {"embedded_epoch": true}}'):
                with self.assertRaises(ValueError) as c:
                    readers._pack_save({}, {}, body)
                self.assertIn("holds no rules", str(c.exception))
                # said as it is: nothing in the text is matched, but a trace's own actor and thread fields are still read
                self.assertIn("match nothing in the text of any record", str(c.exception))
                self.assertIn("only from a trace's own actor, thread or channel fields", str(c.exception))
                self.assertNotIn("no identity and no place.", str(c.exception))
            self.assertEqual(os.listdir(packs_dir), [])
            # the way out the message names: a pack that says it reads the structure only is a choice, and is saved
            out = readers._pack_save({}, {}, b'{"name": "structure only", "structural_channels": true}')
            self.assertEqual(out["file"], "structure_only.json")
            os.remove(os.path.join(packs_dir, "structure_only.json"))
            out = readers._pack_save({}, {}, json.dumps({"name": "one rule", "intents": [{"name": "other", "pattern": "."}]}).encode())
            self.assertEqual(out["file"], "one_rule.json")
            self.assertEqual(os.listdir(packs_dir), ["one_rule.json"])
            with self.assertRaises(ValueError) as c:            # the name checks still come first
                readers._pack_save({}, {}, b'{"name": "generic"}')
            self.assertIn("shipped pack", str(c.exception))

    def test_what_a_pack_with_no_rules_reads(self):
        """Why the route refuses it, and what its message may claim: on a code trace (no actor or thread field) a
        name-only pack finds nothing; on a trace that names its actors and threads it still finds those, but no
        intent and no tag."""
        out = readers.save_pack({"name": "only a name"}, pack_dir=self.d)       # the library call still saves one
        s = Session()
        s.load(self.trace(rows()), out["path"])
        sm = s.summary()
        self.assertEqual((sm["records"], sm["identities_total"], sm["flow"]["channels"], sm["flow"]["deliveries"]), (4, 0, 0, 0))
        s2 = Session()
        s2.load(self.trace(rows()), "code_traces.json")
        self.assertEqual(s2.summary()["flow"]["deliveries"], 2)
        chat = os.path.join(PKG, "samples", "chat_transcript.json")
        s3 = Session()
        s3.load(chat, out["path"])
        sm3 = s3.summary()
        self.assertGreater(sm3["identities_total"], 0)
        self.assertGreater(sm3["flow"]["deliveries"], 0)
        self.assertEqual([v for v in s3.rec["_intents"].values() if v], [])
        self.assertEqual(sum(len(v) for v in s3.res["_evidence"].values()), 0)

    def test_every_pack_key_is_classed_as_a_rule_or_not(self):
        """pack_rules decides by a hand-written list. This ties the list to the packs and to the code that reads
        them: a key added later must be put in RULE_LISTS / RULE_SWITCHES / RULE_OTHER or in NOT_RULES, or a pack
        that does match something would be refused by the route."""
        rules = set(readers.RULE_LISTS) | set(readers.RULE_SWITCHES) | set(readers.RULE_OTHER)
        known = rules | set(readers.NOT_RULES)
        self.assertEqual(rules & set(readers.NOT_RULES), set())
        shipped = sorted(glob.glob(os.path.join(PKG, "packs", "*.json")))
        self.assertGreaterEqual(len(shipped), 5)
        for path in shipped:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
            self.assertGreater(readers.pack_rules(raw), 0, path)                 # no shipped pack would be refused
            for k, v in raw.items():
                self.assertIn(k, known, f"{os.path.basename(path)} has the key {k!r}: class it in readers.RULE_* or readers.NOT_RULES")
                if k in rules and v not in ([], {}, False, None, ""):
                    self.assertGreaterEqual(readers.pack_rules({"name": "x", k: v}), 1, (path, k))
                if k in readers.NOT_RULES:
                    self.assertEqual(readers.pack_rules({"name": "x", k: v}), 0, (path, k))
        # every key the pack loader and the message rules read from a pack, by name
        read = set()
        for mod in ("packs.py", "messages.py", "reconstruct.py"):
            with open(os.path.join(PKG, mod), encoding="utf-8") as f:
                read |= set(re.findall(r'\braw\.get\("(\w+)"', f.read()))
        self.assertGreaterEqual(len(read), 15)
        self.assertEqual(read - known, set(), "a pack key the code reads is in neither list")


class Served(Base):
    def setUp(self):
        super().setUp()
        self.saved = {k: server.STATE[k] for k in ("session", "busy", "error", "upload_dir")}
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        server.STATE.update(self.saved)
        super().tearDown()

    def post(self, path, body):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=body, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def stalled(self, sent=b'{"id": "a"'):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        s.sendall(b"POST /api/upload?filename=stalled.jsonl&pack=code_traces.json HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                  b"Content-Length: 100000\r\n\r\n" + sent)
        return s

    def body(self):
        return "".join(json.dumps(r) + "\n" for r in rows()).encode()


class UploadTests(Served):
    def test_a_stalled_upload_does_not_hold_the_load_lock(self):
        s = self.stalled()
        try:
            time.sleep(0.3)                                     # the server is now waiting for the rest of the body
            self.assertFalse(server.STATE["lock"].locked())
            self.assertFalse(server.STATE["busy"])
            code, out = self.post("/api/upload?filename=second.jsonl&pack=code_traces.json", self.body())
            self.assertEqual(code, 200, out)
            self.assertEqual(out["summary"]["name"], "second.jsonl")
            # the stalled upload's folder was not swept away by the load that just ended
            self.assertEqual(len(server.RECEIVING), 1)
            self.assertTrue(all(os.path.isdir(d) and d == os.path.realpath(d) for d in server.RECEIVING))
            self.assertIs(server.STATE["receiving"], server.RECEIVING)
            # live mode still waits for it, as it did when a receiving upload counted as busy
            with self.assertRaises(LookupError) as c:
                live.live_start(server.STATE, {}, json.dumps({"path": os.path.join(PKG, "samples", "chat_transcript.json")}).encode())
            self.assertIn("still arriving", str(c.exception))
            self.assertFalse(live.LIVE["watching"])
        finally:
            s.close()
        for _ in range(100):                                    # the dropped upload leaves nothing behind
            if not server.RECEIVING:
                break
            time.sleep(0.05)
        self.assertEqual(server.RECEIVING, set())
        self.assertFalse(server.STATE["lock"].locked())

    def test_a_stalled_upload_is_given_up(self):
        """The idle limit. save_body catches TimeoutError and socket.timeout: they are one class from Python 3.10 on
        and two before, and pyproject.toml allows 3.9, so this test covers whichever the running Python raises."""
        self.assertTrue(issubclass(socket.timeout, OSError))
        with mock.patch.object(server, "BODY_IDLE_S", 0.4):
            s = self.stalled()
            try:
                t0 = time.time()
                reply = b""
                while b"\r\n\r\n" not in reply or not reply.rstrip().endswith(b"}"):
                    chunk = s.recv(65536)
                    if not chunk:
                        break
                    reply += chunk
                self.assertLess(time.time() - t0, 5)
                self.assertIn(b" 400 ", reply.split(b"\r\n", 1)[0])
                self.assertIn(b"the upload stalled", reply)
            finally:
                s.close()
        self.assertEqual(server.RECEIVING, set())

    def test_both_timeout_names_end_a_stalled_body(self):
        """Without a socket: a reader that raises either name is answered with the stalled-upload refusal."""
        for exc in (TimeoutError("timed out"), socket.timeout("timed out")):
            class Conn:
                def gettimeout(self):
                    return None

                def settimeout(self, v):
                    pass

            class Reader:
                def read(self, n):
                    raise exc

            h = server.Handler.__new__(server.Handler)
            h.headers, h.connection, h.rfile, h.close_connection = {"Content-Length": "10"}, Conn(), Reader(), False
            with self.assertRaises(ValueError) as c:
                h.save_body(os.path.join(self.d, "part"))
            self.assertIn("the upload stalled", str(c.exception))
            self.assertTrue(h.close_connection)

    def test_a_receiving_folder_is_kept_however_its_path_is_spelled(self):
        """_replace_upload_dir compares real paths: here the upload folder is reached through a link, so the path it
        joins and the path noted in RECEIVING are spelled differently."""
        real = os.path.join(self.d, "uploads")
        os.makedirs(real)
        link = os.path.join(self.d, "uploads-link")
        try:
            os.symlink(real, link)
        except (OSError, NotImplementedError):
            self.skipTest("no symbolic links here")
        made = {n: os.path.join(real, n) for n in ("up-new", "up-receiving", "up-old")}
        for p in made.values():
            os.makedirs(p)
        with mock.patch.object(server, "UPLOAD_DIR", link), mock.patch.object(server, "RECEIVING", {os.path.realpath(made["up-receiving"])}):
            server._replace_upload_dir(os.path.join(link, "up-new"))
        self.assertEqual(sorted(os.listdir(real)), ["up-new", "up-receiving"])

    def test_an_upload_during_an_analysis_is_still_refused(self):
        self.assertTrue(server.STATE["lock"].acquire(blocking=False))
        try:
            code, out = self.post("/api/upload?filename=x.jsonl&pack=code_traces.json", self.body())
            self.assertEqual((code, out["error"]), (409, "An analysis is already running."))
        finally:
            server.STATE["lock"].release()


class EmptyInputTests(Base):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            cli.main(list(argv))
        return out.getvalue(), err.getvalue()

    def test_auto_takes_the_general_pack_for_an_empty_input(self):
        p = self.trace([], "empty.jsonl")
        for cmd, made in (("analyze", "summary.json"), ("flow", "flow.json")):
            o = os.path.join(self.d, "out_" + cmd)
            out, err = self.run_cli(cmd, p, "--out", o)                     # --pack auto is the default
            self.assertIn("pack: generic.json (the input has no records", err)
            self.assertTrue(os.path.isfile(os.path.join(o, made)))
        with open(os.path.join(self.d, "out_analyze", "summary.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["records"], 0)
        with open(os.path.join(self.d, "out_flow", "deliveries.csv"), encoding="utf-8") as f:
            self.assertEqual(len(f.read().splitlines()), 1)                # the header only
        # the same outputs as with the pack named
        o2 = os.path.join(self.d, "named")
        self.run_cli("flow", p, "--pack", "generic.json", "--out", o2)
        with open(os.path.join(o2, "flow.json"), encoding="utf-8") as a, open(os.path.join(self.d, "out_flow", "flow.json"), encoding="utf-8") as b:
            self.assertEqual(json.load(a), json.load(b))

    def test_claims_and_sample_take_it_too_and_serve_still_refuses(self):
        """claims and sample share the pack lookup, so they stop refusing as well: the same answer as with the pack
        named. The app's own loader (serve, upload) still refuses a file with no records, in its own words."""
        p = self.trace([], "empty.jsonl")
        report = os.path.join(PKG, "claims", "swarm_traces_report.json")
        got = {}
        for name, extra in (("auto", []), ("named", ["--pack", "generic.json"])):
            o = os.path.join(self.d, "claims_" + name)
            out, err = self.run_cli("claims", p, "--claims", report, "--out", o, *extra)
            self.assertEqual("pack: generic.json (the input has no records" in err, name == "auto")
            with open(os.path.join(o, "claims.json"), encoding="utf-8") as f:
                got[name] = json.load(f)
        self.assertEqual(got["auto"], got["named"])
        self.assertTrue(all(r["records"] == 0 for r in got["auto"]))
        out, err = self.run_cli("sample", p, "--out", os.path.join(self.d, "labels.csv"))
        self.assertIn("pack: generic.json (the input has no records", err)
        with self.assertRaises(ValueError) as c:
            Session().load(p, "auto")
        self.assertIn("the file has no records", str(c.exception))


class OrderClockExportTests(Base):
    def session(self, dated):
        if not dated:
            os.environ["SWARM_TRACER_ORDER_CLOCK"] = "1"
        s = Session()
        s.load(self.trace(rows(dated)), "code_traces.json")
        return s

    def test_exports_say_the_times_are_not_real(self):
        s = self.session(dated=False)
        self.assertTrue(s.order_clock)
        note = reconstruct.ORDER_CLOCK_NOTE
        r = fx_whatif.export(s, "timeline_csv")
        self.assertEqual((r["order_clock"], r["note"]), (True, note))
        head = [ln for ln in r["content"].splitlines() if ln.startswith("#")]
        self.assertTrue(any("TIMES ARE NOT REAL" in ln and "order-only clock" in ln for ln in head))
        body = list(csv.DictReader(ln for ln in r["content"].splitlines() if not ln.startswith("#")))
        self.assertEqual({x["time_source"] for x in body}, {"order_clock"})
        ts = list(csv.DictReader(io.StringIO(fx_whatif.export(s, "timesketch_csv")["content"])))
        self.assertIn("TIMES ARE NOT REAL", ts[0]["message"])
        self.assertEqual({x["timestamp_desc"] for x in ts[1:]}, {"Position in the file (order-only clock, not a real time)"})
        stix = json.loads(fx_whatif.export(s, "stix")["content"])
        (n,) = [o for o in stix["objects"] if o["type"] == "note"]
        self.assertIn(note, n["content"])
        self.assertTrue(n["x_swarm_tracer_custody"]["order_clock"])
        det = json.loads(fx_whatif.export(s, "detections")["content"])["custody"]
        self.assertEqual((det["order_clock"], det["time_note"]), (True, note))
        # the fingerprint names the inputs, the pack and the tool: the clock is told beside it, not folded into it
        os.environ.pop("SWARM_TRACER_ORDER_CLOCK")
        plain = Session()
        plain.load(s.path, "code_traces.json")
        self.assertFalse(plain.order_clock)
        self.assertEqual(fx_whatif.custody(plain)["fingerprint"], fx_whatif.custody(s)["fingerprint"])
        self.assertNotIn("time_note", fx_whatif.custody(plain))
        d = casework.get_case_export({"session": s}, {"format": "json"})["dossier"]
        self.assertEqual((d["order_clock"], d["data_notes"]), (True, [note]))
        page = casework.get_case_export({"session": s}, {"format": "html"})["html"]
        self.assertLess(page.index("How this trace was read"), page.index("Key numbers of the dataset"))
        self.assertNotIn("time (UTC)", page)
        self.assertIn("position in the file (order-only clock, not a real time)", page)
        st = fx_behavior.story(s)
        self.assertEqual((st["order_clock"], st["notes"]), (True, [note]))
        self.assertIn("placed by their position in the file", st["opening"][0])
        self.assertNotIn("are dated", st["opening"][0])
        self.assertIn("> **How this trace was read.** " + note, st["markdown"])
        self.assertNotIn("times are UTC", st["markdown"])
        # one record's own answer (the Inspector, /api/event) and what the assistant is told about it
        self.assertEqual({s.trace(e.id)["time_source"] for e in s.events}, {"order_clock"})
        self.assertIn("(not a real time: the record's position in the file, order-only clock)", ai.event_context(s, "R1"))
        self.assertNotIn("(time field)", ai.event_context(s, "R1"))

    def test_a_dated_trace_exports_as_before(self):
        s = self.session(dated=True)
        self.assertFalse(s.order_clock)
        r = fx_whatif.export(s, "timeline_csv")
        self.assertEqual(sorted(r), ["bytes", "content", "count", "custody", "filename", "mime"])
        self.assertNotIn("NOT REAL", r["content"])
        body = list(csv.DictReader(ln for ln in r["content"].splitlines() if not ln.startswith("#")))
        self.assertEqual({x["time_source"] for x in body}, {"time field"})
        ts = list(csv.DictReader(io.StringIO(fx_whatif.export(s, "timesketch_csv")["content"])))
        self.assertEqual({x["timestamp_desc"] for x in ts[1:]}, {"Record time"})
        self.assertNotIn("order_clock", fx_whatif.custody(s))
        d = casework.get_case_export({"session": s}, {"format": "json"})["dossier"]
        self.assertNotIn("order_clock", d)
        self.assertNotIn("data_notes", d)
        page = casework.get_case_export({"session": s}, {"format": "html"})["html"]
        self.assertNotIn("How this trace was read", page)
        self.assertIn("time (UTC)", page)
        st = fx_behavior.story(s)
        self.assertNotIn("order_clock", st)
        self.assertNotIn("notes", st)
        self.assertIn("actions are dated, from 2026-07-09", st["opening"][0])
        self.assertIn("times are UTC and may be estimated", st["markdown"])
        self.assertNotIn("How this trace was read", st["markdown"])
        self.assertEqual({s.trace(e.id)["time_source"] for e in s.events}, {"time field"})
        self.assertIn("(time field)", ai.event_context(s, "R1"))

    def test_an_undated_trace_carries_its_note_into_the_case_file_and_the_story(self):
        s = Session()                                           # no order clock: nothing can be ordered, and the exports say why
        s.load(self.trace(rows(dated=False)), "code_traces.json")
        d = casework.get_case_export({"session": s}, {"format": "json"})["dossier"]
        self.assertEqual(d["data_notes"], [reconstruct.UNDATED_NOTE])
        self.assertIn(reconstruct.UNDATED_NOTE.split(",")[0], fx_behavior.story(s)["markdown"])


class AppSourceTests(unittest.TestCase):
    """The app has no JS test runner in the unit suite: its behaviour is checked in a browser by
    `python3 -m agenttrace.tools.interact` (Runner.tester_checks, which needs Chrome). The two one-line fixes are
    pinned here as written; for the rest only what a merge must not lose is checked, loosely."""
    def read(self, *parts):
        with open(os.path.join(APP, *parts), encoding="utf-8") as f:
            return f.read()

    def test_a_delayed_redraw_checks_that_its_view_is_still_there(self):
        core = self.read("core.js")
        fn = core[core.index("function onResize("):core.index("// ------", core.index("function onResize("))]
        self.assertRegex(fn, r"setTimeout\(\(\) => \{ if \(host\.isConnected\) draw\(\); \}, 120\)")
        self.assertNotIn("setTimeout(draw, 120)", fn)

    def test_a_dataset_change_drops_the_inspector_answer_still_on_its_way(self):
        core = self.read("core.js")
        fn = core[core.index("function setSummary("):core.index("// one search box")]
        self.assertRegex(fn, r"INS\.seq = \(INS\.seq \|\| 0\) \+ 1;")

    def test_forensics_filters_have_a_listener_for_another_dataset(self):
        js = self.read("views", "fx_lineage.js")
        for state in ("CR", "C2", "DR"):
            self.assertRegex(js, r'addEventListener\("datasetchange",[^\n]*\b%s\b' % state, state)

    def test_a_unit_in_the_address_is_taken_out_once_applied(self):
        core = self.read("core.js")
        self.assertIn("function takeUnitLink()", core)
        self.assertGreaterEqual(len(re.findall(r"takeUnitLink\(\);", core)), 2)   # a fresh load of the link, and a change of the address

    def test_the_reading_notes_are_shown_open_where_times_are_drawn(self):
        core = self.read("core.js")
        self.assertIn("function dataNotes(", core)
        ov, tl = self.read("views", "overview.js"), self.read("views", "timeline.js")
        self.assertIn("dataNotes(s)", ov[:ov.index("How the data was read")])        # above the collapsed block, not only in it
        self.assertIn("dataNotes(s)", tl)
        self.assertNotIn("(estimated times, UTC)", tl)                              # the captions go through timesWord()
        self.assertIn(".datanote", self.read("app.css"))
        self.assertIn("position in the file (order-only clock)", core)              # the Inspector's line for one record

    def test_the_note_in_the_top_bar_is_not_one_of_the_counted_items(self):
        """The top bar's counted items carry the class rb; the two the Count-by check of tools/interact.py reads
        (units, messages) also rbkey, and it reads them by that class. The note's own class must not be rb: a tool
        that still reads "#ribbon .rb" by position would read every count one place off."""
        core = self.read("core.js")
        ribbon = core[core.index("function drawRibbon("):core.index("function status(")]
        self.assertIn("data-gonotes", ribbon)
        self.assertRegex(ribbon, r'<span class="rbnote">')
        self.assertNotRegex(ribbon, r'class="rb rbnote"|class="rbnote rb"')
        with open(interact.__file__, encoding="utf-8") as f:
            src = f.read()
        self.assertIn("'#ribbon .rb.rbkey'", src)
        self.assertRegex(ribbon, r'i === 2 \|\| i === 4 \? " rbkey"')                 # units and messages, with or without the clock item
        self.assertIn("def tester_checks(self):", src)
        self.assertIn("r.tester_checks", src)                                       # and it is run with the scripted checks


if __name__ == "__main__":
    unittest.main()
