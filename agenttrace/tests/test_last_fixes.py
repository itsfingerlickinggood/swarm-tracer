"""The small fixes that the last independent check of the improvement round handed over, one test class each."""
import inspect
import json
import os
import re
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from agenttrace import attribution, behavior_change, live, server, writeback
from agenttrace.model import Event


class CatchAllProbeTests(unittest.TestCase):
    """A label whose pattern matches every short text is a real label, not the pack's catch-all."""

    @staticmethod
    def _pack(*patterns):
        return SimpleNamespace(intents=[(f"l{i}", re.compile(p)) for i, p in enumerate(patterns)])

    def test_a_label_for_short_texts_is_not_a_catch_all(self):
        got = behavior_change.catch_all_labels(self._pack(r"^.{0,12}$", r"."))
        self.assertEqual(got, frozenset({"l1"}))

    def test_every_way_of_writing_any_text_is_still_one(self):
        pats = [r".", r".*", r".+", r"(?s).", r"", r"^", r"[\s\S]"]
        self.assertEqual(behavior_change.catch_all_labels(self._pack(*pats)), frozenset(f"l{i}" for i in range(len(pats))))
        self.assertEqual(behavior_change.catch_all_labels(self._pack(r"\w", r"\S", r"curl")), frozenset())

    def test_the_limits_text_names_the_longer_probe(self):
        self.assertTrue(any("one longer text of two lines" in x for x in behavior_change.LIMITS))


class HeadIsNotAReadTests(unittest.TestCase):
    """The write-back test: a request that fetches nothing of the content is not the read before the write."""

    def test_head_forms_with_an_option_that_takes_a_value(self):
        for text in ('curl -sIo /dev/null -w "%{http_code}" http://board.example/a',
                     'curl -sIH "Authorization: Bearer x" http://board.example/a',
                     'curl -sIm 5 http://board.example/a',
                     'wget --method=HEAD http://board.example/a',
                     'wget --method HEAD http://board.example/a',
                     'curl -sI http://board.example/a', 'curl --head http://board.example/a',
                     'wget --spider http://board.example/a'):
            self.assertTrue(writeback.NOT_A_READ.search(text), text)

    def test_a_plain_read_stays_a_read(self):
        for text in ('curl -s http://board.example/a', 'curl -si http://board.example/a', 'curl -i http://board.example/a',
                     'curl -sSL http://board.example/Index', 'wget -q -O - http://board.example/a',
                     'curl -s --max-time 5 http://board.example/a'):
            self.assertIsNone(writeback.NOT_A_READ.search(text), text)


class HoldoutOrderTests(unittest.TestCase):
    """attribution.holdout met the hidden threads in the order of a frozenset, so the kinds of wrong_evidence with the
    same count came out in an order that followed the hash seed. A source pin: the trace that showed it is a run-3
    world of 850 records, too slow for a unit test."""

    def test_the_hidden_threads_are_walked_in_a_fixed_order(self):
        src = inspect.getsource(attribution)
        self.assertIn("for u in sorted(hide):", src)
        self.assertNotRegex(src, r"\n\s+for u in hide:\n\s+recs = res\[\"unit_recs\"\]")


class SigtermBeforeStartupTests(unittest.TestCase):
    """serve --input analyzes before it listens; a kill during that analysis must clean up as a later one does."""

    def test_the_handler_is_set_before_the_start_up_analysis(self):
        src = inspect.getsource(server.serve)
        self.assertEqual(src.count("_exit_on_sigterm()"), 1)
        self.assertLess(src.index("_exit_on_sigterm()"), src.index("run_load("))


class ShiftedRowsTests(unittest.TestCase):
    """A file read whole whose records are named by position: rows added before the others, or dropped at the head,
    give the same records other ids. That is the same trace, as it was read before the sample test existed."""

    @staticmethod
    def _sess(texts):
        evs = [Event(id=f"noid:{i + 1}", text=t, kind="payload") for i, t in enumerate(texts)]
        return SimpleNamespace(events=evs, by_id={e.id: e for e in evs})

    def _prev(self, texts):
        s = self._sess(texts)
        return {"ids": set(s.by_id), "sample": live._sample(s)}

    def test_a_rolling_window_is_the_same_trace(self):
        rows = [f"curl http://board.example/f{i}" for i in range(500)]
        self.assertIsNone(live._other_trace(self._prev(rows[:400]), self._sess(rows[50:450])))

    def test_newest_row_first_is_the_same_trace(self):
        rows = [f"curl http://board.example/f{i}" for i in range(500)]
        self.assertIsNone(live._other_trace(self._prev(rows[:300][::-1]), self._sess(rows[:400][::-1])))

    def test_other_records_under_the_same_ids_are_another_trace(self):
        a = [f"curl http://board.example/f{i}" for i in range(300)]
        b = [f"wget http://hub.example/g{i}" for i in range(300)]
        self.assertRegex(live._other_trace(self._prev(a), self._sess(b)) or "", r"^\d+ of \d+ records sampled")

    def test_growth_and_one_edited_record_are_the_same_trace(self):
        a = [f"curl http://board.example/f{i}" for i in range(300)]
        self.assertIsNone(live._other_trace(self._prev(a), self._sess(a + ["curl http://board.example/new"])))
        edited = list(a)
        edited[0] += " # checked"
        self.assertIsNone(live._other_trace(self._prev(a), self._sess(edited)))


class SnapshotOfOneJsonDocumentTests(unittest.TestCase):
    """Live mode copies a watched file up to its last complete line. A .json file is one document, not lines."""

    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="st-lastfix-")
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.work = os.path.join(self.d, "work")
        os.mkdir(self.work)

    def test_a_pretty_printed_json_file_without_a_final_newline_is_copied_whole(self):
        rows = [{"id": f"r{i}", "text": "curl http://board.example/a"} for i in range(30)]
        p = os.path.join(self.d, "feed.json")
        with open(p, "w", encoding="utf-8") as f:
            f.write(json.dumps(rows, indent=1))          # ends in "]" with no newline after it
        with open(live._snapshot(p, self.work), encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)), 30)

    def test_a_half_written_last_line_of_a_jsonl_file_is_still_left_out(self):
        p = os.path.join(self.d, "feed.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            f.write('{"id": "r1", "text": "a"}\n{"id": "r2", "text": "b"}\n{"id": "r3", "te')
        with open(live._snapshot(p, self.work), encoding="utf-8") as f:
            self.assertEqual(f.read().count("\n"), 2)


class ExportFollowsItsOwnButtonsTests(unittest.TestCase):
    """The hosted demo: buttons the page itself offers on a saved reply are saved too."""

    def test_the_trace_of_a_spread_map_item_and_the_second_trace_example(self):
        from agenttrace.tools import export_static as X
        responses = {
            ("/api/x/spreadmap_item", "/api/x/spreadmap_item?q=x1"): {"item": "x1", "trace_q": "x1"},
            ("/api/x/spreadmap_item", "/api/x/spreadmap_item?q=x2"): {"item": "x2", "trace_q": ""},
            ("/api/state", "/api/state?"): {"loaded": True, "summary": {"top_channels": [{"channel": "board:drop/a.txt"}, {"channel": "hub:b"}]}},
        }
        self.assertEqual(X.follow_ups(responses), [("/api/x/trace_path", {"q": "x1"}), ("/api/x/fx_trace", {"q": "drop/a.txt"})])
        self.assertEqual(X.follow_ups({("/api/state", "/api/state?"): {"loaded": True, "summary": {"top_channels": []}}}), [])
        src = inspect.getsource(X.export)
        self.assertIn("again = [r for r in follow_ups(responses) if (r[0], canon(r[0], r[1])) not in responses]", src)


if __name__ == "__main__":
    unittest.main()
