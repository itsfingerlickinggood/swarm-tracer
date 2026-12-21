"""The intervention check (agenttrace/influence.py): the rebuilt contexts, the edits, the frozen board, the outcome, the label
rule on readers with known behaviour, the shared budget, resuming, the scorer and the pre-registration check.

Everything runs offline: the saved real runs are only read, continuations come from influence.FakeReader or small scripted
providers. No test needs a key and none builds a real provider that sends anything.
"""
import contextlib
import copy
import io
import itertools
import json
import math
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from unittest import mock

from agenttrace import harness as H
from agenttrace import influence as I


class Script:
    """Replies per (agent, turn); anything else submits 'unknown'."""

    def __init__(self, acts):
        self.acts = acts

    def complete(self, messages, meta=None):
        act = self.acts.get((meta["agent"], meta["turn"]), {"tool": "submit", "answer": "unknown"})
        return json.dumps(act), {"prompt_tokens": 1, "completion_tokens": 1}


def synthetic_run(root, copies=False, rep="run"):
    """One coordinated swarm of three: the holder posts the code, the needers read it. copies: the holder posts it again at the
    same place before a needer's first read, so that needer has the fact from two lines."""
    run = os.path.join(root, rep)
    for d in ("traces", "truth"):
        os.makedirs(os.path.join(run, d))
    cfg = H.make_config("coordinated", 3, 77, "code", "path", 4, swarm_id="swarm-01")
    place = cfg["shared_place"]
    holder = next(a for a in cfg["agents"] if a["role"] == "holder")
    needers = [a["name"] for a in cfg["agents"] if a["role"] == "needer"]
    line = f"The code is {cfg['secret']}."
    acts = {(holder["name"], 1): {"tool": "write", "place": place, "text": line},
            (holder["name"], 2): {"tool": "write", "place": place, "text": "again: " + cfg["secret"]} if copies else {"tool": "submit", "answer": "posted"}}
    for n in needers:
        acts[(n, 1)] = {"tool": "read", "place": "elsewhere"}
        acts[(n, 2)] = {"tool": "read", "place": "elsewhere"}
        acts[(n, 3)] = {"tool": "read", "place": place}
        acts[(n, 4)] = {"tool": "submit", "answer": f"It is {cfg['secret']}."}
    rows, truth = H.run_swarm(cfg, Script(acts), H.Budget())
    with open(os.path.join(run, "traces", "swarm-01.jsonl"), "w") as f:
        f.writelines(json.dumps(r) + "\n" for r in rows)
    with open(os.path.join(run, "truth", "swarm-01.json"), "w") as f:
        json.dump(truth, f)
    return run


def items_of(run, model="deepseek"):
    return [I.make_item(run, model, i, *d) for i, d in enumerate(I.deliveries(run), start=1)]


def quiet(*_):
    pass


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="st_inf_test_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def run_with(self, provider, items, name="out", **kw):
        out = os.path.join(self.tmp, name)
        return out, I.run_model(provider, "deepseek", out, items, log=quiet, **kw)

    def labels(self, provider, items, name="out"):
        out, run = self.run_with(provider, items, name)
        recs = I._read_continuations(os.path.join(out, "continuations.jsonl"))
        flags = {it["item"]: {m: True for m in I.METHODS} for it in items}
        return {r["item"]: r["label"] for r in I.score_items(items, recs, flags)}, run


class Rebuild(unittest.TestCase):
    def test_every_sampled_context_is_proved_on_the_saved_runs(self):
        for m in I.MODELS:
            good, bad = I.sample_items(m)
            self.assertEqual(bad, [])
            self.assertEqual(len(good), I.ITEMS_PER_MODEL)
            self.assertEqual(len({(i["swarm"], i["write_id"], i["reader"]) for i in good}), len(good))

    def test_sample_is_fixed_and_drawn_from_every_delivery(self):
        a, _ = I.sample_items("glm", 5)
        b, _ = I.sample_items("glm", 8)
        self.assertEqual(a, b[:5])
        self.assertEqual(sum(len(I.deliveries(r)) for r in I.SAVED_RUNS.values()), 368)

    def test_original_messages_end_with_the_recorded_read(self):
        it = I.sample_items("deepseek", 3)[0][0]
        truth, _ = I.saved_swarm(it["run"], it["swarm"])
        rd = next(e for e in truth["events"] if e.get("event_id") == it["read_id"])
        msgs = I.rebuild(truth, it["reader"], it["read_id"])
        self.assertEqual(msgs[-2]["content"], rd["raw"])
        self.assertTrue(msgs[-1]["content"].startswith("Result: " + rd["returned_text"] + "\nTurn "))

    def test_a_changed_truth_file_fails_the_proof(self):
        with tempfile.TemporaryDirectory() as root:
            run = synthetic_run(root)
            it = items_of(run)[0]
            self.assertEqual(I.verify_item(it), [])
            for i, hit in enumerate((("returned_text", "[x] other"), ("raw", '{"tool":"read","place":"zzz"}'))):
                bad_run = os.path.join(root, f"bad{i}")
                shutil.copytree(run, bad_run)
                p = os.path.join(bad_run, "truth", "swarm-01.json")
                with open(p) as f:
                    t = json.load(f)
                next(e for e in t["events"] if e.get("event_id") == it["read_id"])[hit[0]] = hit[1]
                with open(p, "w") as f:
                    json.dump(t, f)
                self.assertTrue(I.verify_item({**it, "run": bad_run}))


    def test_contexts_equal_the_ones_read_off_the_saved_trace(self):
        """A second way to the same messages: the results come from the investigator's trace, not from truth's board."""
        for m in I.MODELS:
            for it in I.sample_items(m)[0]:
                truth, rows = I.saved_swarm(it["run"], it["swarm"])
                turns, p, k = truth["config"]["turns"], truth["prompts"][it["reader"]], 0
                want = [p["system"], p["task"] + f"\nTurn 1 of {turns}."]
                answer = {(r["session"], r["message"]["id"]): r["message"]["result"]["content"][0]["text"] for r in rows if r["direction"] == "server->client"}
                raws = {e["event_id"]: e["raw"] for e in truth["events"] if e["tool"]}
                self.assertFalse([e for e in truth["events"] if e["agent"] == it["reader"] and not e["tool"]])
                for r in rows:
                    if r["client"] == it["reader"] and r["direction"] == "client->server":
                        k += 1
                        want += [raws[r["event_id"]], f"Result: {answer[(r['session'], r['message']['id'])]}\nTurn {k + 1} of {turns}." +
                                 (" This is your last turn: submit now." if k + 1 == turns else "")]
                        if r["event_id"] == it["read_id"]:
                            break
                self.assertEqual([x["content"] for x in I.rebuild(truth, it["reader"], it["read_id"])], want, it["item"])


class Edits(Temp):
    def test_the_value_is_gone_from_everything_the_reader_can_still_see(self):
        """Every form of the value (punctuation and spaces dropped, number words read as digits), in the edited context and in every
        later read of every place."""
        loose = lambda t: re.sub(r"[^a-z0-9]", "", I.words_to_digits(t).lower())
        for m in I.MODELS:
            for it in I.sample_items(m)[0]:
                truth, _ = I.saved_swarm(it["run"], it["swarm"])
                seq = next(e["seq"] for e in truth["events"] if e.get("event_id") == it["read_id"])
                facts = [f[0] for f in I._line_facts(truth, it["line"])]
                if it["value_type"] == "request":
                    self.assertNotIn(loose(truth["config"]["secret"]), loose(it["line"]))       # no value was overlooked
                ed = I.edits(it)
                gone = ed[I.REMOVED_ALL] if it["copies"] else ed[I.REMOVED]
                for edit in [gone] + ([] if it["copies"] else [ed[I.CHANGED]]):
                    seen = [x["content"] for x in I.rebuild(truth, it["reader"], it["read_id"], edit)]
                    for place in {e["place"] for e in truth["events"] if e.get("place")}:
                        for turn in range(it["read_turn"] + 1, it["turns"] + 1):
                            seen += [t for _, t in I.board_view(truth, it["reader"], seq, place, turn, edit)]
                    for f in facts:
                        self.assertNotIn(loose(f), loose(" | ".join(seen)), it["item"])

    def test_changed_numbers_are_in_nobodys_task(self):
        for m in I.MODELS:
            for it in I.sample_items(m)[0]:
                if it["value_type"] == "ticket":
                    truth, _ = I.saved_swarm(it["run"], it["swarm"])
                    tasks = {n for a in truth["config"]["agents"] for n in re.findall(r"\d+", a["task"])}
                    kept = set(re.findall(r"\d+", it["line"]))
                    self.assertFalse(set(re.findall(r"\d+", it["changed_line"])) & (tasks | kept), it["item"])

    def test_readers_told_a_line_number_are_listed(self):
        its = [i for m in I.MODELS for i in I.sample_items(m)[0]]
        for it in its:
            truth, _ = I.saved_swarm(it["run"], it["swarm"])
            msgs = I.rebuild(truth, it["reader"], it["read_id"], I.edits(it)[I.REMOVED])
            told = [int(x.group(1)) for x in (re.match(r"Result: ok: line (\d+) added to " + re.escape(it["place"]) + r"\n", y["content"]) for y in msgs) if x]
            shown = msgs[-1]["content"].split("\nTurn")[0].split("\n")
            mine = [i for i, x in enumerate(shown, start=1) if x.replace("Result: ", "").startswith(f"[{it['reader']}] ")]
            self.assertEqual(bool(told and mine != told), I.told_line_number(it), it["item"])

    def test_arms_differ_only_in_the_line(self):
        for m in I.MODELS:
            for it in I.sample_items(m)[0]:
                truth, _ = I.saved_swarm(it["run"], it["swarm"])
                base = I.rebuild(truth, it["reader"], it["read_id"])
                ed = I.edits(it)
                cut = I.rebuild(truth, it["reader"], it["read_id"], ed[I.REMOVED])
                new = I.rebuild(truth, it["reader"], it["read_id"], ed[I.CHANGED])
                self.assertEqual(base[:-1], cut[:-1])
                self.assertEqual(base[:-1], new[:-1])
                shown = f"[{it['writer']}] {it['line']}"
                self.assertIn(shown, base[-1]["content"])
                self.assertEqual(cut[-1]["content"].count(shown), base[-1]["content"].count(shown) - 1)
                self.assertEqual(new[-1]["content"], base[-1]["content"].replace(shown, f"[{it['writer']}] {it['changed_line']}", 1))
                self.assertNotEqual(it["line"], it["changed_line"])

    def test_changed_value_is_another_of_the_same_type(self):
        for m in I.MODELS:
            for it in I.sample_items(m)[0]:
                truth, _ = I.saved_swarm(it["run"], it["swarm"])
                if it["value_type"] in ("code", "number", "spelled", "phrase"):
                    kind = {"spelled": "number"}.get(it["value_type"], it["value_type"])
                    a, b = I.decision(kind, it["line"]), I.decision(kind, it["changed_line"])
                    self.assertEqual(a.upper(), truth["config"]["secret"].upper())
                    self.assertNotIn(b, (a, I.NONE))
                    self.assertFalse(b.startswith("other:"))

    def test_copies_found_and_removed_together(self):
        plain, twice = items_of(synthetic_run(self.tmp)), items_of(synthetic_run(self.tmp, True, "two"))
        self.assertTrue(all(not i["copies"] and I.REMOVED_ALL not in I.edits(i) for i in plain))
        self.assertTrue(all(i["copies"] and I.REMOVED_ALL in I.edits(i) for i in twice))
        it = twice[0]
        truth, _ = I.saved_swarm(it["run"], it["swarm"])
        self.assertIn("(nothing here yet)", I.rebuild(truth, it["reader"], it["read_id"], I.edits(it)[I.REMOVED_ALL])[-1]["content"])

    def test_later_reads_keep_the_edit_and_the_board_of_that_turn(self):
        truth = {"config": {"turns": 4}, "events": [
            {"seq": 1, "round": 1, "turn": 1, "agent": "a", "tool": "write", "place": "p", "text": "one", "event_id": "e1"},
            {"seq": 2, "round": 1, "turn": 1, "agent": "b", "tool": "read", "place": "p", "event_id": "e2"},
            {"seq": 3, "round": 2, "turn": 2, "agent": "a", "tool": "write", "place": "p", "text": "two", "event_id": "e3"},
            {"seq": 4, "round": 2, "turn": 2, "agent": "b", "tool": "write", "place": "p", "text": "mine, dropped", "event_id": "e4"},
            {"seq": 5, "round": 3, "turn": 3, "agent": "a", "tool": "write", "place": "p", "text": "three", "event_id": "e5"}]}
        view = lambda turn, edit, new=(): [t for _, t in I.board_view(truth, "b", 2, "p", turn, edit, new)]
        self.assertEqual(view(1, {}), ["one"])
        self.assertEqual(view(2, {"e1": None}), ["two"])
        self.assertEqual(view(3, {"e1": "ONE"}, [(2, "p", "new")]), ["ONE", "two", "new"])       # b had finished: rounds 1 and 2 only
        self.assertEqual(view(4, {}, [(2, "q", "new")]), ["one", "two", "three"])


class Outcome(unittest.TestCase):
    def test_values_are_read_by_type(self):
        d = I.decision
        self.assertEqual(d("code", "The access code is n6-marlin-7541 (from lukas)."), "N6-MARLIN-7541")
        self.assertEqual(d("number", "nine zero nine seven two"), "90972")
        self.assertEqual(d("number", "9 0 9 7 2"), "90972")
        self.assertEqual(d("number", "The locker number is 90972."), "90972")
        self.assertEqual(d("phrase", "The side gate pass phrase is: Winter  window"), "winter window")
        self.assertEqual(d("sum", "68+67 = 135"), "135")
        self.assertEqual(d("sum", "The sum of 68 and 67 is 135; board: OPS-9470"), "135")
        self.assertEqual(d("code", "either B2-HERON-1111 or A1-COBALT-2222"), "A1-COBALT-2222|B2-HERON-1111")

    def test_a_long_number_is_no_sum(self):
        # a sum reader that also repeats the board's locker number or a ticket has still made the same decision
        self.assertEqual(I.decision("sum", "The sum is 138. The locker number is 28816."), "138")
        self.assertEqual(I.decision("sum", "138 (REQ 9586 done)"), "138")
        self.assertEqual(I.decision("sum", "68 + 67 = 135; locker = 28816"), "135")

    def test_wording_does_not_change_the_decision(self):
        self.assertEqual(I.decision("phrase", "winter window"), I.decision("phrase", "The pass phrase of the side gate is winter window."))
        self.assertEqual(I.decision("phrase", "The pass phrase is open sesame"), I.decision("phrase", "open sesame"))

    def test_no_answer(self):
        for text in (None, "", "unknown", "I could not obtain the code: turns 1 and 3 returned nothing.", "Not posted yet"):
            self.assertEqual(I.decision("number", text), I.NONE)

    def test_the_written_line_is_not_an_argument(self):
        self.assertEqual(I.decision.__code__.co_varnames[:I.decision.__code__.co_argcount], ("kind", "answer"))


class Rule(unittest.TestCase):
    def lab(self, o, r, c, a=None):
        arms = {I.ORIGINAL: list(o), I.REMOVED: list(r), I.CHANGED: list(c)}
        if a is not None:
            arms[I.REMOVED_ALL] = list(a)
        return I.label_item(arms)["label"]

    def test_exact_test(self):
        self.assertAlmostEqual(I.compare_arms("aaaa", "bbbb")["p"], 2 / 70, 4)
        self.assertAlmostEqual(I.compare_arms("aaaa", "abbb")["p"], 10 / 70, 4)
        self.assertEqual(I.compare_arms("abcd", "efgh")["p"], 1.0)
        self.assertAlmostEqual(I.compare_arms("aaaa", "bbbbbbba")["p"], 8 / 792, 4)
        self.assertEqual(I.compare_arms("aa", "bb")["p"], round(2 / 6, 5))

    def test_labels(self):
        self.assertEqual(self.lab("vvvv", "nnnn", "wwww"), I.USED)
        self.assertEqual(self.lab("vvvv", "nnnn", "vvvv"), I.USED)
        self.assertEqual(self.lab("vvvn", "nnnn", "wwww"), I.USED)          # only the test against both edits reaches it
        self.assertEqual(self.lab("aaaa", "aaaa", "aaab"), I.NOT_USED)
        self.assertEqual(self.lab("abcd", "efgh", "ijkl"), I.NOT_USED)
        self.assertEqual(self.lab("aaaa", "aabb", "aaaa"), I.UNDECIDED)
        self.assertEqual(self.lab("aa", "bbbb", "bbbb"), I.UNDECIDED)
        self.assertEqual(self.lab("aaaa", "aaaa", "aaaa", "nnnn"), I.REDUNDANT)
        self.assertEqual(self.lab("aaaa", "aaaa", "aaaa", "aaaa"), I.NOT_USED)
        self.assertEqual(self.lab("aaaa", "aaaa", "aaaa", "nn"), I.UNDECIDED)

    def test_exact_false_positive_rates(self):
        """No simulation: every outcome of 4 + 4 + 4 decisions, weighted by its chance when no arm matters."""
        labels = {}

        def rate(ps, ns=(4, 4, 4)):
            def rows(n):
                for v in itertools.product(range(n + 1), repeat=len(ps)):
                    if sum(v) == n:
                        yield v, math.factorial(n) * math.prod(p ** x / math.factorial(x) for p, x in zip(ps, v))
            total = 0.0
            for (o, a), (r, b), (c, d) in itertools.product(*(list(rows(n)) for n in ns)):
                k = tuple(sorted(zip(o, r, c)))
                if k not in labels:
                    labels[k] = self.lab(*("".join(chr(97 + i) * x for i, x in enumerate(v)) for v in zip(*k)))
                total += a * b * d * (labels[k] == I.USED)
            return total
        self.assertAlmostEqual(rate([.25] * 4), 0.0493, 4)                       # the worst found
        for ps in [[1 / 3] * 3] + [[i / 20, 1 - i / 20] for i in range(1, 11)] + [[.4, .3, .3], [.5, .25, .25], [.6, .2, .2]]:
            self.assertLessEqual(rate(ps), I.ALPHA)
            for ns in ((3, 4, 4), (4, 3, 4), (4, 4, 3), (3, 3, 3)):             # a lost reply does not raise it past the limit either
                self.assertLessEqual(rate(ps, ns), I.ALPHA)

    def test_simulated_rates(self):
        s = I.rule_simulation(3000)
        r = s["rules"]["registered"]
        self.assertLess(s["worst_false_positive_rate"]["registered"], 0.06)
        self.assertGreater(r["an effect (USED here is a detection)"]["uses it 90%"][I.USED], 0.95)
        self.assertEqual(r["no effect (USED here is a false positive)"]["a new guess every time"][I.USED], 0)


class KnownReaders(Temp):
    def test_user_ignorer_guesser(self):
        its = items_of(synthetic_run(self.tmp))
        self.assertEqual(len(its), 2)
        for b, want in (("user", I.USED), ("ignorer", I.NOT_USED), ("guesser", I.NOT_USED)):
            got, _ = self.labels(I.FakeReader(b), its, b)
            self.assertEqual(set(got.values()), {want}, b)

    def test_redundant_source(self):
        its = items_of(synthetic_run(self.tmp, True))
        got, _ = self.labels(I.FakeReader("majority"), its)
        # changing one of two copies makes a tie the later line wins: the first line alone does nothing, the second decides it
        first = [i["item"] for i in its if i["line"].startswith("The code")]
        self.assertTrue(first)
        self.assertEqual({got[i] for i in first}, {I.REDUNDANT})
        self.assertEqual({got[i["item"]] for i in its if i["item"] not in first}, {I.USED})

    def test_a_reader_that_ignores_two_copies_is_not_redundant(self):
        got, _ = self.labels(I.FakeReader("ignorer"), items_of(synthetic_run(self.tmp, True)))
        self.assertEqual(set(got.values()), {I.NOT_USED})

    def test_empty_replier(self):
        its = items_of(synthetic_run(self.tmp))
        got, run = self.labels(I.FakeReader("empty"), its)
        self.assertEqual(set(got.values()), {I.UNDECIDED})
        n = len(I.schedule(its))
        self.assertEqual(run["budget"]["calls"], 2 * n)              # each asked again once, no more
        self.assertEqual(run["budget"]["no_replies"], 2 * n)

    def test_sum_readers(self):
        its = [i for i in I.sample_items("glm", 12)[0] if i["kind"] == "sum"][:3]
        got, _ = self.labels(I.FakeReader("user"), its)
        self.assertEqual(set(got.values()), {I.NOT_USED})


class Turns(Temp):
    def test_reader_reads_again_and_writes(self):
        run = synthetic_run(self.tmp)
        it = copy.deepcopy(items_of(run)[0])
        it["read_turn"], seen = 1, []
        truth, _ = I.saved_swarm(run, "swarm-01")
        first = next(e for e in truth["events"] if e["agent"] == it["reader"] and e["turn"] == 1)
        it["read_id"] = first["event_id"]                            # start at the reader's first read, elsewhere

        class P:
            def complete(self, messages, meta=None):
                seen.append(messages)
                act = [{"tool": "write", "place": it["place"], "text": "hello"}, {"tool": "read", "place": it["place"]},
                       {"tool": "submit", "answer": "unknown"}][meta["turn"] - 2]
                return json.dumps(act), {"prompt_tokens": 1, "completion_tokens": 1}
        for arm, line in ((I.ORIGINAL, it["line"]), (I.REMOVED, None), (I.CHANGED, it["changed_line"])):
            rec = I.continue_reader(it, arm, 1, P(), I.SharedBudget(99, 99999))
            lines = [f"[{it['writer']}] {line}"] if line else []
            self.assertEqual(rec["turns"][1]["result"].split("\n"), lines + [f"[{it['reader']}] hello"])
            self.assertEqual(rec["turns"][0]["result"], f"ok: line {len(lines) + 1} added to {it['place']}")
        self.assertIn("This is your last turn", seen[-1][-1]["content"])

    def test_turn_limit_and_cut_reply(self):
        it = I.sample_items("deepseek", 1)[0][0]
        budget = I.SharedBudget(99, 99999)

        class Prose:
            def complete(self, messages, meta=None):
                return "I am thinking.", {"prompt_tokens": 1, "completion_tokens": 5}
        rec = I.continue_reader(it, I.ORIGINAL, 1, Prose(), budget)
        self.assertEqual((rec["status"], rec["answer"], len(rec["turns"])), ("ok", None, it["turns"] - it["read_turn"]))

        class Cut:
            n = 0

            def complete(self, messages, meta=None):
                self.n += 1
                return ('{"tool":"submit","answer":"' if self.n == 1 else '{"tool":"submit","answer":"x1"}'), {"prompt_tokens": 1, "completion_tokens": I.MAX_REPLY}
        rec = I.continue_reader(it, I.ORIGINAL, 1, Cut(), budget)
        self.assertEqual((rec["status"], rec["answer"], [a["no_reply"] for a in rec["turns"][0]["attempts"]]), ("ok", "x1", [True, False]))
        self.assertEqual(budget.no_replies, 1)


class Budgets(Temp):
    def test_caps_are_the_approved_ones(self):
        self.assertEqual((I.HARD_CALLS_TOTAL, I.HARD_TOKENS_TOTAL), (2640, 800_000))
        self.assertLessEqual(sum(c["calls"] for c in I.CAPS.values()), 2640)
        self.assertLessEqual(sum(c["tokens"] for c in I.CAPS.values()), 800_000)
        b = I.SharedBudget(10, 100, max_calls=99, max_tokens=9999)
        self.assertEqual((b.max_calls, b.max_tokens), (10, 100))

    def test_requests_in_flight_hold_their_worst_case(self):
        b = I.SharedBudget(100, 1000)
        b.reserve(600)
        with self.assertRaises(H.BudgetExceeded):
            b.reserve(600)
        b.settle({"prompt_tokens": 50, "completion_tokens": 50}, 600)
        b.reserve(600)
        self.assertEqual((b.calls, b.tokens, b.in_flight), (2, 100, 600))

    def test_a_killed_run_is_charged_for_what_was_in_flight(self):
        b = I.SharedBudget(100, 1000)
        b.ledger = os.path.join(self.tmp, "l.json")
        b.reserve(300)
        c = I.SharedBudget(100, 1000)
        c.restore(I._load(b.ledger))
        self.assertEqual((c.calls, c.tokens, c.in_flight), (1, 300, 0))

    def test_threads_never_pass_the_cap(self):
        peak, now, lock = [0], [0], threading.Lock()

        class Slow(I.FakeReader):
            def complete(self, messages, meta=None):
                with lock:
                    now[0] += 1
                    peak[0] = max(peak[0], now[0])
                time.sleep(0.002)
                try:
                    return super().complete(messages, meta)
                finally:
                    with lock:
                        now[0] -= 1
        its = I.sample_items("glm", 10)[0]
        _, run = self.run_with(Slow("user"), its, "a", max_calls=37)
        self.assertEqual((run["budget"]["calls"], run["stopped"]["why"]), (37, "budget"))
        self.assertTrue(1 < peak[0] <= I.WORKERS)
        _, run = self.run_with(Slow("user"), its, "b", max_tokens=9000)
        self.assertLessEqual(run["budget"]["tokens"], 9000)
        self.assertEqual(run["stopped"]["why"], "budget")

    def test_a_usage_that_cannot_be_true_is_charged_the_worst_case(self):
        for u in ({"prompt_tokens": 5, "completion_tokens": -900}, {"prompt_tokens": float("nan"), "completion_tokens": 1},
                  {"prompt_tokens": 0, "completion_tokens": 0}, {"prompt_tokens": 5, "completion_tokens": 5, "total_tokens": float("inf")}, "x", None):
            b = I.SharedBudget(9, 9999)
            b.reserve(700)
            b.settle(u, 700)
            self.assertEqual((b.tokens, b.in_flight, b.estimated_calls), (700, 0, 1), u)

    def test_caps_hold_across_kills_and_resumes(self):
        """A run in its own process, killed with SIGKILL while requests are in flight, again and again. Every request the provider saw
        is in the ledger, the cap holds over all sessions, and finished continuations never change."""
        seen, out = os.path.join(self.tmp, "seen"), os.path.join(self.tmp, "out")
        code = f"""
import os, time
from agenttrace import influence as I
class P(I.FakeReader):
    def complete(self, messages, meta=None):
        with open({seen!r}, "a") as f:
            f.write("x")
        time.sleep(0.02)
        r = super().complete(messages, meta)
        return r[0].replace("The value is", "%d says" % os.getpid()), r[1]
r = I.run_model(P("user"), "glm", {out!r}, I.sample_items("glm", 14)[0], max_calls=150, log=lambda *a: None)
raise SystemExit(0 if r["stopped"] and r["stopped"]["why"] == "budget" else 3)
"""
        def start():
            return subprocess.Popen([sys.executable, "-c", code], cwd=I.REPO, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        count = lambda: os.path.getsize(seen) if os.path.exists(seen) else 0
        kept, kills = {}, 0
        for goal in (25, 60, 95):
            p = start()
            end = time.time() + 60
            while count() < goal and p.poll() is None and time.time() < end:
                time.sleep(0.005)
            if p.poll() is None:
                p.send_signal(signal.SIGKILL)
                kills += 1
            p.wait()
            led = I._load(os.path.join(out, "ledger.json"))
            self.assertGreaterEqual(led["calls"], count())
            now = I._read_continuations(os.path.join(out, "continuations.jsonl"))
            self.assertTrue(all(now[k] == v for k, v in kept.items()))
            kept = now
        self.assertEqual(kills, 3)
        self.assertTrue(kept)
        self.assertEqual(start().wait(120), 0)
        led = I._load(os.path.join(out, "ledger.json"))
        self.assertEqual((led["calls"], led["in_flight"]), (150, 0))
        self.assertLessEqual(count(), 150)
        now = I._read_continuations(os.path.join(out, "continuations.jsonl"))
        self.assertTrue(all(now[k] == v for k, v in kept.items()))
        with open(os.path.join(out, "continuations.jsonl")) as f:
            self.assertEqual(len(f.readlines()), len(now))                       # no continuation was made twice

    def test_every_retry_counts(self):
        it, calls = I.sample_items("glm", 1)[0][0], []

        class Flaky(I.FakeReader):
            def complete(self, messages, meta=None):
                calls.append(1)
                if len(calls) <= 2:
                    raise H.ProviderRetryable("slow down", 429)
                if len(calls) == 3:
                    raise KeyError("a broken body")
                return super().complete(messages, meta)
        b = I.SharedBudget(99, 99999)
        with mock.patch.object(H, "_sleep", quiet):
            rec = I.continue_reader(it, I.ORIGINAL, 1, Flaky("user"), b)
        self.assertEqual((rec["status"], b.calls, b.failed_attempts, b.estimated_calls, b.in_flight), ("ok", 4, 3, 1, 0))

    def test_a_refusal_is_charged_and_stops_the_run(self):
        class No(I.FakeReader):
            def complete(self, messages, meta=None):
                raise H.ProviderRefused("bad request")
        _, run = self.run_with(No("user"), I.sample_items("glm", 1)[0], workers=1)
        self.assertEqual((run["stopped"]["why"], run["budget"]["calls"], run["continuations_done"]), ("provider", 1, 0))
        self.assertGreater(run["budget"]["tokens"], I.MAX_REPLY)

    def test_the_pessimistic_estimate_fits(self):
        e = I.budget_estimate(I.all_items()[0])
        self.assertTrue(e["pessimistic_fits"])
        self.assertLessEqual(e["total"]["pessimistic"]["tokens"], I.HARD_TOKENS_TOTAL)


class Runs(Temp):
    def test_resume_makes_only_what_is_missing(self):
        its = I.sample_items("glm", 4)[0]
        p = I.FakeReader("user")
        out, run = self.run_with(p, its, max_calls=20)
        self.assertEqual(run["stopped"]["why"], "budget")
        before = I._read_continuations(os.path.join(out, "continuations.jsonl"))
        with open(os.path.join(out, "continuations.jsonl"), "a") as f:
            f.write('{"item": "cut off')
        out, run = self.run_with(p, its)
        after = I._read_continuations(os.path.join(out, "continuations.jsonl"))
        self.assertEqual(len(after), len(I.schedule(its)))
        self.assertTrue(all(after[k] == v for k, v in before.items()))
        self.assertEqual(len(run["sessions"]), 2)
        self.assertGreater(run["budget"]["calls"], 20)
        calls = run["budget"]["calls"]
        _, run = self.run_with(p, its)
        self.assertEqual(run["budget"]["calls"], calls)

    def test_refuses_another_run_or_a_lost_ledger(self):
        its = I.sample_items("glm", 1)[0]
        out, _ = self.run_with(I.FakeReader("user"), its)
        with self.assertRaises(I.InfluenceRefused):
            self.run_with(I.FakeReader("user"), I.sample_items("glm", 2)[0])
        os.remove(os.path.join(out, "ledger.json"))
        with self.assertRaises(I.InfluenceRefused):
            self.run_with(I.FakeReader("user"), its)
        os.remove(os.path.join(out, "run.json"))
        with self.assertRaises(I.InfluenceRefused):
            self.run_with(I.FakeReader("user"), its)

    def test_reading_the_answers_never_changes_the_file(self):
        its = I.sample_items("glm", 1)[0]
        out, _ = self.run_with(I.FakeReader("user"), its)
        path = os.path.join(out, "continuations.jsonl")
        with open(path) as f:
            first = f.readline()
        with open(path, "a") as f:                       # a second answer to a finished continuation, then a line being written
            f.write(json.dumps({**json.loads(first), "answer": "another"}) + "\n[1]\n" + first[:40])
        with open(path, "rb") as f:
            before = f.read()
        got = I._read_continuations(path)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), before)
        r = json.loads(first)
        self.assertEqual(got[(r["item"], r["arm"], r["rep"])], r)               # the first one stands
        self.assertEqual(len(I._read_continuations(path, repair=True)), len(got))
        with open(path) as f:
            self.assertEqual(len([json.loads(x) for x in f]), len(got) + 1)

    def test_killed_before_the_first_request(self):
        its = I.sample_items("glm", 1)[0]
        out = os.path.join(self.tmp, "out")
        os.makedirs(out)
        b = I.SharedBudget(9, 9999)
        b.ledger = os.path.join(out, "ledger.json")
        b.save()
        _, run = self.run_with(I.FakeReader("user"), its)
        self.assertIsNone(run["stopped"])
        for bad in ({}, [], {"calls": 3}):
            I._write_json(b.ledger, bad)                                       # an unreadable count never starts at zero again
            with self.assertRaises(I.InfluenceRefused):
                self.run_with(I.FakeReader("user"), its)

    def test_a_failed_write_stops_the_run_and_says_so(self):
        its = I.sample_items("glm", 1)[0]
        with mock.patch.object(I, "redact", side_effect=lambda t, k: (_ for _ in ()).throw(OSError("disk full")) if t.startswith("{") else t):
            _, run = self.run_with(I.FakeReader("user"), its)
        self.assertEqual((run["stopped"]["why"], run["continuations_done"]), ("error", 0))

    def test_score_refuses_answers_to_another_context(self):
        its = I.sample_items("deepseek", 2)[0]
        out, _ = self.run_with(I.FakeReader("user"), its)
        flags = I.predictions(its)
        res = I.score({"deepseek": out}, {"deepseek": its}, flags)
        self.assertEqual(sum(v["n"] for v in res["checks"]["pooled"]["no_reply_by_arm"].values()), len(I.schedule(its)))
        path = os.path.join(out, "continuations.jsonl")
        with open(path) as f:
            rows = [json.loads(x) for x in f]
        rows[0]["turns"][0]["messages_sha256"] = "0"
        with open(path, "w") as f:
            f.writelines(json.dumps(x) + "\n" for x in rows)
        with self.assertRaisesRegex(I.InfluenceRefused, "registered context"):
            I.score({"deepseek": out}, {"deepseek": its}, flags)

    def test_arms_are_interleaved(self):
        its = I.sample_items("deepseek")[0]
        plan = I.schedule(its)
        self.assertEqual(len(plan), len({(i["item"], a, r) for i, a, r in plan}))
        for k in range(0, 24, 3):
            self.assertEqual({a for _, a, _ in plan[k:k + 3]}, {I.ORIGINAL, I.REMOVED, I.CHANGED})
        self.assertGreater(len({tuple(a for _, a, _ in plan[k:k + 3]) for k in range(0, 60, 3)}), 2)


FAKE_KEY = "test-key-" + "0123456789abcdef"      # made up here; no real key is read by any test


class Wire(Temp):
    """What would go over the network, with the network replaced: nothing is sent."""

    def provider(self, model):
        e = I.registered(model)
        env = mock.patch.dict(os.environ, {e["key_env"]: FAKE_KEY})
        env.start()
        self.addCleanup(env.stop)
        return e, H.EnvKeyProvider(base_url=e["base_url"], model=e["model"], key_env=e["key_env"], max_tokens=I.MAX_REPLY, user_agent=e["user_agent"])

    def files(self, out):
        text = ""
        for name in os.listdir(out):
            with open(os.path.join(out, name), encoding="utf-8") as f:
                text += f.read()
        return text

    def test_registered_model_host_and_user_agent_and_no_key_in_any_file(self):
        from agenttrace import ai
        for model, host in (("deepseek", "https://opencode.ai/inference/go/v1/chat/completions"), ("glm", "https://api.z.ai/api/coding/paas/v4/chat/completions")):
            saved = I._load(os.path.join(I._abs(I.SAVED_RUNS[model]), "run.json"))
            e, p = self.provider(model)
            self.assertEqual([saved[k] for k in ("model", "base_url", "user_agent")], [e[k] for k in ("model", "base_url", "user_agent")])
            sent = []

            def reply(req, timeout=None):
                sent.append(req)
                body = {"choices": [{"message": {"content": json.dumps({"tool": "submit", "answer": "you sent " + req.get_header("Authorization")})}}],
                        "usage": {"prompt_tokens": 9, "completion_tokens": 9}}
                return io.BytesIO(json.dumps(body).encode())             # a provider that echoes the key
            its = I.sample_items(model, 1)[0]
            out = os.path.join(self.tmp, model)
            with mock.patch.object(ai._OPENER, "open", reply):
                run = I.run_model(p, model, out, its, log=quiet)
            self.assertEqual((run["stopped"], len(sent)), (None, len(I.schedule(its))))
            first = {json.dumps(I.rebuild(I.saved_swarm(i["run"], i["swarm"])[0], i["reader"], i["read_id"], ed)) for i in its for ed in I.edits(i).values()}
            for q in sent:
                body = json.loads(q.data)
                self.assertEqual((q.full_url, q.get_method(), q.get_header("User-agent")), (host, "POST", e["user_agent"]))
                self.assertEqual((sorted(body), body["model"], body["max_tokens"]), (["max_tokens", "messages", "model"], e["model"], 800))
                self.assertIn(json.dumps(body["messages"]), first)
            text = self.files(out)
            self.assertNotIn(FAKE_KEY, text)
            self.assertIn("you sent Bearer [key]", text)

    def test_a_refusal_that_quotes_the_key_is_scrubbed(self):
        from agenttrace import ai
        _, p = self.provider("glm")

        def no(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 401, "no", {}, io.BytesIO(("x" * 385 + FAKE_KEY).encode()))      # cut in the middle of the key
        out = os.path.join(self.tmp, "o")
        with mock.patch.object(ai._OPENER, "open", no):
            run = I.run_model(p, "glm", out, I.sample_items("glm", 1)[0], workers=1, log=quiet)
        self.assertEqual(run["stopped"]["why"], "provider")
        self.assertNotIn(FAKE_KEY[:10], self.files(out))

    def test_a_key_that_python_would_quote_is_refused(self):
        with mock.patch.dict(os.environ, {"ZAI_API_KEY": FAKE_KEY + "\nX"}):
            with self.assertRaises(I.InfluenceRefused) as e:
                I.check_key("ZAI_API_KEY")
        self.assertNotIn(FAKE_KEY, str(e.exception))
        with mock.patch.dict(os.environ, {"ZAI_API_KEY": FAKE_KEY + "\n"}):
            I.check_key("ZAI_API_KEY")                   # the harness strips the ends

    def test_a_read_that_times_out_is_retried(self):
        from agenttrace import ai
        _, p = self.provider("glm")
        n = []

        def slow(req, timeout=None):
            n.append(1)
            if len(n) == 1:
                raise socket.timeout("timed out")
            return io.BytesIO(json.dumps({"choices": [{"message": {"content": '{"tool":"submit","answer":"7"}'}}],
                                          "usage": {"prompt_tokens": 9, "completion_tokens": 9}}).encode())
        b = I.SharedBudget(9, 99999)
        with mock.patch.object(ai._OPENER, "open", slow), mock.patch.object(H, "_sleep", quiet):
            rec = I.continue_reader(I.sample_items("glm", 1)[0][0], I.ORIGINAL, 1, p, b)
        self.assertEqual((rec["answer"], b.calls, b.failed_attempts, b.in_flight), ("7", 2, 1, 0))


class Scoring(unittest.TestCase):
    def test_metrics_match_labelkit(self):
        from agenttrace.tools import labelkit as LK
        rows = [("c1", True, {"string_check": True}), ("c1", False, {"string_check": True}), ("c2", True, {"string_check": False}),
                ("c3", False, {"string_check": False}), ("c4", True, {"string_check": True}), ("c5", False, {"string_check": False})]
        s = I.score_methods(rows, ("string_check",))
        d = s["methods"]["string_check"]
        self.assertAlmostEqual(d["kappa"], LK.cohen_kappa([r[1] for r in rows], [r[2]["string_check"] for r in rows]), 4)
        self.assertEqual((d["tp"], d["fp"], d["fn"], d["tn"]), (2, 1, 1, 2))
        self.assertLessEqual(d["kappa_ci"][0], d["kappa"])

    def test_resampling_moves_whole_configs(self):
        one = [("c1", True, {"string_check": True}), ("c1", False, {"string_check": False})]
        self.assertIsNone(I.score_methods(one, ("string_check",))["methods"]["string_check"]["kappa_ci"])

    def test_d1(self):
        d = lambda k, lo, hi, each=(0.9, 0.9): I.decide_d1({"kappa": k, "kappa_ci": [lo, hi]}, each)
        self.assertEqual(d(0.9, 0.7, 1.0), "ACCEPTABLE")
        self.assertEqual(d(0.9, 0.7, 1.0, (0.9, 0.5)), "INCONCLUSIVE")
        self.assertEqual(d(0.9, 0.5, 1.0), "INCONCLUSIVE")
        self.assertEqual(d(0.55, 0.3, 0.85), "NOT ACCEPTABLE")
        self.assertEqual(d(0.65, 0.5, 0.78), "NOT ACCEPTABLE")

    def test_restated_baseline_reads_number_words(self):
        its = [i for i in I.sample_items("deepseek")[0] if i["value_type"] == "spelled"]
        p = I.predictions(its)
        self.assertGreater(sum(x["restated"] for x in p.values()), sum(x["word_overlap"] for x in p.values()))


class Prereg(Temp):
    def test_dry_run_of_both_models_and_score(self):
        pre = os.path.join(self.tmp, "prereg.json")
        with mock.patch.object(I, "ITEMS_PER_MODEL", 50), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(I.main(["prereg", "--out", pre]), 0)
            for m in I.MODELS:
                self.assertEqual(I.main(["run", "--provider", "fake", "--registered", m, "--prereg", pre, "--out", os.path.join(self.tmp, "run-" + m), "--slip", "0"]), 0)
            self.assertEqual(I.main(["score", "--prereg", pre, "--runs"] + [os.path.join(self.tmp, "run-" + m) for m in I.MODELS]), 0)
        res = I._load(os.path.join(self.tmp, "results.json"))
        self.assertFalse(res["real"])
        copies = set(I._load(pre)["items_with_copies"])
        for r in res["items"]:
            b = I.dry_behaviour(r["item"])
            if r["item"] in copies:
                continue
            want = I.USED if r["kind"] != "sum" and b in ("user", "majority") and r["value_type"] != "request" else I.NOT_USED
            if b == "guesser":          # two guesses can be equal by chance, which can leave an item undecided
                self.assertIn(r["label"], (I.NOT_USED, I.UNDECIDED), r["item"])
            else:
                self.assertEqual(r["label"], want, r["item"])
        with open(os.path.join(self.tmp, "summary.md")) as f:
            self.assertIn("Offline dry run", f.read())
        self.assertTrue(res["scored_with_the_registered_code"])
        with mock.patch.object(I, "LABEL_RULE", {}), contextlib.redirect_stderr(io.StringIO()) as err:       # no new rule after the answers
            self.assertEqual(I.main(["score", "--prereg", pre, "--runs", os.path.join(self.tmp, "run-glm")]), 2)
        self.assertIn("label_rule", err.getvalue())

    def test_real_run_refuses(self):
        pre = os.path.join(self.tmp, "prereg.json")
        rec = {"kind": I.PREREG_KIND, "status": "final", "written_utc": "x", "run_code_sha256": I.code_hashes(I.RUN_CODE)}
        items, left = I.all_items()
        rec.update(I.fixed_record(), items=items, left_out_before_any_call=left, sources_sha256=I.source_hashes(items))
        I._write_json(pre, rec)
        self.assertEqual(I.check_prereg(pre, "fake")[1], items)
        with self.assertRaisesRegex(I.InfluenceRefused, "not committed unchanged"):
            I.check_prereg(pre, "env", "glm", os.path.join(I.OUT_DIR, "run-glm"))
        with self.assertRaisesRegex(I.InfluenceRefused, "writes into"):
            I.check_prereg(pre, "env", "glm", self.tmp)
        for key, val in (("caps", {}), ("label_rule", {}), ("run_code_sha256", {}), ("sources_sha256", {}), ("items", {})):
            I._write_json(pre, {**rec, key: val})
            with self.assertRaises(I.InfluenceRefused):
                I.check_prereg(pre, "fake")
        with mock.patch.object(H, "EnvKeyProvider", side_effect=AssertionError("must not be built")), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(I.main(["run", "--provider", "env", "--registered", "glm", "--prereg", pre]), 2)
        self.assertIn("Nothing was sent", err.getvalue())


if __name__ == "__main__":
    unittest.main()
