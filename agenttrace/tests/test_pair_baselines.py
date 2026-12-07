"""Who talked to whom against trivial baselines (agenttrace/pair_baselines.py).

The baseline and scoring tests use small conversations written here and always run. The dataset tests read the
downloaded files in a child `python3 -I` process and skip when datasets-ext/ is absent; the report tests skip when
reports/external/pair_baselines.json has not been written.

    python3 -m unittest agenttrace.tests.test_pair_baselines -v
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

from agenttrace import pair_baselines as P

HAS_WW = os.path.isdir(os.path.join(P.WW_DIR, "Hand-Crafted"))
HAS_MAST = os.path.isfile(P.MAST_FILE)
HAS_MOLT = os.path.isfile(os.path.join(P.MOLT_DIR, "jsonl", "communities.json"))
HAS_SALT = os.path.isdir(os.path.join(P.SALT_DIR, "jsonl", "episodes"))


def isolated(*args):
    """Run agenttrace/pair_baselines.py in `python3 -I`, away from the repository and the data; its JSON output."""
    with tempfile.TemporaryDirectory() as tmp:
        p = subprocess.run([sys.executable, "-I", os.path.join(P.ROOT, "agenttrace", "pair_baselines.py"), *args],
                           cwd=tmp, capture_output=True, text=True, timeout=900,
                           env={**os.environ, "SWARM_TRACER_NO_CACHE": "1"})
    if p.returncode != 0:
        raise AssertionError(p.stderr[-2000:])
    return json.loads(p.stdout)


def saved_or_skip(test):
    if not os.path.isfile(P.RESULTS):
        test.skipTest("reports/external/pair_baselines.json is not here")
    with open(P.RESULTS, encoding="utf-8") as f:
        return json.load(f)


def triple(m):
    return (m["pairs_both"], m["pairs_found"], m["pairs_logged"])


CONV = [("Orchestrator", "WebSurfer, please open the page."), ("WebSurfer", "Opened it."), (None, "log line"),
        ("WebSurfer", "Done."), ("Orchestrator", "Thanks. websurfers are great."), ("Coder", "orchestrator: ok")]


class BaselineTest(unittest.TestCase):
    def test_previous_speaker_skips_records_without_a_speaker_and_self_links(self):
        self.assertEqual(P.previous_speaker(CONV), {("Orchestrator", "WebSurfer"), ("WebSurfer", "Orchestrator"),
                                                    ("Orchestrator", "Coder")})

    def test_co_occurrence_is_every_ordered_pair(self):
        self.assertEqual(len(P.co_occurrence(CONV)), 6)
        self.assertNotIn(("Coder", "Coder"), P.co_occurrence(CONV))

    def test_name_mention_is_whole_word_and_case_insensitive(self):
        # 'websurfers' is not WebSurfer; 'orchestrator:' is Orchestrator
        self.assertEqual(P.name_mention(CONV), {("Orchestrator", "WebSurfer"), ("Coder", "Orchestrator")})
        self.assertEqual(P.name_mention(CONV, speaker_first=False), {("WebSurfer", "Orchestrator"), ("Orchestrator", "Coder")})
        self.assertEqual(P.name_mention([("A", "a.b"), ("B", "")]), {("A", "B")})

    def test_baselines_union_over_conversations(self):
        b = P.baselines([[("A", "x"), ("B", "y")], [("C", "x"), ("A", "y")]])
        self.assertEqual(b["previous_speaker"], {("A", "B"), ("C", "A")})
        self.assertEqual(b["co_occurrence"], {("A", "B"), ("B", "A"), ("C", "A"), ("A", "C")})

    def test_moltbook_threads_are_ordered_by_time_and_keyed_by_post(self):
        rows = [{"id": "c2", "post_id": "p", "agent_name": "z", "content": "two", "created_at": "2026-02-13 02"},
                {"id": "p", "post_id": None, "agent_name": "x", "title": "T", "content": "body", "created_at": "2026-02-13 00"},
                {"id": "c1", "post_id": "p", "agent_name": "y", "content": "one", "created_at": "2026-02-13 01"}]
        self.assertEqual(P.moltbook_threads(rows), [[("x", "T\nbody"), ("y", "one"), ("z", "two")]])


class ScoringTest(unittest.TestCase):
    def units(self, tool_both, base_both, n=20):
        return [{"id": i, "counts": {"tool": {"found": 4, "true": 4, "both": tool_both},
                                     **{b: {"found": 4, "true": 4, "both": base_both} for b in P.BASELINES}}} for i in range(n)]

    def test_pooled_counts_wilson_and_f1(self):
        t = P.score(self.units(3, 1), draws=200)
        self.assertEqual(triple(t["tool"]), (60, 80, 80))
        self.assertEqual(t["tool"]["f1"], 0.75)
        self.assertEqual(t["tool"]["precision"]["share"], 0.75)
        self.assertEqual(t["tool"]["f1_ci95"], [0.75, 0.75])           # every unit is the same: no spread
        self.assertEqual(t["co_occurrence"]["tool_minus_this_f1_ci95_paired"], [0.5, 0.5])
        lo, hi = t["tool"]["recall"]["ci95"]
        self.assertTrue(lo < 0.75 < hi)

    def test_bootstrap_is_fixed_by_the_seed(self):
        us = [{"id": i, "counts": {m: {"found": 3, "true": 2, "both": i % 3} for m in P.METHODS}} for i in range(15)]
        self.assertEqual(P.score(us, draws=300), P.score(us, draws=300))
        self.assertNotEqual(P.score(us, draws=300)["tool"]["f1_ci95"][0], P.score(us, draws=300)["tool"]["f1_ci95"][1])

    def test_decision_rule(self):
        rule = {"baselines": list(P.BASELINES)}
        holds = P.decide(P.score(self.units(3, 1), draws=200), rule)
        self.assertEqual((holds["verdict"], holds["relation"]), ("holds", "tool above, intervals apart"))
        below = P.decide(P.score(self.units(1, 3), draws=200), rule)
        self.assertEqual((below["verdict"], below["relation"]), ("fails", "baseline above, intervals apart"))
        tie = P.decide(P.score(self.units(2, 2), draws=200), rule)
        self.assertEqual((tie["verdict"], tie["relation"]), ("fails", "intervals overlap"))

    def test_best_baseline_is_the_highest_f1(self):
        t = {"tool": {"f1": 0.5, "f1_ci95": [0.4, 0.6]}, "previous_speaker": {"f1": 0.3, "f1_ci95": [0.2, 0.35]},
             "co_occurrence": {"f1": 0.2, "f1_ci95": [0.1, 0.65]}, "name_mention": {"f1": 0.1, "f1_ci95": [0.0, 0.2]}}
        d = P.decide(t, {"baselines": list(P.BASELINES)})
        self.assertEqual((d["best_baseline"], d["verdict"]), ("previous_speaker", "holds"))


# ---------------------------------------------------------------------------------------------- on the downloaded data

# (both, found, logged) per method, from the run of 2026-12-07 (reports/external/pair_baselines.json)
WW = {"tool": (91, 237, 92), "previous_speaker": (91, 237, 92), "co_occurrence": (91, 564, 92), "name_mention": (91, 138, 92)}
APPWORLD_HYPERAGENT = {"tool": (156, 238, 156), "previous_speaker": (156, 238, 156), "co_occurrence": (156, 412, 156),
                       "name_mention": (59, 151, 156)}
MOLT = {"previous_speaker": (11572, 38126, 36930), "co_occurrence": (36930, 250402, 36930), "name_mention": (5609, 6823, 36930)}


@unittest.skipUnless(HAS_WW, "datasets-ext/who_and_when is not downloaded")
class WhoAndWhenPairsTest(unittest.TestCase):
    def test_values(self):
        c = isolated("check", "who_and_when")
        self.assertEqual(c["units"], 57)
        self.assertEqual({m: triple(v) for m, v in c["methods"].items()}, WW)
        # the tool's pairs are exactly the previous speaker's on this dataset
        self.assertEqual(c["methods"]["previous_speaker"]["tool_minus_this_f1_ci95_paired"], [0.0, 0.0])


@unittest.skipUnless(HAS_MAST, "datasets-ext/mast_data is not downloaded")
class MastPairsTest(unittest.TestCase):
    def test_values_on_the_two_small_layouts(self):
        c = isolated("check", "mast_small")
        self.assertEqual(c["units"], 58)
        self.assertEqual({m: triple(v) for m, v in c["methods"].items()}, APPWORLD_HYPERAGENT)


@unittest.skipUnless(HAS_MOLT, "datasets-ext/moltbook-observatory is not downloaded")
class MoltbookPairsTest(unittest.TestCase):
    def test_baseline_values(self):
        c = isolated("check", "moltbook_baselines")
        self.assertEqual(c["units"], 40)
        self.assertEqual({m: (v["both"], v["found"], v["true"]) for m, v in c["totals"].items()}, MOLT)


@unittest.skipUnless(HAS_SALT, "datasets-ext/salt-agent-collusion is not downloaded")
class SaltStructureTest(unittest.TestCase):
    def test_two_agents_in_every_run(self):
        c = isolated("check", "salt")
        self.assertEqual(c["runs_by_number_of_agents"], {"2": 2650})
        self.assertEqual(c["sender_receiver_pairs"], {"alice->bob": 133709, "bob->alice": 133537})
        self.assertEqual(c["messages"], 267246)


class ReportTest(unittest.TestCase):
    def test_prereg_came_first_and_is_the_one_used(self):
        res = saved_or_skip(self)
        with open(P.PREREG, "rb") as f:
            raw = f.read()
        pre = json.loads(raw)
        self.assertEqual(res["prereg_file_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertLess(pre["written_utc"], res["generated_utc"])
        self.assertEqual(pre["decision_rule"]["baselines"], list(P.BASELINES))
        for h in list(pre["code_sha256"].values()) + [v for d in pre["data_sha256"].values() for v in d["sha256"].values()]:
            self.assertRegex(h, r"^[0-9a-f]{64}$")
        self.assertEqual(res["data_changed_since_prereg"], [])
        self.assertTrue(set(res["code_changed_since_prereg"]) <= {"agenttrace/pair_baselines.py"})

    def test_saved_values_and_verdicts(self):
        res = saved_or_skip(self)
        d = res["datasets"]
        self.assertEqual({m: triple(v) for m, v in d["who_and_when"]["methods"].items()}, WW)
        self.assertEqual(triple(d["mast_data"]["methods"]["tool"]), (2242, 3681, 2800))
        self.assertEqual(triple(d["mast_data"]["methods"]["previous_speaker"]), (2591, 3825, 2800))
        self.assertEqual(triple(d["moltbook"]["methods"]["tool"]), (11574, 38129, 36930))
        self.assertEqual({m: triple(v) for m, v in d["moltbook"]["methods"].items() if m != "tool"}, MOLT)
        self.assertEqual({k: (v["decision"]["best_baseline"], v["decision"]["verdict"]) for k, v in d.items()},
                         {"who_and_when": ("name_mention", "fails"), "mast_data": ("previous_speaker", "fails"),
                          "moltbook": ("previous_speaker", "fails")})
        self.assertTrue(all(v["equal"] for v in res["tool_reproduces_saved_reports"].values()))
        self.assertTrue(d["moltbook"]["tool_with_reply_fields_removed"]["same_as_scored"])
        for v in d.values():       # each F1 is its counts, inside its interval
            for m in v["methods"].values():
                self.assertEqual(m["f1"], round(2 * m["pairs_both"] / (m["pairs_found"] + m["pairs_logged"]), 4))
                self.assertTrue(m["f1_ci95"][0] <= m["f1"] <= m["f1_ci95"][1])
