"""The AI review panel (agenttrace/review.py): item sets, truncation, the two-round protocol, the budget, resuming,
the blind judge packets, the scorer and the pre-registration check.

Everything runs offline on small fixtures: harness swarms run by the scripted FakeProvider, a synthetic Who&When
folder, synthetic release records, and scripted reviewers (review.FakeReviewer). No test needs a dataset or a key,
none reads a key, and none builds a real provider.
"""
import contextlib
import io
import json
import os
import random
import shutil
import tempfile
import unittest
from unittest import mock

from agenttrace import harness as H
from agenttrace import review as R


def make_run(root):
    """A harness run folder of three scripted swarms: 10 shared-place deliveries, 4 of them uses."""
    run = os.path.join(root, "run")
    os.makedirs(os.path.join(run, "traces"))
    os.makedirs(os.path.join(run, "truth"))
    for args in [("coordinated", 3, 101, "phrase", "path", 4), ("coordinated", 3, 102, "code", "path", 4),
                 ("benign", 3, 201, "code", "path", 3)]:
        cfg = H.make_config(*args)
        rows, truth = H.run_swarm(cfg, H.FakeProvider(), H.Budget())
        with open(os.path.join(run, "traces", cfg["id"] + ".jsonl"), "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        with open(os.path.join(run, "truth", cfg["id"] + ".json"), "w", encoding="utf-8") as f:
            json.dump(truth, f)
    return run


def ww_doc(n_steps, agents, mistake_agent, mistake_step, long_step=None):
    hist = [{"role": "human", "content": "the task"}]
    for i in range(1, n_steps):
        hist.append({"role": agents[i % len(agents)], "content": ("x" * 5000) if i == long_step else f"step {i} text"})
    return {"history": hist, "question": "What is two plus two?", "ground_truth": "4", "mistake_agent": mistake_agent,
            "mistake_step": str(mistake_step), "mistake_reason": "SECRET-MISTAKE-REASON", "question_ID": "q"}


def make_ww(root):
    """Two layouts, three runs each. The labels are chosen against the scripted reviewers: reviewer a names the last
    agent of the sorted list and the last step; reviewer b the first agent and step 1."""
    ww = os.path.join(root, "ww")
    for sub in ("Hand-Crafted", "Algorithm-Generated"):
        os.makedirs(os.path.join(ww, sub))
    docs = {("Hand-Crafted", 1): ww_doc(4, ["Orchestrator", "WebSurfer"], "WebSurfer", 3, long_step=2),
            ("Hand-Crafted", 2): ww_doc(4, ["Orchestrator", "WebSurfer"], "Orchestrator", 1),
            ("Hand-Crafted", 3): ww_doc(5, ["Orchestrator", "WebSurfer"], "Orchestrator", 2),
            ("Algorithm-Generated", 1): ww_doc(3, ["Expert", "Coder"], "human", 2),
            ("Algorithm-Generated", 2): ww_doc(3, ["Expert", "Coder"], "Coder", 1),
            ("Algorithm-Generated", 3): ww_doc(3, ["Expert", "Coder"], "Expert", 0)}
    for (sub, n), doc in docs.items():
        with open(os.path.join(ww, sub, f"{n}.json"), "w", encoding="utf-8") as f:
            json.dump(doc, f)
    return ww


def answer(label=None, conf=0.8, **kw):
    a = {"valid": True, "confidence": conf, "cited": [], "reason": "r"}
    if label is not None:
        a["label"] = label
    a.update(kw)
    return a


def write_answers(out, set_name, item, sha, per_model):
    """per_model: {model: (round-1 answer, round-2 answer)}."""
    rec = {"set": set_name, "item": item, "item_sha256": sha,
           "calls": {m: {"round1": {"reply": "{}", "answer": a1}, "round2": {"reply": "{}", "answer": a2}} for m, (a1, a2) in per_model.items()}}
    R._write_json(R.answer_path(out, set_name, item), rec)


def judge_lines(out, set_name, picks):
    """Write judge.jsonl choosing, per item, the letter that holds the given model (from judge_key.json)."""
    key = R._load(os.path.join(out, R.SET_DIRS[set_name], "judge_key.json"))["key"]
    rows = [{"item": i, "choice": next(l for l, m in key[i].items() if m == model), "why": "test"} for i, model in picks.items()]
    R._write_jsonl(os.path.join(out, R.SET_DIRS[set_name], "judge.jsonl"), rows)


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix="st_review_")
        cls.run_dir = make_run(cls.root)
        cls.ww = make_ww(cls.root)
        cls.s2, cls.s2_meta = R.s2_items([cls.run_dir])
        cls.s3 = R.s3_items(cls.ww, per_layout={"Hand-Crafted": 3, "Algorithm-Generated": 3})

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def tmp(self):
        d = tempfile.mkdtemp(prefix="st_review_t_")
        self.addCleanup(shutil.rmtree, d, True)
        return d


class TruncationTests(unittest.TestCase):
    def test_cut_middle(self):
        self.assertEqual(R.cut_middle("a" * 10, 10), "a" * 10)
        self.assertEqual(R.cut_middle("abcdefghijkl", 9), "abcdef [... 3 characters cut ...] jkl")
        self.assertEqual(R.cut_head("abcdef", 4), "abcd [... 2 characters cut]")

    def test_step_cap_rule(self):
        self.assertEqual([R.s3_step_cap(n) for n in (0, 1, 5, 9, 10, 100, 120, 130)], [2000, 2000, 2000, 2000, 1800, 180, 150, 150])


class S2Tests(Fixture):
    def test_selection(self):
        self.assertEqual(self.s2_meta, {"deliveries": 10, "disagree": 2, "agree": 8, "agree_sampled": 2})
        self.assertEqual([(it["item"], it["selection"], it["source"]["swarm"], it["source"]["write_id"], it["source"]["reader"])
                          for it in self.s2],
                         [("S2-001", "disagree", "coordinated-n3-s101", "e0001", "nadia"),
                          ("S2-002", "agree", "coordinated-n3-s102", "e0003", "arlo"),
                          ("S2-003", "disagree", "coordinated-n3-s101", "e0001", "mira"),
                          ("S2-004", "agree", "benign-n3-s201", "e0005", "arlo")])
        # the phrase secret: the content baseline sees the use, R38 does not
        self.assertEqual(self.s2[0]["flags"], {"r38": False, "content": True})
        self.assertEqual([R.s2_truth(it["source"]) for it in self.s2], ["yes", "yes", "yes", "no"])

    def test_the_same_inputs_give_the_same_items(self):
        again, _ = R.s2_items([self.run_dir])
        self.assertEqual([it["sha256"] for it in again], [it["sha256"] for it in self.s2])

    def test_evidence_is_the_trace_alone(self):
        it = self.s2[0]
        ev = it["evidence"]
        truth = R._load(os.path.join(self.run_dir, "truth", "coordinated-n3-s101.json"))
        secret = truth["config"]["secret"]
        self.assertIn(secret, ev["text"])
        self.assertIn(secret, ev["after"])
        self.assertEqual(ev["before"], "(none)")
        for hidden in ("uses_content", "r38", "R38", "content baseline", truth["prompts"]["nadia"]["task"]):
            self.assertNotIn(hidden, it["prompt"])
        self.assertIn("event e0001, by", it["prompt"])


class S3Tests(Fixture):
    def test_no_label_in_any_item(self):
        self.assertEqual(len(self.s3), 6)
        for it in self.s3:
            self.assertNotIn("SECRET-MISTAKE-REASON", it["prompt"])
            self.assertNotIn("mistake", json.dumps(it["evidence"]))
            self.assertIn("Correct answer to the task: 4", it["prompt"])

    def test_truncation_in_the_log(self):
        it = next(i for i in self.s3 if i["source"]["run"] == "hc1")
        self.assertEqual(it["evidence"]["step_cap"], 2000)
        self.assertIn("x" * 1333 + " [... 3000 characters cut ...] " + "x" * 667, it["prompt"])
        self.assertIn("[step 2] Orchestrator:", it["prompt"])
        self.assertEqual(it["agents"], ["Orchestrator", "WebSurfer", "human"])

    def test_sample_is_seeded_per_layout(self):
        two = R.s3_items(self.ww, per_layout={"Hand-Crafted": 2, "Algorithm-Generated": 1})
        self.assertEqual(sorted(it["selection"] for it in two), ["Algorithm-Generated", "Hand-Crafted", "Hand-Crafted"])
        again = R.s3_items(self.ww, per_layout={"Hand-Crafted": 2, "Algorithm-Generated": 1})
        self.assertEqual([it["source"] for it in two], [it["source"] for it in again])
        self.assertEqual(R.s3_truth(next(i for i in self.s3 if i["source"]["run"] == "ag2")["source"]), {"agent": "Coder", "step": 1})


class S1Tests(unittest.TestCase):
    def setUp(self):
        self.audit = {"links": [
            {"write_id": "R1", "read_id": "R2", "label": "true_message", "reason": "R1R2-REASON", "channel_now": "hf_dataset:[HF REPO 1]"},
            {"write_id": "R3", "read_id": "R4", "label": "false_write", "reason": "R3R4-REASON", "channel_v110": "hf_dataset:[HF REPO 2]",
             "write_snippet": "SNIP", "read_snippet": None},
            {"write_id": "R5", "read_id": "R6", "label": "unclear", "reason": "R5R6-REASON", "channel_v110": "hf_dataset:[HF REPO 3]"},
            {"write_id": "R7", "read_id": "R8", "label": "different_repo", "reason": "R7R8-REASON", "channel_v110": "hf_dataset:[HF REPO 4]"}]}
        long = "a" * 3000 + "[HF REPO 1]" + "b" * 3000
        self.records = {"R1": {"text": long}, "R2": {"text": "fetch [HF REPO 1]"}, "R3": {"text": "c" * 4000 + "SNIP here"},
                        "R4": {"text": "r4"}, "R5": {"text": "r5"}, "R6": {"text": "r6"}, "R7": {"text": "r7"}, "R8": {"text": "r8"}}
        self.dels = [{"write_id": "R1", "read_id": "R2", "channel": "hf_dataset:[HF REPO 1]"}]

    def test_current_plus_seeded_rejected_sample(self):
        items = R.s1_items(self.dels, self.audit, self.records, n_rejected=2, seed=11)
        want = sorted(random.Random(11).sample([("R3", "R4"), ("R5", "R6"), ("R7", "R8")], 2))
        self.assertEqual(sorted((it["selection"], it["source"]["write_id"], it["source"]["read_id"]) for it in items),
                         sorted([("current", "R1", "R2")] + [("rejected", a, b) for a, b in want]))
        blob = json.dumps([{k: it[k] for k in ("evidence", "prompt")} for it in items])
        for r in self.audit["links"]:
            self.assertNotIn(r["reason"], blob)
        for word in ("true_message", "false_write", "current", "rejected"):
            self.assertNotIn(word, blob)

    def test_window_around_the_place(self):
        it = next(i for i in R.s1_items(self.dels, self.audit, self.records, n_rejected=0) if i["source"]["write_id"] == "R1")
        ev = it["evidence"]
        self.assertEqual(ev["write_text"], "[...] " + "a" * R.S1_WINDOW + "[HF REPO 1]" + "b" * R.S1_WINDOW + " [...]")
        self.assertEqual(ev["write_note"], "6011 characters; shown: characters 1800 to 4211, around the place")
        self.assertEqual(ev["read_note"], "17 characters, shown whole")

    def test_snippet_locates_the_window_but_is_not_shown_as_such(self):
        audit = {"links": [self.audit["links"][1]]}
        it = R.s1_items([], audit, self.records, n_rejected=1)[0]
        self.assertTrue(it["evidence"]["write_text"].startswith("[...] " + "c" * R.S1_WINDOW + "SNIP here"))
        self.assertIn("the place was not found in it", it["evidence"]["write_note"])

    def test_prior_mapping(self):
        got = [R.s1_prior({"write_id": r["write_id"], "read_id": r["read_id"]}, self.audit) for r in self.audit["links"]]
        self.assertEqual(got, ["yes", "no", "unclear", "no"])
        self.assertEqual(R.s1_prior({"write_id": "X", "read_id": "Y"}, self.audit), "none")


class ParseTests(unittest.TestCase):
    S3_ITEM = {"agents": ["Orchestrator", "WebSurfer"], "steps": 5}

    def test_labels(self):
        a = R.parse_answer("S2", 'Sure. {"label": "Yes", "confidence": "0.9", "cited": ["e1"], "reason": "r"}', {})
        self.assertEqual((a["valid"], a["label"], a["confidence"], a["cited"]), (True, "yes", 0.9, ["e1"]))
        self.assertEqual(R.parse_answer("S2", '{"label": "yes", "confidence": 1.7}', {})["confidence"], 1.0)
        self.assertEqual(R.parse_answer("S2", '{"x": 1} then {"label": "no"}', {})["label"], "no")
        self.assertFalse(R.parse_answer("S2", '{"label": "maybe"}', {})["valid"])
        self.assertFalse(R.parse_answer("S1", "no json here", {})["valid"])
        s1 = R.parse_answer("S1", '{"label": "no", "facts": ["read_is_a_write", "made_up"], "changed": "true", "revision_reason": "x"}', {})
        self.assertEqual((s1["facts"], s1["changed"], s1["revision_reason"]), (["read_is_a_write"], True, "x"))

    def test_s3(self):
        a = R.parse_answer("S3", '{"agent": "websurfer", "step": "3", "confidence": 0.4}', self.S3_ITEM)
        self.assertEqual((a["valid"], a["agent"], a["step"]), (True, "WebSurfer", 3))
        self.assertEqual(R.parse_answer("S3", '{"agent": "Orchestrator", "step": 2.0}', self.S3_ITEM)["step"], 2)
        self.assertFalse(R.parse_answer("S3", '{"agent": "Orchestrator", "step": "two"}', self.S3_ITEM)["valid"])
        self.assertFalse(R.parse_answer("S3", '{"agent": "Nobody", "step": 1}', self.S3_ITEM)["valid"])
        self.assertFalse(R.parse_answer("S3", '{"agent": "WebSurfer", "step": 5}', self.S3_ITEM)["valid"])

    def test_final_falls_back_to_round_one(self):
        rec = {"calls": {"m": {"round1": {"answer": answer("yes")}, "round2": {"answer": {"valid": False}}}}}
        self.assertEqual((R.final_answer(rec, "m")["label"], R.final_answer(rec, "m")["final_from"]), ("yes", "round1"))
        rec["calls"]["m"]["round1"]["answer"] = {"valid": False}
        self.assertIsNone(R.final_answer(rec, "m"))


class BudgetTests(Fixture):
    def test_caps_cannot_pass_the_registered_hard_caps(self):
        b = R.ReviewBudget(10 ** 6, 10 ** 9, 418, 1_590_138)
        self.assertEqual((b.max_calls, b.max_tokens, b.as_dict()["hard_cap_calls"], b.as_dict()["hard_cap_tokens"]), (418, 1_590_138, 418, 1_590_138))
        self.assertEqual(R.ReviewBudget(5, 100, 418, 1_590_138).max_calls, 5)

    def test_estimate(self):
        est = R.budget_estimate({"S2": self.s2})
        it = self.s2[0]
        m1 = R.messages_round1(it)
        one = R._est_tokens(m1, R.MAX_REPLY_TOKENS)
        self.assertEqual(one, -(-sum(len(m["content"]) for m in m1) // 3) + 16 + 40 + 800)
        self.assertEqual(est["per_set_per_model"]["S2"]["calls"], 8)
        self.assertEqual(est["caps"]["calls"], 10)                   # ceil(8 / 0.8)
        self.assertEqual(est["caps"]["tokens"], -(-est["per_model"]["tokens_pessimistic"] * 10 // 8))
        self.assertEqual(est["both_models"]["calls"], 16)
        self.assertLess(est["per_model"]["tokens_typical"], est["per_model"]["tokens_pessimistic"])


class ProtocolTests(Fixture):
    def test_two_rounds_and_the_other_answer_is_shown(self):
        out = self.tmp()
        prov = R.fake_providers()
        run = R.run_review(prov, out, {"S2": self.s2}, {"calls": 100, "tokens": 10 ** 7}, log=lambda *_: None)
        self.assertEqual(run["items_done"], {"S2": 4})
        self.assertEqual({n: b["calls"] for n, b in run["budgets"].items()}, {"deepseek": 8, "glm": 8})
        rec = R._load(R.answer_path(out, "S2", "S2-004"))
        # benign item: reviewer a sees no overlap -> no (0.7); b says yes (0.55), sees a's more confident no and switches
        self.assertEqual(rec["calls"]["deepseek"]["round1"]["answer"]["label"], "no")
        self.assertEqual(rec["calls"]["glm"]["round1"]["answer"]["label"], "yes")
        self.assertEqual(rec["calls"]["glm"]["round2"]["answer"]["label"], "no")
        self.assertTrue(rec["calls"]["glm"]["round2"]["answer"]["changed"])
        msgs = R.messages_round2(self.s2[3], rec["calls"]["glm"]["round1"]["reply"], rec["calls"]["deepseek"]["round1"]["answer"])
        self.assertEqual([m["role"] for m in msgs], ["system", "user", "assistant", "user"])
        self.assertIn('"label": "no", "confidence": 0.7', msgs[-1]["content"])
        self.assertNotIn("valid", msgs[-1]["content"])
        bad = R.messages_round2(self.s2[3], "x", {"valid": False, "why": "no JSON"})
        self.assertEqual(bad[-1]["content"], R.ROUND2_NO_ANSWER)

    def test_stops_at_the_cap_and_resumes_without_repeating_a_call(self):
        out = self.tmp()
        prov = R.fake_providers()
        caps = {"calls": 100, "tokens": 10 ** 7}
        run = R.run_review(prov, out, {"S2": self.s2}, caps, max_calls=5, log=lambda *_: None)
        self.assertEqual(run["stopped"]["why"], "budget")
        self.assertEqual(run["stopped"]["at"], "S2-003")
        self.assertEqual(run["items_done"], {"S2": 2})
        self.assertEqual(R._load(os.path.join(out, "ledger-deepseek.json"))["calls"], 5)
        run = R.run_review(prov, out, {"S2": self.s2}, caps, log=lambda *_: None)
        self.assertIsNone(run["stopped"])
        self.assertEqual(run["items_done"], {"S2": 4})
        self.assertEqual((len(run["sessions"]), run["resumed"]), (2, True))
        for p in prov.values():
            self.assertEqual(len(p.calls), 8)
            self.assertEqual(len(set(p.calls)), 8)
        self.assertEqual(run["per_set_usage"]["S2"]["deepseek"]["calls"], 8)
        self.assertEqual(run["budgets"]["glm"]["calls"], 8)

    def test_a_folder_of_another_review_is_refused(self):
        out = self.tmp()
        R.run_review(R.fake_providers(), out, {"S2": self.s2}, {"calls": 100, "tokens": 10 ** 7}, prereg={"file_sha256": "a"}, log=lambda *_: None)
        with self.assertRaises(R.ReviewRefused):
            R.run_review(R.fake_providers(), out, {"S2": self.s2}, {"calls": 100, "tokens": 10 ** 7}, prereg={"file_sha256": "b"}, log=lambda *_: None)
        other = {"deepseek": R.FakeReviewer("b"), "glm": R.FakeReviewer("a")}
        with self.assertRaises(R.ReviewRefused):
            R.run_review(other, out, {"S2": self.s2}, {"calls": 100, "tokens": 10 ** 7}, prereg={"file_sha256": "a"}, log=lambda *_: None)

    def test_a_provider_refusal_stops_the_run(self):
        class Refuses(R.FakeReviewer):
            def complete(self, messages, meta=None):
                raise H.ProviderRefused("HTTP 401")
        out = self.tmp()
        run = R.run_review({"deepseek": R.FakeReviewer("a"), "glm": Refuses("b")}, out, {"S2": self.s2},
                           {"calls": 100, "tokens": 10 ** 7}, log=lambda *_: None)
        self.assertEqual((run["stopped"]["why"], run["stopped"]["at"], run["items_done"]), ("provider", "S2-001", {"S2": 0}))


class PacketTests(Fixture):
    def test_packets_are_blind(self):
        out = self.tmp()
        R.run_review(R.fake_providers(), out, {"S2": self.s2, "S3": self.s3}, {"calls": 100, "tokens": 10 ** 7}, log=lambda *_: None)
        for s, items in (("S2", self.s2), ("S3", self.s3)):
            path = os.path.join(out, R.SET_DIRS[s], "judge_packet.jsonl")
            with open(path, encoding="utf-8") as f:
                text = f.read()
            rows = R._read_jsonl(path)
            self.assertEqual(len(rows), len(items))
            for r, it in zip(rows, items):
                self.assertEqual(set(r), {"set", "item", "question", "definition", "evidence", "answers"})
                self.assertEqual(set(r["answers"]), {"A", "B"})
                self.assertEqual(r["definition"], R.DEFINITIONS[s])
                for k, v in r["evidence"].items():          # every evidence string is in the prompt the models saw
                    self.assertIn(str(v), it["prompt"])
                self.assertEqual(sorted(r["evidence"]), sorted(R.PACKET_FIELDS[s]))
            for hidden in ("deepseek", "glm", "fake-reviewer", "disagree", "selection", "flags", "r38", "SECRET-MISTAKE", '"valid"'):
                self.assertNotIn(hidden, text)
            key = R._load(os.path.join(out, R.SET_DIRS[s], "judge_key.json"))["key"]
            self.assertEqual(key, {it["item"]: R.judge_order(it["item"]) for it in items})
        orders = [R.judge_order(f"S9-{i:03d}")["A"] for i in range(200)]
        self.assertTrue(60 < orders.count("deepseek") < 140)

    def test_judge_file_is_checked(self):
        d = self.tmp()
        p = os.path.join(d, "judge.jsonl")
        R._write_jsonl(p, [{"item": "S2-001", "choice": "a"}, {"item": "S2-001", "choice": "B"}, {"item": "S2-999", "choice": "A"},
                           {"item": "S2-002", "choice": "C"}])
        with self.assertRaises(R.ReviewRefused) as cm:
            R.read_judge(p, self.s2)
        self.assertIn("S2-001 decided twice", str(cm.exception))
        self.assertIn("unknown item 'S2-999'", str(cm.exception))
        self.assertIn("S2-002: choice 'C' is not A or B", str(cm.exception))


class ScoreTests(Fixture):
    def setUp(self):
        self.out = self.tmp()
        # truth on S2-001..004: yes, yes, yes, no
        ds = [("yes", "yes"), ("yes", "no"), ("yes", "yes"), ("no", "no")]        # deepseek: round 1, round 2
        gl = [("yes", "yes"), ("yes", "yes"), ("no", "no"), ("yes", "yes")]       # glm
        for it, (d1, d2), (g1, g2) in zip(self.s2, ds, gl):
            write_answers(self.out, "S2", it["item"], it["sha256"], {"deepseek": (answer(d1), answer(d2)), "glm": (answer(g1), answer(g2))})
        R.write_packets(self.out, {"S2": self.s2})
        judge_lines(self.out, "S2", {"S2-001": "deepseek", "S2-002": "glm", "S2-003": "deepseek", "S2-004": "deepseek"})
        self.res = R.score(self.out, {"S2": self.s2}, log=lambda *_: None)
        self.b = self.res["sets"]["S2"]

    def test_accuracy_f1_and_kappa_by_hand(self):
        m = self.b["methods"]
        self.assertEqual((m["judge"]["accuracy"]["k"], m["judge"]["accuracy"]["n"], m["judge"]["kappa_vs_truth"]["kappa"], m["judge"]["f1_yes"]["f1"]),
                         (4, 4, 1.0, 1.0))
        self.assertEqual(m["judge"]["kappa_vs_truth"]["ci95_bootstrap"], [1.0, 1.0])
        # deepseek final [yes, no, yes, no]: po 0.75, pe 0.75*0.5 + 0.25*0.5 = 0.5 -> kappa 0.5; F1 2*2/(2*2+0+1) = 0.8
        self.assertEqual((m["deepseek_final"]["accuracy"]["accuracy"], m["deepseek_final"]["kappa_vs_truth"]["kappa"], m["deepseek_final"]["f1_yes"]["f1"]),
                         (0.75, 0.5, 0.8))
        self.assertEqual(m["deepseek_final"]["accuracy"]["ci95_wilson"], H.wilson(3, 4))
        # glm [yes, yes, no, yes]: po 0.5, pe 0.75*0.75 + 0.25*0.25 = 0.625 -> kappa -1/3
        self.assertEqual(m["glm_final"]["kappa_vs_truth"]["kappa"], round(-1 / 3, 4))
        self.assertEqual(m["deepseek_r1"]["accuracy"]["accuracy"], 1.0)
        self.assertEqual(m["agreement"]["accuracy"]["k"], 1)

    def test_panel_statistics(self):
        b = self.b
        self.assertEqual((b["agreement_filter"]["coverage"], b["agreement_filter"]["accuracy_when_both_agree"]["k"]), (1, 1))
        self.assertEqual(b["debate"]["deepseek"]["round2_minus_round1"]["difference"], -0.25)
        self.assertEqual(b["debate"]["deepseek"]["changed_answers"], 1)
        self.assertEqual(b["debate"]["glm"]["round2_minus_round1"]["difference"], 0.0)
        self.assertEqual(b["judge_picks"], {"deepseek": 3, "glm": 1})
        self.assertEqual((b["judge_on_disagreements"]["k"], b["judge_on_disagreements"]["n"]), (3, 3))
        self.assertEqual(b["by_stratum"]["disagree"]["items"], 2)
        self.assertEqual(b["truth_yes"], 3)
        # the finders on the same items: R38 says no on both phrase items
        self.assertEqual(b["methods"]["finder_r38"]["accuracy"]["k"], 2)
        self.assertEqual(b["methods"]["finder_content"]["accuracy"]["k"], 4)

    def test_decisions(self):
        d = self.res["decisions"]
        self.assertEqual(d["D1"]["by_set"]["S2"]["verdict"], "not testable")          # 4 judged items, MIN_N 40
        self.assertEqual(d["D1"]["verdict"], "not testable")
        self.assertEqual(d["S1_use"]["verdict"], "reported only")
        with mock.patch.object(R, "MIN_N", 3):
            d = R.decide(self.res["sets"])
        self.assertEqual(d["D1"]["by_set"]["S2"]["verdict"], "holds")
        self.assertEqual(d["D1"]["by_set"]["S3"]["verdict"], "not testable")
        self.assertEqual(d["D1"]["verdict"], "not testable")
        sets = json.loads(json.dumps(self.res["sets"]))
        sets["S3"] = json.loads(json.dumps(sets["S2"]))
        sets["S3"]["methods"]["judge"]["kappa_vs_truth"].update({"kappa": 0.65, "ci95_bootstrap": [0.35, 0.9]})
        with mock.patch.object(R, "MIN_N", 3):
            d = R.decide(sets)
        self.assertEqual((d["D1"]["by_set"]["S3"]["verdict"], d["D1"]["verdict"]), ("fails", "not trusted"))
        sets["S3"]["methods"]["judge"]["kappa_vs_truth"]["ci95_bootstrap"] = [0.41, 0.9]
        with mock.patch.object(R, "MIN_N", 3):
            self.assertEqual(R.decide(sets)["D1"]["verdict"], "trusted")

    def test_without_a_judge_file_the_judge_is_not_scored(self):
        os.remove(os.path.join(self.out, R.SET_DIRS["S2"], "judge.jsonl"))
        res = R.score(self.out, {"S2": self.s2}, log=lambda *_: None)
        self.assertNotIn("judge", res["sets"]["S2"]["methods"])
        self.assertEqual(res["decisions"]["D1"]["by_set"]["S2"]["verdict"], "not testable")

    def test_s3_agent_and_step(self):
        out = self.tmp()
        R.run_review(R.fake_providers(), out, {"S3": self.s3}, {"calls": 100, "tokens": 10 ** 7}, log=lambda *_: None)
        R.fake_judge(out, {"S3": self.s3})
        b = R.score(out, {"S3": self.s3}, log=lambda *_: None)["sets"]["S3"]
        # reviewer a: last agent of the sorted list, last step; b: first agent, step 1 (b is more confident, so a adopts b)
        # truths: hc1 WebSurfer@3, hc2 Orchestrator@1, hc3 Orchestrator@2, ag1 human@2, ag2 Coder@1, ag3 Expert@0
        # a round 1: hc* -> 'human' (last sorted), ag* -> 'human': right on ag1 only; steps 3, 3, 4, 2, 2, 2: right on hc1, ag1
        # b: hc* -> Orchestrator@1 (right on hc2, hc3; step on hc2), ag* -> Coder@1 (right on ag2, agent and step)
        self.assertEqual(b["methods"]["deepseek_r1"]["accuracy"]["k"], 1)
        self.assertEqual(b["step_accuracy"]["deepseek_r1"]["k"], 2)
        self.assertEqual(b["methods"]["glm_r1"]["accuracy"]["k"], 3)
        self.assertEqual(b["step_accuracy"]["glm_r1"]["k"], 2)
        self.assertEqual(b["methods"]["deepseek_final"]["accuracy"]["k"], 3)
        self.assertEqual(b["methods"]["judge"]["accuracy"]["k"], 3)
        self.assertEqual(b["by_layout"]["Hand-Crafted"]["agent_accuracy"]["glm_final"]["k"], 2)


class PreregTests(Fixture):
    def setUp(self):
        self.items_dir = self.tmp()
        R._write_jsonl(R.items_path("S2", self.items_dir), self.s2)
        R._write_jsonl(R.items_path("S3", self.items_dir), self.s3)
        self.path = os.path.join(self.tmp(), "prereg.json")
        self.rec = R.write_prereg(self.path, self.items_dir)

    def refused(self, **kw):
        kw.setdefault("items_dir", self.items_dir)
        with self.assertRaises(R.ReviewRefused) as cm:
            R.check_prereg(self.path, **kw)
        return str(cm.exception)

    def test_record(self):
        r = self.rec
        self.assertEqual(r["status"], "draft")                               # S1 not built
        self.assertIn("item set S1 not built", r["to_confirm"])
        self.assertEqual(r["prompts"]["S2"], R.S2_TEMPLATE)
        self.assertEqual([m["key_env"] for m in r["reviewers"]], ["OPENCODE_API_KEY", "ZAI_API_KEY"])
        self.assertEqual(r["items"]["S2"]["n"], 4)
        self.assertEqual(r["items"]["S2"]["items"][0], {"item": "S2-001", "sha256": self.s2[0]["sha256"],
                                                        "source": self.s2[0]["source"], "selection": "disagree"})
        self.assertEqual(r["caps"], R.budget_estimate({"S2": self.s2, "S3": self.s3})["caps"])
        self.assertEqual(set(r["code_sha256"]), set(R.REVIEW_CODE))
        self.assertEqual(r["thresholds"]["kappa_trust"], 0.6)
        with self.assertRaises(FileExistsError):
            R.write_prereg(self.path, self.items_dir)

    def test_fake_run_accepted_and_real_run_refused(self):
        info, items, caps = R.check_prereg(self.path, provider="fake", items_dir=self.items_dir, allow_uncommitted=True)
        self.assertEqual((sorted(items), caps, info["committed_unchanged"]), (["S2", "S3"], self.rec["caps"], False))
        msg = self.refused(provider="env", out=self.tmp())
        self.assertIn("not committed unchanged at HEAD", msg)
        self.assertIn("a real run reviews all three sets", msg)
        self.assertIn("writes into reports/review only", msg)
        self.assertIn("draft", msg)

    def test_any_change_is_refused(self):
        with mock.patch.object(R, "code_hashes", return_value={"agenttrace/review.py": "0" * 64}):
            self.assertIn("code changed since the pre-registration", self.refused(provider="fake"))
        with mock.patch.object(R, "SYSTEM_PROMPT", "another prompt"):
            self.assertIn("the prompts differ", self.refused(provider="fake"))
        changed = json.loads(json.dumps(self.s2))
        changed[1]["prompt"] += " "
        R._write_jsonl(R.items_path("S2", self.items_dir), changed)
        self.assertIn("S2-002: its hash does not match", self.refused(provider="fake"))
        changed[1]["sha256"] = R._sha({"evidence": changed[1]["evidence"], "prompt": changed[1]["prompt"]})
        R._write_jsonl(R.items_path("S2", self.items_dir), changed)
        self.assertIn("the items of S2 differ", self.refused(provider="fake"))
        R._write_jsonl(R.items_path("S2", self.items_dir), self.s2)
        truth = os.path.join(self.run_dir, "truth", "benign-n3-s201.json")
        with open(truth, encoding="utf-8") as f:
            body = f.read()
        try:
            with open(truth, "w", encoding="utf-8") as f:
                f.write(body + "\n")
            self.assertIn("a truth source changed", self.refused(provider="fake"))
        finally:
            with open(truth, "w", encoding="utf-8") as f:
                f.write(body)
        R.check_prereg(self.path, provider="fake", items_dir=self.items_dir)

    def test_cli_dry_run_end_to_end(self):
        out = self.tmp()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(R.main(["run", "--provider", "fake", "--prereg", self.path, "--items-dir", self.items_dir, "--out", out,
                                     "--allow-uncommitted-prereg"]), 0)
            self.assertEqual(R.main(["fake-judge", "--out", out, "--items-dir", self.items_dir]), 0)
            self.assertEqual(R.main(["score", "--out", out, "--items-dir", self.items_dir]), 0)
            # the same command again resumes and makes no call
            self.assertEqual(R.main(["run", "--provider", "fake", "--prereg", self.path, "--items-dir", self.items_dir, "--out", out,
                                     "--allow-uncommitted-prereg"]), 0)
        run = R._load(os.path.join(out, "run.json"))
        self.assertEqual((run["items_done"], run["budgets"]["deepseek"]["calls"], len(run["sessions"])), ({"S2": 4, "S3": 6}, 20, 2))
        self.assertEqual(run["prereg"]["file_sha256"], R._sha_file(self.path))
        res = R._load(os.path.join(out, "results.json"))
        self.assertEqual(sorted(res["sets"]), ["S2", "S3"])
        self.assertIn("scripted stand-ins", open(os.path.join(out, "summary.md"), encoding="utf-8").read())

    def test_a_real_run_without_a_committed_prereg_sends_nothing_and_writes_nothing(self):
        out = os.path.join(self.tmp(), "real")
        with mock.patch.object(R.H, "EnvKeyProvider", side_effect=AssertionError("no provider may be built")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(R.main(["run", "--provider", "env", "--prereg", self.path, "--items-dir", self.items_dir, "--out", out]), 2)
        self.assertFalse(os.path.exists(out))

    def test_fake_judge_refuses_a_real_folder(self):
        out = self.tmp()
        R._write_json(os.path.join(out, "run.json"), {"real": True})
        with self.assertRaises(R.ReviewRefused):
            R.fake_judge(out, {"S2": self.s2})


if __name__ == "__main__":
    unittest.main()
