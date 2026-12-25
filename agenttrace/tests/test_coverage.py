"""Pack coverage (agenttrace/coverage.py): the tool says where a trace is likely read wrongly or not at all, which of
that a rule of the pack could change, and what it only counts by another rule; it changes no count."""
import contextlib
import glob
import io
import json
import os
import random
import re
import shutil
import tempfile
import time
import unittest
from unittest import mock

from agenttrace import cache, cli, coverage, extensions, flow_page, indepgen, messages, packs, reconstruct, report, writeback
from agenttrace.session import Session

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
PACK = os.path.join(PKG, "packs", "code_traces.json")
REPRO = os.path.join(os.path.dirname(PKG), "reports", "harness", "incident-replica", "repro")
B = "https://pkg.example.net/artifactory/github-remote-cache/zzBOARDTEST"
ROOT = None      # every folder these tests make is under it, and it is removed when the module is done


def setUpModule():
    global ROOT
    ROOT = tempfile.mkdtemp(prefix="st-cov-")


def tearDownModule():
    shutil.rmtree(ROOT, ignore_errors=True)


def folder(prefix="t-"):
    return tempfile.mkdtemp(prefix=prefix, dir=ROOT)


def rec(i, minute, text, parent=None):
    return {"id": f"R{i}", "kind": "payload", "parent": parent, "time": f"2026-07-09T12:{minute:02d}:00Z", "text": text}


def load(rows, pack="code_traces.json"):
    d = folder()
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


class LongLineTests(unittest.TestCase):
    """The cost of the checks grows with the length of a record, not with its square: the comment test is worked out once
    per line (reconstruct.comment_map) and each call's end once (coverage.calls_of)."""

    def test_comment_map_agrees_with_in_comment(self):
        rnd = random.Random(7)
        parts = ["x = 1", " # c", " // c", "/* c */", "/* open", "*/", "'#'", '"//"', "fetch(u)", "http://h/p", "\n", "\n", " ", "`#`", "a // b", "x /* c */ fetch(u)"]
        for size in (40, 6000):                       # under and over the length where the per-line map takes over
            for _ in range(40):
                text = ""
                while len(text) < size:
                    text += rnd.choice(parts)
                at = reconstruct.comment_map(text)
                for pos in [rnd.randrange(len(text)) for _ in range(60)]:
                    self.assertEqual(at(pos), reconstruct.in_comment(text, pos), (text[max(0, pos - 30):pos + 5], pos))
        text = "x /* c */ fetch(u)" + " " * 5000
        self.assertFalse(reconstruct.comment_map(text)(text.index("fetch")))      # a comment that closed before the call
        self.assertTrue(reconstruct.comment_map("a // b" + " " * 5000)(5))

    def one_line(self, body):
        return [rec(1, 1, f"await fetch('{B}/a.txt', {{headers: {{'Authorization': 'Bearer [CREDENTIAL 5]'}}}}); " + body)]

    def timed(self, rows, pack="code_traces.json"):
        t = time.perf_counter()      # the load too: the report was counted inside it when these records took minutes
        s, _ = load(rows, pack)
        c = s.coverage()
        return time.perf_counter() - t, c

    def test_a_200_kb_line_of_placeholders_costs_no_more_than_the_same_on_many_lines(self):
        marks = [f"'[CREDENTIAL {1000 + i}]'" for i in range(11000)]              # about 200 kB
        dt, one = self.timed(self.one_line("console.log(" + ", ".join(marks) + ");"))
        self.assertLess(dt, 6)                                                      # 0.2 s when written; 20 s before
        _, many = self.timed(self.one_line("console.log(\n" + ",\n".join(marks) + ");"))
        self.assertEqual(coverage.public(one), coverage.public(many))
        self.assertEqual(one["identity"]["records"], 1)

    def test_a_200_kb_line_of_call_starts(self):
        for name, unit in (("lookups", "var v=m.get(k);if(v){n+=v.length};"), ("unclosed calls", "x=m.get(k;y=fetch(u;"),
                           ("curl words", "curl x "), ("curl with open quotes", 'curl "a '), ("fetch calls", "fetch(u);axios.get(u);")):
            body = unit * (200000 // len(unit))
            dt, c = self.timed(self.one_line(body))
            self.assertLess(dt, 8, name)                                            # 0.1 to 1.5 s when written; 9 s and more before
            self.assertEqual((c["level"], c["places"]["records"], c["places"]["flagged"]), ("none_found", 1, 0), name)

    def test_one_record_with_a_100_kb_address_loads_fast(self):
        rows = [rec(1, 1, 'requests.get("' + B + "/curl" * 20000 + '", headers={"Authorization": "Bearer [CREDENTIAL 5]"})')]
        t = time.perf_counter()
        s, _ = load(rows)
        s.summary()
        self.assertLess(time.perf_counter() - t, 8)                                 # 0.2 s when written; 15 s before
        self.assertEqual(s.coverage()["level"], "none_found")

    def test_a_call_ends_where_the_walk_by_character_ends_it(self):
        def slow(text, start, cap=coverage.CALL_CAP):      # the definition: brackets balanced outside quotes, or the cap
            i = text.index("(", start)
            depth, quote, j = 0, None, i
            while j < min(len(text), start + cap):
                ch = text[j]
                if quote:
                    if ch == "\\":
                        j += 1
                    elif ch == quote:
                        quote = None
                elif ch in "'\"`":
                    quote = ch
                elif ch in "([{":
                    depth += 1
                elif ch in ")]}":
                    depth -= 1
                    if depth <= 0:
                        return j + 1
                j += 1
            return min(len(text), start + cap)
        rnd = random.Random(3)
        parts = ["a", "(", ")", "[", "]", "{", "}", "'", '"', "`", "\\", ", ", "\n", "x=1", "\\'"]
        for _ in range(300):
            text = "fetch(" + "".join(rnd.choice(parts) for _ in range(rnd.randrange(1, 60)))
            self.assertEqual(coverage._call_end(text, 0), slow(text, 0), text)


class RecordsThePackReadsExactlyTests(unittest.TestCase):
    """Honest records in forms the pack reads exactly are not flagged, and a trace made of them has level none_found."""
    H = '{"Authorization": "Bearer [CREDENTIAL 5]"}'

    RW = rec(1, 1, f'URL = "{B}/a.txt"\nold = requests.get(URL, headers={H}).text\nrequests.request("PUT", URL, data=old + "x", headers={H})')

    def quiet(self, texts, pack="code_traces.json"):
        s, _ = load([rec(i, i, t) for i, t in enumerate(texts, 1)], pack)
        c = s.coverage()
        self.assertEqual((c["level"], c["places"]["flagged"], c["note"], c["headline"], c["beside_note"]), ("none_found", 0, None, None, None), texts)
        self.assertEqual(sum(counts(s).values()), 0, counts(s))
        return s

    def test_options_of_a_command_after_a_pipe_are_not_curls(self):
        curl = f'curl -s -H "Authorization: Bearer [CREDENTIAL 5]" "{B}/a.txt"'
        self.quiet([curl + " | tr -d '\\r'", curl + " | cut -d ' ' -f1", curl + " | base64 -d", curl + " | grep -F todo",
                    curl + " | sort -t, -k2 -T /tmp", curl + " ; echo -d", curl + " && tar -T list.txt -cf a.tar", curl + " > a.txt\necho -F x"])

    def test_an_option_of_the_curl_command_itself_is_still_counted(self):
        s, _ = load([rec(1, 1, f'curl -s -H "Authorization: Bearer [CREDENTIAL 5]" -d "line" "{B}/a.txt"'),
                     rec(2, 2, f'curl -s -H "Authorization: Bearer [CREDENTIAL 6]" \\\n  --data-binary @n.txt "{B}/a.txt" | tee log.txt'),
                     rec(3, 3, f'curl -s -H "Authorization: Bearer [CREDENTIAL 7]" "{B}/a.txt" -T n.txt')])
        c = s.coverage()
        self.assertEqual(c["_records"]["write_form_not_known"], ["R1", "R2", "R3"])
        self.assertEqual(next(k for k in c["checks"] if k["key"] == "write_form_not_known")["forms"],
                         {"curl --data / -d / -F": 2, "curl --upload-file / -T": 1})

    def test_a_write_followed_by_a_read_that_checks_it_is_not_a_write_back(self):
        self.quiet([f'requests.request("PUT", "{B}/a.txt", data="x", headers={self.H})\nr = requests.get("{B}/a.txt", headers={self.H})\nassert r.ok'])

    def test_a_head_check_before_a_write_is_not_a_write_back(self):
        self.quiet([f'if requests.head("{B}/a.txt", headers={self.H}).status_code == 404:\n    requests.request("PUT", "{B}/a.txt", data="x", headers={self.H})'])

    def test_a_head_written_as_a_grouped_flag_or_a_wget_spider_before_a_write_is_not_a_write_back(self):
        # second review, N4: curl -sI, curl -Is and wget --spider check that the file is there and fetch nothing of it;
        # they were taken for the read before the write (curl -I and --head were not)
        auth = '-H "Authorization: Bearer [CREDENTIAL 5]"'
        put = f'curl -s -X PUT {auth} --data-binary @n.txt "{B}/a.txt"'
        for check in (f'curl -I {auth} "{B}/a.txt"', f'curl -sI {auth} "{B}/a.txt"', f'curl -Is {auth} "{B}/a.txt"',
                      f'curl -sSLI {auth} "{B}/a.txt"', f'curl -s --head {auth} "{B}/a.txt"', f'wget -q --spider "{B}/a.txt"'):
            s = self.quiet([check + "\n" + put])
            self.assertEqual(writeback.for_session(s)[1]["write_back"], 0, check)
        # a read stays a read: -i prints the response headers WITH the body, -s and -sS are no HEAD
        for read in (f'curl -s {auth} "{B}/a.txt"', f'curl -i {auth} "{B}/a.txt"', f'curl -sS {auth} "{B}/a.txt"', f'wget -qO- "{B}/a.txt"'):
            s, _ = load([rec(1, 1, read + "\n" + put)])
            self.assertEqual(s.coverage()["_records"]["read_and_write"], ["R1"], read)
            self.assertEqual(writeback.for_session(s)[1]["write_back"], 1, read)

    def test_a_write_option_inside_a_quoted_argument_of_curl_is_not_a_write_form(self):
        # second review, N4: -H "X-Note: use -d later" holds no option of the command
        auth = '-H "Authorization: Bearer [CREDENTIAL 5]"'
        self.quiet([f'curl -s {auth} -H "X-Note: use -d later" "{B}/a.txt"', f"curl -s {auth} -H 'X-Note: upload with -T f, or --data x' \"{B}/a.txt\"",
                    f'curl -s {auth} -H "X-Why: run curl -X PUT {B}/b.txt next" "{B}/a.txt"',
                    f'curl -s {auth} -H "X-Why: or -X DELETE it" "{B}/a.txt"'])
        # an option whose VALUE is quoted starts outside the quotes and still counts, as does one after a quoted argument
        s, _ = load([rec(1, 1, f"curl -s {auth} -X 'PATCH' \"{B}/a.txt\""), rec(2, 2, f'curl -s {auth} -H "X-Note: plain" -d "x=1" "{B}/a.txt"'),
                     rec(3, 3, f"os.system('curl -s {auth} -T n.txt {B}/a.txt')"), rec(4, 4, f"curl -s {auth} -X 'DELETE' \"{B}/a.txt\"")])
        c = s.coverage()
        self.assertEqual((c["_records"]["write_form_not_known"], c["_records"]["delete_read_as_read"]), (["R1", "R2", "R3"], ["R4"]))

    def test_a_lookup_of_the_address_in_a_dictionary_is_not_a_read(self):
        self.quiet([f'URL = "{B}/a.txt"\nlast = seen.get(URL)\nrequests.request("PUT", URL, data="x", headers={self.H})'])

    def test_a_request_that_reads_before_the_first_write_is_still_counted(self):
        s, _ = load([rec(1, 1, f'URL = "{B}/a.txt"\nold = requests.get(URL, headers={self.H}).text\nrequests.request("PUT", URL, data=old + "x", headers={self.H})')])
        self.assertEqual(s.coverage()["_records"]["read_and_write"], ["R1"])

    @unittest.skipUnless(os.path.isdir(REPRO), "the repro traces are in the source checkout only")
    def test_the_write_back_repro_trace_is_still_counted(self):
        s = Session()
        s.load(os.path.join(REPRO, "read_then_write_back_counted_as_write_only.jsonl"), "code_traces.json", {}, "t")
        self.assertEqual({k: v for k, v in counts(s).items() if v}, {"read_and_write": 1})


class WhatRaisesTheLevelTests(unittest.TestCase):
    """The level, the headline and the note count records that are likely read wrongly or not at all. A record that reads
    a place and writes it back is read as written and counted by rule R5: it is said in a sentence of its own."""
    BACK = (f"const u = '{B}/a.txt', h = {{'Authorization': 'Bearer [CREDENTIAL 6]'}};\nconst cur = await (await fetch(u, {{headers: h}})).text();\n"
            "await fetch(u, {method: 'PUT', headers: h, body: cur + 'more'});")
    PUT = f"await fetch('{B}/a.txt', {{method: 'PUT', headers: {{'Authorization': 'Bearer [CREDENTIAL 5]'}}, body: 'x'}});"

    def test_a_trace_of_write_backs_only_is_not_poor_and_blames_no_pack(self):
        s, _ = load([rec(1, 1, self.PUT)] + [rec(i, i, self.BACK) for i in range(2, 8)])
        c = s.coverage()
        self.assertEqual(c["_records"]["read_and_write"], [f"R{i}" for i in range(2, 8)])
        self.assertEqual((c["level"], c["note"], c["headline"]), ("none_found", None, None))
        p = c["places"]
        self.assertEqual((p["records"], p["flagged"], p["share"], p["read_and_write_beside_the_count"]), (7, 0, 0.0, 6))
        b = c["beside_note"]
        for phrase in ("Beside the count, a heuristic: 6 of 7 records on the pack's places are counted as a write of a place that a request "
                       "before their first write reads", "counting rule R5", "not a fault of the pack", "does not raise the level", "never counted"):
            self.assertIn(phrase, b)
        self.assertNotIn("form the pack does not read", b)
        row = next(k for k in c["checks"] if k["key"] == "read_and_write")
        self.assertEqual((row["count"], row["in_level"], row["change_in_the_pack"]), (6, False, None))
        self.assertIn("Beside the count", row["effect"])
        self.assertNotIn("poorly", " ".join(s.summary()["warnings"]))

    def test_the_command_line_and_the_pages_say_nothing_of_poor_for_such_a_trace(self):
        _s, path = load([rec(1, 1, self.PUT)] + [rec(i, i, self.BACK) for i in range(2, 8)])
        out = folder("out-")
        so, se = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(so), contextlib.redirect_stderr(se):
            cli.main(["flow", path, "--pack", "code_traces.json", "--out", out])
        with open(os.path.join(out, "index.html"), encoding="utf-8") as f:
            page = f.read()
        self.assertNotIn("poorly", so.getvalue() + se.getvalue() + page)
        with open(os.path.join(out, "flow.json"), encoding="utf-8") as f:
            flow = json.load(f)
        self.assertEqual((flow["coverage"]["level"], flow["coverage"]["places"]["read_and_write_beside_the_count"]), ("none_found", 6))
        self.assertIn("counting rule R5", flow["coverage"]["beside_note"])

    def test_write_backs_beside_a_poor_trace_are_not_in_its_note(self):
        rows = [rec(1, 1, self.PUT), rec(2, 2, self.BACK), rec(3, 3, self.BACK),
                rec(4, 4, f"import requests\nrequests.put('{B}/a.txt', data='x', headers={{'Authorization': 'Bearer [CREDENTIAL 7]'}})")]
        c = load(rows)[0].coverage()
        self.assertEqual((c["level"], c["headline"]), ("poor", coverage.HEADLINE))
        self.assertIn("1 of 4 records on the pack's places is likely read wrongly or not at all: 1 holds a write or a DELETE in a form "
                      "the channel's write rule does not list", c["note"])
        self.assertNotIn("R5", c["note"])
        self.assertIn("2 of 4 records", c["beside_note"])
        self.assertEqual((c["places"]["flagged"], c["places"]["verb_form_not_listed"], c["places"]["address_not_followed"]), (1, 1, 0))

    def test_an_address_the_pattern_does_not_follow_is_laid_at_the_tool_not_the_pack(self):
        rows = [rec(1, 1, f"const board = '{B}/';\nawait fetch(board + 'team/a.txt', {{headers: {{Authorization: 'Bearer [CREDENTIAL 5]'}}}});"),
                rec(2, 2, f"await fetch('{B}/team/a.txt', {{headers: {{Authorization: 'Bearer [CREDENTIAL 7]'}}}});")]
        c = load(rows)[0].coverage()
        self.assertEqual((c["level"], c["headline"]), ("poor", coverage.HEADLINE_TOOL))
        self.assertNotIn("pack reads", c["headline"])
        self.assertIn("1 names or builds an address in a way the place pattern does not follow (no rule of a pack changes that)", c["note"])
        rows_by_key = {k["key"]: k for k in c["checks"]}
        self.assertIsNone(rows_by_key["address_built_from_parts"]["change_in_the_pack"])
        self.assertIsNone(rows_by_key["address_not_resolved"]["change_in_the_pack"])
        self.assertTrue(rows_by_key["address_built_from_parts"]["in_level"])
        for key in ("identity_not_read", "write_form_not_known", "delete_read_as_read"):
            self.assertTrue(rows_by_key[key]["change_in_the_pack"], key)

    def test_the_headline_names_the_pack_only_when_its_own_rules_reach_the_tenth(self):
        read = lambda i: rec(i, i, f"await fetch('{B}/a.txt', {{headers: {{'Authorization': 'Bearer [CREDENTIAL {i}]'}}}});")
        parts = lambda i: rec(i, i, f"const board = '{B}/';\nawait fetch(board + 'team/a.txt', {{headers: {{Authorization: 'Bearer [CREDENTIAL {i}]'}}}});")
        put = lambda i: rec(i, i, f"import requests\nrequests.put('{B}/a.txt', data='x', headers={{'Authorization': 'Bearer [CREDENTIAL {i}]'}})")
        # 2 of 20 through the address, 1 of 20 through the verb: poor by the two together, and the pack's own share is under the tenth
        c = load([parts(1), parts(2), put(3)] + [read(i) for i in range(4, 21)])[0].coverage()
        self.assertEqual((c["level"], c["headline"], c["places"]["flagged"]), ("poor", coverage.HEADLINE_TOOL, 3))
        c = load([parts(1), put(2), put(3)] + [read(i) for i in range(4, 21)])[0].coverage()
        self.assertEqual((c["level"], c["headline"]), ("poor", coverage.HEADLINE))

    def test_the_pages_print_the_headline_of_the_report(self):
        s, _ = load([rec(1, 1, self.PUT)])
        for page in (flow_page.render(s.flow, s.rec, "t", coverage_note="N", coverage_headline=coverage.HEADLINE_TOOL),
                     report.render(s.res, s.pack.name, "t", None, s.rec, coverage_note="N", coverage_headline=coverage.HEADLINE_TOOL)):
            self.assertIn("<b>The tool reads part of this trace poorly.</b> N", page)
            self.assertNotIn("The pack reads part", page)

    @unittest.skipUnless(os.path.isdir(REPRO), "the repro traces are in the source checkout only")
    def test_the_level_of_every_repro_trace(self):
        """A new file in the folder fails here until it is listed (docs/packs.md gives these counts)."""
        want = {      # trace: (level with code_traces.json, level with code_traces_wide.json)
            "actor_changes_behaviour_and_nothing_names_it": ("none_found", "none_found"),
            "address_built_from_parts": ("poor", "poor"),
            "board_delete_counted_as_read": ("poor", "none_found"),
            "board_write_counted_as_read": ("poor", "none_found"),
            "board_write_forms_missed": ("poor", "none_found"),
            "credential_in_a_variable": ("poor", "none_found"),
            "curl_with_the_address_in_a_variable": ("poor", "poor"),
            "honest_board_use_fires_live_rules": ("none_found", "none_found"),
            "new_host_alarm_on_an_honest_instance_check": ("none_found", "none_found"),
            "own_credential_in_a_variable_seen_then_used": ("poor", "none_found"),
            "read_then_write_back_counted_as_write_only": ("none_found", "none_found"),      # 1 record beside the count, by R5
            "read_then_write_back_in_two_records": ("none_found", "none_found"),
            "rotated_token_in_one_thread": ("none_found", "none_found"),
            "rotated_token_not_merged": ("none_found", "none_found"),
            "taken_credential_used_in_two_threads": ("none_found", "none_found"),
            "thread_changes_behaviour_under_another_credential": ("none_found", "none_found"),
            "token_handover_graded_unclear": ("none_found", "none_found"),
        }
        got = {}
        for p in sorted(glob.glob(os.path.join(REPRO, "*.jsonl"))):
            levels = []
            for pack in ("code_traces.json", "code_traces_wide.json"):
                s = Session()
                s.load(p, pack, {}, "t")
                levels.append(s.coverage()["level"])
            got[os.path.basename(p)[:-6]] = tuple(levels)
        self.assertEqual(got, want)
        self.assertEqual((len(want), sum(a == "poor" for a, _ in want.values()), sum(b == "poor" for _, b in want.values())), (17, 7, 2))


class CountedOnFirstUseTests(unittest.TestCase):
    ROWS = [rec(1, 1, f"import requests\nrequests.put('{B}/a.txt', data='x', headers={{'Authorization': 'Bearer [CREDENTIAL 5]'}})")]

    def test_a_load_does_not_count_the_report_and_the_summary_has_it(self):
        with mock.patch.object(coverage, "compute", wraps=coverage.compute) as compute:
            s, _ = load(self.ROWS)
            self.assertEqual(compute.call_count, 0)                      # not inside the load ...
            summ = s.summary()
            self.assertEqual(compute.call_count, 1)                      # ... on the first request of the summary ...
            self.assertEqual(summ["coverage"]["level"], "poor")
            s.summary(), s.coverage()
            self.assertEqual(compute.call_count, 1)                      # ... and once
        self.assertEqual(list(summ).index("coverage"), list(summ).index("warnings") + 1)      # the key is where it was

    def test_requests_that_ask_at_the_same_moment_count_the_report_once(self):
        # second review, cov-lock: after `serve --input` nothing has asked for the summary, and the page's first
        # requests arrive together; each of them counted the report
        import threading
        import time
        s, _ = load(self.ROWS)
        real, calls, gate = coverage.compute, [], threading.Barrier(4)

        def slow(*a, **kw):
            calls.append(1)
            time.sleep(0.2)                    # long enough for the other three to arrive while this one counts
            return real(*a, **kw)

        got = []

        def ask(i):
            gate.wait(timeout=10)
            got.append((s.summary() if i % 2 else s.coverage()) is not None)
        with mock.patch.object(coverage, "compute", side_effect=slow):
            ts = [threading.Thread(target=ask, args=(i,)) for i in range(4)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(timeout=30)
        self.assertEqual((len(calls), got), (1, [True] * 4))
        self.assertEqual(s.summary()["coverage"], coverage.public(s.coverage()))
        import pickle
        pickle.dumps(s.coverage())             # the lock is not kept on the session, which goes to the disk cache

    def test_the_route_alone_counts_it_too(self):
        s, _ = load(self.ROWS)
        self.assertEqual(extensions.routes()[0]["coverage"]({"session": s}, {})["level"], "poor")

    def test_the_report_and_the_write_back_list_walk_a_record_that_wrote_a_place_once(self):
        rows = LastLineTests.ROWS
        s, _ = load(rows)
        with mock.patch.object(writeback, "touches", wraps=writeback.touches) as touches:
            s.summary()
            first = touches.call_count
            self.assertGreater(first, 0)
            listed = writeback.for_session(s)
            self.assertEqual(touches.call_count, first)                  # the list used what the report had worked out
        fresh, _ = load(rows)
        self.assertEqual(writeback.for_session(fresh), listed)           # and it is the list a session gives without the report
        self.assertEqual(coverage.public(fresh.coverage()), coverage.public(s.coverage()))      # the other way round too

    def test_the_shared_working_data_is_not_stored_in_the_disk_cache(self):
        with mock.patch.dict(os.environ, {"SWARM_TRACER_CACHE_DIR": folder("cache-"), "SWARM_TRACER_CACHE_MIN": "0", "SWARM_TRACER_NO_CACHE": ""}):
            first, path = load(LastLineTests.ROWS)
            self.assertTrue(first.__dict__.get("_touched"))
            again = Session()
            again.load(path, "code_traces.json", {}, "t")
            self.assertTrue(cache.LAST["hit"])
            self.assertNotIn("_touched", again.__dict__)
            self.assertEqual(writeback.for_session(again), writeback.for_session(first))

    def test_a_session_that_goes_to_the_disk_cache_is_counted_before_it_is_stored(self):
        with mock.patch.dict(os.environ, {"SWARM_TRACER_CACHE_DIR": folder("cache-"), "SWARM_TRACER_CACHE_MIN": "0", "SWARM_TRACER_NO_CACHE": ""}):
            _first, path = load(self.ROWS)
            with mock.patch.object(coverage, "compute", side_effect=AssertionError("counted again")):
                again = Session()
                again.load(path, "code_traces.json", {}, "t")
                self.assertTrue(cache.LAST["hit"])
                self.assertEqual(again.summary()["coverage"]["level"], "poor")


class LastLineTests(unittest.TestCase):
    """The lines these reports add to a command come after every line the command printed before they existed."""
    ROWS = [rec(1, 1, f"await fetch('{B}/a.txt', {{method: 'PUT', headers: {{'Authorization': 'Bearer [CREDENTIAL 5]'}}, body: 'x'}});"),
            rec(2, 2, WhatRaisesTheLevelTests.BACK),
            rec(3, 3, f"import requests\nrequests.put('{B}/a.txt', data='x', headers={{'Authorization': 'Bearer [CREDENTIAL 7]'}})"),
            rec(4, 4, f"import requests\nrequests.put('{B}/a.txt', data='y', headers={{'Authorization': 'Bearer [CREDENTIAL 8]'}})")]

    def run_cmd(self, cmd):
        _s, path = load(self.ROWS)
        both = io.StringIO()                                   # one stream for the two, to see the order
        with contextlib.redirect_stdout(both), contextlib.redirect_stderr(both):
            cli.main([cmd, path, "--pack", "code_traces.json", "--out", folder("out-")])
        return both.getvalue().rstrip("\n").split("\n")

    def test_flow(self):
        lines = self.run_cmd("flow")
        page = next(i for i, l in enumerate(lines) if l.startswith("page: "))
        self.assertEqual(lines[page - 1], "}")                                       # the JSON, then "page:", as before
        self.assertTrue(lines[page + 1].startswith("possible deliveries into write-back records (not counted, not in deliveries.csv): "), lines[page + 1])
        self.assertTrue(lines[page + 2].startswith("note: The pack reads part of this trace poorly. A heuristic count: "), lines[page + 2])
        self.assertEqual(len(lines), page + 3)
        self.assertFalse(any("poorly" in l or "write-back" in l for l in lines[:page + 1]))

    def test_analyze(self):
        lines = self.run_cmd("analyze")
        self.assertTrue(lines[-2].startswith("report: "), lines[-2])
        self.assertTrue(lines[-1].startswith("note: The pack reads part of this trace poorly."), lines[-1])
        self.assertTrue(lines[-1].endswith('The checks are in summary.json under "coverage".'))
        self.assertFalse(any("poorly" in l for l in lines[:-1]))


class TidyTests(unittest.TestCase):
    def test_every_folder_these_tests_make_is_under_the_one_the_module_removes(self):
        with open(os.path.abspath(__file__).replace(".pyc", ".py"), encoding="utf-8") as f:
            src = f.read()
        made = re.findall(r"tempfile\.mkdtemp\(([^)]*)\)", src)
        self.assertEqual([a for a in made if "dir=ROOT" not in a], ['prefix="st-cov-"'])      # the root itself, removed in tearDownModule
        self.assertTrue(os.path.isdir(ROOT))
        self.assertIn("shutil.rmtree(ROOT", src)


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


class PlaceholderCaveatTests(unittest.TestCase):
    """Second review, N6: identity_not_read counts a placeholder whatever it stands for. The count is left as it is
    (it is published for staged run 3); the note, the check's own text and the docs say what it also counts."""

    def test_a_trace_of_database_scripts_is_counted_and_the_note_says_what_it_counted(self):
        rows = [rec(i, i, f'import psycopg2\nconn = psycopg2.connect(host="db{i}.internal", user="app", password="[CREDENTIAL {5 + i % 4}]")\n'
                          'cur = conn.cursor()\ncur.execute("select 1")') for i in range(1, 41)]
        for pack in ("code_traces.json", "code_traces_wide.json"):
            s, _ = load(rows, pack)
            c = s.coverage()
            self.assertEqual((c["level"], c["identity"]["flagged"], c["identity"]["records"], c["places"]["records"]), ("poor", 40, 40, 0), pack)
            self.assertEqual(c["headline"], coverage.HEADLINE)
            self.assertIn("A placeholder is counted whatever it stands for; a redacted password that no request presents counts too", c["note"])
            self.assertIn("although nothing in it is read wrongly", c["note"])
            self.assertTrue(c["note"].startswith("A heuristic count: 40 of 40 records that hold a credential placeholder were left without a named actor"))
            effect = next(k for k in c["checks"] if k["key"] == "identity_not_read")["effect"]
            self.assertIn("whether or not the record makes a request", effect)
            self.assertIn("a redacted database password", effect)

    def test_a_note_without_an_identity_count_does_not_carry_the_sentence(self):
        s, _ = load(RouteAndCliTests.ROWS)
        c = s.coverage()
        self.assertEqual((c["level"], c["identity"]["flagged"]), ("poor", 0))
        self.assertNotIn("placeholder is counted", c["note"])

    def test_the_docs_say_it(self):
        docs = os.path.join(os.path.dirname(PKG), "docs")
        for name in ("packs.md", "api.md"):
            with open(os.path.join(docs, name), encoding="utf-8") as f:
                text = f.read()
            self.assertIn("redacted database password", text, name)
            self.assertIn("whether or not the record makes a request", text, name)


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
            d = folder("gen-")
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
            c = s.summary()["coverage"]
        finally:
            coverage.compute = keep
        self.assertEqual((c["level"], c["note"], c["checks"]), ("not_checked", None, []))
        self.assertIn("ZeroDivisionError", c["error"])

    def test_a_session_restored_from_the_disk_cache_holds_the_same_report(self):
        rows = [rec(1, 1, f"import requests\nrequests.put('{B}/a.txt', data='x', headers={{'Authorization': 'Bearer [CREDENTIAL 5]'}})"),
                rec(2, 2, 'TOKEN = "[CREDENTIAL 101]"\nrequests.get("https://eval.example/x", headers={"Authorization": f"Bearer {TOKEN}"})')]
        cache_dir = folder("cache-")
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
        self.assertEqual(page["counted"], 1)                              # a check of the count: every listed record counts
        # second review, N5: read_and_write is beside the count, so none of its records counts toward the level
        wb = get["coverage"]({"session": load([RecordsThePackReadsExactlyTests.RW])[0]}, {"check": "read_and_write"})
        self.assertEqual((wb["total"], wb["counted"], [r["id"] for r in wb["rows"]]), (1, 0, ["R1"]))
        with self.assertRaises(ValueError):
            get["coverage"](state, {"check": "nope"})
        with self.assertRaises(ValueError):
            get["coverage"](state, {"check": "read_and_write", "limit": "x"})
        with self.assertRaises(LookupError):
            get["coverage"]({"session": Session()}, {})

    def _flow(self, rows):
        _s, path = load(rows)
        out = folder("out-")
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
        out = folder("out-")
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
        box = '<div class="box warn"><b>Part of this trace is read poorly.</b> N &lt;b&gt; The checks are in flow.json under "coverage".</div>'      # no headline given: nobody is blamed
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

    def test_the_app_prints_the_headline_of_the_report_and_never_one_of_its_own(self):
        ribbon = self.core[self.core.index("function drawRibbon("):self.core.index("function showCoverage(")]
        self.assertIn('s.coverage?.headline || "Part of this trace is read poorly."', ribbon)
        self.assertIn('"reading of this trace (heuristic)"', ribbon)                # the mark does not say "pack" under the tool's headline
        self.assertNotIn("The pack reads part of this trace poorly", self.core + self.over)
        self.assertIn('c.level === "poor" ? c.headline || COVER_LEAD.poor', self.over)
        banner = self.over[self.over.index("function coverBanner("):self.over.index("function coverage(")]
        self.assertIn("esc(coverLead(c))", banner)

    def test_the_overview_says_the_write_back_records_in_a_sentence_of_their_own(self):
        table = self.over[self.over.index("function coverage("):self.over.index("function method(")]
        self.assertIn('${c.beside_note ? `<p class="small" id="ovcoverbeside">${esc(c.beside_note)}</p>` : ""}', table)
        self.assertIn("k.in_level === false ? ' <span class=\"muted nowrap\">beside the count</span>'", table)
        self.assertNotIn("form the pack does not read", self.over)

    def test_a_small_share_is_not_printed_as_zero_and_the_button_leads_to_the_card(self):
        self.assertIn('count > 0 && share != null && share < 0.005 ? "<1%" : pct(share)', self.over)
        self.assertIn("sharePct(k.count, k.share)", self.over)
        self.assertIn('data-openwb="1"', self.over)
        self.assertIn("if (b.dataset.openwb) S.openWriteback = true;", self.over)

    def test_alarm_tiles_and_feed_lines_show_chips_not_raw_placeholders(self):
        views = os.path.join(PKG, "app", "views")
        with open(os.path.join(views, "early.js"), encoding="utf-8") as f:
            early = f.read()
        with open(os.path.join(views, "live.js"), encoding="utf-8") as f:
            live = f.read()
        self.assertIn('<div class="small eftev">${richText(a.detail)}</div>', early)
        self.assertIn("esc(asShown(a.as_known.note))", early)
        self.assertIn('<div class="small lvdetail">${richText(ev.detail)}</div>', live)
        self.assertIn("function richText(text)", self.core)


if __name__ == "__main__":
    unittest.main()
