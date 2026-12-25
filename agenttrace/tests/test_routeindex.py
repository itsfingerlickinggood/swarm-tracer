"""The route list (agenttrace/routeindex.py): GET /api/routes, `python3 -m agenttrace routes` and the tables of
docs/api.md are one list, and these tests hold it to the server.

What is held: every route the server answers has an entry and every entry a route; the query parameters an entry
lists are exactly the ones a static scan finds the handler reading; the row caps printed are the server's; the reply
fields an entry names are in the replies on the bundled demo swarm; docs/api.md holds the generated tables.
What is not: that a one-line description is true, and the fields of a POST body.
"""
import contextlib
import inspect
import io
import json
import os
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

from agenttrace import attribution, cli, model, routeindex, server, units
from agenttrace.session import Session
from agenttrace.tools import smoke

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
ROOT = os.path.dirname(PKG)
API_MD = os.path.join(ROOT, "docs", "api.md")
DEMO = os.path.join(PKG, "samples", "demo_swarm")
REPRO = os.path.join(ROOT, "reports", "harness", "incident-replica", "repro")
NEEDS_DOCS = unittest.skipUnless(os.path.isfile(API_MD), "needs the source checkout (docs/ is not in an installed copy)")
ENV = ("SWARM_TRACER_HOME", "SWARM_TRACER_NO_CACHE", model.ORDER_CLOCK_ENV)


class Clean(unittest.TestCase):
    """A scratch home folder, no cache, no order-only clock, and the server's STATE put back afterwards."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="st-routes-")
        self.addCleanup(self.tmp.cleanup)
        env = {k: os.environ.get(k) for k in ENV}
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v) for k, v in env.items()])
        os.environ.update({"SWARM_TRACER_HOME": self.tmp.name, "SWARM_TRACER_NO_CACHE": "1"})
        os.environ.pop(model.ORDER_CLOCK_ENV, None)
        keep = dict(server.STATE)
        self.addCleanup(lambda: (server.STATE.clear(), server.STATE.update(keep)))
        server.STATE["session"] = Session()

    def load(self, path, pack="auto", name=None):
        s = Session()
        s.load(path, pack, {}, name or os.path.basename(path))
        server.STATE["session"] = s
        return s

    def write(self, name, rows):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(r) for r in rows) + "\n")
        return path


def reply(s, method, path, q=None):
    """A GET route's reply, in process: the same call the server's dispatch makes."""
    q = q or {}
    if path == "/api/state":
        return server.loaded_reply(s)
    if path == "/api/event":
        return s.trace(q.get("id", ""))
    if path == "/api/list":
        return s.listing(q.get("name", ""))
    if path.startswith("/api/x/"):
        return server.XGET[path[7:]](server.STATE, q)
    return server.VIEWS[path[5:]](s, q)


# ---------------------------------------------------------------------- the table against the routes served

class RouteTableTests(unittest.TestCase):
    def test_every_route_is_described_and_every_description_has_a_route(self):
        self.assertEqual(routeindex.problems(), [],
                         "agenttrace/routeindex.py ROUTES and the routes the server answers do not match: add or remove the entry "
                         "named, then run python3 -m agenttrace routes --update-docs")
        live = routeindex.live_routes()
        self.assertEqual(len(live), len(set(live)), "a route is served twice")
        self.assertEqual(set(live), set(routeindex.ROUTES))

    def test_a_route_added_without_a_description_is_reported_and_still_listed(self):
        with mock.patch.dict(server.XGET, {"zz_new": lambda st, q: {}}):
            self.assertIn("GET /api/x/zz_new is served but has no entry in routeindex.ROUTES (agenttrace/routeindex.py)", routeindex.problems())
            out = routeindex.listing()
            row = next(r for r in out["routes"] if r["path"] == "/api/x/zz_new")
            self.assertEqual((row["described"], row["about"], row["params"], row["group"]), (False, None, None, "Not described"))
            self.assertIn("nobody has written what it does", row["note"])
            self.assertEqual((out["undescribed"], out["total"]), (1, len(routeindex.ROUTES) + 1))
            self.assertEqual(out["routes"][-1], row, "an undescribed route comes last")
            self.assertIn("nobody has written what it does", routeindex.text("zz_new"))
            self.assertIn("| `GET /api/x/zz_new` |  | This route exists but nobody has written what it does", routeindex.markdown())
        self.assertEqual(routeindex.listing()["undescribed"], 0)

    def test_a_description_whose_route_is_gone_is_reported(self):
        gone = {("GET", "/api/x/gone"): ("Dataset", {}, "A route that was removed.", None)}
        with mock.patch.dict(routeindex.ROUTES, gone):
            self.assertIn("GET /api/x/gone has an entry in routeindex.ROUTES but no route serves it", routeindex.problems())
            self.assertNotIn("/api/x/gone", [r["path"] for r in routeindex.listing()["routes"]], "only served routes are listed")

    def test_a_bad_entry_is_reported(self):
        bad = {("GET", "/api/packs"): ("No such group", {"x": ""}, "two\nlines", None)}
        with mock.patch.dict(routeindex.ROUTES, bad):
            got = routeindex.problems()
        self.assertIn("GET /api/packs: unknown group 'No such group'", got)
        self.assertIn("GET /api/packs: the description must be one line that ends with a full stop", got)
        self.assertIn("GET /api/packs: the text for parameter 'x' must be one line", got)
        with mock.patch.dict(routeindex.FIELDS, {("GET", "/api/x/gone"): {"a": "b"}}):
            self.assertIn("GET /api/x/gone has reply fields in routeindex.FIELDS but no entry in routeindex.ROUTES", routeindex.problems())

    def test_core_routes_are_the_paths_written_in_do_GET_and_post(self):
        # (method, path) pairs on both sides, GET /api/routes included on both: a path added to the if-chain of
        # Handler.do_GET or Handler._post without being added to server.CORE_ROUTES fails here
        found = routeindex.core_paths_in_source()
        self.assertEqual(len(found), len(set(found)))
        self.assertEqual(set(found), set(server.CORE_ROUTES))
        self.assertIn(("GET", "/api/routes"), found)
        self.assertIn(("POST", "/api/ai/check"), found, "a path named in `u.path in (...)` is found too")
        self.assertTrue(all(isinstance(x, tuple) and len(x) == 2 and x[0] in ("GET", "POST") for x in found))

    def test_every_row_has_the_same_keys_and_the_order_is_stable(self):
        rows = routeindex.listing()["routes"]
        for r in rows:
            self.assertEqual(set(r) - {"max_rows"}, {"method", "path", "group", "about", "params", "body", "fields", "described"}, r["path"])
        self.assertEqual([(r["method"], r["path"]) for r in rows], list(routeindex.ROUTES), "described routes come in the table's order")
        groups = [r["group"] for r in rows]
        self.assertEqual([g for i, g in enumerate(groups) if i == 0 or groups[i - 1] != g], routeindex.GROUPS,
                         "each group is one run of rows, in the order of GROUPS")


# ---------------------------------------------------------------------- the parameters against the handlers

class ParamTests(unittest.TestCase):
    def test_listed_parameters_are_the_ones_each_handler_reads(self):
        self.assertEqual(routeindex.param_problems(), [],
                         "an entry of routeindex.ROUTES lists other query parameters than its handler reads")
        scanned = routeindex.scan()
        self.assertEqual(set(scanned), set(routeindex.live_routes()), "every route's handler was found in the source")
        self.assertEqual({k: sorted(lost) for k, (_, lost) in scanned.items() if lost}, {}, "every handler was read to the end")
        self.assertEqual(routeindex.PARAMS_BY_HAND, set(), "no route is exempt from the scan today")

    def test_a_parameter_left_out_or_made_up_is_reported(self):
        ev = routeindex.ROUTES[("GET", "/api/events")]
        cr = routeindex.ROUTES[("GET", "/api/x/fx_credentials")]
        changed = dict(routeindex.ROUTES)
        changed[("GET", "/api/events")] = (ev[0], {k: v for k, v in ev[1].items() if k != "hour"}, ev[2], ev[3])
        changed[("GET", "/api/x/fx_credentials")] = (cr[0], {"top": "how many"}, cr[2], cr[3])
        self.assertEqual(routeindex.param_problems(changed),
                         ["GET /api/events reads 'hour', which its entry does not list",
                          "GET /api/x/fx_credentials lists 'top', which its handler does not read"])

    def test_a_route_the_scan_cannot_find_is_reported(self):
        with mock.patch.dict(server.XGET, {"zz_new": lambda st, q: {}}), \
                mock.patch.dict(routeindex.ROUTES, {("GET", "/api/x/zz_new"): ("Dataset", {}, "A route.", None)}):
            self.assertIn("GET /api/x/zz_new: the scan found no handler for this route", routeindex.param_problems())

    SOURCE = '''
from . import othermod
from .othermod import far

def _int(q, key, default):
    return int(q.get(key) or default)

def helper(state, query):
    return query.get("e"), "f" in query

def handler(state, q):
    a = q.get("a", ""), q["b"], "c" in q, _int(q, "d", 0)
    return helper(state, q), len(q)

def dynamic(state, q):
    name = "x"
    return q.get(name), q[name], dict(q), [k for k in q], unknown(state, q), other.thing(q)

def keyword(state, q):
    return helper(state, query=q)

GET = {"h": handler, "l": lambda st, q: st.f(q.get("z"))}
'''

    def test_the_scan_follows_a_helper_and_says_what_it_cannot_follow(self):
        found, lost = routeindex.reads_in_source(self.SOURCE, "handler")
        self.assertEqual((found, lost), ({"a", "b", "c", "d", "e", "f"}, set()))
        found, lost = routeindex.reads_in_source(self.SOURCE, "dynamic")
        self.assertEqual(found, set())
        self.assertEqual(lost, {"q.get with a name that is not a literal", "q[...] with a name that is not a literal",
                                "passed to dict, which the scan cannot follow", "q used in a way the scan cannot read (comprehension)",
                                "passed to unknown, which the scan cannot follow", "passed to other.thing, which the scan cannot follow"})
        found, lost = routeindex.reads_in_source(self.SOURCE, "keyword")
        self.assertEqual((found, lost), (set(), {"q used in a way the scan cannot read (keyword)"}))
        self.assertEqual(routeindex.reads_in_source(self.SOURCE, "missing")[1], {"the handler is not a lambda or a function of its own module"})
        src = routeindex._Source(self.SOURCE, "<test>")
        self.assertEqual(routeindex._handler_reads(src.dict_nodes("GET")["l"], src), ({"z"}, set()), "a lambda in the GET dict is read")
        self.assertEqual(routeindex._handler_reads(src.dict_nodes("GET")["h"], src)[0], {"a", "b", "c", "d", "e", "f"})

    def test_the_scan_reads_what_the_core_routes_pass_on(self):
        scanned = routeindex.scan()
        self.assertEqual(scanned[("POST", "/api/upload")], ({"filename", "pack", "map"}, set()), "through self.upload and self._mapping")
        self.assertEqual(scanned[("GET", "/api/x/units_events")][0],
                         {"q", "kind", "actor", "intent", "tag", "hour", "channels", "offset", "limit"}, "through units._actor_facet")
        self.assertEqual(scanned[("GET", "/api/routes")], ({"q"}, set()))
        self.assertEqual(scanned[("GET", "/api/messages")], (set(), set()))


# ---------------------------------------------------------------------- the reply fields against the replies

class FieldTests(Clean):
    PARAMS = {"/api/list": {"name": "seen_then_used"}, "/api/x/case_export": {"format": "json"},
              "/api/x/fx_export": {"format": "timeline_csv"}}

    def test_named_reply_fields_are_in_the_replies_on_the_demo_swarm(self):
        s = self.load(DEMO)
        looked = 0
        for (method, path), fields in routeindex.FIELDS.items():
            self.assertEqual(method, "GET", "reply fields are named for GET routes only: a test can ask those")
            q = dict(self.PARAMS.get(path, {}), **({"id": s.events[0].id} if path == "/api/event" else {}))
            out = reply(s, method, path, q)
            for name, about in fields.items():
                if routeindex.conditional(about):
                    continue
                looked += 1
                self.assertTrue(routeindex.has_field(out, name), f"{method} {path}: routeindex.FIELDS names {name}, which the reply does not hold")
        self.assertGreater(looked, 40)

    def test_fields_named_with_only_are_there_when_their_condition_holds(self):
        checked = set()

        def check(s, path, q, names):
            out = reply(s, "GET", path, q)
            checked.update((path, n) for n in names)
            for name in names:
                self.assertTrue(routeindex.conditional(routeindex.FIELDS[("GET", path)][name]), name)
                self.assertTrue(routeindex.has_field(out, name), f"GET {path} {q}: {name} is not in the reply")
        s = self.load(DEMO)
        actor = next(r["a"] for r in reply(s, "GET", "/api/x/identity")["proposals"])
        check(s, "/api/x/identity", {"actor": actor}, ["thread_tier.used_as", "thread_tier.uses"])
        check(s, "/api/x/coverage", {"check": "read_and_write"}, ["rows"])
        s = self.load(os.path.join(REPRO, "own_credential_in_a_variable_seen_then_used.jsonl"))
        check(s, "/api/sim", {}, ["signals[].seen_how", "signals[].note", "signals[].before_use_group"])
        check(s, "/api/list", {"name": "seen_then_used"}, ["rows[].first_seen_how", "rows[].first_seen_how_label", "rows[].before_use_group",
                                                           "rows[].before_use_group_label", "rows[].exposed_record"])
        check(s, "/api/list", {"name": "seen_then_used"}, ["rows[].lead_minutes"])
        check(s, "/api/x/online_replay", {}, ["events[].seen_how", "events[].before_use_group"])
        s = self.load(os.path.join(REPRO, "token_handover_graded_unclear.jsonl"))      # a token in a record of an exposed class
        check(s, "/api/sim", {}, ["signals[].exposed_record"])
        check(s, "/api/x/online_replay", {}, ["events[].exposed_record"])
        s = self.load(os.path.join(REPRO, "read_then_write_back_counted_as_write_only.jsonl"))
        check(s, "/api/x/writeback", {}, ["rows[].write_back_id", "rows[].read_seen"])
        s = self.load(os.path.join(REPRO, "new_host_alarm_on_an_honest_instance_check.jsonl"))
        rules = os.path.join(self.tmp.name, "rules_alarm.json")
        with open(rules, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "rules": [{"id": "on-alarm", "name": "On the new-host alarm", "severity": "watch",
                                                "conditions": [{"type": "alarm", "ids": ["new_host_12h"]}]}]}, f)
        with mock.patch.dict(os.environ, {"SWARM_TRACER_RULES": rules}):
            check(s, "/api/x/rules_eval", {}, ["rules[].alarm"])
            check(s, "/api/x/rules_eval", {}, ["rules[].alarms"])
        os.environ[model.ORDER_CLOCK_ENV] = "1"
        s = self.load(self.write("untimed.jsonl", [{"id": f"u{i}", "actor": f"a{i % 3}", "kind": "action", "text": "print('work')"} for i in range(30)]),
                      "generic.json")
        self.assertTrue(s.order_clock)
        self.assertTrue(s.summary()["warnings"], "the order-only clock leaves a reading note")
        check(s, "/api/x/fx_story", {}, ["order_clock", "notes"])
        check(s, "/api/x/fx_custody", {}, ["order_clock"])
        check(s, "/api/x/fx_drops_csv", {}, ["order_clock"])
        check(s, "/api/x/fx_export", {"format": "timeline_csv"}, ["order_clock"])
        check(s, "/api/x/case_export", {"format": "json"}, ["dossier.order_clock", "dossier.data_notes"])
        check(s, "/api/x/earlywarn_main", {}, ["order_clock", "order_clock_note"])
        self.assertEqual(reply(s, "GET", "/api/event", {"id": "u0"})["time_source"], "order_clock")
        with mock.patch.dict(os.environ, {"SWARM_TRACER_RULES_PRESET": "quiet"}):      # no rules file is saved in the scratch home
            check(s, "/api/x/rules_eval", {}, ["rules[].preset_note"])
        # not looked up here: the fields of live mode's events, which exist only while live mode has logged some
        # (agenttrace/tests/test_live.py reads them from the log)
        checked.update(("/api/x/live_status", "events[]." + k) for k in ("type", "note", "order_clock", "was", "initial"))
        checked.update(("/api/x/live_status", "events[]." + k) for k in ("can_move", "seq"))
        self.assertEqual(checked, {(k[1], n) for k, f in routeindex.FIELDS.items() for n, a in f.items() if routeindex.conditional(a)},
                         "a new field whose line says 'only' needs a lookup under its condition here")

    def test_the_lookup_reads_objects_and_rows(self):
        r = {"a": {"b": [{"c": 1}, {"d": None}]}, "e": []}
        for name, want in (("a", True), ("a.b", True), ("a.b[]", True), ("a.b[].c", True), ("a.b[].d", True), ("a.b[].x", False),
                           ("a.x", False), ("e[]", True), ("e[].c", False), ("a[].b", False), ("x", False)):
            self.assertEqual(routeindex.has_field(r, name), want, name)
        self.assertTrue(routeindex.conditional("only with the order-only clock: true"))
        self.assertFalse(routeindex.conditional("the lonely field"))
        self.assertFalse(routeindex.conditional("true when the trace was read with the order-only clock"), "that is not a condition")
        plain = [(k, n) for k, f in routeindex.FIELDS.items() for n, a in f.items() if not routeindex.conditional(a)]
        self.assertIn((("GET", "/api/state"), "summary.order_clock"), plain)
        self.assertIn((("GET", "/api/event"), "time_source"), plain)


# ---------------------------------------------------------------------- docs/api.md

@NEEDS_DOCS
class DocsTests(unittest.TestCase):
    def setUp(self):
        with open(API_MD, encoding="utf-8") as f:
            self.doc = f.read()

    def test_api_md_holds_the_generated_tables(self):
        self.assertEqual(routeindex.docs_block(self.doc), routeindex.markdown(),
                         "docs/api.md is out of date: run python3 -m agenttrace routes --update-docs")

    def test_api_md_names_every_route(self):
        for method, path in routeindex.live_routes():
            self.assertIn(f"| `{method} {path}` |", self.doc)
        for words in ("At most 500 rows a call", "`GET /api/routes`", "ignored without an error", "python3 -m agenttrace routes",
                      "403", "413", "500", "502", "written by hand"):
            self.assertIn(words, self.doc)
        self.assertEqual(self.doc.count(routeindex.BEGIN), 1)
        self.assertEqual(self.doc.count(routeindex.END), 1)

    def test_the_hand_written_part_names_no_route_that_is_not_served(self):
        outside = self.doc.replace(routeindex.docs_block(self.doc), "")
        named = set(re.findall(r"/api/(?:x/|ai/)?[a-z_0-9]+", outside))
        served = {p for _, p in routeindex.live_routes()}
        self.assertEqual(sorted(named - served), [])
        self.assertGreater(len(named), 15)


class MarkdownTests(unittest.TestCase):
    def test_markdown_is_safe_for_the_site(self):
        md = routeindex.markdown()
        self.assertTrue(md.startswith(routeindex.BEGIN + "\n") and md.endswith("\n" + routeindex.END))
        self.assertNotIn("{{", md)       # the site generator would read these as template code
        self.assertNotIn("{%", md)
        body = md[len(routeindex.BEGIN):-len(routeindex.END)]
        self.assertNotRegex(re.sub(r"`[^`\n]*`", "", body), r"[<>]", "an angle bracket outside a code span would be read as HTML")
        rows = [ln for ln in body.splitlines() if ln.startswith("|")]
        self.assertEqual(len([ln for ln in rows if ln.startswith("| `")]), len(routeindex.live_routes()))
        for ln in rows:
            self.assertEqual(len(re.findall(r"(?<!\\)\|", ln)), 4, ln[:80])       # three cells
            self.assertEqual(ln.count("`") % 2, 0, ln[:80])
        self.assertEqual([ln[3:] for ln in body.splitlines() if ln.startswith("## ")], routeindex.GROUPS)

    def test_a_cell_is_escaped(self):
        self.assertEqual(routeindex._md("a | b <c> `x|y <z>` {{ d"), "a \\| b &lt;c&gt; `x\\|y <z>` { { d")
        self.assertEqual(routeindex._code("run:<id> `x` a|b"), "`run:<id> 'x' a\\|b`")

    def test_update_docs_rewrites_only_the_block_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "api.md")
            before, after = "# Title\n\nkept above | as it is\n\n", "\n\nkept below `as` it is\n"
            with open(p, "w", encoding="utf-8") as f:
                f.write(before + routeindex.BEGIN + "\nan old table\n" + routeindex.END + after)
            self.assertTrue(routeindex.update_docs(p))
            with open(p, encoding="utf-8") as f:
                doc = f.read()
            self.assertEqual(doc, before + routeindex.markdown() + after)
            self.assertFalse(routeindex.update_docs(p), "a second run changes nothing")
            with open(p, "w", encoding="utf-8") as f:
                f.write("# no markers here\n")
            with self.assertRaises(ValueError) as e:
                routeindex.update_docs(p)
            self.assertIn(p, str(e.exception))
            self.assertIn("has no routes:begin / routes:end markers", str(e.exception))
            with open(p, encoding="utf-8") as f:
                self.assertEqual(f.read(), "# no markers here\n", "a page without markers is left as it is")


# ---------------------------------------------------------------------- over HTTP

class Served(Clean):
    def setUp(self):
        super().setUp()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def call(self, path, data=None, method=None):
        """(status, headers, body bytes)"""
        req = urllib.request.Request(self.base + path, data=data, method=method or ("POST" if data is not None else "GET"))
        try:
            with contextlib.redirect_stderr(io.StringIO()), urllib.request.urlopen(req, timeout=30) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def json(self, path, data=None, method=None):
        code, _, body = self.call(path, data, method)
        return code, json.loads(body)


class HttpTests(Served):
    def test_routes_answers_with_no_dataset_loaded(self):
        self.assertFalse(server.STATE["session"].loaded)
        code, out = self.json("/api/routes")
        self.assertEqual(code, 200)
        self.assertEqual(out, json.loads(json.dumps(routeindex.listing())), "the route gives routeindex.listing()")
        n = len(routeindex.live_routes())
        self.assertEqual((out["total"], out["count"], out["undescribed"], out["q"]), (n, n, 0, ""))
        for r in out["routes"]:
            self.assertTrue(r["described"] and r["about"].endswith(".") and isinstance(r["params"], list) and isinstance(r["fields"], list), r["path"])
        ev = next(r for r in out["routes"] if (r["method"], r["path"]) == ("GET", "/api/events"))
        self.assertEqual(ev["max_rows"], 500)
        self.assertIn("At most 500 rows a call", ev["about"])
        self.assertEqual([p["name"] for p in ev["params"]], ["q", "kind", "actor", "intent", "tag", "hour", "channels", "offset", "limit"])
        self.assertEqual({r["path"]: r["max_rows"] for r in out["routes"] if "max_rows" in r},
                         {"/api/events": 500, "/api/pairs": 500, "/api/list": 1000, "/api/x/units_events": 500})
        self.assertIn("at most 500 rows a call, /api/list 1,000, /api/x/units_events 500", out["notes"]["paging"])
        self.assertEqual(set(out["notes"]), {"about", "parameters", "paging", "fields", "errors", "pending"})
        for code_ in ("400", "403", "404", "409", "413", "500", "502"):
            self.assertIn(f"{code_} (", out["notes"]["errors"].replace(" or ", ", "))
        self.assertIn("written by hand and not checked", out["notes"]["about"])
        self.assertNotIn("held to the code", out["notes"]["about"], "the tests cannot hold a description to the code")
        new = {r["path"] for r in out["routes"]}
        self.assertLessEqual({"/api/x/coverage", "/api/x/writeback", "/api/x/fx_changes", "/api/routes"}, new)

    def test_q_narrows_the_list(self):
        code, out = self.json("/api/routes?q=CREDENTIAL")
        self.assertEqual(code, 200)
        self.assertTrue(0 < out["count"] < out["total"])
        self.assertEqual((out["count"], out["total"], out["q"]), (len(out["routes"]), len(routeindex.live_routes()), "CREDENTIAL"))
        for r in out["routes"]:
            self.assertIn("credential", " ".join([r["method"], r["path"], r["about"], r["group"]]).lower())
        self.assertIn("/api/x/fx_credentials", [r["path"] for r in out["routes"]])
        code, out = self.json("/api/routes?q=no-such-word-anywhere")
        self.assertEqual((code, out["count"], out["routes"]), (200, 0, []))
        self.assertEqual(self.json("/api/routes?q=post+/api/x/label")[1]["count"], 1, "method and path can be given together")

    def test_an_unknown_path_under_api_is_a_json_404_that_names_the_list(self):
        # before: 404 with an empty body and no Content-Type
        for path in ("/api/nope", "/api/x/fx_credentails", "/api/", "/api/x/"):
            code, headers, body = self.call(path + "?token=SECRET-VALUE")
            self.assertEqual(code, 404, path)
            self.assertEqual(headers["Content-Type"], "application/json; charset=utf-8")
            self.assertEqual(json.loads(body), {"error": f"unknown endpoint: GET {path}. GET /api/routes lists every route."})
            self.assertNotIn(b"SECRET-VALUE", body, "the query string is not echoed")
        code, out = self.json("/api/" + "a" * 500)
        self.assertEqual(code, 404)
        self.assertEqual(out["error"], "unknown endpoint: GET /api/" + "a" * 115 + ". GET /api/routes lists every route.", "a long path is cut to 120 characters")

    def test_a_wrong_method_says_which_method_the_route_takes(self):
        code, out = self.json("/api/x/live_start")
        self.assertEqual((code, out), (404, {"error": "unknown endpoint: GET /api/x/live_start (this route takes POST). GET /api/routes lists every route."}))
        code, out = self.json("/api/x/fx_trace", data=b"{}")
        self.assertEqual((code, out), (404, {"error": "unknown endpoint: POST /api/x/fx_trace (this route takes GET). GET /api/routes lists every route."}))
        self.assertEqual(self.json("/api/upload")[1]["error"], "unknown endpoint: GET /api/upload (this route takes POST). GET /api/routes lists every route.")
        self.assertEqual(self.json("/api/events", data=b"{}")[1]["error"], "unknown endpoint: POST /api/events (this route takes GET). GET /api/routes lists every route.")
        # before: {"error": "unknown endpoint"}; the status and the first two words are as they were
        code, out = self.json("/api/nope", data=b"{}")
        self.assertEqual((code, out), (404, {"error": "unknown endpoint: POST /api/nope. GET /api/routes lists every route."}))
        self.assertRegex(out["error"], smoke.ERRORISH)
        self.assertEqual(self.json("/api/x/rules", data=b"not json")[0], 400, "a route served by both methods is not an unknown one")
        self.assertEqual(self.json("/api/x/rules")[0], 200)

    def test_static_files_are_served_as_before(self):
        code, headers, body = self.call("/")
        self.assertEqual(code, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/html"))
        self.assertEqual(headers["Content-Security-Policy"], server.CSP)
        self.assertIn(b"<html", body)
        for path in ("/nope.js", "/api", "/apix/routes", "/views/nope.js"):
            code, headers, body = self.call(path)
            self.assertEqual((code, body, headers["Content-Type"]), (404, b"", None), path)

    def test_routes_already_served_answer_as_before(self):
        self.assertEqual(self.json("/api/state")[1], {"loaded": False, "error": None})
        self.assertEqual(self.json("/api/events"), (409, {"error": "No dataset loaded. Upload a file first."}))
        self.assertEqual(self.json("/api/x/formats")[0], 200)
        self.assertEqual(self.json("/api/x/coverage"), (409, {"error": "no dataset is loaded"}))


class CapTests(Served):
    def test_the_caps_in_the_text_are_the_servers_constants(self):
        rows = [{"id": f"r{i:02d}", "actor": f"a{i % 3}", "time": f"2026-07-03T10:{i:02d}:00Z", "kind": "action", "text": "print('work')"} for i in range(20)]
        with open(self.write("few.jsonl", rows), "rb") as f:
            code, out = self.json("/api/upload?filename=few.jsonl&pack=generic.json", data=f.read())
        self.assertEqual((code, out["summary"]["records"]), (200, 20))
        self.assertEqual(len(self.json("/api/events?limit=100")[1]["rows"]), 20)
        with mock.patch.dict(server.MAX_ROWS, {"events": 7, "pairs": 3, "list": 5}):
            out = self.json("/api/events?limit=100")[1]
            self.assertEqual((len(out["rows"]), out["total"], out["offset"]), (7, 20, 0))
            self.assertEqual(len(self.json("/api/list?name=identities&limit=100")[1]["rows"]), min(5, self.json("/api/list?name=identities")[1]["total"]))
            lst = self.json("/api/routes")[1]
            by = {r["path"]: r for r in lst["routes"]}
            self.assertEqual((by["/api/events"]["max_rows"], by["/api/pairs"]["max_rows"], by["/api/list"]["max_rows"]), (7, 3, 5))
            self.assertIn("At most 7 rows a call: a larger limit is cut to 7 without an error.", by["/api/events"]["about"])
            self.assertEqual(by["/api/events"]["params"][-1], {"name": "limit", "about": "rows to return (default 100, at most 7)"})
            self.assertIn("At most 3 rows a call", by["/api/pairs"]["about"])
            self.assertIn("/api/events and /api/pairs give at most 7 rows a call, /api/list 5,", lst["notes"]["paging"])
            self.assertIn("At most 7 rows a call", routeindex.markdown())
        src = inspect.getsource(server.Handler.do_GET)
        self.assertEqual(re.findall(r'_int\(q, "limit", \d+, \d+, (\d+)\)', src), [], "no row cap is written as a number in do_GET")
        self.assertEqual(len(re.findall(r'_int\(q, "limit", \d+, 0, MAX_ROWS\["(?:events|pairs|list)"\]\)', src)), 3)
        self.assertEqual(server.MAX_ROWS, {"events": 500, "pairs": 500, "list": 1000})
        self.assertNotRegex(json.dumps([routeindex.ROUTES[k][1:3] for k in (("GET", "/api/events"), ("GET", "/api/pairs"), ("GET", "/api/list"))]),
                            r"\b(500|1,?000)\b", "the table's own texts for the three lists name no cap as a number")

    def test_units_events_is_cut_at_500_as_the_list_says(self):
        # agenttrace/units.py may not be edited, so the number in the list is a copy of the one in its handler: pinned here
        rows = [{"id": f"r{i:04d}", "actor": f"a{i % 5}", "time": f"2026-07-03T{10 + i // 60:02d}:{i % 60:02d}:00Z", "kind": "action", "text": "print('work')"}
                for i in range(520)]
        self.load(self.write("many.jsonl", rows), "generic.json")
        out = units._events_get(server.STATE, {"limit": "100000"})
        self.assertEqual((len(out["rows"]), out["total"]), (routeindex.UNITS_EVENTS_MAX, 520))
        row = next(r for r in routeindex.listing()["routes"] if r["path"] == "/api/x/units_events")
        self.assertEqual(row["max_rows"], 500)
        self.assertIn("At most 500 rows a call", row["about"])


# ---------------------------------------------------------------------- the path of attribution_score

class AttributionScorePathTests(Served):
    """GET /api/x/attribution_score?path= loaded any folder on the machine that held a truth file. It now goes through
    the server's path guard, as live mode and Compare do. The default folder (no path) is the tool's own and is not guarded."""

    def test_a_folder_outside_the_allowed_ones_is_refused(self):
        outside = tempfile.mkdtemp(prefix="st-outside-")
        self.addCleanup(lambda: os.rmdir(outside))
        with mock.patch.object(attribution, "score_swarms") as score:
            code, out = self.json("/api/x/attribution_score?path=" + urllib.request.quote(outside))
            self.assertEqual(code, 400)
            self.assertIn("is outside the folders this server may read", out["error"])
            code, out = self.json("/api/x/attribution_score?path=" + urllib.request.quote(os.path.join(DEMO, "..", "..")))
            self.assertEqual((code, out["error"]), (400, "the path may not contain '..'; give the full path of the file or folder"))
            score.assert_not_called()

    def test_an_allowed_folder_and_the_default_are_scored_as_before(self):
        seen = []
        with mock.patch.object(attribution, "score_swarms", side_effect=lambda p=None: seen.append(p) or {"available": False, "why": "stub"}):
            self.assertEqual(self.json("/api/x/attribution_score?path=" + urllib.request.quote(DEMO)), (200, {"available": False, "why": "stub"}))
            self.assertEqual(self.json("/api/x/attribution_score"), (200, {"available": False, "why": "stub"}))
            with mock.patch.object(server, "EXTRA_ROOTS", [self.tmp.name]):
                self.assertEqual(self.json("/api/x/attribution_score?path=" + urllib.request.quote(self.tmp.name))[0], 200)
        self.assertEqual(seen, [DEMO, None, self.tmp.name], "an allowed path is passed on; with no path the default is used, unguarded")

    def test_without_a_server_the_function_takes_any_path(self):
        # a caller with no guard in its state (the command line, a test) is not held to the server's policy
        with mock.patch.object(attribution, "score_swarms", return_value={"available": False}) as score:
            attribution.GET["attribution_score"]({"session": None}, {"path": "/somewhere"})
        score.assert_called_once_with("/somewhere")


# ---------------------------------------------------------------------- the command line, the app and the tools

class CliTests(unittest.TestCase):
    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(list(argv))
        return out.getvalue()

    def test_routes_prints_the_list_json_markdown_and_a_narrowed_list(self):
        text = self.run_cli("routes")
        self.assertEqual(text, routeindex.text())
        lines = text.splitlines()
        self.assertIn("  GET  /api/events?q=&kind=&actor=&intent=&tag=&hour=&channels=&offset=&limit=", lines)
        self.assertIn("  POST /api/x/pack_save?overwrite=", lines)
        self.assertIn("         body        the pack as JSON", lines)
        self.assertEqual([ln for ln in lines if ln and not ln.startswith(" ")][:len(routeindex.GROUPS)], routeindex.GROUPS)
        n = len(routeindex.live_routes())
        self.assertIn(f"{n} of {n} routes.", lines)
        self.assertIn(routeindex.listing()["notes"]["paging"], lines)
        self.assertEqual(len([ln for ln in lines if re.match(r"  (GET |POST) /api/", ln)]), n)
        self.assertEqual(json.loads(self.run_cli("routes", "--json")), json.loads(json.dumps(routeindex.listing())))
        self.assertEqual(json.loads(self.run_cli("routes", "writeback", "--json"))["count"], routeindex.listing("writeback")["count"])
        narrowed = self.run_cli("routes", "credential")
        self.assertTrue(0 < len(re.findall(r"(?m)^  (?:GET |POST) /api/", narrowed)) < n)
        self.assertIn("No route matches 'zz-nothing'.", self.run_cli("routes", "zz-nothing"))
        self.assertEqual(self.run_cli("routes", "--markdown"), routeindex.markdown() + "\n")

    def test_update_docs_from_the_command_line(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "page.md")
            with open(p, "w", encoding="utf-8") as f:
                f.write("above\n" + routeindex.BEGIN + "\n" + routeindex.END + "\nbelow\n")
            self.assertEqual(self.run_cli("routes", "--update-docs", p), f"{p}: updated\n")
            self.assertEqual(self.run_cli("routes", "--update-docs", p), f"{p}: already up to date\n")
            with open(p, encoding="utf-8") as f:
                self.assertEqual(f.read(), "above\n" + routeindex.markdown() + "\nbelow\n")
            with open(p, "w", encoding="utf-8") as f:
                f.write("no markers\n")
            with self.assertRaises(SystemExit) as e:
                self.run_cli("routes", "--update-docs", p)
            self.assertEqual(str(e.exception), f"swarm-tracer: {p} has no routes:begin / routes:end markers")
            with self.assertRaises(SystemExit) as e:
                self.run_cli("routes", "--update-docs", os.path.join(d, "missing.md"))
            self.assertIn("swarm-tracer: No such file or directory", str(e.exception))
        self.assertEqual(cli.DOCS_API, API_MD)


class AppAndToolsTests(unittest.TestCase):
    def test_the_app_links_to_the_list_and_the_tools_cover_it(self):
        with open(os.path.join(PKG, "app", "core.js"), encoding="utf-8") as f:
            js = f.read()
        fn = js[js.index("function openGlossary("):js.index("// ------------------------------------------------------------------ hover cards")]
        self.assertIn('await api("/api/routes")', fn, "the list is asked for through api(), like every request of the app")
        panel = next(ln for ln in fn.splitlines() if "el.innerHTML = " in ln)
        self.assertIn('id="routesbtn"', panel)
        self.assertIn('${STATIC ? "" : \'<p class="gfoot', panel, "the link is not drawn in the static demo, which has no server to ask")
        self.assertLess(panel.index(">Close</button>"), panel.index("routesbtn"), "Close is still the first button of the panel")
        self.assertEqual(panel.index("<button"), panel.index('<button type="button" class="link">Close</button>'))
        self.assertIn('el.querySelector("button").addEventListener("click", () => closeGlossary(true));', fn)
        self.assertNotIn("onclick", fn, "no inline handler: the page's Content-Security-Policy forbids them")
        self.assertEqual(js.count("fetch("), 1)
        with open(os.path.join(PKG, "app", "app.css"), encoding="utf-8") as f:
            self.assertIn(".glossary .gfoot{", f.read())
        paths = smoke.api_paths({"rec": None, "actor": None, "place": None, "pair": None}, [])
        self.assertIn("/api/routes", paths, "the smoke test and the hash-seed check call the route")

    def test_the_server_says_where_the_list_is_when_it_starts(self):
        self.assertEqual(server.banner(8010), "Swarm Tracer: http://127.0.0.1:8010/\n"
                                              "API routes: http://127.0.0.1:8010/api/routes (or: python3 -m agenttrace routes)")
        self.assertIn("print(banner(port), flush=True)", inspect.getsource(server.serve))

    def test_the_listing_does_not_depend_on_the_hash_seed(self):
        import subprocess
        import sys
        outs = set()
        for seed in ("0", "1", "12345"):
            env = dict(os.environ, PYTHONHASHSEED=seed, PYTHONPATH=ROOT)
            outs.add(subprocess.run([sys.executable, "-m", "agenttrace", "routes", "--json"], env=env, cwd=ROOT, capture_output=True,
                                    text=True, check=True).stdout)
        self.assertEqual(len(outs), 1)


if __name__ == "__main__":
    unittest.main()
