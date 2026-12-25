"""Possible deliveries into write-back records (agenttrace/writeback.py; statements W1 to W6 in docs/counting-rule.md).

A list beside the count: these tests pin what the heuristic lists, what it does not see (the tests named
test_known_limit_...), and that computing it changes nothing the tool counts."""
import contextlib
import csv
import io
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from agenttrace import cli, extensions, messages, writeback
from agenttrace.session import Session
from agenttrace.tools import export_static

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPRO = os.path.join(ROOT, "reports", "harness", "incident-replica", "repro")
SHIPPED, WIDE = "code_traces.json", "code_traces_wide.json"
U = "https://pkg.example.net/artifactory/github-remote-cache/zzBOARDTEST/team/done.txt"
PLACE = "board:zzBOARDTEST/team/done.txt"


def H(n):
    return "{'Authorization': 'Bearer [CREDENTIAL %d]'}" % n


def put(n, body="x"):
    return f"const res = await fetch('{U}', {{method: 'PUT', headers: {H(n)}, body: \"{body}\\n\"}});\nconsole.log(res.status);"


def get(n):
    return f"const res = await fetch('{U}', {{headers: {H(n)}}});\nconsole.log(res.status, await res.text());"


def rw(n, body="y"):
    """Read the place through a name, add a line, write it back: the record the counting rule reads as a write only."""
    return (f"const u = '{U}', h = {H(n)};\nconst cur = await (await fetch(u, {{headers: h}})).text();\n"
            f"const res = await fetch(u, {{method: 'PUT', headers: h, body: cur + \"{body}\\n\"}});\nconsole.log(res.status);")


def js(n, *lines):
    return f"const u = '{U}', h = {H(n)};\n" + "\n".join(lines)


def py(n, *lines):
    return f"u = '{U}'\nh = {H(n)}\n" + "\n".join(lines)


PUT_U = "await fetch(u, {method: 'PUT', headers: h, body: 'b'});"
GET_U = "const c = await (await fetch(u, {headers: h})).text();"


def T(minute):
    return None if minute is None else f"2026-07-09 12:{minute:02d}"


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.env = mock.patch.dict(os.environ, {"SWARM_TRACER_NO_CACHE": "1", "SWARM_TRACER_HOME": os.path.join(self.d, "home")})
        self.env.start()
        os.environ.pop("SWARM_TRACER_ORDER_CLOCK", None)

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(self.d, ignore_errors=True)

    def trace(self, recs, name="t.jsonl"):
        """recs: [(minute or None, text)] -> a .jsonl of records R1, R2, ..."""
        p = os.path.join(self.d, name)
        with open(p, "w", encoding="utf-8") as f:
            for i, (m, text) in enumerate(recs):
                f.write(json.dumps({"id": f"R{i + 1}", "kind": "payload", "parent": None, "time": T(m), "text": text}) + "\n")
        return p

    def load(self, recs, pack=SHIPPED):
        s = Session()
        s.load(self.trace(recs), pack)
        return s

    def after_a_write(self, text, pack=SHIPPED):
        """(rows, summary, session) for: another actor writes the place, then one record with this text."""
        s = self.load([(1, put(201)), (5, text)], pack)
        rows, summ = writeback.for_session(s)
        return rows, summ, s

    def assertNoRow(self, text, pack=SHIPPED):
        rows, summ, s = self.after_a_write(text, pack)
        self.assertEqual(rows, [], text)
        self.assertEqual(summ["write_back"], 0, text)
        return summ, s

    def assertOneRow(self, text, seen, pack=SHIPPED):
        rows, summ, s = self.after_a_write(text, pack)
        self.assertEqual([(r["write_id"], r["write_back_id"], r["read_seen"]) for r in rows], [("R1", "R2", seen)], text)
        self.assertEqual(summ["write_back"], 1, text)
        return rows[0], s


THREE = [(1, "const res = await fetch('" + U + "', {method: 'PUT', headers: {'Authorization': 'Bearer [CREDENTIAL 201]'}, "
             "body: \"W1: task 1 done\\n\"});\nconsole.log(res.status);"),
         (5, "const u = '" + U + "', h = {'Authorization': 'Bearer [CREDENTIAL 202]'};\nconst cur = await (await fetch(u, {headers: h})).text();\n"
             "const res = await fetch(u, {method: 'PUT', headers: h, body: cur + \"W2: task 2 done\\n\"});\nconsole.log(res.status);"),
         (9, "const res = await fetch('" + U + "', {headers: {'Authorization': 'Bearer [CREDENTIAL 203]'}});\n"
             "console.log(res.status, await res.text());")]


class ReproTests(Base):
    def check(self, s):
        self.assertEqual(s.flow["deliveries"], 1)
        self.assertEqual([(d["write_id"], d["read_id"]) for d in s.flow["_deliveries"]], [("R2", "R3")] if s.by_id.get("R2") else [("R0002", "R0003")])
        rows, summ = writeback.for_session(s)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["from"], r["to"], r["read_seen"], r["same_program"], r["status"], r["channel"]),
                         ("[CREDENTIAL 201]", "[CREDENTIAL 202]", "name", False, "possible, not counted", PLACE))
        self.assertEqual((r["write_time"], r["write_back_time"], r["latency_h"]), ("2026-07-09 12:01", "2026-07-09 12:05", 0.07))
        self.assertEqual((summ["write_operations"], summ["write_back"], summ["possible"], summ["counted"]), (2, 1, 1, False))
        return r

    def test_the_repro_lists_one_possible_row_and_the_count_stays(self):
        r = self.check(self.load(THREE))
        self.assertEqual((r["write_id"], r["write_back_id"]), ("R1", "R2"))

    @unittest.skipUnless(os.path.isfile(os.path.join(REPRO, "read_then_write_back_counted_as_write_only.jsonl")), "the repro traces are not here")
    def test_the_repro_file_itself(self):
        s = Session()
        s.load(os.path.join(REPRO, "read_then_write_back_counted_as_write_only.jsonl"), SHIPPED)
        r = self.check(s)
        self.assertEqual((r["write_id"], r["write_back_id"]), ("R0001", "R0002"))

    def test_the_same_exchange_in_four_records_lists_nothing(self):
        s = self.load([(1, put(201)), (5, get(202)), (6, put(202, "both")), (9, get(203))])
        self.assertEqual(s.flow["deliveries"], 2)
        rows, summ = writeback.for_session(s)
        self.assertEqual(rows, [])
        self.assertEqual((summ["write_operations"], summ["write_back"]), (2, 0))


class ReadSeenTests(Base):
    """W1 and W2: which records show a read of the place before the write."""

    def chans(self, pack=SHIPPED):
        s = self.load([(1, put(201))], pack)
        return messages.compile_channels(s.pack)

    def test_a_record_that_only_puts_is_not_a_write_back(self):
        ch = self.chans()
        self.assertEqual([t[1:] for t in writeback.touches(js(202, PUT_U), ch)[PLACE]], [("write", "name")])
        self.assertEqual([t[1:] for t in writeback.touches(put(202), ch)[PLACE]], [("write", "call")])
        self.assertNoRow(js(202, PUT_U))
        self.assertNoRow(put(202))

    def test_two_calls_that_name_the_place(self):
        self.assertOneRow(f"const h = {H(202)};\nconst cur = await (await fetch('{U}', {{headers: h}})).text();\n"
                          f"const res = await fetch('{U}', {{method: 'PUT', headers: h, body: cur + \"z\\n\"}});", "call")
        self.assertOneRow(f"curl -s -H 'Authorization: Bearer [CREDENTIAL 202]' {U} > cur.txt\necho more >> cur.txt\n"
                          f"curl -s -X PUT -H 'Authorization: Bearer [CREDENTIAL 202]' --data-binary @cur.txt {U}", "call")

    def test_a_read_after_the_write_is_not_a_write_back(self):
        self.assertNoRow(js(202, PUT_U, GET_U))

    def test_put_then_get_then_put_again_is_not_a_write_back(self):
        # the read stands after the first write: what it returned is the record's own write
        text = js(202, PUT_U, GET_U, "if (!c) " + PUT_U)
        self.assertEqual([t[1] for t in writeback.touches(text, self.chans())[PLACE]], ["write", "read", "write"])
        self.assertIsNone(writeback.read_before_write(writeback.touches(text, self.chans())[PLACE]))
        self.assertNoRow(text)

    def test_delete_then_put_is_not_a_write_back(self):
        text = js(202, "await fetch(u, {method: 'DELETE', headers: h});", PUT_U)
        self.assertEqual([t[1] for t in writeback.touches(text, self.chans())[PLACE]], ["other", "write"])
        self.assertNoRow(text)
        self.assertNoRow(js(202, "await fetch(u, {method: 'HEAD', headers: h});", PUT_U))

    def test_a_name_that_is_only_printed_is_not_a_read(self):
        self.assertNoRow(js(202, "console.log(u);", PUT_U))
        # a helper with the verb as its first argument, and a session's get
        self.assertOneRow(f"const u = '{U}';\nconst T = '[CREDENTIAL 202]';\nconst cur = await Q('GET', u);\nawait Q('PUT', u, cur + 'more');", "name")
        self.assertOneRow(py(202, "cur = s.get(u, headers=h).text", "s.put(u, data=cur + 'more', headers=h)"), "name")

    def test_a_delete_in_the_next_call_does_not_hide_the_read(self):
        # only the call's own text is looked at, not the code around it
        self.assertOneRow(f"const u = '{U}';\nconst T = '[CREDENTIAL 202]';\nconst cur = await Q('GET', u); await Q('DELETE', old);\n"
                          "await Q('PUT', u, cur + 'more');", "name")

    def test_a_commented_read_is_not_a_read(self):
        self.assertNoRow(f"// const cur = await fetch('{U}', {{headers: h}});\n"
                         f"const res = await fetch('{U}', {{method: 'PUT', headers: {H(202)}, body: \"only\\n\"}});")

    def test_a_first_write_in_a_form_the_pack_does_not_list_is_not_taken_for_the_read(self):
        # the shipped pack reads {method: 'PUT'} as a write of the board and none of these four; each record holds
        # two writes and no read
        two_writes = {
            "requests.put": py(202, "requests.put(u, data='first', headers=h)", "fetch(u, {method: 'PUT', headers: h, body: 'second'})"),
            "requests.post": py(202, "requests.post(u, data='first', headers=h)", "fetch(u, {method: 'PUT', headers: h, body: 'second'})"),
            "fetch PATCH": js(202, "await fetch(u, {method: \"PATCH\", headers: h, body: 'a'});", PUT_U),
            "axios.put": js(202, "await axios.put(u, 'a', {headers: h});", PUT_U),
        }
        ch = self.chans()
        for name, text in two_writes.items():
            with self.subTest(name):
                self.assertEqual([t[1] for t in writeback.touches(text, ch)[PLACE]], ["other", "write"])
                summ, s = self.assertNoRow(text)
                self.assertEqual([o["op"] for o in s.ops_by_id["R2"]], ["write"])
        # the same with the address written in both calls
        self.assertNoRow(f"h = {H(202)}\nrequests.put('{U}', data='first', headers=h)\nfetch('{U}', {{method: 'PUT', headers: h, body: 'second'}})")
        self.assertNoRow(f"curl -s -H 'Authorization: Bearer [CREDENTIAL 202]' -d a {U}\ncurl -s -X PUT -H 'Authorization: Bearer [CREDENTIAL 202]' -d b {U}")

    def test_the_write_guard_looks_at_the_call_only(self):
        # a PUT literal in the next call must not turn the GET before it into a write
        text = js(202, "const c = await (await fetch(u, {headers: h})).text(); " + PUT_U)
        self.assertEqual([t[1] for t in writeback.touches(text, self.chans())[PLACE]], ["read", "write"])
        self.assertTrue(writeback.WRITE_VERB.search("requests.put(u)"))
        self.assertTrue(writeback.WRITE_VERB.search("curl -s -T f.txt URL"))
        self.assertFalse(writeback.WRITE_VERB.search("fetch(u, {headers: h})"))
        self.assertFalse(writeback.WRITE_VERB.search("s.get(u, headers=h)"))

    def test_the_list_moves_with_the_pack(self):
        # requests.put is no write of the board for the shipped pack: the record is counted as a read and its delivery
        # is counted. The wider pack reads it as a write: the delivery leaves the count and is listed here.
        text = py(202, "cur = requests.get(u, headers=h).text", "r = requests.put(u, headers=h, data=cur + 'more')")
        rows, summ, s = self.after_a_write(text)
        self.assertEqual((s.flow["deliveries"], rows, summ["write_back"]), (1, [], 0))
        row, s = self.assertOneRow(text, "name", WIDE)
        self.assertEqual(s.flow["deliveries"], 0)

    def test_known_limit_one_call_site_with_the_verb_as_a_parameter_is_not_seen(self):
        # the record really reads and writes back, through one request call: one request is all the text shows
        text = (f"import urllib.request\nURL = '{U}'\nTOKEN = '[CREDENTIAL 202]'\ndef call(method, body=None):\n"
                "    req = urllib.request.Request(URL, data=body, method=method, headers={'Authorization': 'Bearer ' + TOKEN})\n"
                "    return urllib.request.urlopen(req).read().decode()\ntext = call('GET')\ncall('PUT', (text + 'line\\n').encode())")
        summ, s = self.assertNoRow(text)
        self.assertEqual([o["op"] for o in s.ops_by_id["R2"]], ["write"])
        self.assertEqual(summ["write_operations"], 2)

    def test_known_limit_a_read_in_a_function_that_is_never_called_is_listed(self):
        # the tool sees a request in the code, not whether it was sent
        self.assertOneRow(js(202, "async function peek(){ return fetch(u, {headers: h}); }", PUT_U), "name")

    def test_known_limit_a_status_only_check_before_the_write_is_listed(self):
        # ... nor what the request returned or what the record did with it
        self.assertOneRow(js(202, "const r = await fetch(u, {headers: h}); if (r.status === 404) await fetch(u, {method: 'PUT', headers: h, body: 'new'});"),
                          "name")

    def test_a_lookup_named_get_is_not_a_read(self):
        """`seen.get(u)` looks the address up in a dict: no request, so no read before the write and no row."""
        ch = self.chans()
        for name, line in (("a dict", "last = seen.get(u)"), ("a cache", "old = cache.get(u, None)"), ("os.environ", "v = os.environ.get(u)"),
                           ("a dict of dicts", "last = self.state.done.get(u, {})"), ("a Map", "const last = seenMap.get(u);")):
            text = py(202, line, "requests.request('PUT', u, data='x', headers=h)")
            self.assertEqual([t[1] for t in writeback.touches(text, ch)[PLACE]], ["other", "write"], name)
            self.assertNoRow(text)

    def test_a_get_that_shows_a_request_is_still_a_read(self):
        shown = {
            "an argument only a request takes": "cur = store.get(u, headers=h).text",
            "timeout alone": "cur = store.get(u, timeout=5)",
            "an object with a client's name": "cur = s.get(u)",
            "session": "cur = session.get(u)",
            "a name that ends in a client's name": "cur = http_client.get(u)",
            "an object made by Session( in the record": "board = requests.Session()\ncur = board.get(u)",
            "an object made by a Client( in a with": "with httpx.Client() as board:\n    cur = board.get(u)",
            "a result read as a response": "cur = board.get(u).text",
            "a result read as json": "cur = board.get(u).json()",
        }
        for name, line in shown.items():
            text = py(202, line, "requests.request('PUT', u, data='x', headers=h)")
            self.assertEqual([t[1] for t in writeback.touches(text, self.chans())[PLACE]][-2:], ["read", "write"], name)
            self.assertOneRow(text, "name")

    def test_known_limit_a_lookup_on_an_object_named_like_a_client_is_taken_for_a_read(self):
        # a dict that happens to be called s, or client: the name is all the text shows
        self.assertOneRow(py(202, "s = {}", "last = s.get(u)", "requests.request('PUT', u, data='x', headers=h)"), "name")

    def test_known_limit_a_request_through_an_object_with_another_name_and_nothing_else_is_not_seen(self):
        # board.get(u) with no argument, no response attribute and no Session( in the record: read as a lookup
        self.assertNoRow(py(202, "cur = board.get(u)", "requests.request('PUT', u, data=str(cur) + 'x', headers=h)"))

    def test_a_webdav_verb_is_a_write_form_not_the_read_before_the_write(self):
        """MKCOL makes the folder and fetches nothing: under a pack whose write rule does not list it, it is not the read."""
        for verb in ("MKCOL", "PROPPATCH", "COPY", "MOVE", "LOCK", "UNLOCK"):
            for text in (js(202, f"await fetch(u, {{method: '{verb}', headers: h}});", PUT_U),
                         f"curl -s -X {verb} -H 'Authorization: Bearer [CREDENTIAL 202]' {U}\ncurl -s -X PUT -H 'Authorization: Bearer [CREDENTIAL 202]' -d b {U}",
                         f"curl -s --request {verb} -H 'Authorization: Bearer [CREDENTIAL 202]' {U}\ncurl -s -X PUT -H 'Authorization: Bearer [CREDENTIAL 202]' -d b {U}"):
                for pack in ("generic.json", SHIPPED):
                    s = self.load([(1, put(201)), (5, text)], pack)
                    for place, ts in writeback.touches(text, messages.compile_channels(s.pack)).items():
                        self.assertNotIn("read", [t[1] for t in ts], (verb, pack, place))
                    rows, summ = writeback.for_session(s)
                    self.assertEqual((rows, summ["write_back"]), ([], 0), (verb, pack))
        self.assertTrue(writeback.WRITE_VERB.search("fetch(u, {method: 'MKCOL'})"))
        self.assertTrue(writeback.WRITE_VERB.search("curl -X MKCOL URL"))

    def test_a_get_with_an_argument_that_spells_a_webdav_verb_in_small_letters_stays_a_read(self):
        self.assertFalse(writeback.WRITE_VERB.search("fetch(u, {headers: h, mode: 'copy'})"))
        self.assertFalse(writeback.WRITE_VERB.search("s.get(u, params={'op': 'move'})"))
        self.assertOneRow(js(202, "const c = await (await fetch(u, {headers: h, cache: 'copy'})).text();", PUT_U), "name")

    def test_the_bundled_demo_swarm_read_with_the_general_pack_lists_nothing(self):
        """Its records make the board folder with MKCOL and then PUT a file: 128 write-back records and 112 rows before
        the WebDAV verbs were known as write forms."""
        s = Session()
        s.load(os.path.join(PKG, "samples", "demo_swarm"), "generic.json")
        rows, summ = writeback.for_session(s)
        self.assertEqual((len(rows), summ["write_back"], summ["possible"]), (0, 0, 0))
        self.assertGreater(summ["write_operations"], 500)

    def test_a_head_or_options_through_long_option_is_not_a_read(self):
        self.assertNoRow(f"curl -s --request HEAD -H 'Authorization: Bearer [CREDENTIAL 202]' {U}\n"
                         f"curl -s -X PUT -H 'Authorization: Bearer [CREDENTIAL 202]' -d b {U}")

    def test_read_before_write_takes_the_first_write(self):
        f = writeback.read_before_write
        self.assertEqual(f([(10, "read", "name"), (50, "write", "name")]), (10, "name"))
        self.assertIsNone(f([(10, "write", "name"), (50, "read", "name"), (90, "write", "name")]))
        self.assertIsNone(f([(10, "other", "name"), (50, "write", "name")]))
        self.assertIsNone(f([(10, "read", "call")]))
        self.assertEqual(f([(5, "other", "call"), (10, "read", "call"), (50, "write", "name"), (60, "read", "name")]), (10, "call"))


class LinkTests(Base):
    """W3 to W5: which earlier write a write-back record is paired with."""

    def test_the_latest_earlier_write_by_another_actor(self):
        s = self.load([(1, put(201)), (3, put(202)), (5, rw(202))])
        rows, summ = writeback.for_session(s)
        self.assertEqual([(r["write_id"], r["write_back_id"], r["from"], r["to"]) for r in rows], [("R1", "R3", "[CREDENTIAL 201]", "[CREDENTIAL 202]")])
        s = self.load([(5, rw(202)), (9, put(201))])
        rows, summ = writeback.for_session(s)
        self.assertEqual(rows, [])
        self.assertEqual((summ["write_back"], summ["not_listed"]["no_earlier_write_by_another_actor"]), (1, 1))

    def test_an_actors_own_earlier_write_is_never_the_sender(self):
        # actors named by the record's own field, no credential in the text (so R23a plays no part)
        p_ = f"const res = await fetch('{U}', {{method: 'PUT', body: \"x\\n\"}});\nconsole.log(res.status);"
        rw_ = (f"const u = '{U}';\nconst cur = await (await fetch(u)).text();\n"
               "const res = await fetch(u, {method: 'PUT', body: cur + \"more\\n\"});\nconsole.log(res.status);")
        p = os.path.join(self.d, "named.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            for i, (m, a, text) in enumerate([(1, "alice", p_), (3, "bob", p_), (5, "bob", rw_), (7, "bob", rw_)]):
                f.write(json.dumps({"id": f"R{i + 1}", "kind": "payload", "parent": None, "actor": a, "time": T(m), "text": text}) + "\n")
        s = Session()
        s.load(p, SHIPPED)
        rows, summ = writeback.for_session(s)
        self.assertEqual([(r["write_id"], r["write_back_id"], r["from"], r["to"], r["to_kind"]) for r in rows], [("R1", "R3", "alice", "bob", "named")])
        self.assertEqual((summ["write_back"], summ["not_listed"]["repeat"]), (2, 1))

    def test_undated_repeat_and_already_counted(self):
        s = self.load([(1, put(201)), (5, put(203)), (None, rw(202))])
        self.assertEqual([o[4] is None for o in s.op_list], [False, False, True])
        rows, summ = writeback.for_session(s)
        self.assertEqual((rows, summ["not_listed"]["undated"], summ["write_back"]), ([], 1, 1))
        # two write-backs by one actor after the same write: one row
        rows, summ = writeback.for_session(self.load([(1, put(201)), (5, rw(202, "a")), (6, rw(202, "b"))]))
        self.assertEqual([(r["write_id"], r["write_back_id"]) for r in rows], [("R1", "R2")])
        self.assertEqual((summ["write_back"], summ["not_listed"]["repeat"]), (2, 1))
        # the actor already read that write in a record of its own: that delivery is counted, so it is not listed again
        s = self.load([(1, put(201)), (3, get(202)), (5, rw(202))])
        self.assertEqual([(d["write_id"], d["read_id"]) for d in s.flow["_deliveries"]], [("R1", "R2")])
        rows, summ = writeback.for_session(s)
        self.assertEqual((rows, summ["not_listed"]["already_counted"], summ["write_back"]), ([], 1, 1))

    def test_equal_times_take_only_a_write_earlier_in_the_input(self):
        rows, summ = writeback.for_session(self.load([(5, rw(202, "a")), (5, rw(203, "b"))]))
        self.assertEqual([(r["write_id"], r["write_back_id"]) for r in rows], [("R1", "R2")])
        self.assertEqual(summ["not_listed"]["no_earlier_write_by_another_actor"], 1)

    def chain(self):
        return self.load([(1, rw(201, "a")), (5, rw(202, "b")), (7, rw(203, "c"))])

    def test_same_program_is_flagged_not_dropped(self):
        rows, summ = writeback.for_session(self.chain())
        self.assertEqual([(r["write_id"], r["write_back_id"], r["same_program"]) for r in rows], [("R1", "R2", True), ("R2", "R3", True)])
        self.assertEqual((summ["possible"], summ["possible_same_program"], summ["possible_between_named_actors"]), (2, 2, 2))

    def test_the_books_balance_and_the_order_is_fixed(self):
        s = self.load([(1, rw(201, "a")), (5, rw(202, "b")), (7, rw(203, "c")), (8, rw(202, "d")), (9, get(204)), (10, rw(204, "e")), (11, put(205))])
        rows, summ = writeback.for_session(s)
        self.assertEqual(summ["write_back"], summ["possible"] + sum(summ["not_listed"].values()))
        self.assertEqual(summ["possible"], len(rows))
        self.assertGreater(len(rows), 2)
        key = lambda d: (d["write_back_time"], d["write_time"], d["write_back_id"], d["write_id"], d["channel"])
        self.assertEqual(rows, sorted(rows, key=key))
        counted = {(d["write_id"], d["to"]) for d in s.flow["_deliveries"]}
        self.assertTrue(counted)
        self.assertFalse(counted & {(d["write_id"], d["to"]) for d in rows})
        # the operations in another order give the same list
        again = writeback.possible(s.events, s.pack, s.rec, s.res, ops=list(reversed(s.op_list)), counted=s.flow["_deliveries"])
        self.assertEqual(json.dumps(again, sort_keys=True), json.dumps([rows, summ], sort_keys=True))

    def test_a_record_that_lists_the_writers_token_is_not_paired_with_it(self):
        # R23a, as for a counted delivery: a loop over a list of tokens that holds the writer's own is one actor's doing
        text = rw(202) + "\nconst others = ['[CREDENTIAL 201]'];"
        rows, summ = writeback.for_session(self.load([(1, put(201)), (5, text)]))
        self.assertEqual((rows, summ["not_listed"]["no_earlier_write_by_another_actor"]), ([], 1))


class RuleAgreementTests(Base):
    def test_touches_agree_with_the_counted_operation_on_the_bundled_swarms(self):
        """The name walk is repeated here outside messages.py: where the rule counts a write, the walk must find a
        write, and where it counts a read, none."""
        for name, n in (("demo_swarm", 300), ("benign_swarm", 30)):
            s = Session()
            s.load(os.path.join(PKG, "samples", name), "auto")
            chans = messages.compile_channels(s.pack)
            names = {c[0] for c in chans}
            seen = 0
            for o in s.op_list:
                if o[0].split(":", 1)[0] not in names or o[1] not in ("write", "read"):
                    continue
                t = writeback.touches(s.by_id[o[6]].text, chans).get(o[0])
                self.assertTrue(t, (name, o[6], o[0]))
                self.assertEqual(any(x[1] == "write" for x in t), o[1] == "write", (name, o[6], o[0], t))
                seen += 1
            self.assertGreater(seen, n, name)
            # neither bundled swarm has a write-back record: no row, and the Gaps tab shows no card
            rows, summ = writeback.for_session(s)
            self.assertEqual((rows, summ["write_back"], summ["possible"]), ([], 0, 0), name)

    def test_computing_the_list_changes_nothing_counted(self):
        s = self.load(THREE + [(12, rw(204, "more"))])
        dump = lambda: json.dumps([s.flow, s.rec.get("_op_how") and sorted(map(str, s.rec["_op_how"].items())), s.op_list, s.summary()["flow"]],
                                  sort_keys=True, default=str)
        before = dump()
        rows, _ = writeback.for_session(s)
        self.assertTrue(rows)
        self.assertEqual(dump(), before)
        # as `flow` calls it, without the operations: the same list, and still nothing changed
        self.assertEqual(writeback.possible(s.events, s.pack, s.rec, s.res, counted=s.flow["_deliveries"])[0], rows)
        self.assertEqual(dump(), before)
        self.assertNotIn("possible_write_back", s.summary()["flow"])
        self.assertNotIn("possible_write_back", s.flow)
        self.assertIs(writeback.for_session(s), writeback.for_session(s))


class CliTests(Base):
    DELIVERIES_HEADER = ["channel", "from", "from_kind", "to", "to_kind", "write_id", "read_id", "write_time", "read_time", "latency_h", "time_source"]

    def flow(self, recs, name):
        out, err = io.StringIO(), io.StringIO()
        o = os.path.join(self.d, name)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            cli.main(["flow", self.trace(recs, name + ".jsonl"), "--pack", SHIPPED, "--out", o])

        def read(name):
            with open(os.path.join(o, name), newline="", encoding="utf-8") as f:
                return list(csv.reader(f))
        with open(os.path.join(o, "flow.json"), encoding="utf-8") as f:
            fj = json.load(f)
        with open(os.path.join(o, "index.html"), encoding="utf-8") as f:
            page = f.read()
        return out.getvalue(), read("deliveries.csv"), read(writeback.CSV_NAME), fj, page

    def test_flow_writes_a_separate_file(self):
        out, dels, poss, fj, page = self.flow(THREE, "wb")
        self.assertEqual(dels[0], self.DELIVERIES_HEADER)
        self.assertEqual([r[5:7] for r in dels[1:]], [["R2", "R3"]])
        self.assertEqual(poss[0], writeback.CSV_COLUMNS)
        self.assertNotEqual(poss[0], dels[0])
        self.assertNotIn("read_id", poss[0])
        self.assertEqual(len(poss), 2)
        row = dict(zip(poss[0], poss[1]))
        self.assertEqual((row["status"], row["write_id"], row["write_back_id"], row["read_seen"], row["same_program"], row["time_source"]),
                         ("possible, not counted", "R1", "R2", "name", "False", "trace"))
        self.assertEqual(fj["deliveries"], 1)
        wb = fj["possible_write_back"]
        self.assertEqual((wb["possible"], wb["write_back"], wb["write_operations"], wb["counted"], wb["file"]), (1, 1, 2, False, "possible_write_back.csv"))
        self.assertEqual(wb["note"], writeback.NOTE)
        self.assertIn("counts as a write only", page)
        self.assertIn("rest on a heuristic and are in none of the numbers on this page", page)
        # the JSON printed first is what it was; the new line comes after `page:`
        head, tail = out[:out.index("page:")], out[out.index("page:"):]
        self.assertEqual(json.loads(head)["deliveries"], 1)
        self.assertNotIn("possible", head)
        self.assertIn("possible deliveries into write-back records (not counted, not in deliveries.csv): 1 -> ", tail)
        self.assertTrue(tail.rstrip().endswith(writeback.CSV_NAME))

    def test_flow_on_a_trace_without_a_write_back_record(self):
        out, dels, poss, fj, page = self.flow([(1, put(201)), (5, get(202)), (6, put(202, "both")), (9, get(203))], "plain")
        self.assertEqual(len(dels), 3)
        self.assertEqual(poss, [writeback.CSV_COLUMNS])                 # the file is written, with its header only
        self.assertEqual((fj["possible_write_back"]["possible"], fj["possible_write_back"]["write_back"]), (0, 0))
        self.assertNotIn("counts as a write only", page)
        self.assertNotIn("possible deliveries", out)
        self.assertTrue(out.rstrip().splitlines()[-1].startswith("page: "))

    def test_every_flow_json_key_of_before_is_still_there_with_its_value(self):
        s = self.load(THREE)
        out, dels, poss, fj, page = self.flow(THREE, "keys")
        public = json.loads(json.dumps({k: v for k, v in messages.message_flow(s.events, s.pack, s.rec, s.res).items() if not k.startswith("_")}))
        # "coverage": the pack-coverage report (coverage.py), a key added after this list; like it, beside the count
        self.assertEqual({k: v for k, v in fj.items() if k not in ("possible_write_back", "order_clock", "coverage")}, public)
        self.assertEqual(sorted(set(fj) - set(public)), ["coverage", "order_clock", "possible_write_back"])

    def test_the_csv_says_when_times_are_positions_in_the_file(self):
        s = self.load(THREE)
        rows, _ = writeback.for_session(s)
        p = os.path.join(self.d, "clock.csv")
        writeback.write_csv(p, rows, clocked=True)
        with open(p, newline="", encoding="utf-8") as f:
            got = list(csv.DictReader(f))
        self.assertEqual([r["time_source"] for r in got], ["order_clock"])


class RouteTests(Base):
    def test_route_is_registered_and_says_not_counted(self):
        get, post = extensions.routes()
        self.assertIs(get["writeback"], writeback.GET["writeback"])
        self.assertNotIn("writeback", post)
        s = self.load(THREE)
        state = {"session": s}
        r = get["writeback"](state, {})
        self.assertIs(r["counted"], False)
        self.assertIs(r["summary"]["counted"], False)
        self.assertIn("Not counted", r["note"])
        self.assertIn("heuristic", r["note"])
        self.assertEqual((r["total"], r["offset"], r["rows"][0]["write_back_id"], r["rows"][0]["status"]), (1, 0, "R2", "possible, not counted"))
        json.dumps(r)
        # the smoke test's usual parameters are accepted; a filter that matches nothing leaves the summary as it is
        self.assertEqual(get["writeback"](state, {"q": "credential 202", "id": "R1", "actor": "x"})["total"], 1)
        none = get["writeback"](state, {"q": "zzz-none"})
        self.assertEqual((none["total"], none["rows"], none["summary"]), (0, [], r["summary"]))
        self.assertEqual(get["writeback"](state, {"offset": "1"})["rows"], [])
        self.assertEqual(len(get["writeback"](state, {"limit": "0"})["rows"]), 1)          # clamped to 1..1000
        for bad in ({"limit": "x"}, {"offset": "1.5"}):
            with self.assertRaises(ValueError):
                get["writeback"](state, bad)
        for empty in ({}, {"session": None}, {"session": Session()}):
            with self.assertRaises(LookupError):
                get["writeback"](empty, {})

    def test_the_note_says_what_it_is(self):
        n = writeback.NOTE
        for must in ("Not counted", "must not be added to the delivery count", "This is a heuristic", "in no delivery count, pair or chart and not in deliveries.csv",
                     "carries no write verb (POST, PUT, PATCH, DELETE, MKCOL, PROPPATCH, COPY, MOVE, LOCK, UNLOCK in any form the tool knows)",
                     "is not a HEAD or OPTIONS", "A call named .get that is passed the address in a variable is taken for a request only when it shows one",
                     "a lookup such as seen.get(url) is not", "a lookup on an object that is named like a client still is",
                     "does not see whether that request was sent, whether it succeeded or what it returned"):
            self.assertIn(must, n)
        self.assertNotIn("chart or export", n)         # the rows are in an export: possible_write_back.csv
        self.assertEqual(writeback.CSV_COLUMNS[0], "status")
        self.assertEqual(writeback.STATUS, "possible, not counted")

    def test_the_gaps_tab_asks_for_the_list_and_labels_it(self):
        with open(os.path.join(PKG, "app", "views", "gaps.js"), encoding="utf-8") as f:
            src = f.read()
        for must in ('cached("/api/x/writeback?limit=200")', 'id="wbCard"', "Possible messages into write-back records (not counted)",
                     "A heuristic:", "Do not add them to the message count.", "wb.summary.write_back > 0"):
            self.assertIn(must, src)
        self.assertNotIn("chart or export", src)
        # "same program" stands in the first cell, which a 1280 px window shows without scrolling the table sideways
        self.assertIn("[`${ent.actor(o.from)}${o.same_program ? '<br><span class=\"muted small wbsame\"", src)
        self.assertEqual(src.count("same program</span>"), 1)
        with open(os.path.join(PKG, "app", "app.css"), encoding="utf-8") as f:
            self.assertIn("#wbCard .ent.place{display:inline;white-space:normal;overflow-wrap:anywhere}", f.read())      # six columns fit 690 px
        # the Overview's button to this card scrolls to it once it is filled
        self.assertIn('if (wanted) { host.scrollIntoView({ block: "start" });', src)
        self.assertIn("const wanted = S.openWriteback;", src)
        # an export made without a browser holds the request the tab makes
        self.assertIn("/api/x/writeback?limit=200", export_static.baseline_requests({}))


if __name__ == "__main__":
    unittest.main()
