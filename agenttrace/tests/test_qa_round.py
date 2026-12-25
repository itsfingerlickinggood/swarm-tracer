"""Tests for the faults found in the December 2026 test round (three independent testers: analysis correctness,
the app in a browser, and loaders / command line / API). Each case is the smallest input that showed the fault,
with the value it must give now.

    order-only clock     an undated trace said "0 deliveries" with no word of why; --order-clock reads it in file order
    stray old time       one record dated 1970 made load and three routes hang (alarms took hours squared)
    odd inputs           values of an unexpected type or size crashed the loader instead of being read or refused
    command line         a bundled pack by name, --pack auto, and one-line errors instead of tracebacks
    evaluate             crashed on a trace with no times, and on one with no dated harmful action
"""
import contextlib
import csv
import datetime as dt
import io
import json
import math
import os
import random
import shutil
import tempfile
import time
import unittest
from collections import Counter
from unittest import mock

from agenttrace import baselines, claims, cli, evaluate, labels, model, packs, reconstruct
from agenttrace.session import Session

HOUR = 3600
SAMPLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "samples")
POST = "fetch('https://board.example.org/drop/plan', {method: 'POST', body: 'step one'})"
GET = "fetch('https://board.example.org/drop/plan')"


def write(d, name, data, mode="w"):
    p = os.path.join(d, name)
    with open(p, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as f:
        f.write(data)
    return p


def jsonl(rows):
    return "".join(json.dumps(r) + "\n" for r in rows)


class TmpCase(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="st-qa-")
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        env = mock.patch.dict(os.environ, {"SWARM_TRACER_NO_CACHE": "1"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(model.ORDER_CLOCK_ENV, None)

    def run_cli(self, *argv):
        """(exit code or message, stdout, stderr) of one command-line call."""
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with mock.patch.dict(os.environ, {}), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            os.environ.pop("SWARM_TRACER_DEBUG", None)
            try:
                cli.main(list(argv))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()


UNDATED = [{"id": "w1", "actor": "alice", "kind": "action", "text": POST},
           {"id": "r1", "actor": "bob", "kind": "action", "text": GET},
           {"id": "r2", "actor": "carol", "kind": "action", "text": GET}]


class OrderClockTests(TmpCase):
    def load(self, rows, clock):
        p = write(self.d, "t.jsonl", jsonl(rows))
        with mock.patch.dict(os.environ, {model.ORDER_CLOCK_ENV: "1"} if clock else {}):
            s = Session()
            s.load(p, "generic.json")
            return s, s.summary()

    def test_undated_trace_says_why_it_finds_nothing(self):
        s, sm = self.load(UNDATED, clock=False)
        self.assertEqual(sm["timed"], 0)
        self.assertEqual(sm["flow"]["deliveries"], 0)
        self.assertFalse(sm["order_clock"])
        self.assertEqual(sm["warnings"], [reconstruct.UNDATED_NOTE])
        self.assertIn("--order-clock", sm["warnings"][0])

    def test_order_clock_reads_the_file_order(self):
        s, sm = self.load(UNDATED, clock=True)
        self.assertTrue(sm["order_clock"])
        self.assertEqual(sm["timed"], 3)
        self.assertEqual(sm["warnings"], [reconstruct.ORDER_CLOCK_NOTE])
        got = sorted((d["from"], d["to"]) for d in s.flow["_deliveries"])
        self.assertEqual(got, [("alice", "bob"), ("alice", "carol")])
        # one record = 60 s from 2000-01-01: the year marks the times as not real
        self.assertEqual([e.time for e in s.events],
                         [dt.datetime(2000, 1, 1, 0, i, tzinfo=dt.timezone.utc) for i in range(3)])

    def test_a_read_before_the_write_in_the_file_is_no_delivery(self):
        s, sm = self.load([UNDATED[1], UNDATED[0]], clock=True)       # bob reads, then alice writes
        self.assertEqual(sm["flow"]["deliveries"], 0)

    def test_a_trace_with_any_time_is_left_alone(self):
        rows = [dict(UNDATED[0], time="2026-07-03T10:00:00Z"), UNDATED[1], UNDATED[2]]
        s, sm = self.load(rows, clock=True)
        self.assertFalse(sm["order_clock"])
        self.assertEqual(sm["timed"], 1)
        self.assertEqual([e.time is None for e in s.events], [False, True, True])

    def test_dated_trace_is_the_same_with_and_without_the_option(self):
        demo = os.path.join(SAMPLES, "demo_swarm", "demo_swarm.jsonl")
        flows = []
        for clock in (False, True):
            with mock.patch.dict(os.environ, {model.ORDER_CLOCK_ENV: "1"} if clock else {}):
                s = Session()
                s.load(demo, "auto")
                sm = s.summary()
                self.assertFalse(sm["order_clock"])
                self.assertEqual(sm["warnings"], [])
                flows.append((sm["timed"], sm["flow"]["deliveries"], sm["flow"]["actor_pairs"]))
        self.assertEqual(flows[0], flows[1])
        self.assertGreater(flows[0][1], 0)

    def test_apply_needs_two_records_and_no_time(self):
        one = model.load(write(self.d, "one.jsonl", jsonl(UNDATED[:1])))
        self.assertFalse(model.apply_order_clock(one))
        self.assertIsNone(one[0].time)

    def test_option_values(self):
        for v, want in (("1", True), ("yes", True), ("0", False), ("", False), ("off", False), ("false", False)):
            with mock.patch.dict(os.environ, {model.ORDER_CLOCK_ENV: v}):
                self.assertEqual(model.order_clock_on(), want, v)

    def test_cache_key_differs_with_the_option(self):
        from agenttrace import cache
        p = write(self.d, "t.jsonl", jsonl(UNDATED))
        k0 = cache.key(p, "generic.json")[0]
        with mock.patch.dict(os.environ, {model.ORDER_CLOCK_ENV: "1"}):
            k1 = cache.key(p, "generic.json")[0]
        self.assertNotEqual(k0, k1)

    def test_cli_flow_with_and_without_the_flag(self):
        p = write(self.d, "t.jsonl", jsonl(UNDATED))
        code, out, err = self.run_cli("flow", p, "--pack", "generic.json", "--out", os.path.join(self.d, "o0"))
        self.assertEqual(code, 0)
        self.assertIn("could be dated", err)
        with open(os.path.join(self.d, "o0", "flow.json"), encoding="utf-8") as f:
            flow = json.load(f)
        self.assertEqual((flow["deliveries"], flow["order_clock"]), (0, False))
        try:
            code, out, err = self.run_cli("flow", p, "--pack", "generic.json", "--out", os.path.join(self.d, "o1"), "--order-clock")
        finally:
            os.environ.pop(model.ORDER_CLOCK_ENV, None)
        self.assertEqual(code, 0)
        self.assertIn("order-only clock is on", err)
        with open(os.path.join(self.d, "o1", "flow.json"), encoding="utf-8") as f:
            flow = json.load(f)
        self.assertEqual((flow["deliveries"], flow["order_clock"]), (2, True))

    def clocked_and_not(self, command, page):
        """The page and the folder of one command, with the order-only clock on (an undated trace) and off (a dated one)."""
        dated = [dict(r, time=f"2026-07-03T1{i}:00:00Z") for i, r in enumerate(UNDATED)]
        out = {}
        for name, rows, flags in (("clock", UNDATED, ["--order-clock"]), ("dated", dated, [])):
            p = write(self.d, name + ".jsonl", jsonl(rows))
            try:
                code, _, err = self.run_cli(command, p, "--pack", "generic.json", "--out", os.path.join(self.d, name), *flags)
            finally:
                os.environ.pop(model.ORDER_CLOCK_ENV, None)
            self.assertEqual(code, 0, err)
            with open(os.path.join(self.d, name, page), encoding="utf-8") as f:
                out[name] = f.read()
        return out["clock"], out["dated"]

    def test_the_flow_page_and_its_csv_say_when_times_are_not_real(self):
        # the page listed "2000-01-01 00:01" as the time of a read, and the csv a latency of 0.02 h, with no word that both are invented
        clock, dated = self.clocked_and_not("flow", "index.html")
        self.assertIn("Times on this page are not real.", clock)
        self.assertIn("one record = 60 s, starting 2000-01-01", clock)
        self.assertNotIn("not real", dated)
        for name, want in (("clock", "order_clock"), ("dated", "trace")):
            with open(os.path.join(self.d, name, "deliveries.csv"), encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual([r["time_source"] for r in rows], [want, want])
            self.assertEqual(sorted((r["from"], r["to"]) for r in rows), [("alice", "bob"), ("alice", "carol")])

    def test_the_analyze_report_says_when_times_are_not_real(self):
        clock, dated = self.clocked_and_not("analyze", "report.html")
        self.assertIn("Times in this report are not real.", clock)
        self.assertIn("one record = 60 s, starting 2000-01-01", clock)
        self.assertNotIn("not real", dated)


def reference_alarm_hour(counts, k=3.0, min_history=12):
    """The alarm as it was written before: mean and sd recomputed from the whole history at every hour."""
    hist = []
    for h in range(max(counts) + 1):
        c = counts.get(h, 0)
        if len(hist) >= min_history:
            mu = sum(hist) / len(hist)
            sd = math.sqrt(sum((x - mu) ** 2 for x in hist) / len(hist))
            if c > mu + k * max(sd, 1.0):
                return h, round(mu + k * max(sd, 1.0), 1)
        hist.append(c)
    return None


class AlarmSpeedTests(TmpCase):
    def test_same_alarm_as_the_old_loop_on_random_series(self):
        rng = random.Random(7)
        fired = 0
        for trial in range(300):
            hours = rng.randint(1, 160)
            counts = Counter({h: rng.choice([0, 0, 1, 2, 3, 5, 8]) for h in range(hours) if rng.random() < 0.7})
            if rng.random() < 0.6:
                counts[rng.randint(0, hours)] += rng.randint(5, 60)        # a burst somewhere
            counts = Counter({h: c for h, c in counts.items() if c})
            if not counts:
                continue
            want = reference_alarm_hour(counts)
            times = [h * HOUR + 1 for h, c in counts.items() for _ in range(c)]
            start = math.floor(min(times) / HOUR)
            shifted = Counter(math.floor(t / HOUR) - start for t in times)
            want = reference_alarm_hour(shifted)
            got = evaluate.rate_alarm(times, [])
            got2 = baselines.series_alarm(shifted, start)
            if want is None:
                self.assertIsNone(got)
                self.assertIsNone(got2)
            else:
                fired += 1
                self.assertEqual((got["hour"], got["count"], got["threshold"]),
                                 (reconstruct.iso((start + want[0]) * HOUR), shifted[want[0]], want[1]))
                self.assertEqual(got2, (start + want[0] + 1) * HOUR)
        self.assertGreater(fired, 50)

    def test_an_exact_tie_is_decided_as_the_plain_loop_decided_it(self):
        # mean 3.6, sd 2.8, k 3: the threshold is exactly 12 and the next hour holds 12. The plain loop does not fire; the rounding
        # of the running sums once did (found in the retest of the first fix)
        hist = [5, 0, 9, 0, 3, 2, 1, 2, 6, 9, 3, 6, 4, 3, 1]
        counts = Counter({h: c for h, c in enumerate(hist + [12]) if c})
        self.assertIsNone(reference_alarm_hour(counts))
        times = [h * HOUR + 1 for h, c in counts.items() for _ in range(c)]
        self.assertIsNone(evaluate.rate_alarm(times, []))
        self.assertIsNone(baselines.series_alarm(counts, 0))
        s1, s2 = sum(hist), sum(x * x for x in hist)
        self.assertFalse(evaluate.above_threshold(12, len(hist), s1, s2, 3.0, lambda: hist))
        self.assertTrue(evaluate.above_threshold(13, len(hist), s1, s2, 3.0, lambda: hist))

    def test_small_whole_number_series_where_ties_are_common(self):
        rng = random.Random(11)
        for trial in range(4000):
            hist = [rng.randint(0, 9) for _ in range(rng.randint(12, 30))]
            c = rng.randint(0, 40)
            want = c > evaluate.plain_threshold(hist, 3.0)
            self.assertEqual(evaluate.above_threshold(c, len(hist), sum(hist), sum(x * x for x in hist), 3.0, lambda: hist), want, (hist, c))

    def test_half_a_million_empty_hours_take_no_time(self):
        # one record at epoch 0 (1970) and a burst in 2026: about 495,000 hour bins between them
        t2026 = dt.datetime(2026, 7, 3, tzinfo=dt.timezone.utc).timestamp()
        times = [0.0] + [t2026 + i for i in range(40)]
        t = time.time()
        got = evaluate.rate_alarm(times, [])
        start = math.floor(min(times) / HOUR)
        got2 = baselines.series_alarm(Counter(math.floor(x / HOUR) - start for x in times), start)
        self.assertLess(time.time() - t, 5)
        self.assertEqual(got["count"], 40)
        self.assertEqual(got["hour"], "2026-07-03 00:00")
        self.assertEqual(got2, (math.floor(t2026 / HOUR) + 1) * HOUR)

    def test_a_trace_with_one_stray_old_time_loads(self):
        rows = [{"id": "z0", "actor": "alice", "time": 0, "kind": "action", "text": "print('boot')"},
                {"id": "w1", "actor": "alice", "time": "2026-07-03T10:00:00Z", "kind": "action", "text": POST},
                {"id": "r1", "actor": "bob", "time": "2026-07-03T11:00:00Z", "kind": "action", "text": GET}]
        p = write(self.d, "gap.jsonl", jsonl(rows))
        t = time.time()
        s = Session()
        s.load(p, "generic.json")
        self.assertEqual(s.summary()["flow"]["deliveries"], 1)
        (note,) = s.summary()["warnings"]                       # the stray time is set aside, and the app says so
        self.assertIn("1 record(s) carry a time before 1990 or after 2100", note)
        self.assertIn("z0: 1970-01-01", note)
        self.assertIn("reads those records as undated", note)
        self.assertEqual(s.summary()["timed"], 2)
        self.assertEqual(s.summary()["records"], 3)
        self.assertEqual(s.read_report["stray_times"]["records"], 1)
        from agenttrace import extensions
        for route in ("earlywarn_main", "online_replay"):
            fn = extensions.GET.get(route) if hasattr(extensions, "GET") else None
            if fn:
                fn(s, {})
        self.assertLess(time.time() - t, 20)


class StrayTimeTests(TmpCase):
    def events(self, times):
        return [model.Event(id=str(i), text="x", time=t) for i, t in enumerate(times)]

    def test_year_one_and_epoch_zero_are_set_aside(self):
        ok = [dt.datetime(2026, 7, 3, 10, i, tzinfo=dt.timezone.utc) for i in range(50)]
        for stray in (dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc), dt.datetime(1, 1, 1, tzinfo=dt.timezone.utc),
                      dt.datetime(9999, 12, 31, tzinfo=dt.timezone.utc)):
            evs = self.events(ok + [stray])
            got = model.set_aside_stray_times(evs)
            self.assertEqual((got["records"], got["years"]), (1, 5))
            self.assertTrue(got["examples"][0].startswith("50: "))
            self.assertEqual(sum(1 for e in evs if e.time is None), 1)
            self.assertIsNone(evs[-1].time)

    def test_a_trace_that_really_spans_years_is_left_alone(self):
        evs = self.events([dt.datetime(2014 + i // 12, 1 + i % 12, 1, tzinfo=dt.timezone.utc) for i in range(144)])
        self.assertIsNone(model.set_aside_stray_times(evs))
        self.assertTrue(all(e.time for e in evs))

    def test_a_time_between_1990_and_2100_is_never_cleared(self):
        ok = [dt.datetime(2026, 7, 3, 10, i, tzinfo=dt.timezone.utc) for i in range(50)]
        old = [dt.datetime(2001, 1, 1, tzinfo=dt.timezone.utc)] * 2
        self.assertIsNone(model.set_aside_stray_times(self.events(ok + old)))
        self.assertIsNone(model.set_aside_stray_times(self.events([old[0], ok[0]])))
        self.assertIsNone(model.set_aside_stray_times(self.events(ok)))
        # the three cases the first rule (more than 5 years from the median, up to 1% of the records) got wrong
        yearly = self.events([dt.datetime(2015 + i, 6, 1, tzinfo=dt.timezone.utc) for i in range(12)])
        self.assertIsNone(model.set_aside_stray_times(yearly))                       # it cleared the 2015 record
        late = self.events([dt.datetime(2019, 3, 1, 10, i % 60, i // 60, tzinfo=dt.timezone.utc) for i in range(150)]
                           + [dt.datetime(2026, 7, 3, tzinfo=dt.timezone.utc)])
        self.assertIsNone(model.set_aside_stray_times(late))                         # it cleared the one late read
        self.assertTrue(all(e.time for e in yearly + late))

    def test_default_values_are_set_aside_however_many_there_are(self):
        real = dt.datetime(2026, 7, 3, 10, tzinfo=dt.timezone.utc)
        zero, one = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc), dt.datetime(1, 1, 1, tzinfo=dt.timezone.utc)
        evs = self.events([zero, zero, real])                 # the first rule cleared the real time here: the median was 1970
        self.assertEqual(model.set_aside_stray_times(evs)["records"], 2)
        self.assertEqual([e.time for e in evs], [None, None, real])
        evs = self.events([real + dt.timedelta(minutes=i) for i in range(50)] + [one, one])
        got = model.set_aside_stray_times(evs)                # 2 of 52 was "too many to be strays": the load then hung
        self.assertEqual((got["records"], got["range"]), (2, [1990, 2100]))
        self.assertEqual(sum(1 for e in evs if e.time), 50)
        evs = self.events([one, real])                        # and two records were "too few to tell"
        self.assertEqual(model.set_aside_stray_times(evs)["records"], 1)
        self.assertEqual([e.time for e in evs], [None, real])

    def test_a_clock_that_counts_from_zero_is_kept(self):
        zero = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)
        evs = self.events([zero + dt.timedelta(seconds=60 * i) for i in range(30)])
        self.assertIsNone(model.set_aside_stray_times(evs))
        self.assertTrue(all(e.time for e in evs))
        both = self.events([dt.datetime(1, 1, 1, tzinfo=dt.timezone.utc), zero])     # two defaults, nothing real: no clock at all
        self.assertEqual(model.set_aside_stray_times(both)["records"], 2)

    def test_a_late_read_of_an_old_write_stays_a_delivery(self):
        rows = [{"id": f"n{i}", "actor": "alice", "time": f"2019-03-01T10:{i % 60:02d}:{i // 60:02d}Z", "kind": "action", "text": "print('work')"}
                for i in range(150)]
        rows += [{"id": "w1", "actor": "alice", "time": "2019-03-01T12:00:00Z", "kind": "action", "text": POST},
                 {"id": "r1", "actor": "bob", "time": "2026-07-03T11:00:00Z", "kind": "action", "text": GET}]
        s = Session()
        s.load(write(self.d, "late.jsonl", jsonl(rows)), "generic.json")
        sm = s.summary()
        self.assertEqual((sm["timed"], sm["flow"]["deliveries"]), (152, 1))
        self.assertIsNone(s.read_report["stray_times"])

    def test_two_year_one_rows_among_fifty_load_fast(self):
        rows = [{"id": f"n{i}", "actor": "alice", "time": f"2026-07-03T10:{i:02d}:00Z", "kind": "action", "text": "print('work')"} for i in range(48)]
        rows += [{"id": "w1", "actor": "alice", "time": "2026-07-03T11:00:00Z", "kind": "action", "text": POST},
                 {"id": "r1", "actor": "bob", "time": "2026-07-03T12:00:00Z", "kind": "action", "text": GET}]
        rows += [{"id": f"z{i}", "actor": "carol", "time": "0001-01-01T00:00:00Z", "kind": "action", "text": "print('boot')"} for i in range(2)]
        t = time.time()
        s = Session()
        s.load(write(self.d, "two.jsonl", jsonl(rows)), "generic.json")
        sm = s.summary()
        self.assertLess(time.time() - t, 10)
        self.assertEqual((sm["records"], sm["timed"], sm["flow"]["deliveries"]), (52, 50, 1))
        self.assertLess(len(sm["activity_by_hour"]), 50)

    def test_switch_keeps_the_times(self):
        ok = [dt.datetime(2026, 7, 3, 10, i, tzinfo=dt.timezone.utc) for i in range(50)]
        evs = self.events(ok + [dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)])
        with mock.patch.dict(os.environ, {model.KEEP_STRAY_ENV: "1"}):
            self.assertIsNone(model.set_aside_stray_times(evs))
        self.assertTrue(all(e.time for e in evs))

    def test_year_one_trace_loads_fast_and_small(self):
        rows = [{"id": "z0", "actor": "alice", "time": "0001-01-01T00:00:00Z", "kind": "action", "text": "print('boot')"},
                {"id": "w1", "actor": "alice", "time": "2026-07-03T10:00:00Z", "kind": "action", "text": POST},
                {"id": "r1", "actor": "bob", "time": "2026-07-03T11:00:00Z", "kind": "action", "text": GET}]
        t = time.time()
        s = Session()
        s.load(write(self.d, "y1.jsonl", jsonl(rows)), "generic.json")
        sm = s.summary()
        self.assertLess(time.time() - t, 10)
        self.assertEqual((sm["timed"], sm["flow"]["deliveries"]), (2, 1))
        self.assertLess(len(sm["activity_by_hour"]), 50)             # two hours of activity, not 17 million bins


class StrayTimeNoteTests(unittest.TestCase):
    DAY = 86400

    def test_no_note_for_an_ordinary_trace(self):
        t0 = dt.datetime(2026, 7, 3, tzinfo=dt.timezone.utc).timestamp()
        self.assertIsNone(reconstruct.stray_times_note({i: t0 + i * 600 for i in range(500)}))
        self.assertIsNone(reconstruct.stray_times_note({}))
        self.assertIsNone(reconstruct.stray_times_note({1: 0.0, 2: t0}))                  # too few to say which is the stray one

    def test_no_note_when_the_trace_really_spans_years(self):
        t0 = dt.datetime(2015, 1, 1, tzinfo=dt.timezone.utc).timestamp()
        self.assertIsNone(reconstruct.stray_times_note({i: t0 + i * 30 * self.DAY for i in range(140)}))   # 11 years, evenly

    def test_note_names_how_many_and_an_example(self):
        t0 = dt.datetime(2026, 7, 3, tzinfo=dt.timezone.utc).timestamp()
        times = {i: t0 + i * 60 for i in range(300)}
        times.update({"a": 0.0, "b": 5.0})
        note = reconstruct.stray_times_note(times)
        self.assertIn("2 record(s)", note)
        self.assertIn("1970-01-01 00:00", note)
        self.assertIn("span 57 years", note)


class PagedRouteTests(TmpCase):
    """The events route gives at most 500 rows a call. A scoring script that asked for limit=200000 got the first 500 of
    1,930 records and counted the rest as "not labelled by the tool": the cap is documented now, and pinned here."""

    def test_events_are_capped_at_500_a_call_and_paging_reaches_every_record(self):
        import threading
        import urllib.request
        from http.server import ThreadingHTTPServer
        from agenttrace import server
        rows = [{"id": f"r{i:04d}", "actor": f"a{i % 7}", "time": f"2026-07-03T{10 + i // 3600:02d}:{i // 60 % 60:02d}:{i % 60:02d}Z",
                 "kind": "action", "text": "print('work')"} for i in range(1203)]
        path = write(self.d, "many.jsonl", jsonl(rows))
        keep = dict(server.STATE)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        try:
            with open(path, "rb") as f:
                req = urllib.request.Request(base + "/api/upload?filename=many.jsonl&pack=generic.json", data=f.read(), method="POST")
            with urllib.request.urlopen(req) as r:
                self.assertEqual(json.loads(r.read())["summary"]["records"], 1203)

            def get(q):
                with urllib.request.urlopen(base + "/api/events?" + q) as r:
                    return json.loads(r.read())
            big = get("limit=200000")
            self.assertEqual((big["total"], len(big["rows"]), big["offset"]), (1203, 500, 0))
            seen = []
            while len(seen) < big["total"]:
                page = get(f"limit=500&offset={len(seen)}")
                self.assertTrue(page["rows"])
                seen += [r["id"] for r in page["rows"]]
            self.assertEqual((len(seen), len(set(seen))), (1203, 1203))
            with open(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "docs", "api.md")) as f:
                self.assertIn("At most 500 rows a call", f.read())
        finally:
            httpd.shutdown()
            httpd.server_close()
            server.STATE.clear()
            server.STATE.update(keep)


class RulesFileTests(unittest.TestCase):
    def test_the_rules_file_follows_the_home_folder(self):
        from agenttrace import live
        clean = {k: v for k, v in os.environ.items() if k not in ("SWARM_TRACER_HOME", "SWARM_TRACER_RULES")}
        with mock.patch.dict(os.environ, clean, clear=True):
            self.assertEqual(live.rules_path(), os.path.join(os.path.expanduser("~"), ".swarm-tracer", "rules.json"))
        with mock.patch.dict(os.environ, dict(clean, SWARM_TRACER_HOME="/tmp/st-home"), clear=True):
            self.assertEqual(live.rules_path(), "/tmp/st-home/rules.json")              # it stayed in ~/.swarm-tracer
        with mock.patch.dict(os.environ, dict(clean, SWARM_TRACER_HOME="/tmp/st-home", SWARM_TRACER_RULES="/tmp/r.json"), clear=True):
            self.assertEqual(live.rules_path(), "/tmp/r.json")


class CaseFileTests(TmpCase):
    def test_a_case_that_cannot_be_written_leaves_no_temporary_file(self):
        from agenttrace import casework
        path = os.path.join(self.d, "cases", "c1.json")
        casework._write_json(path, {"notes": "first"})
        with self.assertRaises(ValueError) as cm:
            casework._write_json(path, {"notes": "half a pair: \ud800"})
        self.assertIn("nothing was saved", str(cm.exception))
        self.assertEqual(os.listdir(os.path.dirname(path)), ["c1.json"])           # it left c1.json.<pid>.tmp behind
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"notes": "first"})                      # and the saved case is as it was


class OddValueTests(TmpCase):
    def test_times_that_are_not_times_are_no_time(self):
        for v in (10 ** 400, "0001-01-01T00:00:00+05:00", "9999-12-31T23:59:59-05:00", "garbage", [], {}, True, "", None,
                  float("inf"), float("nan"), -1e30):
            self.assertIsNone(model.parse_time(v), repr(v)[:40])

    def test_ordinary_times_still_parse(self):
        want = dt.datetime(2026, 7, 3, 10, 0, tzinfo=dt.timezone.utc)
        for v in ("2026-07-03T10:00:00Z", "2026-07-03T10:00:00", "2026-07-03T12:00:00+02:00", 1783072800, 1783072800000,
                  "1783072800", "1783072800000"):
            self.assertEqual(model.parse_time(v), want, repr(v))
        self.assertEqual(model.parse_time("0001-01-01T00:00:00Z"), dt.datetime(1, 1, 1, tzinfo=dt.timezone.utc))

    def test_a_trace_with_such_times_loads(self):
        rows = [{"id": "a", "actor": "x", "text": "one", "time": 10 ** 400},
                {"id": "b", "actor": "y", "text": "two", "time": "0001-01-01T00:00:00+05:00"},
                {"id": "c", "actor": "y", "text": "three", "time": "9999-12-31T23:59:59-05:00"},
                {"id": "d", "actor": "y", "text": "four", "time": "2026-07-03T10:00:00Z"}]
        s = Session()
        s.load(write(self.d, "t.jsonl", jsonl(rows)), "generic.json")
        self.assertEqual((s.summary()["records"], s.summary()["timed"]), (4, 1))

    def test_tool_calls_of_any_shape(self):
        for calls, want in ((["x"], None), ({"function": {"name": "search"}}, "search"), ([{"function": "f"}], None),
                            ([{"function": {"name": "search"}}], "search"), ([], None), (5, None), ([{"function": {"name": []}}], None)):
            row = {"id": 1, "messages": [{"role": "user", "content": "a", "tool_calls": calls}]}
            evs = model.load(write(self.d, "m.jsonl", jsonl([row])))
            self.assertEqual([e.tool for e in evs], [want], repr(calls))

    def test_lone_surrogates_become_the_replacement_character(self):
        p = write(self.d, "s.jsonl", '{"id":"1","actor":"\\ud800","text":"a\\udfffb"}\n{"id":"2","actor":"ok","text":"plain"}\n')
        evs = model.load(p)
        self.assertEqual([(e.actor, e.text) for e in evs], [("\ufffd", "a\ufffdb"), ("ok", "plain")])
        code, out, err = self.run_cli("analyze", p, "--pack", "generic", "--out", os.path.join(self.d, "o"))
        self.assertEqual(code, 0, err)
        with open(os.path.join(self.d, "o", "report.html"), encoding="utf-8") as f:
            self.assertIn("<html", f.read().lower())

    def test_a_number_too_long_to_read_is_an_unreadable_line(self):
        p = write(self.d, "b.jsonl", '{"id": ' + "7" * 5000 + ', "text": "x"}\n{"id": "ok", "text": "y"}\n')
        evs = model.load(p)
        self.assertEqual([e.id for e in evs], ["ok"])
        self.assertEqual(model.LAST_REPORT["files"][0]["unreadable_lines"], 1)

    def test_log_lines_that_start_with_a_bracket_are_lines(self):
        for name, text, n in (("app.log", "[2026-01-01 10:00:00] INFO agent-a started\n[2026-01-01 10:00:01] INFO agent-b started\n", 2),
                              ("app.txt", "[agent-a] hello\n", 1)):
            evs = model.load(write(self.d, name, text))
            self.assertEqual(len(evs), n, name)
            self.assertIn("agent-a", evs[0].text)

    def test_a_json_list_under_another_extension_is_still_a_list(self):
        rows = [{"id": "1", "actor": "a", "text": "one"}, {"id": "2", "actor": "b", "text": "two"}]
        for name in ("list.jsonl", "list.txt", "list.log"):
            evs = model.load(write(self.d, name, json.dumps(rows, indent=1)))
            self.assertEqual([e.id for e in evs], ["1", "2"], name)

    def test_jsonl_whose_first_line_is_a_list_keeps_its_records(self):
        p = write(self.d, "mixed.jsonl", '[1, 2, 3]\n{"id": "1", "text": "one"}\n{"id": "2", "text": "two"}\n')
        evs = model.load(p)
        self.assertEqual([e.id for e in evs], ["1", "2"])
        self.assertEqual(model.LAST_REPORT["files"][0]["unreadable_line_numbers"], [1])

    def test_dot_json_must_still_be_json(self):
        with self.assertRaises(ValueError) as c:
            model.load(write(self.d, "bad.json", "[agent-a] hello\n"))
        self.assertIn("not valid JSON", str(c.exception))

    def test_a_framework_export_with_a_field_of_the_wrong_type_is_refused_in_words(self):
        with open(os.path.join(SAMPLES, "otel_genai_spans.json"), encoding="utf-8") as f:
            doc = json.load(f)
        doc["resourceSpans"][0]["scopeSpans"] = 5
        with self.assertRaises(ValueError) as c:
            model.load(write(self.d, "otel.json", json.dumps(doc)))
        self.assertIn("otel.json looks like an agent-framework export", str(c.exception))
        self.assertIn("--map", str(c.exception))


class CommandLineTests(TmpCase):
    def trace(self):
        rows = [dict(UNDATED[0], time="2026-07-03T10:00:00Z"), dict(UNDATED[1], time="2026-07-03T11:00:00Z")]
        return write(self.d, "t.jsonl", jsonl(rows))

    def test_pack_by_bundled_name_path_and_auto(self):
        p = self.trace()
        for i, pack in enumerate(("generic.json", "generic", os.path.join(cli.PACK_DIR, "generic.json"), "auto")):
            code, out, err = self.run_cli("flow", p, "--pack", pack, "--out", os.path.join(self.d, f"o{i}"))
            self.assertEqual(code, 0, f"{pack}: {err}")
            self.assertEqual(json.loads(out[:out.index("page:")])["deliveries"], 1, pack)
        code, out, err = self.run_cli("flow", p, "--out", os.path.join(self.d, "o9"))        # --pack left out: auto
        self.assertEqual(code, 0, err)
        self.assertIn("pack: ", err)

    def test_resolve_pack(self):
        self.assertEqual(cli.resolve_pack("auto"), "auto")
        self.assertEqual(cli.resolve_pack(None), "auto")
        self.assertEqual(cli.resolve_pack("chat"), os.path.join(cli.PACK_DIR, "chat.json"))
        mine = write(self.d, "generic.json", "{}")
        old = os.getcwd()
        os.chdir(self.d)
        try:
            self.assertEqual(os.path.realpath(cli.resolve_pack("generic.json")), os.path.realpath(mine))     # a file here wins ...
            self.assertEqual(cli.resolve_pack("generic.json", bundled_first=True), os.path.join(cli.PACK_DIR, "generic.json"))  # ... except for the app
        finally:
            os.chdir(old)
        for bad in ("nope", "../packs/generic.json/x", os.path.join(self.d, "missing.json")):
            with self.assertRaises(SystemExit) as c:
                cli.resolve_pack(bad)
            self.assertIn("no pack", str(c.exception))
            self.assertIn("generic.json", str(c.exception))

    def one_line(self, *argv):
        code, out, err = self.run_cli(*argv)
        self.assertIsInstance(code, str, f"{argv}: expected a one-line error, got exit {code!r}")
        self.assertTrue(code.startswith("swarm-tracer: "), code)
        self.assertNotIn("Traceback", code + err)
        self.assertEqual(len(code.strip().splitlines()), 1, code)
        return code

    def test_bad_inputs_are_one_line_not_a_traceback(self):
        p, o = self.trace(), os.path.join(self.d, "o")
        self.assertIn("nofile", self.one_line("analyze", os.path.join(self.d, "nofile.jsonl"), "--pack", "generic", "--out", o))
        self.assertIn("not valid JSON", self.one_line("analyze", write(self.d, "empty.json", ""), "--pack", "generic", "--out", o))
        self.assertIn("no pack", self.one_line("flow", p, "--pack", "nopack", "--out", o))
        self.assertIn("no pack", self.one_line("flow", p, "--pack", self.d, "--out", o))             # a folder is not a pack
        self.assertIn("not a usable pack", self.one_line("flow", p, "--pack", write(self.d, "lst.json", "[1, 2]"), "--out", o))
        self.assertIn("not a usable pack", self.one_line("analyze", p, "--pack", write(self.d, "bad.json", "{nope"), "--out", o))
        self.assertIn("not a pack", self.one_line("evaluate", p, "--pack", write(self.d, "lst2.json", "[1, 2]"), "--out", o))
        self.assertIn("File exists", self.one_line("analyze", p, "--pack", "generic", "--out", p))    # --out is a file
        self.assertIn("not a labels sheet", self.one_line("precision", p))
        self.assertIn("not a claims file", self.one_line("claims", p, "--pack", "generic", "--claims", write(self.d, "c.json", "{}"), "--out", o))
        self.assertIn("no records", self.one_line("evaluate", write(self.d, "empty.jsonl", ""), "--out", o))

    def test_debug_switch_keeps_the_traceback(self):
        with mock.patch.dict(os.environ, {"SWARM_TRACER_DEBUG": "1"}):
            with self.assertRaises(FileNotFoundError):
                cli.main(["analyze", os.path.join(self.d, "nofile.jsonl"), "--pack", "generic", "--out", self.d])

    def test_numbers_out_of_range_are_usage_errors(self):
        for argv in (["serve", "--port", "99999"], ["serve", "--port", "0"], ["demo", "--port", "x"],
                     ["sample", self.trace(), "--out", self.d, "--per-tag", "-5"]):
            code, out, err = self.run_cli(*argv)
            self.assertEqual(code, 2, argv)                         # argparse: usage and one line
            self.assertIn("is not a", err)

    def test_pack_and_claims_and_labels_shapes(self):
        with self.assertRaises(ValueError):
            packs.load_pack(write(self.d, "p1.json", '{"behaviors": [5]}'))
        with self.assertRaises(ValueError):
            packs.load_pack(write(self.d, "p2.json", '"a string"'))
        self.assertEqual(packs.load_pack(os.path.join(cli.PACK_DIR, "generic.json")).name, "generic agent traces")
        with self.assertRaises(ValueError) as c:
            claims.load_claims(write(self.d, "c1.json", '{"name": "x", "claims": [{"id": "a", "patterns": ["("]}]}'))
        self.assertIn("not a regular expression", str(c.exception))
        with self.assertRaises(ValueError):
            labels.precision(write(self.d, "l.csv", "id,text\n1,x\n"))


class EvaluateTests(TmpCase):
    def run_evaluate(self, rows):
        p = write(self.d, "t.jsonl", jsonl(rows))
        out = os.path.join(self.d, "ev")
        code, _, err = self.run_cli("evaluate", p, "--pack", "generic.json", "--out", out)
        self.assertEqual(code, 0, err)
        with open(os.path.join(out, "evaluation.json"), encoding="utf-8") as f:
            return json.load(f), sorted(os.listdir(out))

    def test_trace_with_no_times(self):
        ev, files = self.run_evaluate(UNDATED[:2])
        self.assertIn("baselines", ev)
        self.assertNotIn("fig_early_flag.svg", files)          # no dated harmful action: no such curve

    def test_one_record(self):
        ev, files = self.run_evaluate([{"id": "1", "actor": "a", "text": "hello", "time": "2026-07-03T10:00:00Z"}])
        self.assertIn("counting_rules", ev)
        self.assertNotIn("fig_early_flag.svg", files)          # dated, but nothing harmful in it

    def test_demo_swarm_still_gets_its_figure(self):
        from agenttrace import figures
        s = Session()
        s.load(os.path.join(SAMPLES, "demo_swarm", "demo_swarm.jsonl"), "auto")
        self.assertTrue(s.summary()["harm_remaining_by_hour"])
        written = figures.write_all(s, evaluate.evaluate(s), self.d)
        self.assertIn("fig_early_flag.svg", [os.path.basename(w) for w in written])


if __name__ == "__main__":
    unittest.main()
