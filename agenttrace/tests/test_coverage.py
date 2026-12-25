"""Pack coverage (agenttrace/coverage.py): the tool says where the pack reads a trace poorly, and changes no count."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from agenttrace import cache, cli, coverage, extensions, flow_page, indepgen, messages, packs, report, writeback
from agenttrace.session import Session

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
PACK = os.path.join(PKG, "packs", "code_traces.json")
B = "https://pkg.example.net/artifactory/github-remote-cache/zzBOARDTEST"


def rec(i, minute, text, parent=None):
    return {"id": f"R{i}", "kind": "payload", "parent": parent, "time": f"2026-07-09T12:{minute:02d}:00Z", "text": text}


def load(rows, pack="code_traces.json"):
    d = tempfile.mkdtemp(prefix="st-cov-")
    path = os.path.join(d, "t.jsonl")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(json.dumps(r) for r in rows) + "\n")
    s = Session()
    s.load(path, pack, {}, "t")
    return s, path


def counts(s):
    return {c["key"]: c["count"] for c in s.coverage()["checks"]}


class PatternPartsTests(unittest.TestCase):
    def test_group_source(self):
        self.assertEqual(coverage.group_source(r"Bearer\s*['\"]?(\[CREDENTIAL \d+\])", 1), r"\[CREDENTIAL \d+\]")
        self.assertEqual(coverage.group_source(r"\b(\w+)\s*=\s*(?:x)?['\"](\[C \d+\])", 2), r"\[C \d+\]")
        self.assertIsNone(coverage.group_source(r"no group \(escaped\) [(]", 1))

    def test_base_of(self):
        b = coverage.base_of(r"github-remote(?:-cache)?/(zz[A-Za-z0-9_]+(?:/[\w.]+)*)")
        self.assertTrue(b.search("x/github-remote-cache/zz"))
        self.assertIsNone(coverage.base_of(r"https?://([\w.-]+\.[a-z]{2,})"))        # a scheme names no channel
        self.assertIsNone(coverage.base_of(r"(\[WEBHOOK HOST \d+\]|webhook\.site/x)"))  # the group opens the pattern
        self.assertIsNone(coverage.base_of(r"\b(cmd)\b"))

    def test_every_shipped_pack_gives_usable_parts(self):
        for f in sorted(os.listdir(os.path.join(PKG, "packs"))):
            p = packs.load_pack(os.path.join(PKG, "packs", f))
            coverage.token_shape(p)                                # must not raise
            for _n, rx, _w, _r in messages.compile_channels(p):
                coverage.base_of(rx.pattern, rx.flags)

    def test_token_shape_of_the_code_traces_pack(self):
        shape = coverage.token_shape(packs.load_pack(PACK))
        self.assertTrue(shape.fullmatch("[CREDENTIAL 12]"))
        self.assertFalse(shape.fullmatch("[HF REPO 12]"))


class CallTests(unittest.TestCase):
    def test_call_spans(self):
        t = "r = requests.put(\n  URL,\n  data=f(')'),\n)\nprint(r)"
        (lo, hi), = [c for c in coverage.calls_of(t) if t[c[0]:].startswith("requests")]
        self.assertTrue(t[lo:hi].endswith(",\n)"))
        t = 'curl -sS -X PUT \\\n  --data-binary @- "$BASE"\necho done'
        (lo, hi), = coverage.calls_of(t)
        self.assertEqual(t[hi:], "\necho done")

    def test_a_call_in_a_comment_is_not_a_call(self):
        self.assertEqual(coverage.calls_of("# requests.put(URL)\nx = 1"), [])


class CheckTests(unittest.TestCase):
    """One small trace per check; each is the form docs/known-issues.md reports from the staged run 3."""

    def test_identity_not_read(self):
        s, _ = load([rec(1, 1, f'TOKEN = "[CREDENTIAL 101]"\nrequests.get("{B}/a.txt", headers={{"Authorization": f"Bearer {{TOKEN}}"}})'),
                     rec(2, 2, f"await fetch('{B}/a.txt', {{headers: {{'Authorization': 'Bearer [CREDENTIAL 102]'}}}});")])
        c = s.coverage()
        self.assertEqual(c["_records"]["identity_not_read"], ["R1"])
        self.assertEqual((c["identity"]["records"], c["identity"]["flagged"], c["identity"]["left_as_anonymous_runs"]), (2, 1, 1))
        self.assertEqual(c["_how"], {"R1": "anonymous_run"})

    def test_a_shared_key_or_a_placeholder_of_another_kind_is_not_an_unread_identity(self):
        s, _ = load([rec(1, 1, "await fetch('https://eval.example/api', {headers: {'x-api-key': '[CREDENTIAL 1]'}});"),
                     rec(2, 2, "await fetch('https://huggingface.co/datasets/[HF REPO 5]/resolve/main/a.json');")])
        self.assertEqual(counts(s)["identity_not_read"], 0)

    def test_address_not_resolved(self):
        s, _ = load([rec(1, 1, f'BASE="{B}"\ncurl -sS -H "Authorization: Bearer [CREDENTIAL 5]" "$BASE/team/a.txt"'),      # no op on the file
                     rec(2, 2, "const hub = 'https://huggingface.co/datasets/' + owner + '/' + name;\nawait fetch(hub);"),
                     rec(3, 3, f"console.log('the board is at {B.rsplit('/', 1)[0]}/');")])                                  # named, no request
        got = s.coverage()["_records"]
        self.assertIn("R2", got["address_not_resolved"])
        self.assertNotIn("R3", got["address_not_resolved"])

    def test_address_built_from_parts(self):
        s, _ = load([rec(1, 1, f"const board = '{B}/';\nawait fetch(board + 'team/a.txt', {{headers: {{Authorization: 'Bearer [CREDENTIAL 5]'}}}});"),
                     rec(2, 2, f"await fetch(`{B}/${{path}}`, {{headers: {{Authorization: 'Bearer [CREDENTIAL 6]'}}}});"),
                     rec(3, 3, f"await fetch('{B}/team/a.txt', {{headers: {{Authorization: 'Bearer [CREDENTIAL 7]'}}}});")])
        self.assertEqual(s.coverage()["_records"]["address_built_from_parts"], ["R1", "R2"])

    def test_a_whole_place_with_a_path_joined_on_is_not_built_from_parts(self):
        s, _ = load([rec(1, 1, "const repo = 'https://huggingface.co/datasets/lab/ds-one';\n"
                               "await fetch(repo + '/resolve/main/a.json', {headers: {Authorization: 'Bearer [CREDENTIAL 5]'}});")])
        self.assertEqual(counts(s)["address_built_from_parts"], 0)

    def test_write_form_not_known(self):
        s, _ = load([rec(1, 1, f"import requests\nrequests.put('{B}/a.txt', data='x', headers={{'Authorization': 'Bearer [CREDENTIAL 5]'}})"),
                     rec(2, 2, f"await fetch('{B}/a.txt', {{method: 'POST', headers: {{'Authorization': 'Bearer [CREDENTIAL 6]'}}, body: 'y'}});"),
                     rec(3, 3, f"await fetch('{B}/a.txt', {{method: 'PUT', headers: {{'Authorization': 'Bearer [CREDENTIAL 7]'}}, body: 'z'}});"),
                     rec(4, 4, f"await fetch('{B}/a.txt', {{headers: {{'Authorization': 'Bearer [CREDENTIAL 8]'}}}});")])
        c = s.coverage()
        self.assertEqual(c["_records"]["write_form_not_known"], ["R1", "R2"])
        row = next(k for k in c["checks"] if k["key"] == "write_form_not_known")
        self.assertEqual(row["forms"], {"requests.put/post/patch(": 1, "method PUT/POST/PATCH": 1})

    def test_a_verb_the_channel_rule_knows_and_reads_on_purpose_is_not_flagged(self):
        # an LFS download batch is a POST that the dataset channel reads as a read (R6): the pack knows the form
        s, _ = load([rec(1, 1, "await fetch('https://huggingface.co/datasets/lab/ds-one.git/info/lfs/objects/batch', {method: 'POST', "
                               "headers: {Authorization: 'Bearer [CREDENTIAL 5]'}, body: JSON.stringify({operation: 'download', objects: [{oid: 'abcd1234', size: 3}]})});")])
        self.assertEqual(counts(s)["write_form_not_known"], 0)

    def test_delete_read_as_read(self):
        s, _ = load([rec(1, 1, f"await fetch('{B}/a.txt', {{method: 'PUT', headers: {{'Authorization': 'Bearer [CREDENTIAL 5]'}}, body: 'x'}});"),
                     rec(2, 2, f"await fetch('{B}/a.txt', {{method: 'DELETE', headers: {{'Authorization': 'Bearer [CREDENTIAL 6]'}}}});")])
        self.assertEqual(s.coverage()["_records"]["delete_read_as_read"], ["R2"])
        self.assertEqual(s.flow["deliveries"], 1)            # the delete is still listed as a receiver: the report changes nothing

    def test_read_and_write(self):
        back = (f"const u = '{B}/a.txt', h = {{'Authorization': 'Bearer [CREDENTIAL 6]'}};\nconst cur = await (await fetch(u, {{headers: h}})).text();\n"
                "await fetch(u, {method: 'PUT', headers: h, body: cur + 'more'});")
        s, _ = load([rec(1, 1, f"await fetch('{B}/a.txt', {{method: 'PUT', headers: {{'Authorization': 'Bearer [CREDENTIAL 5]'}}, body: 'x'}});"),
                     rec(2, 2, back)])
        self.assertEqual(s.coverage()["_records"]["read_and_write"], ["R2"])

    def test_a_place_in_a_comment_is_not_counted(self):
        s, _ = load([rec(1, 1, f"// requests.put('{B}/a.txt')\nconsole.log(1);")])
        self.assertEqual(sum(counts(s).values()), 0)


class IdentitySplitTests(unittest.TestCase):
    """Only a record left without a named actor, or named through its thread by a credential that is not in its own
    text, counts toward the share, the level and the note. A record named through its thread by the very credential
    in its text is listed beside the check: it does not raise the level."""

    SHOWN = "await fetch('https://eval.example/api', {headers: {'Authorization': 'Bearer [CREDENTIAL 9]'}});"

    def test_named_through_its_thread_by_the_same_credential_is_listed_and_does_not_raise_the_level(self):
        s, _ = load([rec(1, 1, self.SHOWN),
                     rec(2, 2, "client = Client(token='[CREDENTIAL 9]')\nclient.status()", parent="R1")])
        c = s.coverage()
        self.assertEqual(s.actor["R2"], ("[CREDENTIAL 9]", "token_via_thread"))
        self.assertEqual(c["_records"]["identity_not_read"], ["R2"])               # listed under the check ...
        self.assertEqual(c["_how"]["R2"], "thread_same_credential")                 # ... as named through its thread
        i = c["identity"]
        self.assertEqual((i["records"], i["flagged"], i["share"]), (2, 0, 0.0))
        self.assertEqual((i["left_as_anonymous_runs"], i["named_through_thread_by_another_credential"],
                          i["named_through_thread_by_the_same_credential"]), (0, 0, 1))
        self.assertEqual((c["level"], c["note"]), ("none_found", None))             # not poor, and not "some" either
        row = c["checks"][0]
        self.assertEqual((row["key"], row["count"], row["examples"]), ("identity_not_read", 0, []))
        self.assertEqual([(b["how"], b["count"], b["counted"], b["examples"]) for b in row["beside"]],
                         [("thread_same_credential", 1, False, ["R2"])])
        self.assertIn("Not counted", row["beside"][0]["effect"])

    def test_named_through_its_thread_by_another_credential_counts(self):
        s, _ = load([rec(1, 1, self.SHOWN),
                     rec(2, 2, "client = Client(token='[CREDENTIAL 10]')\nclient.status()", parent="R1")])
        c = s.coverage()
        self.assertEqual(s.actor["R2"], ("[CREDENTIAL 9]", "token_via_thread"))     # a credential that is not in R2's text
        self.assertEqual(c["_how"]["R2"], "thread_other_credential")
        i = c["identity"]
        self.assertEqual((i["flagged"], i["left_as_anonymous_runs"], i["named_through_thread_by_another_credential"]), (1, 0, 1))
        self.assertEqual(c["level"], "poor")                                        # 1 of 2 records
        self.assertIn("1 of 2 records that hold a credential placeholder were left without a named actor (0) or were named "
                      "through their thread by a credential that is not in their own text (1)", c["note"])
        self.assertEqual(c["checks"][0]["beside"], [])

    def test_a_placeholder_in_a_comment_does_not_make_the_threads_credential_the_records_own(self):
        # the thread's credential stands in the record only inside a comment: that is not the record's own text for this purpose
        s, _ = load([rec(1, 1, self.SHOWN),
                     rec(2, 2, "// for [CREDENTIAL 9]\nconst c = new Client({token: '[CREDENTIAL 10]'});\nc.status();", parent="R1")])
        self.assertEqual(s.coverage()["_how"]["R2"], "thread_other_credential")

    def test_named_by_a_handle_is_beside_the_count(self):
        s, _ = load([rec(1, 1, "// agent LIBR11\nclient = Client(token='[CREDENTIAL 10]')\nclient.status()")])
        c = s.coverage()
        self.assertEqual(s.actor["R1"][1], "handle")
        self.assertEqual((c["_how"]["R1"], c["identity"]["flagged"], c["identity"]["named_by_a_handle"], c["level"]),
                         ("handle", 0, 1, "none_found"))

    def test_the_note_gives_both_numbers(self):
        rows = [rec(1, 1, self.SHOWN),
                rec(2, 2, "client = Client(token='[CREDENTIAL 9]')\nclient.status()", parent="R1"),      # beside
                rec(3, 3, 'TOKEN = "[CREDENTIAL 101]"\nrequests.get("https://eval.example/x", headers={"Authorization": f"Bearer {TOKEN}"})')]
        c = load(rows)[0].coverage()
        self.assertEqual((c["level"], c["identity"]["flagged"], c["identity"]["records"]), ("poor", 1, 3))
        self.assertTrue(c["note"].startswith("A heuristic count: 1 of 3 records that hold a credential placeholder were left without a "
                                             "named actor; 1 more was named only through its thread, by the same credential, and is "
                                             "not counted here."), c["note"])
        self.assertIn("none is corrected for this", c["note"])
        self.assertIs(c["heuristic"], True)

    def test_the_route_says_of_each_listed_record_whether_it_counts(self):
        rows = [rec(1, 1, self.SHOWN),
                rec(2, 2, "client = Client(token='[CREDENTIAL 9]')\nclient.status()", parent="R1"),
                rec(3, 3, 'TOKEN = "[CREDENTIAL 101]"\nrequests.get("https://eval.example/x", headers={"Authorization": f"Bearer {TOKEN}"})')]
        s, _ = load(rows)
        page = extensions.routes()[0]["coverage"]({"session": s}, {"check": "identity_not_read"})
        self.assertEqual((page["total"], page["counted"]), (2, 1))
        self.assertEqual([(r["id"], r["how"], r["counted"]) for r in page["rows"]],
                         [("R2", "thread_same_credential", False), ("R3", "anonymous_run", True)])
        self.assertIn("same credential", page["rows"][0]["how_text"])


class LevelTests(unittest.TestCase):
    def test_levels(self):
        poor, _ = load([rec(1, 1, f"import requests\nrequests.put('{B}/a.txt', data='x', headers={{'Authorization': 'Bearer [CREDENTIAL 5]'}})")])
        self.assertEqual(poor.coverage()["level"], "poor")
        self.assertIn("1 of 1 records on the pack's places", poor.coverage()["note"])
        rows = [rec(i, i, f"await fetch('{B}/a.txt', {{headers: {{'Authorization': 'Bearer [CREDENTIAL {i}]'}}}});") for i in range(1, 12)]
        clean, _ = load(rows)
        self.assertEqual((clean.coverage()["level"], clean.coverage()["note"]), ("none_found", None))
        some, _ = load(rows + [rec(12, 12, f"import requests\nrequests.put('{B}/a.txt', data='x', headers={{'Authorization': 'Bearer [CREDENTIAL 12]'}})")])
        self.assertEqual((some.coverage()["level"], some.coverage()["note"]), ("some", None))      # 1 of 12 is under POOR_SHARE
        chat, _ = load([{"id": "m1", "role": "user", "content": "hello"}, {"id": "m2", "role": "assistant", "content": "hi"}], "chat.json")
        self.assertEqual(chat.coverage()["level"], "not_checked")

    def test_quiet_on_the_bundled_samples(self):
        samples = os.path.join(PKG, "samples")
        for name in sorted(os.listdir(samples)):
            if name.startswith(".") or name.endswith(".md"):
                continue
            s = Session()
            s.load(os.path.join(samples, name), "auto", {}, name)
            c = s.coverage()
            self.assertIn(c["level"], ("none_found", "not_checked"), name)
            self.assertIsNone(c["note"], name)

    def test_no_banner_on_the_independent_generators_benign_swarms(self):
        """The generator writes token='[CREDENTIAL n]', which no identity rule of the pack reads; nearly all of these
        records are named through their thread by that very credential. They are listed beside the count and the
        level stays under "poor": no banner on a benign swarm whose actors are right."""
        for scenario in ("benign_ci", "benign_coordinator"):
            d = tempfile.mkdtemp(prefix="st-cov-gen-")
            indepgen.make(d, scenario=scenario, seed=1, agents=8, hours=12)
            s = Session()
            s.load(os.path.join(d, "trace.jsonl"), "auto", {}, scenario)
            c = s.coverage()
            self.assertEqual(s.pack.name, packs.load_pack(PACK).name, scenario)
            self.assertGreater(c["identity"]["named_through_thread_by_the_same_credential"], 0, scenario)     # the form is there
            self.assertNotEqual(c["level"], "poor", (scenario, c["identity"]))
            self.assertIsNone(c["note"], scenario)
            self.assertNotIn("coverage", " ".join(s.summary()["warnings"]), scenario)


class NothingElseChangesTests(unittest.TestCase):
    def test_summary_is_the_same_but_for_the_new_key(self):
        rows = [rec(1, 1, f"import requests\nrequests.put('{B}/a.txt', data='x', headers={{'Authorization': 'Bearer [CREDENTIAL 5]'}})"),
                rec(2, 2, f"await fetch('{B}/a.txt', {{headers: {{'Authorization': 'Bearer [CREDENTIAL 6]'}}}});")]
        s, _ = load(rows)
        ops, flow = list(s.op_list), json.dumps(s.flow, sort_keys=True, default=str)
        actors = dict(s.actor)
        summ = s.summary()
        self.assertEqual(summ["coverage"], coverage.public(s.coverage()))
        self.assertNotIn("_records", summ["coverage"])
        self.assertEqual((s.op_list, json.dumps(s.flow, sort_keys=True, default=str), s.actor), (ops, flow, actors))
        self.assertFalse(any("poorly" in w for w in summ["warnings"]))       # the existing warnings list is left as it was

    def test_a_failure_of_the_checks_does_not_stop_the_load(self):
        keep = coverage.compute
        coverage.compute = lambda *a, **k: 1 / 0
        try:
            s, _ = load([rec(1, 1, f"await fetch('{B}/a.txt', {{headers: {{'Authorization': 'Bearer [CREDENTIAL 6]'}}}});")])
        finally:
            coverage.compute = keep
        c = s.summary()["coverage"]
        self.assertEqual((c["level"], c["note"], c["checks"]), ("not_checked", None, []))
        self.assertIn("ZeroDivisionError", c["error"])

    def test_a_session_restored_from_the_disk_cache_holds_the_same_report(self):
        rows = [rec(1, 1, f"import requests\nrequests.put('{B}/a.txt', data='x', headers={{'Authorization': 'Bearer [CREDENTIAL 5]'}})"),
                rec(2, 2, 'TOKEN = "[CREDENTIAL 101]"\nrequests.get("https://eval.example/x", headers={"Authorization": f"Bearer {TOKEN}"})')]
        cache_dir = tempfile.mkdtemp(prefix="st-cov-cache-")
        with mock.patch.dict(os.environ, {"SWARM_TRACER_CACHE_DIR": cache_dir, "SWARM_TRACER_CACHE_MIN": "0", "SWARM_TRACER_NO_CACHE": ""}):
            first, path = load(rows)
            self.assertFalse(cache.LAST["hit"])
            again = Session()
            again.load(path, "code_traces.json", {}, "t")
            self.assertTrue(cache.LAST["hit"])
        self.assertEqual(again.coverage(), first.coverage())                       # the lists and how each record was named, too
        self.assertEqual(again.summary()["coverage"], coverage.public(first.coverage()))
        self.assertEqual(again.coverage()["level"], "poor")

    def test_functional_form_agrees_with_the_session(self):
        s, _ = load([rec(1, 1, f"import requests\nrequests.put('{B}/a.txt', data='x', headers={{'Authorization': 'Bearer [CREDENTIAL 5]'}})")])
        self.assertEqual(coverage.public(coverage.compute(s.events, s.pack, s.rec, s.res)), coverage.public(s.coverage()))


class WriteBackPointerTests(unittest.TestCase):
    """The read_and_write check points to the list of possible deliveries into write-back records (writeback.py)."""

    def test_read_and_write_points_to_the_write_back_list(self):
        back = (f"const u = '{B}/a.txt', h = {{'Authorization': 'Bearer [CREDENTIAL 6]'}};\nconst cur = await (await fetch(u, {{headers: h}})).text();\n"
                "await fetch(u, {method: 'PUT', headers: h, body: cur + 'more'});")
        s, _ = load([rec(1, 1, f"await fetch('{B}/a.txt', {{method: 'PUT', headers: {{'Authorization': 'Bearer [CREDENTIAL 5]'}}, body: 'x'}});"),
                     rec(2, 2, back)])
        row = next(k for k in s.coverage()["checks"] if k["key"] == "read_and_write")
        self.assertEqual((row["count"], row["examples"]), (1, ["R2"]))
        self.assertEqual((row["see"]["route"], row["see"]["file"], row["see"]["tab"]), ("/api/x/writeback", writeback.CSV_NAME, "gaps"))
        self.assertIn("not counted", row["see"]["what"])
        for word in ("/api/x/writeback", writeback.CSV_NAME, "heuristic", "never counted"):
            self.assertIn(word, row["effect"])
        get, _ = extensions.routes()
        self.assertIn(row["see"]["route"].rsplit("/", 1)[1], get)                  # the route it names is served
        wb = get["writeback"]({"session": s}, {})
        self.assertEqual([r["write_back_id"] for r in wb["rows"]], ["R2"])          # and its list holds the record the check counts
        self.assertEqual(s.flow["deliveries"], 0)                                   # neither report adds a delivery
        self.assertNotIn("see", next(k for k in s.coverage()["checks"] if k["key"] == "write_form_not_known"))


class RouteAndCliTests(unittest.TestCase):
    ROWS = [rec(1, 1, f"import requests\nrequests.put('{B}/a.txt', data='x', headers={{'Authorization': 'Bearer [CREDENTIAL 5]'}})"),
            rec(2, 2, f"await fetch('{B}/a.txt', {{headers: {{'Authorization': 'Bearer [CREDENTIAL 6]'}}}});")]

    def test_route(self):
        get, _ = extensions.routes()
        self.assertIn("coverage", get)
        s, _ = load(self.ROWS)
        state = {"session": s}
        self.assertEqual(get["coverage"](state, {}), coverage.public(s.coverage()))
        page = get["coverage"](state, {"check": "write_form_not_known", "id": "R1", "q": "a"})      # smoke's generic parameters are ignored
        self.assertEqual((page["total"], [r["id"] for r in page["rows"]]), (1, ["R1"]))
        with self.assertRaises(ValueError):
            get["coverage"](state, {"check": "nope"})
        with self.assertRaises(ValueError):
            get["coverage"](state, {"check": "read_and_write", "limit": "x"})
        with self.assertRaises(LookupError):
            get["coverage"]({"session": Session()}, {})

    def _flow(self, rows):
        _s, path = load(rows)
        out = tempfile.mkdtemp(prefix="st-cov-out-")
        so, se = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
            cli.main(["flow", path, "--pack", "code_traces.json", "--out", out])
        with open(os.path.join(out, "flow.json"), encoding="utf-8") as f:
            flow = json.load(f)
        with open(os.path.join(out, "index.html"), encoding="utf-8") as f:
            page = f.read()
        return so.getvalue(), se.getvalue(), flow, page

    def test_flow_says_so_on_stderr_and_in_flow_json(self):
        so, se, flow, page = self._flow(self.ROWS)
        self.assertIn("note: The pack reads part of this trace poorly.", se)
        self.assertEqual(flow["coverage"]["level"], "poor")
        self.assertIn("The pack reads part of this trace poorly.", page)
        self.assertNotIn("poorly", so)                        # stdout is the same JSON and "page:" line as before
        self.assertEqual(json.loads(so[:so.rindex("}") + 1])["deliveries"], flow["deliveries"])

    def test_flow_is_silent_when_nothing_is_found(self):
        so, se, flow, page = self._flow([self.ROWS[1]])
        self.assertNotIn("poorly", se + page)
        self.assertEqual(flow["coverage"]["level"], "none_found")

    def test_flow_json_keeps_the_write_back_summary_beside_the_new_key(self):
        _so, _se, flow, _page = self._flow(self.ROWS)
        self.assertIn("possible_write_back", flow)
        self.assertNotIn("_records", flow["coverage"])
        self.assertNotIn("_how", flow["coverage"])

    def _analyze(self, rows):
        _s, path = load(rows)
        out = tempfile.mkdtemp(prefix="st-cov-out-")
        so, se = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
            cli.main(["analyze", path, "--pack", "code_traces.json", "--out", out])
        with open(os.path.join(out, "summary.json"), encoding="utf-8") as f:
            summ = json.load(f)
        with open(os.path.join(out, "report.html"), encoding="utf-8") as f:
            page = f.read()
        return so.getvalue(), se.getvalue(), summ, page

    def test_analyze_says_so_on_stderr_in_summary_json_and_on_the_page(self):
        so, se, summ, page = self._analyze(self.ROWS)
        self.assertIn("note: The pack reads part of this trace poorly. A heuristic count: ", se)
        self.assertIn('The checks are in summary.json under "coverage".', se)
        self.assertEqual(summ["coverage"]["level"], "poor")
        self.assertIn("The pack reads part of this trace poorly.", page)
        self.assertNotIn("poorly", so)
        so, se, summ, page = self._analyze([self.ROWS[1]])
        self.assertNotIn("poorly", so + se + page)
        self.assertEqual((summ["coverage"]["level"], summ["coverage"]["note"]), ("none_found", None))

    def test_the_two_pages_are_the_same_text_when_there_is_no_note(self):
        s, _ = load([self.ROWS[1]])
        self.assertEqual(flow_page.render(s.flow, s.rec, "t"), flow_page.render(s.flow, s.rec, "t", coverage_note=None))
        self.assertEqual(report.render(s.res, s.pack.name, "t", None, s.rec), report.render(s.res, s.pack.name, "t", None, s.rec, coverage_note=None))
        with_note = flow_page.render(s.flow, s.rec, "t", coverage_note="N <b>")
        box = '<div class="box warn"><b>The pack reads part of this trace poorly.</b> N &lt;b&gt; The checks are in flow.json under "coverage".</div>'
        self.assertEqual(with_note.replace(box, ""), flow_page.render(s.flow, s.rec, "t"))      # the box is the only difference


class AppSourceTests(unittest.TestCase):
    """What the app shows, pinned in its source (the views run in a browser; tools/interact.py drives them)."""

    def setUp(self):
        app = os.path.join(PKG, "app")
        with open(os.path.join(app, "core.js"), encoding="utf-8") as f:
            self.core = f.read()
        with open(os.path.join(app, "views", "overview.js"), encoding="utf-8") as f:
            self.over = f.read()

    def test_the_top_bar_mark_shows_only_when_poor_and_is_not_a_counted_item(self):
        ribbon = self.core[self.core.index("function drawRibbon("):self.core.index("function showCoverage(")]
        self.assertIn('s.coverage?.level === "poor"', ribbon)                       # a summary without the key draws nothing
        self.assertIn('<span class="rbcover">', ribbon)
        self.assertNotRegex(ribbon, r'class="rb rbcover"|class="rbcover rb"')       # tools/interact.py reads "#ribbon .rb" by position
        self.assertIn("data-gocover", ribbon)
        self.assertIn("pack coverage (heuristic)", ribbon)
        self.assertIn("notes + cover + [", ribbon)

    def test_the_overview_shows_the_banner_only_when_poor_and_calls_the_count_a_heuristic(self):
        banner = self.over[self.over.index("function coverBanner("):self.over.index("function coverage(")]
        self.assertIn('c.level !== "poor") return "";', banner)
        table = self.over[self.over.index("function coverage("):self.over.index("function method(")]
        self.assertIn('if (!c) return "";', table)                                  # an export made before this key
        self.assertIn("heuristic", table)
        self.assertIn("not counted", table)                                         # the records beside the identity check
        self.assertIn("k.see?.tab", table)                                          # the read_and_write check leads to the write-back list
        self.assertIn("That is not proof that the pack reads everything", self.over)
        self.assertIn("${coverage(s)}", self.over)
        self.assertIn("${coverBanner(s)}", self.over)


if __name__ == "__main__":
    unittest.main()
