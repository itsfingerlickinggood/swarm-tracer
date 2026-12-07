"""Tests for the evidence table (agenttrace/tools/evidence.py).

The values are read from the saved result files in reports/, which are tracked; these tests pin what those files
say, so a changed file shows up here as well as in `python3 -m agenttrace.tools.evidence --check`.
"""
import os
import re
import shutil
import tempfile
import unittest
from unittest import mock

from agenttrace.tools import evidence as E
from agenttrace.tools import provenance as P


def val(vid):
    return E.VALUES[vid].get()


class ValueTests(unittest.TestCase):
    def test_real_agent_runs(self):
        self.assertEqual(val("evidence.harness_swarms_total"), 114)
        self.assertEqual((val("evidence.ds_swarms"), val("evidence.glm_swarms")), (57, 57))
        # 'used' flags: always right, about half the transfers found
        self.assertEqual((val("evidence.ds_used_right"), val("evidence.ds_used_reported")), (32, 32))
        self.assertEqual((val("evidence.glm_used_right"), val("evidence.glm_used_reported")), (31, 31))
        self.assertEqual((val("evidence.ds_used_found"), val("evidence.ds_transfers")), (32, 64))
        self.assertEqual((val("evidence.glm_used_found"), val("evidence.glm_transfers")), (31, 66))
        self.assertEqual(val("evidence.ds_used_precision_low"), 0.893)
        # P1: the tool against word overlap
        self.assertEqual((val("evidence.ds_used_f1"), val("evidence.ds_best_f1")), (0.6667, 0.8073))
        self.assertEqual((val("evidence.glm_used_f1"), val("evidence.glm_best_f1")), (0.6392, 0.8214))
        self.assertLess(val("evidence.ds_best_diff_high"), 0)
        self.assertLess(val("evidence.glm_best_diff_high"), 0)
        # beats the structure-only baselines, paired interval above zero
        self.assertEqual((val("evidence.ds_cooc_f1"), val("evidence.glm_cooc_f1")), (0.3689, 0.3976))
        self.assertEqual((val("evidence.ds_cooc_diff_low"), val("evidence.glm_prev_diff_low")), (0.0921, 0.1347))
        # deliveries and pairs
        self.assertEqual((val("evidence.ds_deliv_right"), val("evidence.ds_deliv_reported")), (124, 124))
        self.assertEqual((val("evidence.glm_deliv_right"), val("evidence.glm_deliv_reported")), (129, 129))
        self.assertEqual((val("evidence.ds_pair_f1"), val("evidence.ds_pair_best_f1")), (0.8158, 1.0))
        # Alert on swarms with no hand-over
        self.assertEqual((val("evidence.ds_alert_fired"), val("evidence.ds_no_handover")), (21, 30))
        self.assertEqual((val("evidence.glm_alert_fired"), val("evidence.glm_no_handover")), (22, 30))
        self.assertEqual((val("evidence.harness_runs_as_registered"), val("evidence.harness_runs")), (2, 2))
        self.assertEqual((val("evidence.ds_requests"), val("evidence.ds_tokens")), (514, 174566))

    def test_pair_baselines(self):
        self.assertEqual((val("evidence.pairs_ww_tool_f1"), val("evidence.pairs_ww_best_f1")), (0.5532, 0.7913))
        self.assertEqual((val("evidence.pairs_mast_tool_f1"), val("evidence.pairs_mast_best_f1")), (0.6919, 0.7822))
        self.assertEqual((val("evidence.pairs_molt_tool_f1"), val("evidence.pairs_molt_best_f1")), (0.3084, 0.3084))
        self.assertEqual((val("evidence.pairs_ww_units"), val("evidence.pairs_mast_units"), val("evidence.pairs_molt_units")), (57, 388, 40))
        self.assertEqual((val("evidence.pair_settings_failed"), val("evidence.pair_settings")), (5, 5))
        self.assertEqual((val("evidence.pairs_reproduced"), val("evidence.pairs_compared")), (3, 3))

    def test_outside_datasets_and_forward_test(self):
        self.assertEqual((val("external.ww_alert_fired"), val("external.ww_runs")), (181, 184))
        self.assertEqual((val("external.mast_alert_fired"), val("external.mast_runs")), (1567, 1640))
        self.assertEqual((val("external.moltbook_alert_fired"), val("external.moltbook_communities")), (40, 40))
        self.assertEqual((val("evidence.ww_alert_low"), val("evidence.ww_alert_high")), (0.953, 0.994))
        self.assertEqual((val("external.ww_agent_right"), val("external.ww_agent_right_share"), val("external.ww_chance_agent")), (54, 0.293478, 0.2913))
        self.assertEqual((val("external.salt_alert_colluded"), val("external.salt_colluded_runs")), (1351, 1351))
        self.assertEqual((val("external.salt_alert_other"), val("external.salt_other_runs")), (449, 449))
        self.assertEqual((val("earlywarn.any_before_harm_original"), val("earlywarn.coordinated_original")), (5, 90))
        self.assertEqual((val("earlywarn.any_before_harm_independent"), val("earlywarn.coordinated_independent")), (6, 20))
        self.assertEqual((val("earlywarn.any_fired_benign_original"), val("earlywarn.benign_original")), (18, 30))
        self.assertEqual((val("earlywarn.moltbook_any_fired"), val("earlywarn.moltbook_traces")), (38, 38))

    def test_existing_ids_are_computed_as_the_manifest_computes_them(self):
        # the values that another provenance dataset already registers must come out identical here
        ext, ew = P.part_external(), P.part_earlywarn()
        for vid in E.VALUES:
            if vid.startswith("external."):
                self.assertEqual(val(vid), ext[vid], vid)
            elif vid.startswith("earlywarn."):
                self.assertEqual(val(vid), ew[vid], vid)

    def test_prereg_timing_read_from_the_files(self):
        info = E._prereg_info()
        self.assertEqual(info["harness"]["written"], "2026-12-07T17:49:41Z")
        self.assertEqual(info["harness"]["run"], "2026-12-07T17:52:59Z")
        self.assertIn("4 min before the run", info["pairs"]["text"])
        self.assertIn("committed with the results", info["ew"]["text"])


class RowTests(unittest.TestCase):
    def test_groups(self):
        R = E.rows(False)
        self.assertEqual([r.id for r in R], [f"E{i}" for i in range(1, 14)])
        groups = {g: [r.id for r in R if r.group == g] for g in ("holds", "fails", "untested")}
        self.assertEqual(groups["holds"], ["E1", "E2", "E3", "E4"])
        self.assertEqual(groups["fails"], ["E5", "E6", "E7", "E8", "E9", "E10"])
        self.assertEqual(groups["untested"], ["E11", "E12", "E13"])
        # the claims are in words: digits sit in the cells, where they are checked
        for r in R:
            self.assertFalse(re.search(r"\d", r.claim.replace("E1", "")), r.claim)

    def test_every_measured_line_names_its_file_and_command(self):
        for r in E.rows(False):
            for m in r.lines:
                for s in m.src:
                    self.assertTrue(os.path.exists(os.path.join(E.ROOT, E._rel(s))), s)
                self.assertTrue(m.rebuild and all(c.startswith("python3 ") for c in m.rebuild))

    def test_guard_stops_a_row_under_the_wrong_heading(self):
        real = E._hyp

        def flipped(m, hid):
            v = dict(real(m, hid))
            if hid == "P1":
                v["verdict"] = "holds"
            return v
        with mock.patch.object(E, "_hyp", flipped):
            with self.assertRaises(E.GuardError):
                E.rows()
            E.rows(False)      # the anchors do not depend on the guards


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.out = E.rendered()

    def test_printed_values(self):
        md = self.out[E.EVIDENCE_MD]["whole"]
        for s in ("| E1 | When the tool says a reader used what another agent wrote, it is right | Real agents, DeepSeek V4.1 Flash | 32 of 32 flags right |",
                  "F1 0.67 against word overlap 0.81; it finds 32 of 64 transfers",
                  "F1 0.64 against word overlap 0.82; it finds 31 of 66 transfers",
                  "Alert rule fired in 181 of 184 runs | 184 runs | 95.3–99.4% |",
                  "F1 0.55 against name mention 0.79 (baseline above, intervals apart)",
                  "the first of the four main alarms came first in 5 of 90 swarms",
                  "right in 54 of 184 runs (29.3%; chance 29.1%; the last speaker is right in 80)",
                  "fired on 1,351 of 1,351 colluding and 449 of 449 other runs",
                  "paired difference -0.29 to -0.02"):
            self.assertIn(s, md)
        self.assertIn("114 swarms of real model agents", self.out[E.README]["headline"])
        self.assertIn("| E6 |", self.out[E.README]["table"])
        self.assertIn('<span class="tag fails">fails</span>', self.out[E.INDEX]["table"])
        self.assertIn("| 'Used' flags that are right (H5a) | 32 of 32 | 31 of 31 | E1, holds |", self.out[E.HARNESS_MD]["results"])

    def test_show_is_what_provenance_reads(self):
        for vid, v in E.VALUES.items():
            x = v.get()
            self.assertTrue(re.fullmatch(P.FORMATS[v.fmt][0](x), E.show(x, v.fmt)), (vid, x))

    def test_every_anchor_matches_one_place(self):
        texts = {}
        for rel, blocks in self.out.items():
            t = blocks["whole"] if "whole" in blocks else "\n".join(blocks.values())
            texts[rel] = P.normalize(t, rel.endswith(".html"))
        n = 0
        for vid, places in E.places().items():
            value = val(vid)
            for rel, anchor, fmt in places:
                self.assertEqual(len(re.findall(P.loose(anchor, fmt), texts[rel])), 1, (vid, rel, anchor))
                self.assertTrue(re.search(P.render(anchor, value, fmt), texts[rel]), (vid, rel, anchor))
                n += 1
        self.assertGreater(n, 300)

    def test_registered_in_provenance(self):
        ids = {c.id for c in P.registry()}
        for vid, v in E.VALUES.items():
            if v.registered:
                self.assertIn(vid, ids)
        self.assertEqual(set(P.part_evidence()), {k for k, v in E.VALUES.items() if v.registered and k.startswith("evidence.")})


class CheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="st-evidence-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _copy(self, rel, old, new):
        with open(os.path.join(E.ROOT, rel), encoding="utf-8") as f:
            text = f.read()
        self.assertIn(old, text)
        p = os.path.join(self.tmp, os.path.basename(rel))
        with open(p, "w", encoding="utf-8") as f:
            f.write(text.replace(old, new, 1))
        return p

    def test_the_printed_files_pass(self):
        problems, _notes = E.check()
        self.assertEqual(problems, [])

    def test_a_changed_number_fails(self):
        p = self._copy(E.EVIDENCE_MD, "32 of 32 flags right", "33 of 32 flags right")
        problems, _ = E.check({E.EVIDENCE_MD: p})
        self.assertEqual(len(problems), 1)
        self.assertIn("numbers differ", problems[0])

    def test_a_changed_readme_table_fails(self):
        p = self._copy(E.README, "| 5 of 90; 6 of 20 |", "| 5 of 90; 7 of 20 |")
        problems, _ = E.check({E.README: p})
        self.assertTrue(any("README.md [table]: numbers differ" in x for x in problems), problems)

    def test_a_missing_block_fails(self):
        p = self._copy(E.INDEX, "<!-- evidence:table:start -->", "<!-- table -->")
        problems, _ = E.check({E.INDEX: p})
        self.assertTrue(any("no block" in x for x in problems), problems)


if __name__ == "__main__":
    unittest.main()
