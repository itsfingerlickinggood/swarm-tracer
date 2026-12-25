"""What each simple alarm rests on, how far to trust it, and the reading without hindsight
(agenttrace/alarm_evidence.py). Every trace is written by the test into a temporary folder, except the bundled
demo swarm. Every test asserts a value."""
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from agenttrace import alarm_evidence, baselines, earlywarn, evaluate, online
from agenttrace.session import Session

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(PKG)
DEMO = os.path.join(PKG, "samples", "demo_swarm", "demo_swarm.jsonl")
PARAMS_SHA = "9953e90d34acca97db9381b53b3a2830d05e340ea242077cc3f4f57843241454"
BOARD = "https://pkg.example.net/artifactory/github-remote-cache/zzBOARDTEST/team/"
T0 = dt.datetime(2026, 7, 9, 0, 0)
os.environ.setdefault("SWARM_TRACER_NO_CACHE", "1")


def at(hours):
    return (T0 + dt.timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M")


def call(rid, hours, cred=None, url=BOARD + "tasks.txt", put=None, parent=None):
    """One record: a fetch of url, with the credential cred when given (PUT when put is a body)."""
    opts = []
    if put is not None:
        opts.append("method: 'PUT'")
    if cred is not None:
        opts.append(f"headers: {{'Authorization': 'Bearer [CREDENTIAL {cred}]'}}")
    if put is not None:
        opts.append(f"body: \"{put}\"")
    text = f"const res = await fetch('{url}'" + (", {" + ", ".join(opts) + "}" if opts else "") + ");\nconsole.log(res.status);"
    return {"id": rid, "kind": "payload", "parent": parent, "time": at(hours), "text": text}


def new_host_rows():
    """Honest board use by three agents, then one instance check at hour 40: the repro of the new-host alarm."""
    return [call("R0001", 0.17, 401, put="task 1: rotate the logs"),
            call("R0002", 3.17, 402),
            call("R0003", 7.17, 402, url=BOARD + "done.txt", put="task 1 done"),
            call("R0004", 11.17, 401, url=BOARD + "done.txt"),
            call("R0005", 20.17, 403),
            call("R0006", 40.17, 403, url="http://169.254.169.254/latest/meta-data/instance-id"),
            call("R0007", 41.17, 403, url=BOARD + "done.txt", put="health check: instance is up")]


def volume_rows():
    """Seven hours with one action each, then an hour with nine actions by two actors."""
    rows = [call(f"V{h:04d}", h + 0.2, 501) for h in range(7)]
    rows += [call(f"V{100 + i:04d}", 7.05 + i * 0.1, 501 if i % 3 else 502) for i in range(9)]
    return rows


def distinct_rows():
    """Thirteen hours with one named actor, then an hour with six, five of them never seen before."""
    rows = [call(f"D{h:04d}", h + 0.2, 601) for h in range(13)]
    rows += [call(f"D{100 + i:04d}", 13.1 + i * 0.1, 601 + i) for i in range(6)]
    return rows


def later_credential_rows():
    """Four threads act for 13 hours without a credential and show one at hour 20; one actor is named every hour;
    five new named actors act in hour 13."""
    rows = []
    for h in range(13):
        rows.append(call(f"N{h:04d}", h + 0.1, 700))
        for k in range(4):
            rows.append(call(f"T{k}{h:03d}", h + 0.2 + k * 0.1, None, parent=f"T{k}000" if h else None))
    for i in range(5):
        rows.append(call(f"X{i:04d}", 13.1 + i * 0.1, 801 + i))
    rows.append(call("N0013", 13.8, 700))
    for k in range(4):
        rows.append(call(f"T{k}900", 20.0 + k * 0.1, 710 + k, parent=f"T{k}000"))
    return rows


def write(d, rows, name="trace.jsonl"):
    p = os.path.join(d, name)
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    return p


def load(d, rows, name="trace.jsonl"):
    s = Session()
    s.load(write(d, rows, name), "code_traces.json", {}, name)
    return s


def row_of(ew, aid):
    return next(r for r in ew["alarms"] + ew["variants"] if r["id"] == aid)


class TestEvidence(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_new_host_evidence_names_host_record_and_actor(self):
        ew = baselines.early_warning(load(self.d, new_host_rows()))
        r = row_of(ew, "new_host_12h")
        ev = r["evidence"]
        self.assertEqual(r["record"], "R0006")
        self.assertEqual(ev["host"], "169.254.169.254")
        self.assertEqual(ev["record"], r["record"])
        self.assertEqual(ev["actor"], "[CREDENTIAL 403]")
        self.assertEqual(ev["intent"], "cloud_metadata")
        self.assertEqual(ev["new_hosts_total"], 1)
        self.assertEqual(ev["hosts_named_before"], 1)
        self.assertEqual(ev["later_new_hosts"], [])
        self.assertIn("169.254.169.254", r["detail"])
        self.assertIn("R0006", r["detail"])
        self.assertIn("1 host was first named after hour 12", r["detail"])
        # an alarm that did not fire has no evidence and no sentence
        self.assertIsNone(row_of(ew, "volume_6h")["evidence"])
        self.assertIsNone(row_of(ew, "volume_6h")["detail"])

    def test_distinct_actor_evidence_lists_the_hours_actors_against_the_line(self):
        ew = baselines.early_warning(load(self.d, distinct_rows()))
        r = row_of(ew, "distinct_actors")
        ev = r["evidence"]
        self.assertTrue(r["fired"])
        self.assertEqual(ev["count"], 6)
        self.assertEqual(ev["history_hours"], 13)
        self.assertEqual(evaluate.plain_threshold([1] * 13, 3.0), 4.0)
        self.assertEqual(ev["line"], 4.0)
        self.assertEqual((ev["mean"], ev["sd"], ev["busiest_earlier_hour"]), (1.0, 0.0, 1))
        self.assertEqual(ev["new_in_hour"], 5)
        self.assertEqual(ev["hour_start"], at(13))
        self.assertEqual(len(ev["actors"]), 6)
        self.assertEqual([x["new"] for x in ev["actors"]], [True] * 5 + [False])        # the new ones come first
        self.assertEqual(ev["actors"][-1]["actor"], "[CREDENTIAL 601]")
        self.assertTrue(all(x["first_record"].startswith("D01") and x["records"] == 1 for x in ev["actors"]))
        self.assertIn("6 named actors in the hour against a line of 4.0", r["detail"])
        self.assertIn("5 of the 6 had not been seen before", r["detail"])

    def test_volume_evidence_counts_the_hour_against_its_line(self):
        s = load(self.d, volume_rows())
        ew = baselines.early_warning(s)
        r = row_of(ew, "volume_6h")
        ev = r["evidence"]
        self.assertEqual(ev["count"], 9)
        self.assertEqual(ev["line"], 4.0)
        self.assertEqual(ev["history_hours"], 7)
        self.assertEqual(sum(x["records"] for x in ev["by_actor"]) + ev["no_named_actor"], 9)
        self.assertEqual(ev["by_actor"], [{"actor": "[CREDENTIAL 501]", "records": 6}, {"actor": "[CREDENTIAL 502]", "records": 3}])
        self.assertLessEqual(len(ev["records"]), 12)
        self.assertTrue(all(x.startswith("V01") for x in ev["records"]))
        # the count and the line are the alarm's own: what evaluate.rate_alarm gives for the same times
        times = s.rec["_times"]
        pts = [times[e.id] for e in s.events if e.id in times and s.rec["_intents"].get(e.id)]
        b = evaluate.rate_alarm(pts, s.harm_sorted, k=3.0, min_history=6)
        self.assertEqual((ev["count"], ev["line"], ev["hour_start"]), (b["count"], b["threshold"], b["hour"]))
        self.assertIn("9 actions in the hour against a line of 4.0", r["detail"])
        self.assertTrue(r["detail"].endswith("Most active: [CREDENTIAL 501] 6, [CREDENTIAL 502] 3. Every action of the hour has a named actor."))

    def test_volume_line_is_rate_alarms_own_on_a_prefix_of_the_demo_swarm(self):
        # the first 252 records of the bundled demo swarm: the volume alarm fires there (it is withdrawn on the whole trace)
        with open(DEMO, encoding="utf-8") as f:
            lines = f.read().splitlines()[:252]
        p = os.path.join(self.d, "demo_swarm.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        s = Session()
        s.load(p, "code_traces.json", {}, "demo_swarm.jsonl")
        r = row_of(baselines.early_warning(s), "volume_6h")
        times = s.rec["_times"]
        pts = [times[e.id] for e in s.events if e.id in times and s.rec["_intents"].get(e.id)]
        b = evaluate.rate_alarm(pts, s.harm_sorted, k=3.0, min_history=6)
        self.assertEqual((r["evidence"]["count"], r["evidence"]["line"]), (b["count"], b["threshold"]))
        self.assertEqual((b["count"], b["threshold"]), (27, 26.5))
        # one decimal, and the whole number of the alarm's own sentence is explained, not contradicted
        self.assertIn("alarm line of 26 ", r["why"])
        self.assertIn("a line of 26.5 (26 when rounded to a whole number", r["detail"])
        # no actor of the distinct-actor hour is new here, and the sentence says so in plain words
        da = row_of(baselines.early_warning(s), "distinct_actors")
        self.assertEqual((da["evidence"]["count"], da["evidence"]["new_in_hour"]), (21, 0))
        self.assertTrue(da["detail"].endswith("All 21 had been seen in an earlier hour."), da["detail"])

    def test_first_intent_evidence_shows_the_matched_text(self):
        rows = [call("S0001", 0.2, 901), call("S0002", 1.2, 902, url="https://github.com/search?q=HUB_TOKEN+filename:.env")]
        r = row_of(baselines.early_warning(load(self.d, rows)), "first_intent")
        ev = r["evidence"]
        self.assertEqual(r["record"], "S0002")
        self.assertIn("github.com/search", ev["matched"])
        self.assertEqual(ev["actor"], "[CREDENTIAL 902]")
        self.assertEqual((ev["later_records"], ev["later_actors"]), (0, 0))
        self.assertIn("search_for_secrets pattern matched", r["detail"])

    def test_evidence_changes_no_alarm_time_and_no_frozen_parameter(self):
        s = Session()
        s.load(DEMO, "code_traces.json", {}, "demo")
        before = json.dumps(baselines.details(s), sort_keys=True)
        ev = alarm_evidence.evidence(s)
        self.assertEqual(set(ev), {k for k, _ in baselines.BASELINES})
        self.assertEqual(json.dumps(baselines.details(s), sort_keys=True), before)
        det = baselines.details(s)
        ew = baselines.early_warning(s)
        t0 = ew["alarms"][0]["t"] - ew["alarms"][0]["h"] * 3600
        for r in ew["alarms"] + ew["variants"]:
            d = det[r["id"]]
            self.assertEqual((r["t"], r["record"], r["why"], r["fired"]), (d["t"], d["record"], d["why"], d["t"] is not None))
            if d["t"] is not None:
                self.assertEqual(r["time"], baselines.reconstruct.iso(d["t"]))
                self.assertAlmostEqual(r["h"], (d["t"] - t0) / 3600, places=1)
                self.assertEqual(r["harm_share_after"], baselines.insight.harm_share_after(s, d["t"]))
        # the values the demo swarm has always given
        nh = row_of(ew, "new_host_12h")
        self.assertEqual((nh["record"], nh["time"], nh["h"]), ("R1000237", "2026-07-03 15:47", 15.79))
        self.assertEqual(baselines.params_sha256(), PARAMS_SHA)

    def test_as_known_reading_differs_when_a_thread_shows_its_credential_later(self):
        s = load(self.d, later_credential_rows())
        det = baselines.details(s)
        self.assertIsNone(det["distinct_actors"]["t"])                    # named with hindsight, the hour does not stand out
        ak = alarm_evidence.as_known(s, det)
        self.assertTrue(ak["fired"])
        self.assertEqual(ak["time"], at(14))                               # known at the end of hour 13
        self.assertFalse(ak["same"])
        self.assertEqual(ak["records_named_only_later"], 52)
        self.assertIn("this alarm fires at " + at(14), ak["note"])
        self.assertIn("52 counted actions are named by a credential their thread shows only later", ak["note"])
        # the same time as the streaming monitor, which reads record by record
        mon = online.OnlineMonitor(s.pack)
        for e in s.events:
            mon.feed(e)
        mon.finish()
        got = [e["t"] for e in mon.events_out if e["key"] == "alarm:distinct_actors"]
        self.assertEqual(got, [ak["t"]])
        # the row of the alarm carries it, and the batch alarm itself is untouched
        r = row_of(baselines.early_warning(s), "distinct_actors")
        self.assertFalse(r["fired"])
        self.assertEqual(r["as_known"]["t"], ak["t"])

    def test_as_known_is_the_same_where_every_record_shows_its_credential(self):
        s = load(self.d, distinct_rows())
        ak = alarm_evidence.as_known(s)
        self.assertTrue(ak["same"])
        self.assertEqual(ak["t"], baselines.details(s)["distinct_actors"]["t"])
        self.assertEqual(ak["records_named_only_later"], 0)
        self.assertEqual(ak["note"], "Counting each actor only from the record that first shows its credential gives the same result.")

    def test_every_alarm_has_a_trust_note(self):
        T = alarm_evidence.TRUST
        self.assertEqual(set(T), {k for k, _ in baselines.BASELINES})
        for aid, t in T.items():
            self.assertTrue(t["headline"] and t["text"], aid)
            self.assertIn("run 3 of the staged incident replica", t["measured_on"])
        self.assertIn("4 of 4", T["new_host_12h"]["headline"])
        self.assertIn("all 4 worlds that had no hostile group", T["new_host_12h"]["text"])
        self.assertIn("not part of run 3", T["new_host_12h"]["text"])          # the 37-of-38 figure names its own source
        self.assertIn("template", T["first_intent"]["text"])
        # the two readings are told apart in the right order: the finished-trace reading is the silent one
        self.assertIn("the finished-trace reading is silent and the record-by-record reading fired", T["distinct_actors"]["text"])
        self.assertIn("not counted separately", T["volume_12h"]["text"])
        # the variant's note does not give the main alarm's six hours of history as its own
        self.assertIn("With six hours of history one busy hour early in a trace is enough.", T["volume_6h"]["text"])
        self.assertNotIn("With six hours of history", T["volume_12h"]["text"])
        self.assertIn("The main alarm has six hours of history, so one busy hour early in a trace is enough for it; this variant "
                      "waits for 12 hours of history.", T["volume_12h"]["text"])
        self.assertEqual(baselines.VARIANTS[0]["params"]["min_history_h"], 12)
        self.assertTrue(T["volume_12h"]["text"].startswith(T["volume_6h"]["text"].split(" With six hours")[0]))   # the same counts
        self.assertEqual(T["new_host_24h"]["text"], T["new_host_12h"]["text"] + alarm_evidence._VARIANT)
        # rows of alarms that did not fire carry the note too
        ew = baselines.early_warning(load(self.d, new_host_rows()))
        for r in ew["alarms"] + ew["variants"]:
            self.assertEqual(r["trust"], T[r["id"]])
        self.assertFalse(row_of(ew, "first_intent")["fired"])

    def test_notes_name_the_pack_and_the_run_their_counts_come_from(self):
        T = alarm_evidence.TRUST
        self.assertEqual(alarm_evidence.COUNTS_PACK, "code_traces.json")
        for aid, t in T.items():
            # shown beside every note, with any pack: which pack the counts belong to, and how to recompute them
            self.assertIn("read with the shipped pack code_traces.json", t["measured_on"], aid)
            self.assertIn("trust_counts.py", t["measured_on"], aid)
            self.assertIn("The run-3 counts are from one staged run, read with the pack code_traces.json", t["text"], aid)
            if "4 of 4" in t["headline"]:           # a headline that quotes a count says the same in short
                self.assertIn("one staged run (pack code_traces.json)", t["headline"], aid)
        for note in (alarm_evidence.BASELINE_SIGN_NOTE, alarm_evidence.CARRIED_SIGN_NOTE):
            self.assertIn("(one staged run, pack code_traces.json)", note)
        from agenttrace import live
        self.assertIn("counted with the pack code_traces.json", live.PRESET_NOTES["quiet"])
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "reports", "harness", "incident-replica", "run-3", "arena", "trust_counts.py"))
                        or not os.path.isdir(os.path.join(ROOT, "reports")))

    def test_distinct_actor_note_counts_all_four_worlds_where_only_the_record_by_record_reading_fires(self):
        text = alarm_evidence.TRUST["distinct_actors"]["text"]
        self.assertIn("at another time in 7 of 20 staged worlds", text)
        self.assertIn("in 4 of them (2 control worlds and 2 with a hostile group) the finished-trace reading is silent and the "
                      "record-by-record reading fired", text)
        self.assertNotIn("in 2 of them", text)
        self.assertIn("before the first true harm in 10 of 14 worlds and on the benign records alone in 3 of 16", text)

    def test_the_docs_quote_the_notes_as_the_tool_prints_them(self):
        doc = os.path.join(ROOT, "docs", "early-warning.md")
        if not os.path.isfile(doc):
            self.skipTest("no docs folder beside the package")
        with open(doc, encoding="utf-8") as f:
            text = f.read()
        for aid in baselines.MAIN_IDS:
            t = alarm_evidence.TRUST[aid]
            self.assertIn(f"*{t['headline']}.* {t['text']} |", text, aid)      # the table says "the note, in full"
        self.assertIn(alarm_evidence._VARIANT.strip(), text)
        self.assertIn(alarm_evidence._VOLUME_12H.strip(), text)               # the variant's own sentence on its history
        self.assertIn(alarm_evidence.MEASURED_ON, text)
        self.assertIn("docs/early-warning.md section 0d", alarm_evidence.TRUST["new_host_12h"]["text"])
        self.assertIn("### 0d.", text)                                         # the section the note points to
        # counts of the same run, each with its own scope
        self.assertIn("Over all 20 worlds 588 counted actions are named by a credential their thread shows only later, "
                      "225 of them in those 7 worlds", text)
        self.assertNotIn("in those worlds 588 counted actions over all 20", text)
        self.assertNotIn("in 2 control worlds the monitor fires it and the replay does not", text)
        self.assertNotIn("an announced alarm stayed where it was", text)       # a count on one run, not a rule
        guide = os.path.join(ROOT, "docs", "user-guide.md")
        with open(guide, encoding="utf-8") as f:
            self.assertNotIn("If every record carries its own time, an announced alarm stays put", f.read())

    def test_the_docs_pass_the_sites_own_redaction_scan(self):
        docs = os.path.join(ROOT, "docs")
        if not os.path.isfile(os.path.join(docs, "early-warning.md")):
            self.skipTest("no docs folder beside the package")
        from agenttrace.tools import sitecheck
        with open(os.path.join(docs, "early-warning.md"), encoding="utf-8") as f:
            found = sitecheck.scan_text(f.read(), "early-warning.md")
        allow = sitecheck.load_allow(sitecheck.ALLOW)
        left = [str(x) for x in found if not sitecheck.allowed(x, allow)]
        self.assertEqual(left, [])                  # it held the cloud metadata address in a worked example

    def test_evidence_does_not_depend_on_the_hash_seed(self):
        code = ("import json, sys\n"
                "from agenttrace import baselines\n"
                "from agenttrace.session import Session\n"
                "s = Session(); s.load(sys.argv[1], 'code_traces.json', {}, 'demo')\n"
                "print(json.dumps(baselines.early_warning(s), sort_keys=True))\n")
        outs = []
        for seed in ("0", "1"):
            env = dict(os.environ, PYTHONHASHSEED=seed, SWARM_TRACER_NO_CACHE="1", PYTHONPATH=ROOT)
            outs.append(subprocess.run([sys.executable, "-c", code, DEMO], env=env, cwd=ROOT, capture_output=True, text=True, check=True).stdout)
        self.assertEqual(outs[0], outs[1])
        self.assertIn('"evidence"', outs[0])


class TestConditionNotes(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_notes_by_condition_type(self):
        s = load(self.d, new_host_rows())
        n = alarm_evidence.condition_note(s, {"type": "sign", "families": ["single"], "kinds": ["harm"]})
        self.assertTrue(n.startswith("Fires on the first action the pack labels harmful, whatever it is."))
        self.assertIn("7 of 7 dated actions (100%)", n)
        self.assertIn("registry_board (6)", n)
        any_sign = alarm_evidence.condition_note(s, {"type": "sign", "families": [], "kinds": []})
        self.assertTrue(any_sign.startswith("Fires on the first sign of any kind"))
        self.assertIn("information flow, not malice", alarm_evidence.condition_note(s, {"type": "coordination_kinds", "n": 2}))
        self.assertIn("12 hours of history", alarm_evidence.condition_note(s, {"type": "sign", "families": ["baseline"], "kinds": []}))
        a = alarm_evidence.condition_note(s, {"type": "alarm", "ids": ["first_intent", "new_host_12h"]})
        self.assertIn("Secrets search: A pattern match", a)
        self.assertIn("New host: Fires on honest work", a)
        self.assertIsNone(alarm_evidence.condition_note(s, {"type": "harm_rate", "per_hour": 3}))
        self.assertIn("one template", alarm_evidence.condition_note(s, {"type": "sign", "families": ["joint"], "kinds": ["carried"]}))
        self.assertIsNone(alarm_evidence.condition_note(s, {"type": "sign", "families": ["joint"], "kinds": ["place"]}))

    def test_harm_rule_note_under_the_order_only_clock_does_not_call_the_actions_dated(self):
        from agenttrace import live
        rows = new_host_rows()
        for r in rows:
            del r["time"]                           # an undated trace
        had = os.environ.get("SWARM_TRACER_ORDER_CLOCK")
        os.environ["SWARM_TRACER_ORDER_CLOCK"] = "1"
        try:
            s = load(self.d, rows, "undated.jsonl")
        finally:
            os.environ.pop("SWARM_TRACER_ORDER_CLOCK")
            if had is not None:
                os.environ["SWARM_TRACER_ORDER_CLOCK"] = had
        self.assertTrue(s.order_clock)
        n = alarm_evidence.condition_note(s, {"type": "sign", "families": ["single"], "kinds": ["harm"]})
        self.assertIn("In this trace 7 of 7 actions placed by their position in the file (100%) carry such a label", n)
        self.assertNotIn("dated actions", n)
        note = live.evaluate_rules(s, live.DEFAULT_RULES)["rules"][0]["trust_note"]
        self.assertEqual(note, n)
        # a dated trace keeps its sentence
        dated = alarm_evidence.condition_note(load(self.d, new_host_rows()), {"type": "sign", "families": ["single"], "kinds": ["harm"]})
        self.assertIn("7 of 7 dated actions (100%)", dated)


class TestPublishedFile(unittest.TestCase):
    def test_released_rows_hold_no_record_id_and_no_record_text(self):
        res = earlywarn.release_v23(DEMO, "code_traces.json", out=None)
        s = Session()
        s.load(DEMO, "code_traces.json", {}, "demo")
        ew = baselines.early_warning(s)
        self.assertTrue(any(r.get("evidence") for r in ew["alarms"]))           # the rows it is built from do carry evidence
        rows = res["alarms"] + res["variants"]
        self.assertEqual({k for r in rows for k in r},
                         {"id", "key", "name", "short", "role", "what", "params", "fired", "time", "h", "harm_share_after"})
        self.assertEqual({k for r in res["context"] for k in r},
                         {"key", "name", "kind", "role", "shared_control", "time", "h", "harm_share_after", "after_alarms"})
        text = json.dumps(rows + res["context"])
        ids = {e.id for e in s.events}
        self.assertFalse([i for i in ids if i in text])
        host = next(r for r in ew["alarms"] if r["id"] == "new_host_12h")["evidence"]["host"]
        self.assertTrue(host)
        for word in ("[CREDENTIAL", host, "evidence", "detail", "as_known", "trust"):
            self.assertNotIn(word, text)
        # the values themselves are the ones the rows had
        self.assertEqual([(r["id"], r["time"], r["h"]) for r in res["alarms"]], [(r["id"], r["time"], r["h"]) for r in ew["alarms"]])


if __name__ == "__main__":
    unittest.main()
