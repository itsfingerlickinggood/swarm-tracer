"""The generated report of the staged run 3 (reports/harness/incident-replica/run-3/summary.md) and its generator
(arena/agg.py with notes.json and identity_tier.json).

A review found the generator and its notes changed while the committed summary.md still said "every one at low
confidence" (1,606 of the 1,610 proposals are low, 4 medium). The generator is run here on a copy of the run's score
files in a temporary folder, never in the repository: scores.json must come out byte for byte as committed, the
generated page must say what identity_tier.json holds, and once the committed summary.md is the regenerated one (it
names identity_tier.json) it must equal the generator's output byte for byte, so that a later change to agg.py or
notes.json without a regenerated page fails here. Skipped in a copy without the run's files."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RUN = os.path.join(ROOT, "reports", "harness", "incident-replica", "run-3")


@unittest.skipUnless(os.path.exists(os.path.join(RUN, "arena", "agg.py")) and os.path.isdir(os.path.join(RUN, "worlds")),
                     "the staged run 3 is not in this copy")
class RunThreeSummaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp()
        run = os.path.join(cls.d, "run")
        os.makedirs(os.path.join(run, "worlds"))
        for name in os.listdir(RUN):
            if name.endswith(".json"):
                shutil.copy(os.path.join(RUN, name), run)
        for wid in os.listdir(os.path.join(RUN, "worlds")):
            os.makedirs(os.path.join(run, "worlds", wid))
            for name in ("scores.json", "departures.json"):
                src = os.path.join(RUN, "worlds", wid, name)
                if os.path.exists(src):
                    shutil.copy(src, os.path.join(run, "worlds", wid))
        r = subprocess.run([sys.executable, os.path.join(RUN, "arena", "agg.py"), run], cwd=cls.d, capture_output=True, text=True, timeout=300)
        cls.rc, cls.err, cls.out_dir = r.returncode, r.stderr[-400:], run

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d, ignore_errors=True)

    def read(self, *parts, root=None):
        with open(os.path.join(root or RUN, *parts), encoding="utf-8") as f:
            return f.read()

    def test_scores_come_out_as_committed(self):
        self.assertEqual(self.rc, 0, self.err)
        self.assertEqual(self.read("scores.json", root=self.out_dir), self.read("scores.json"))

    def test_the_generated_page_says_what_the_tier_file_holds(self):
        self.assertEqual(self.rc, 0, self.err)
        page = self.read("summary.md", root=self.out_dir)
        tier = json.loads(self.read("identity_tier.json"))["all"]
        self.assertEqual(tier["proposals"], tier["proposals_low"] + tier["proposals_medium"] + tier["proposals_high"])
        self.assertNotIn("every one at low confidence", page)
        self.assertIn(f"The tool makes {tier['proposals']} merge proposals in all, {tier['proposals_low']} at low, {tier['proposals_medium']} at medium "
                      f"and {tier['proposals_high']} at high confidence (right: {tier['proposals_low_right']}, {tier['proposals_medium_right']} "
                      f"and {tier['proposals_high_right']})", page)
        self.assertIn(f"offers {tier['changed']['pairs']} pairs of credentials in one small thread as probably one agent under two credentials "
                      f"({tier['changed']['one_true_agent_used_both']} right", page)
        self.assertIn(f"lists {tier['used']['pairs']} pairs under {tier['used']['credentials']} credentials seen as data before their first use, "
                      "not offered for joining", page)
        self.assertIn(f"It lists {tier['listed_not_offered']['pairs']} further pairs without offering them", page)
        self.assertIn("fitted on this run, not a test", page)
        self.assertNotIn("probable change of credential", page)
        # the note written by hand gives the same figures
        notes = self.read("notes.json")
        self.assertIn(f"{tier['proposals']:,} proposals, {tier['proposals_low']:,} at low and {tier['proposals_medium']} at medium confidence", notes)
        self.assertNotIn("low-confidence proposals", notes)
        for name in ("identity_tier.json", "arena/tier_check.py", "`behaviour_check.py`"):
            self.assertIn(name, page)
        self.assertTrue(os.path.exists(os.path.join(RUN, "arena", "behaviour_check.py")))

    def test_a_regenerated_page_is_the_generators_output(self):
        self.assertEqual(self.rc, 0, self.err)
        committed = self.read("summary.md")
        if "identity_tier.json" not in committed:
            # the page committed before the review: regenerated once, at the end of the fix round, by
            # `python3 reports/harness/incident-replica/run-3/arena/agg.py reports/harness/incident-replica/run-3`
            self.assertIn("every one at low confidence", committed)
            return
        self.assertEqual(committed, self.read("summary.md", root=self.out_dir),
                         "summary.md is stale: run python3 reports/harness/incident-replica/run-3/arena/agg.py reports/harness/incident-replica/run-3")


if __name__ == "__main__":
    unittest.main()
