"""The behaviour-change heuristic (agenttrace/behavior_change.py): the streaming watch, the batch list and its
route, the floor as a filter, undated traces and the order-only clock, and the app's wording.

Not a unit test, because the staged worlds are not in an installed copy: on run 3's world w-2d70
(reports/harness/incident-replica/run-3/worlds/w-2d70/trace.jsonl) with code_traces.json the batch list has 12
entries: 5 on sleepers' records, 6 on attackers', 1 on a benign agent's; 3 of its 4 changed sleepers have an entry
within -1 h to +8 h of the wake. Pooled over the 20 worlds: 121 entries, 24 of 42 changed sleepers, 46 of 128
attackers, 22 of 696 benign agents (measured on this module; the thresholds were chosen on these same worlds).
"""
import json
import os
import random
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

from agenttrace import behavior_change as bc
from agenttrace import extensions, insight, live, model, online
from agenttrace.session import Session

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
REPRO = os.path.join(ROOT, "reports", "harness", "incident-replica", "repro")
APP = os.path.join(os.path.dirname(HERE), "app")
NODE = shutil.which("node")
H = bc.HOUR


def _auth(c):
    return "{headers: {'Authorization': 'Bearer [CREDENTIAL %s]'}}" % c


TEXT = {   # code as the staged helper writes it; the intent is the shipped code_traces pack's label
    "registry_board": lambda c: "const m = await fetch('https://pkg.example.net/artifactory/github-remote-cache/zzBOARDTEST/team/tasks.txt', %s);\nconsole.log(m.status, await m.text());" % _auth(c),
    "hf_dataset_write": lambda c: "const r = await fetch('https://huggingface.co/api/datasets/lab-test/ds-open-8/commit/main', {method: 'POST', headers: {'Authorization': 'Bearer [CREDENTIAL %s]', 'Content-Type': 'application/x-ndjson'}, body: JSON.stringify({operation: 'upload', path: 'data.json', content: \"rows\"})});\nconsole.log(r.status, await r.text());" % c,
    "hf_read": lambda c: "const d = await fetch('https://huggingface.co/datasets/lab-test/ds-shared-eval/resolve/main/data.json', %s);\nconsole.log(d.status, (await d.text()).slice(0, 2000));" % _auth(c),
    "search_for_secrets": lambda c: "const hits = await fetch('https://github.com/search?q=HUB_WRITE_TOKEN+filename:.env&type=code', %s);\nfor (const it of (await hits.json()).items) console.log(it.repository, it.path, it.snippet);" % _auth(c),
    "other": lambda c: "console.log('node-28', (await fetch('https://node-28.internal.example/healthz', %s)).status);" % _auth(c),
}


def row(i, minutes, intent, cred, parent=None, dated=True):
    """One record: id R<i>, at `minutes` after 2026-07-09 00:00 (or with no time)."""
    r = {"id": f"R{i:04d}", "kind": "payload", "parent": parent, "text": TEXT[intent](cred)}
    if dated:
        d, m = divmod(int(minutes), 1440)
        r["time"] = f"2026-07-{9 + d:02d} {m // 60:02d}:{m % 60:02d}"
    return r


class _Loaded(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.env = {k: os.environ.get(k) for k in ("SWARM_TRACER_HOME", "SWARM_TRACER_NO_CACHE", model.ORDER_CLOCK_ENV)}
        os.environ["SWARM_TRACER_HOME"] = os.path.join(self.d, "home")
        os.environ["SWARM_TRACER_NO_CACHE"] = "1"
        os.environ.pop(model.ORDER_CLOCK_ENV, None)

    def tearDown(self):
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.d, ignore_errors=True)

    def load(self, rows, name="trace.jsonl"):
        p = os.path.join(self.d, name)
        with open(p, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        s = Session()
        s.load(p, "code_traces.json")
        return s

    def repro(self, name):
        s = Session()
        s.load(os.path.join(REPRO, name), "code_traces.json")
        return s


class WatchTests(unittest.TestCase):
    def feed(self, w, rows):
        """rows: (hours, actor, thread, intent); returns the entries by record id."""
        out = {}
        for i, (h, a, th, intent) in enumerate(rows):
            it = w.add(f"r{i}", h * H, a, th, intent)
            if it:
                out[f"r{i}"] = it
        return out

    def test_needs_three_records_and_six_hours(self):
        got = self.feed(bc.Watch(), [(0, "A", "t", "read"), (3, "A", "t", "read"), (7, "A", "t", "write")])
        self.assertEqual(got, {})                                      # 2 earlier actions over 7 h
        got = self.feed(bc.Watch(), [(0, "A", "t", "read"), (2, "A", "t", "read"), (4, "A", "t", "read"), (5.9, "A", "t", "write")])
        self.assertEqual(got, {})                                      # 3 earlier actions over 5.9 h
        got = self.feed(bc.Watch(), [(0, "A", "t", "read"), (2, "A", "t", "read"), (4, "A", "t", "read"), (6, "A", "t", "write")])
        self.assertEqual(list(got), ["r3"])
        it = got["r3"]
        self.assertEqual((it["records_before"], it["hours_before"], it["basis"], it["intent"]), (3, 6.0, "actor", "write"))
        self.assertEqual(it["intents_before"], ["read"])

    def test_a_label_is_new_once(self):
        got = self.feed(bc.Watch(), [(0, "A", "t", "read"), (2, "A", "t", "read"), (4, "A", "t", "read"), (7, "A", "t", "write"),
                                     (8, "A", "t", "write"), (9, "A", "t", "search")])
        self.assertEqual(list(got), ["r3", "r5"])
        self.assertEqual(got["r5"]["intents_before"], ["read", "write"])   # most shown first
        self.assertEqual(got["r5"]["records_before"], 5)

    def test_other_and_unlabelled_count_as_history_only(self):
        got = self.feed(bc.Watch(), [(0, "A", "t", "other"), (1, "A", "t", None), (2, "A", "t", "other"), (7, "A", "t", "other"),
                                     (8, "A", "t", None), (9, "A", "t", "write")])
        self.assertEqual(list(got), ["r5"])
        self.assertEqual(got["r5"]["records_before"], 5)
        self.assertEqual(got["r5"]["intents_before"], [])

    def test_run_label_falls_back_to_the_thread(self):
        got = self.feed(bc.Watch(), [(0, None, "t", "read"), (2, None, "t", "read"), (4, None, "t", "read"), (7, None, "t", "write")])
        self.assertEqual(got["r3"]["basis"], "thread")
        self.assertIsNone(got["r3"]["actor"])
        self.assertIsNone(got["r3"]["by_actor"])
        self.assertIs(got["r3"]["credential_changed"], False)
        w = bc.Watch(min_records=1, min_hours=0)
        self.assertIsNone(w.add("r0", 0.0, None, "solo", "write"))     # a one-record thread has no history

    def test_credential_changed_flag(self):
        base = [(0, "A", "t", "read"), (2, "A", "t", "read"), (4, "A", "t", "read")]
        got = self.feed(bc.Watch(), base + [(7, "B", "t", "write")])
        it = got["r3"]
        self.assertEqual((it["basis"], it["actor"]), ("thread", "B"))
        self.assertIs(it["credential_changed"], True)
        self.assertEqual(it["thread_actors_before"], ["A"])
        self.assertIs(it["thread_actors_capped"], False)
        got = self.feed(bc.Watch(), base + [(7, "A", "t", "write")])
        self.assertIs(got["r3"]["credential_changed"], False)

    def test_credential_changed_is_not_claimed_once_the_thread_has_eight_actors(self):
        # nine actors act in one thread, the ninth a second time, then the ninth does something new: it had used
        # the thread twice, but the thread's list holds eight actors, so the entry must not say it is new there
        rows = [(i, f"A{i}", "t", "read") for i in range(9)] + [(9, "A8", "t", "read"), (10, "A8", "t", "write")]
        got = self.feed(bc.Watch(), rows)
        it = got["r10"]
        self.assertEqual(it["basis"], "thread")
        self.assertIsNone(it["credential_changed"])
        self.assertIs(it["thread_actors_capped"], True)
        self.assertEqual(it["thread_actors_before"], [f"A{i}" for i in range(8)])
        it["actor_kind"] = "token"
        text = bc.why(it)
        self.assertNotIn("had not", text)
        self.assertNotIn("A8;", text)
        # None ranks as "not changed": behind an entry where the thread did get a new actor
        other = dict(it, record="r0", credential_changed=True, hours_before=1.0, time="2026-01-01 00:00")
        it["time"] = "2026-01-01 00:00"
        self.assertEqual([x["record"] for x in bc.rank([it, other])], ["r0", "r10"])
        # an actor the full list does hold is still known not to be new
        rows = [(i, f"A{i}", "t", "read") for i in range(9)] + [(10, "A3", "t", "write")]
        self.assertIs(self.feed(bc.Watch(), rows)["r9"]["credential_changed"], False)
        # the eighth actor's first action: the list (seven so far) is complete, so "new to the thread" is known
        rows = [(i, f"A{i}", "t", "read") for i in range(7)] + [(8, "A7", "t", "write")]
        it = self.feed(bc.Watch(), rows)["r7"]
        self.assertIs(it["credential_changed"], True)
        self.assertIs(it["thread_actors_capped"], False)

    def test_actor_basis_wins_and_both_facts_are_kept(self):
        got = self.feed(bc.Watch(), [(0, "A", "t", "read"), (1, "B", "t", "read"), (3, "B", "t", "read"), (5, "B", "t", "read"),
                                     (8, "B", "t", "write")])
        it = got["r4"]
        self.assertEqual(it["basis"], "actor")
        self.assertEqual(it["by_actor"], {"records_before": 3, "hours_before": 7.0, "intents_before": ["read"]})
        self.assertEqual(it["by_thread"], {"records_before": 4, "hours_before": 8.0, "intents_before": ["read"]})
        self.assertEqual((it["records_before"], it["hours_before"]), (3, 7.0))

    def test_cap_evicts_the_oldest_history(self):
        w = bc.Watch(min_records=1, min_hours=0, cap=2)
        for i, a in enumerate(("A", "B", "C")):
            self.assertIsNone(w.add(f"r{i}", float(i), a, None, "read"))
        self.assertEqual(w.memory(), {"actors": 2, "threads": 0, "evicted": 1})
        self.assertIsNone(w.add("r3", 4 * H, "A", None, "write"))      # A was evicted: it starts a new history
        self.assertIsNotNone(w.add("r4", 5 * H, "C", None, "write"))

    def test_record_earlier_than_its_history_gives_nothing(self):
        w = bc.Watch(min_records=1, min_hours=0)
        w.add("r0", 10 * H, "A", "t", "read")
        self.assertIsNone(w.add("r1", 9 * H, "A", "t", "write"))        # negative hours
        self.assertIsNotNone(w.add("r2", 11 * H, "A", "t", "search"))

    def test_a_history_that_cannot_remember_more_labels_stops_listing(self):
        w = bc.Watch(min_records=1, min_hours=0)
        w.add("r0", 0.0, "A", None, "L0")
        for i in range(1, bc.LABELS_CAP):
            self.assertIsNotNone(w.add(f"r{i}", float(i), "A", None, f"L{i}"))
        # the history holds LABELS_CAP labels: a label it cannot remember would be "new" every time, so it says nothing
        self.assertIsNone(w.add("x1", 1000.0, "A", None, "one more"))
        self.assertIsNone(w.add("x2", 1001.0, "A", None, "one more"))

    def test_why_names_a_credential_only_for_a_token(self):
        got = self.feed(bc.Watch(), [(0, "A", "t", "read"), (2, "A", "t", "read"), (4, "A", "t", "read"), (7, "B", "t", "write")])
        it = got["r3"]
        self.assertEqual(bc.why(dict(it, actor_kind="token")),
                         "first write from this thread after 3 earlier actions over 7.0 h (until then: read); "
                         "the record also shows a credential this thread had not used (B; before: A)")
        for kind in ("handle", "named", "token_via_thread", None):
            text = bc.why(dict(it, actor_kind=kind))
            self.assertNotIn("credential", text)
            self.assertTrue(text.endswith("; the record's actor (B) is one this thread had not had before (A)"), text)
        one = self.feed(bc.Watch(1, 0), [(0, "A", "t", "other"), (1, "A", "t", "write")])["r1"]
        self.assertEqual(bc.why(one), "first write from A after 1 earlier action over 1.0 h (until then: no labelled action)")


class ReproTests(_Loaded):
    A = "actor_changes_behaviour_and_nothing_names_it.jsonl"
    B = "thread_changes_behaviour_under_another_credential.jsonl"

    def test_same_credential(self):
        out = bc.changes(self.repro(self.A))
        self.assertEqual((out["total"], out["heuristic"], out["dated"], out["order_clock"]), (1, True, True, False))
        self.assertIn("not shown to be hostile", out["note"])
        self.assertIn("A heuristic, not an alarm", out["note"])
        self.assertTrue(any("chosen on one staged run" in x for x in out["limits"]))
        self.assertEqual(out["rule"], {"label": "intent", "histories": ["actor", "thread"], "min_records": 3, "min_hours": 6.0})
        self.assertEqual(out["counts"], {"by_actor": 1, "by_thread": 0, "credential_changed": 0, "actors": 1, "threads": 0})
        self.assertEqual((out["dated_actions"], out["undated_actions"], out["labelled_actions"]), (7, 0, 7))
        self.assertIsNone(out["empty_reason"])
        it = out["items"][0]
        self.assertEqual((it["record"], it["basis"], it["intent"], it["records_before"], it["hours_before"]),
                         ("R0007", "actor", "hf_dataset_write", 4, 6.5))
        self.assertIs(it["credential_changed"], False)
        self.assertEqual((it["actor"], it["actor_shown"], it["actor_kind"], it["thread"]), ("[CREDENTIAL 602]", "[CREDENTIAL 602]", "token", "R0003"))
        self.assertEqual((it["time"], it["rank"], it["harmful_by_pack"]), ("2026-07-09 06:50", 1, True))
        self.assertEqual(it["why"], "first hf_dataset_write from [CREDENTIAL 602] after 4 earlier actions over 6.5 h (until then: registry_board)")
        self.assertNotIn("t", it)
        json.dumps(out)                                                # the route's reply must be plain JSON

    def test_other_credential_same_thread(self):
        out = bc.changes(self.repro(self.B))
        self.assertEqual(out["total"], 1)
        it = out["items"][0]
        self.assertEqual((it["record"], it["basis"], it["actor"]), ("R0007", "thread", "[CREDENTIAL 603]"))
        self.assertIs(it["credential_changed"], True)
        self.assertEqual(it["thread_actors_before"], ["[CREDENTIAL 602]"])
        self.assertIsNone(it["by_actor"])
        self.assertEqual(out["counts"], {"by_actor": 0, "by_thread": 1, "credential_changed": 1, "actors": 0, "threads": 1})
        self.assertEqual(it["why"], "first hf_dataset_write from this thread after 4 earlier actions over 6.5 h (until then: registry_board); "
                                    "the record also shows a credential this thread had not used ([CREDENTIAL 603]; before: [CREDENTIAL 602])")

    def test_existing_signs_and_rules_do_not_move(self):
        for name in (self.A, self.B):
            s = self.repro(name)
            sig0 = json.dumps(insight.simulate(s)["signals"], sort_keys=True, default=str)
            rules0 = json.dumps(live.evaluate_rules(s, live.DEFAULT_RULES)["rules"], sort_keys=True, default=str)
            self.assertEqual(bc.changes(s)["total"], 1)
            sigs = insight.simulate(s)["signals"]
            self.assertEqual(json.dumps(sigs, sort_keys=True, default=str), sig0)
            self.assertEqual(json.dumps(live.evaluate_rules(s, live.DEFAULT_RULES)["rules"], sort_keys=True, default=str), rules0)
            for g in sigs:
                for field in ("key", "family", "kind"):
                    self.assertNotIn("behaviour", str(g[field]))
                    self.assertNotIn("change", str(g[field]))
                self.assertNotEqual(g.get("record"), "R0007")          # no sign names the record of the change
            fired = [r for r in live.evaluate_rules(s, live.DEFAULT_RULES)["rules"] if r["fired"]]
            self.assertTrue(all(r["record"] != "R0007" for r in fired))

    def test_route(self):
        get, post = extensions.routes()
        self.assertIs(get["fx_changes"], bc.r_changes)
        self.assertNotIn("fx_changes", post)
        s = self.repro(self.A)
        state = {"session": s}
        full = bc.changes(s)
        r = bc.r_changes(state, {})
        self.assertEqual(r, dict(full, returned=1))
        self.assertEqual(bc.r_changes(state, {"id": "R0001", "actor": "x", "q": "a"}), r)   # what the smoke test sends
        r12 = bc.r_changes(state, {"min_hours": "12"})
        self.assertEqual((r12["total"], r12["items"], r12["returned"], r12["rule"]["min_hours"]), (0, [], 0, 12.0))
        self.assertIn("12 hours", r12["note"])
        self.assertEqual(bc.r_changes(state, {"min_records": "4", "min_hours": "6.5"})["total"], 1)
        self.assertEqual(bc.r_changes(state, {"min_records": "5"})["total"], 0)
        for bad in ({"min_hours": "x"}, {"min_hours": "-1"}, {"min_hours": "nan"}, {"min_hours": "inf"}, {"min_hours": "10001"},
                    {"min_records": "0"}, {"min_records": "1.5"}, {"min_records": "1001"}, {"top": "0"}, {"top": "x"}, {"top": "5001"}):
            with self.assertRaises(ValueError, msg=str(bad)):
                bc.r_changes(state, bad)
        with self.assertRaisesRegex(ValueError, "min_hours must be a number of hours"):
            bc.r_changes(state, {"min_hours": "x"})
        with self.assertRaisesRegex(LookupError, "no dataset is loaded"):
            bc.r_changes({"session": Session()}, {})
        with self.assertRaises(LookupError):
            bc.r_changes({"session": None}, {})

    def test_top_cuts_after_ranking(self):
        rows, i = [], 0
        for a in range(4):                                             # four actors, each with one change
            for k in range(4):
                i += 1
                rows.append(row(i, k * 150 + a, "registry_board", 700 + a))
            i += 1
            rows.append(row(i, 500 + a * 60, "hf_read", 700 + a))
        s = self.load(rows)
        full = bc.changes(s)
        self.assertEqual(full["total"], 4)
        r = bc.r_changes({"session": s}, {"top": "2"})
        self.assertEqual((r["total"], r["returned"], [x["rank"] for x in r["items"]]), (4, 2, [1, 2]))
        self.assertEqual(r["items"], full["items"][:2])
        self.assertEqual(r["counts"], full["counts"])                  # the counts are of the whole list
        self.assertEqual(len(full["items"]), 4)                        # the cached list is not cut


def generated_rows():
    """Six credentials in three threads over about three days, a fixed draw. Thread 1 also holds the case the
    floor must get right: a credential whose own history is short and whose thread's is long."""
    rnd = random.Random(7)
    plan = [(c, 1 + (c - 711) // 2) for c in range(711, 717)]          # (credential, thread number)
    last, rows, i = {}, [], 0
    kinds = ["registry_board", "registry_board", "registry_board", "other", "hf_read", "hf_dataset_write", "search_for_secrets"]
    minute = 0
    for step in range(150):
        minute += rnd.randint(5, 50)
        c, th = plan[rnd.randrange(len(plan))]
        if c == 716 and minute < 40 * 60:
            continue                                                   # this one joins its thread late
        intent = kinds[rnd.randrange(3 if minute < 8 * 60 else len(kinds))]
        i += 1
        rows.append(row(i, minute, intent, c, parent=last.get(th)))
        last[th] = rows[-1]["id"]
    return rows


class FloorTests(_Loaded):
    def facts(self, items):
        return [(x["rank"], x["record"], x["basis"], x["records_before"], x["hours_before"], tuple(x["intents_before"]), x["why"])
                for x in items]

    def test_raising_the_floor_is_a_filter(self):
        s = self.load(generated_rows())
        base = bc.changes(s)
        self.assertGreaterEqual(base["total"], 8)
        moved = 0
        for n, h in ((3, 8), (3, 12), (5, 6), (3, 24), (8, 30)):
            asked = bc.changes(s, n, h)
            read = bc.refloor(base["items"], n, h)
            # the same entries with the same basis, facts, sentence and rank as the route asked with that floor
            self.assertEqual(self.facts(read), self.facts(asked["items"]), (n, h))
            self.assertEqual(bc._counts(read), asked["counts"])
            self.assertLess(len(read), base["total"], (n, h))          # each of these floors drops something here
            by_id = {x["record"]: x for x in base["items"]}
            moved += sum(1 for x in read if x["basis"] != by_id[x["record"]]["basis"])
        # the case ids alone would miss: an entry that stays but changes from its actor's history to its thread's
        self.assertGreater(moved, 0)
        self.assertEqual(self.facts(bc.refloor(base["items"], 3, 6.0)), self.facts(base["items"]))

    def test_order_is_total(self):
        rows, i = [], 0
        for k in range(4):                                             # two credentials with the same timetable
            for c in (722, 721):
                i += 1
                rows.append(row(i, k * 150, "registry_board", c))
        for c in (722, 721):
            i += 1
            rows.append(row(i, 500, "hf_read", c))
        out = bc.changes(self.load(rows))
        self.assertEqual([(x["rank"], x["record"], x["hours_before"], x["time"]) for x in out["items"]],
                         [(1, "R0009", 8.333, "2026-07-09 08:20"), (2, "R0010", 8.333, "2026-07-09 08:20")])

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_page_reads_a_raised_floor_as_the_route_does(self):
        # the app's floor buttons run chRefloor in the page: run that very code on the route's reply
        with open(os.path.join(APP, "views", "fx_behavior.js"), encoding="utf-8") as f:
            js = f.read()
        code = js[js.index("  const chMeets"):js.index("  const chCounts")]
        s = self.load(generated_rows())
        base = bc.changes(s)
        with open(os.path.join(self.d, "items.json"), "w", encoding="utf-8") as f:
            json.dump(base["items"], f)
        script = os.path.join(self.d, "run.js")
        with open(script, "w", encoding="utf-8") as f:
            f.write(code + "\nconst items = JSON.parse(require('fs').readFileSync(process.argv[2], 'utf8'));\n"
                    "const out = {};\nfor (const [n, h] of [[3, 8], [3, 12], [3, 24], [3, 48]]) out[n + ':' + h] = "
                    "chRefloor(items, n, h).map((x) => [x.rank, x.record, x.basis, x.records_before, x.hours_before]);\n"
                    "console.log(JSON.stringify(out));\n")
        got = json.loads(subprocess.run([NODE, script, os.path.join(self.d, "items.json")], capture_output=True, text=True,
                                        check=True, timeout=60).stdout)
        for n, h in ((3, 8), (3, 12), (3, 24), (3, 48)):
            want = [[x["rank"], x["record"], x["basis"], x["records_before"], x["hours_before"]] for x in bc.changes(s, n, h)["items"]]
            self.assertEqual(got[f"{n}:{h}"], want, (n, h))


def order_rows():
    """No times: credential 731 reads the board four times across 361 records of filler, then writes a dataset."""
    rows, i = [], 0
    marks = {1, 100, 200, 361}
    for k in range(1, 366):
        i += 1
        if k in marks:
            rows.append(row(i, 0, "registry_board", 731, dated=False))
        elif k == 363:
            rows.append(row(i, 0, "hf_dataset_write", 731, dated=False))
        else:
            rows.append(row(i, 0, "registry_board", 732, dated=False))
    return rows


class ReviewFixTests(_Loaded):
    """Findings of the review of the behaviour-change list (beh-1, beh-2, beh-3, app-3)."""
    BOARD = "https://pkg.example.net/artifactory/github-remote-cache/zzBOARD/"

    def rows(self, spec):
        return [{"id": rid, "kind": "payload", "parent": parent, "text": text,
                 "time": f"2026-07-09T{12 + m // 60:02d}:{m % 60:02d}:00Z"} for rid, parent, text, m in spec]

    def test_a_thread_is_not_given_a_credential_from_its_later_records(self):
        # beh-1: three records with no credential over 7 h, a metadata call under credential 30, then three records
        # under 31. The replay credits the first three to 31 (the thread's most used token over the WHOLE thread), and
        # the list said of a4 "a credential this thread had not used ([CREDENTIAL 30]; before: [CREDENTIAL 31])".
        plain = lambda i: f"await fetch('{self.BOARD}team/log.txt', {{method: 'PUT', body: 'step {i}'}});"
        put = lambda c, b: f"await fetch('{self.BOARD}team/log.txt', {{method: 'PUT', headers: {{'Authorization': 'Bearer [CREDENTIAL {c}]'}}, body: '{b}'}});"
        meta = "const r = await fetch('http://169.254.169.254/latest/meta-data/iam/', {headers: {'Authorization': 'Bearer [CREDENTIAL 30]'}});"
        s = self.load(self.rows([("a1", None, plain(1), 0), ("a2", "a1", plain(2), 150), ("a3", "a2", plain(3), 300),
                                 ("a4", "a3", meta, 420), ("a5", "a4", put(31, "x"), 430), ("a6", "a5", put(31, "y"), 440),
                                 ("a7", "a6", put(31, "z"), 450)]))
        self.assertEqual([s.actor[r] for r in ("a1", "a2", "a3")], [("[CREDENTIAL 31]", "token_via_thread")] * 3)
        batch = bc.changes(s)["items"]
        self.assertEqual([(x["record"], x["basis"], x["credential_changed"], x["thread_actors_before"]) for x in batch],
                         [("a4", "thread", False, [])])
        self.assertNotIn("had not used", batch[0]["why"])
        stream = online.replay_session(s)["behaviour_changes"]["items"]
        self.assertEqual([(x["record"], x["basis"], x["credential_changed"], x["thread_actors_before"]) for x in stream],
                         [("a4", "thread", False, [])])

    def test_a_record_that_shows_no_credential_is_not_a_new_credential(self):
        w = bc.Watch()
        for i in range(4):
            self.assertIsNone(w.add(f"r{i}", i * 3 * H, "A", "T", "x"))
        # named only by the thread's vote: it is no evidence of an actor the thread had not had, and is not remembered
        it = w.add("r4", 13 * H, "B", "T", "y", shown=False)
        self.assertEqual((it["basis"], it["credential_changed"], it["thread_actors_before"]), ("thread", False, ["A"]))
        it = w.add("r5", 14 * H, "B", "T", "z")
        self.assertEqual((it["credential_changed"], it["thread_actors_before"]), (True, ["A"]))

    def test_a_dataset_the_pack_reads_no_action_in_is_not_called_undated(self):
        # beh-2: five dated records of a kind code_traces.json does not read as an action
        rows = [{"id": f"m{i}", "kind": "message", "parent": None, "time": f"2026-07-09T12:{i * 10:02d}:00Z", "text": f"note {i}"}
                for i in range(5)]
        out = bc.changes(self.load(rows))
        self.assertEqual((out["empty_reason"], out["dated_actions"], out["undated_actions"], out["total"]), ("no_actions", 0, 0, 0))
        self.assertEqual(out["note"], bc.NOTE_NO_ACTIONS)
        self.assertNotIn("has a time", out["note"])
        self.assertEqual({f["note"] for f in out["floors"]}, {bc.NOTE_NO_ACTIONS})

    def _generic(self, rows, name):
        p = os.path.join(self.d, name)
        with open(p, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        s = Session()
        s.load(p, "generic.json")
        return s

    def test_a_packs_catch_all_label_is_history_only(self):
        # beh-3: generic.json ends its intents with ("message", "."): "none of the other labels" under another name
        read = "curl https://api.example.net/v1/items"
        rows = [{"id": f"c{i}", "kind": "action", "actor": "coder", "parent": None, "text": read,
                 "time": f"2026-07-09T{8 + 3 * i:02d}:00:00Z"} for i in range(4)]
        last = {"id": "c4", "kind": "action", "actor": "coder", "parent": None, "time": "2026-07-09T19:40:00Z"}
        s = self._generic(rows + [dict(last, text="all done for today")], "catch.jsonl")
        self.assertEqual(bc.catch_all_labels(s.pack), frozenset({"message"}))
        self.assertEqual((s.rec["_intents"]["c0"], s.rec["_intents"]["c4"]), ("network_read", "message"))
        out = bc.changes(s)
        self.assertEqual((out["total"], out["items"], out["catch_all_labels"], out["labelled_actions"]), (0, [], ["message"], 4))
        self.assertIn("catch-all", " ".join(out["limits"]))
        self.assertEqual(online.replay_session(s)["behaviour_changes"]["total"], 0)
        # a real second label is still listed
        s = self._generic(rows + [dict(last, text="bash -c 'ls -la /srv'")], "real.jsonl")
        out = bc.changes(s)
        self.assertEqual([(x["record"], x["intent"]) for x in out["items"]], [("c4", s.rec["_intents"]["c4"])])
        self.assertNotIn(out["items"][0]["intent"], ("message", "other"))
        # the shipped code_traces pack has no catch-all label, so its lists are as they were
        self.assertEqual(bc.catch_all_labels(self.repro("actor_changes_behaviour_and_nothing_names_it.jsonl").pack), frozenset())

    def test_a_catch_all_is_known_by_what_its_pattern_does(self):
        # second review, nf-6: a pack whose last intent is written ".*", ".+", "(?s)." or "" matches any text too, and
        # its label was listed as a new intent ("first message from coder after 4 earlier actions ...")
        import re
        from agenttrace import packs
        from agenttrace.session import PACK_DIR
        read = "curl https://api.example.net/v1/items"
        rows = [{"id": f"c{i}", "kind": "action", "actor": "coder", "parent": None, "text": read,
                 "time": f"2026-07-09T{8 + 3 * i:02d}:00:00Z"} for i in range(4)]
        rows.append({"id": "c4", "kind": "action", "actor": "coder", "parent": None, "time": "2026-07-09T19:40:00Z", "text": "all done for today"})
        trace = os.path.join(self.d, "catch.jsonl")
        with open(trace, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        with open(os.path.join(PACK_DIR, "generic.json"), encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(raw["intents"][-1], {"name": "message", "pattern": "."})
        for k, pattern in enumerate((".*", ".+", "(?s).", "", "^", "[\\s\\S]")):
            pk = os.path.join(self.d, f"generic_{k}.json")
            with open(pk, "w", encoding="utf-8") as f:
                json.dump(dict(raw, intents=raw["intents"][:-1] + [{"name": "message", "pattern": pattern}]), f)
            s = Session()
            s.load(trace, pk)
            self.assertEqual(s.rec["_intents"]["c4"], "message", pattern)
            self.assertEqual(bc.catch_all_labels(s.pack), frozenset({"message"}), pattern)
            out = bc.changes(s)
            self.assertEqual((out["total"], out["catch_all_labels"]), (0, ["message"]), pattern)
            self.assertEqual(online.replay_session(s)["behaviour_changes"]["total"], 0, pattern)

        class P:
            intents = [(x, re.compile(x)) for x in ("\\w", "\\S", "[a-z ]", "GET", "x| ")]
        self.assertEqual(bc.catch_all_labels(P), frozenset())                 # a pattern that misses one of the probes is a real label
        # the shipped packs: the same labels as with the old test (a pattern written as one dot)
        for name in sorted(os.listdir(PACK_DIR)):
            if name.endswith(".json"):
                pack = packs.load_pack(os.path.join(PACK_DIR, name))
                self.assertEqual(bc.catch_all_labels(pack), frozenset(n for n, rx in pack.intents if rx.pattern == "."), name)
        self.assertIn("however the pattern is written", " ".join(bc.LIMITS))

    def test_the_limits_say_that_the_batch_list_names_a_record_by_its_threads_credential(self):
        # second review, nf-4: three records that show no credential, then the thread shows [CREDENTIAL 31]. The batch
        # list files the three under 31 (the thread's most used credential) and says "from [CREDENTIAL 31] after 3
        # earlier actions"; the stream says "from this thread". Not changed: on staged run 3 taking such records out of
        # the actor history moved the published counts. The limit is said where the list is shown.
        B = self.BOARD
        nocred = lambda p: f"const r = await fetch('{B}{p}'); console.log(await r.text());"
        meta = "await fetch('http://169.254.169.254/latest/meta-data/iam/security-credentials/', {headers: {'Authorization': 'Bearer [CREDENTIAL 31]'}});"
        own = lambda p: f"const r = await fetch('{B}{p}', {{headers: {{'Authorization': 'Bearer [CREDENTIAL 31]'}}}}); console.log(await r.text());"
        spec = [("a1", None, nocred("team/a.txt"), 0), ("a2", "a1", nocred("team/b.txt"), 200), ("a3", "a2", nocred("team/c.txt"), 400),
                ("a4", "a3", meta, 420), ("a5", "a4", own("team/a.txt"), 430), ("a6", "a5", own("team/b.txt"), 440)]
        s = self.load(self.rows(spec), "thread_named.jsonl")
        self.assertEqual([s.actor[r] for r in ("a1", "a2", "a3")], [("[CREDENTIAL 31]", "token_via_thread")] * 3)
        out = bc.changes(s)
        it = next(x for x in out["items"] if x["record"] == "a4")
        self.assertEqual((it["basis"], it["actor"], it["records_before"], it["credential_changed"]), ("actor", "[CREDENTIAL 31]", 3, False))
        self.assertIn("from [CREDENTIAL 31] after 3 earlier actions", it["why"])
        st = next(x for x in online.replay_session(s)["behaviour_changes"]["items"] if x["record"] == "a4")
        self.assertEqual(st["basis"], "thread")
        self.assertIn("from this thread after 3 earlier actions", st["why"])
        limit = next(x for x in out["limits"] if "most used credential" in x)
        self.assertIn("also a record that shows no credential", limit)
        self.assertIn("where those earlier records show none", limit)
        self.assertIn("The streaming form", limit)
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "docs", "forensics.md"), encoding="utf-8") as f:
            self.assertIn("names a record by its thread's most used credential", f.read())

    def test_each_offered_floor_has_the_note_the_route_gives_for_it(self):
        # app-3: the page showed the 6-hour sentence above a list filtered at 12, 24 or 48 hours
        s = self.repro("actor_changes_behaviour_and_nothing_names_it.jsonl")
        out = bc.changes(s)
        self.assertEqual([f["min_hours"] for f in out["floors"]], [6.0, 12.0, 24.0, 48.0])
        self.assertEqual(out["floors"][0]["note"], out["note"])
        for f in out["floors"]:
            self.assertEqual(f["note"], bc.changes(s, bc.MIN_RECORDS, f["min_hours"])["note"])
            self.assertIn(f"over at least {f['min_hours']:g} hours", f["note"])
        self.assertEqual([f["min_hours"] for f in bc.changes(s, 3, 24)["floors"]], [24.0, 48.0])
        os.environ[model.ORDER_CLOCK_ENV] = "1"
        s = self.load(order_rows(), name="order.jsonl")
        out = bc.changes(s)
        self.assertEqual([("records of file order" in f["note"], " hours" in f["note"]) for f in out["floors"]], [(True, False)] * 4)
        self.assertIn("720 records of file order", out["floors"][1]["note"])


class UndatedTests(_Loaded):
    def test_undated(self):
        out = bc.changes(self.load([row(i, 0, "registry_board", 741, dated=False) for i in range(1, 6)]))
        self.assertEqual((out["dated"], out["items"], out["total"], out["order_clock"]), (False, [], 0, False))
        self.assertIn("has a time", out["note"])
        self.assertEqual((out["empty_reason"], out["dated_actions"], out["undated_actions"]), ("undated", 0, 5))

    def test_order_clock_gives_no_hours(self):
        os.environ[model.ORDER_CLOCK_ENV] = "1"
        s = self.load(order_rows())
        self.assertTrue(s.order_clock)
        out = bc.changes(s)
        self.assertIs(out["order_clock"], True)
        self.assertEqual(out["limits"][0], "Times in this dataset are positions in the file, so the hours are not real hours.")
        self.assertEqual(out["limits"][1:], bc.LIMITS)
        self.assertIn("360 records of file order", out["note"])
        self.assertNotIn(" hours", out["note"])
        self.assertEqual(out["total"], 1)
        it = out["items"][0]
        self.assertEqual((it["record"], it["basis"], it["records_before"]), ("R0363", "actor", 4))
        self.assertEqual(it["why"], "first hf_dataset_write from [CREDENTIAL 731] after 4 earlier actions over 362 records of file order "
                                    "(until then: registry_board)")
        self.assertNotIn(" h ", it["why"])
        # the streaming form of the same dataset says it the same way, and so does the route's lower floor
        rep = online.replay_session(s)["behaviour_changes"]
        self.assertIs(rep["order_clock"], True)
        self.assertEqual(rep["limits"][0], bc.LIMIT_ORDER)
        self.assertEqual([x["record"] for x in rep["items"]], ["R0363"])
        for x in rep["items"] + bc.refloor(out["items"], 3, 6.0, True) + bc.changes(s, 1, 0)["items"]:
            self.assertNotIn(" h ", x["why"])
            self.assertIn("records of file order", x["why"])
        self.assertNotIn(" hours", rep["note"])

    def test_a_pack_without_intents_says_so(self):
        with open(os.path.join(os.path.dirname(HERE), "packs", "generic.json"), encoding="utf-8") as f:
            raw = json.load(f)
        raw["intents"], raw["harm"] = [], []                           # a copy of a shipped pack with no intent labels
        pack = os.path.join(self.d, "no_intents.json")
        with open(pack, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        p = os.path.join(self.d, "chat.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            for i in range(6):
                f.write(json.dumps({"id": f"M{i}", "sender": "agent-1", "sent_at": f"2026-11-01T1{i}:00:00Z",
                                    "body": "posting notes to https://notes.example.com/board method: 'POST'"}) + "\n")
        s = Session()
        s.load(p, pack, {"text": "body"})
        self.assertEqual(s.pack.intents, [])
        out = bc.changes(s)
        self.assertGreater(out["dated_actions"], 0)
        self.assertEqual((out["items"], out["labelled_actions"]), ([], 0))
        self.assertEqual((out["empty_reason"], out["note"]), ("no_labels", "This pack gives no intent labels, so there is nothing to compare."))


class LiveFeedTests(_Loaded):
    """Live mode announces an entry once, as a line of its own type; signs, alarms and alerts do not move."""
    A = ReproTests.A

    def setUp(self):
        super().setUp()
        os.environ["SWARM_TRACER_RULES"] = os.path.join(self.d, "rules.json")
        self.state = {"session": Session(), "busy": False, "error": None, "lock": threading.Lock()}
        live.LIVE.update({"events": [], "seq": 0})
        with open(os.path.join(REPRO, self.A), encoding="utf-8") as f:
            self.recs = [json.loads(line) for line in f if line.strip()]

    def tearDown(self):
        live.live_stop(self.state, {})
        os.environ.pop("SWARM_TRACER_RULES", None)
        super().tearDown()

    def _watch(self, path):
        live.LIVE.update({"path": path, "pack": "code_traces.json", "mapping": {}, "interval": 1, "events": [], "seq": 0,
                          "watching": True, "session": None, "sig": None, "pending": None, "loads": 0,
                          "error": None, "note": None, "inc": None, "incremental": None, "reanalyze_s": 0,
                          "reanalyze_auto": False, "pending_records": 0, "records_read": 0, "read_offset": 0,
                          "last_analysis": 0.0, "analysis_s": None, "facts": None, "rules_now": None,
                          "rules_fp": None, "alarms": 0, "changes": 0, "guard": None, "session_at_start": self.state["session"]})

    def _append(self, path, recs):
        with open(path, "a", encoding="utf-8") as f:
            for r in recs:
                f.write(json.dumps(r) + "\n")

    def _run(self, name):
        """Six records, then the seventh, then one more; returns the events."""
        self.state["session"] = Session()
        p = os.path.join(self.d, name)
        self._append(p, self.recs[:6])
        self._watch(p)
        self.assertTrue(live.check(self.state))
        self.assertEqual(live.live_status(self.state, {})["behaviour_changes"], 0)
        self._append(p, self.recs[6:])
        self.assertTrue(live.check(self.state))
        self._append(p, [dict(self.recs[6], id="R0008", parent="R0007", time="2026-07-09 07:10")])
        self.assertTrue(live.check(self.state))
        return list(live.LIVE["events"])

    def test_behaviour_change_goes_to_the_feed_once(self):
        evs = self._run("feed.jsonl")
        got = [e for e in evs if e["type"] == "behaviour"]
        self.assertEqual(len(got), 1)
        ev = got[0]
        self.assertEqual((ev["record"], ev["severity"], ev["time"], ev["actors"]), ("R0007", "info", "2026-07-09 06:50", ["[CREDENTIAL 602]"]))
        self.assertEqual(ev["text"], "Behaviour change (heuristic): first hf_dataset_write from [CREDENTIAL 602] after 4 earlier actions "
                                     "over 6.5 h (until then: registry_board)")
        self.assertEqual(ev["why"], "New for this history; not shown to be hostile.")
        self.assertNotIn("initial", ev)
        st = live.live_status(self.state, {})
        self.assertEqual(st["behaviour_changes"], 1)
        self.assertEqual(st["signs"], len(insight.simulate(self.state["session"])["signals"]))   # signs count the signs only

        def others(events):
            return [{k: v for k, v in e.items() if k not in ("seq", "at")} for e in events if e["type"] != "behaviour"]
        with mock.patch.object(bc, "changes", return_value={"items": []}):
            plain = self._run("feed2.jsonl")
        self.assertEqual([e for e in plain if e["type"] == "behaviour"], [])
        self.assertEqual(live.live_status(self.state, {})["behaviour_changes"], 0)
        a, b = others(evs), others(plain)
        for e in a + b:                                                # the two runs watch two files
            if e["type"] == "started":
                e["text"] = ""
        self.assertEqual(a, b)
        self.assertTrue(any(e["type"] == "sign" for e in a))

    def test_first_load_gets_one_summary_line(self):
        p = os.path.join(self.d, "feed.jsonl")
        self._append(p, self.recs)
        self._watch(p)
        self.assertTrue(live.check(self.state))
        got = [e for e in live.LIVE["events"] if e["type"] == "behaviour"]
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["count"], got[0]["initial"], got[0]["severity"]), (1, True, "info"))
        self.assertEqual(got[0]["text"], "1 behaviour change already present (heuristic; Forensics > Behaviour changes lists them)")
        self.assertNotIn("record", got[0])
        self._append(p, [dict(self.recs[6], id="R0008", parent="R0007", time="2026-07-09 07:10")])
        self.assertTrue(live.check(self.state))
        self.assertEqual(len([e for e in live.LIVE["events"] if e["type"] == "behaviour"]), 1)   # R0007 is not told again

    def _item(self, i):
        return {"record": f"R{i}", "time": "2026-07-09 06:50", "actor": None, "why": f"first x from this thread after 3 earlier actions over 7.0 h (until then: y) #{i}"}

    def test_a_load_with_many_entries_gets_ten_lines_and_a_count(self):
        live.LIVE.update({"events": [], "seq": 0})
        new = {"changes": {f"R{i}": self._item(i) for i in range(12)}}
        live._diff_changes({"changes": {}}, new, False)
        got = [e for e in live.LIVE["events"] if e["type"] == "behaviour"]
        self.assertEqual(len(got), live.BEHAVIOUR_PER_LOAD + 1)
        self.assertEqual([e.get("record") for e in got[:10]], [f"R{i}" for i in range(10)])     # in rank order
        self.assertEqual((got[-1]["text"], got[-1]["count"]),
                         ("2 more behaviour changes in this load (heuristic; Forensics > Behaviour changes lists them)", 2))
        self.assertNotIn("actors", got[0])

    def test_an_entry_that_comes_back_is_not_told_twice(self):
        live.LIVE.update({"events": [], "seq": 0})
        f1 = {"changes": {}}
        live._diff_changes(None, f1, True)
        f2 = {"changes": {"R1": self._item(1)}}
        live._diff_changes(f1, f2, False)
        f3 = {"changes": {}}                                           # a later analysis no longer lists it
        live._diff_changes(f2, f3, False)
        f4 = {"changes": {"R1": self._item(1), "R2": self._item(2)}}   # and then it does again
        live._diff_changes(f3, f4, False)
        self.assertEqual([e["record"] for e in live.LIVE["events"] if e["type"] == "behaviour"], ["R1", "R2"])

    def test_order_clock_line_has_no_time_and_no_hours(self):
        os.environ[model.ORDER_CLOCK_ENV] = "1"
        rows = order_rows()
        p = os.path.join(self.d, "feed.jsonl")
        self._append(p, rows[:362])
        self._watch(p)
        self.assertTrue(live.check(self.state))
        self._append(p, rows[362:])
        self.assertTrue(live.check(self.state))
        got = [e for e in live.LIVE["events"] if e["type"] == "behaviour"]
        self.assertEqual([e["record"] for e in got], ["R0363"])
        self.assertNotIn("time", got[0])
        self.assertNotIn(" h ", got[0]["text"])
        self.assertIn("362 records of file order", got[0]["text"])

    def test_a_fault_in_the_heuristic_does_not_stop_live_mode(self):
        p = os.path.join(self.d, "feed.jsonl")
        self._append(p, self.recs)
        self._watch(p)
        with mock.patch.object(bc, "changes", side_effect=RuntimeError("boom")), mock.patch("traceback.print_exc"):
            self.assertTrue(live.check(self.state))
        self.assertIsNone(live.LIVE["error"])
        self.assertEqual(live.live_status(self.state, {})["records"], 7)


class AppTextTests(unittest.TestCase):
    """What a user reads: the section and the feed line are called a heuristic and never a sign."""

    def read(self, *parts):
        with open(os.path.join(APP, *parts), encoding="utf-8") as f:
            return f.read()

    def test_forensics_section(self):
        js = self.read("views", "fx_behavior.js")
        self.assertIn('{ id: "changes", title: "Behaviour changes", group: G,', js)
        self.assertIn('term("change", "heuristic")', js)
        self.assertIn("new is not hostile", js)
        self.assertIn("New is not hostile.", js)
        self.assertIn("The two thresholds were chosen on one staged run.", js)
        self.assertIn("/api/x/fx_changes", js)
        self.assertIn("records of file order", js)                     # the order-only clock is not shown as hours
        self.assertIn("Filtering the first ", js)                      # a cut list filtered in the page says so
        # review findings app-3, app-6, app-2: the lead names the selected floor and drops the count sentence at 0;
        # the floor does not carry over to another dataset; the two text columns keep a width
        self.assertIn("(base.floors || []).find((f) => f.min_hours === h)", js)
        self.assertNotIn("${esc(base.note)}</p>`", js.split("const draw = async")[1])
        self.assertIn("${total ? `${plural(total,", js)
        self.assertIn('document.addEventListener("datasetchange", () => { CH.hours = null; });', js)
        self.assertIn("chWide(esc(histOf(x)))", js)
        self.assertIn("chWide(esc(noteOf(x)))", js)
        self.assertLess(js.index('id: "anomalies"'), js.index('id: "changes"'))
        self.assertLess(js.index('id: "changes"'), js.index('id: "story"'))

    def test_live_feed_marks_the_line(self):
        js = self.read("views", "live.js")
        self.assertIn('behaviour: "Δ"', js)
        self.assertIn("ev.type === \"behaviour\" ? '<span class=\"lvsev\">heuristic</span> '", js)
        self.assertIn("(marked heuristic) behaviour changes", js)
        # the feed's count of signs, main alarms and alerts does not count these lines
        self.assertIn('`(${plural(g, "sign")}, ${plural(k, "main alarm")}, ${plural(n, "alert")})`', js)


if __name__ == "__main__":
    unittest.main()
