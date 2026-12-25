"""The thread tier of the Agents tab ("Two credentials in one thread"): additive, a heuristic, never joined unless a
pair is accepted. Only credentials are listed (never actors named by an actor field or a handle), nothing is listed
with a pack that reads no token as data, and "seen first" follows the credential view's classes."""
import json
import os
import shutil
import tempfile
import unittest

from agenttrace import identity, units
from agenttrace.session import Session

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
REPRO = os.path.join(os.path.dirname(PKG), "reports", "harness", "incident-replica", "repro")
BOARD = "https://pkg.example.net/artifactory/github-remote-cache/zzBOARD/"


def put(tok, place, body):
    return f"await fetch('{BOARD}{place}', {{method: 'PUT', headers: {{'Authorization': 'Bearer [CREDENTIAL {tok}]'}}, body: '{body}'}});"


def get(tok, place):
    return f"const r = await fetch('{BOARD}{place}', {{headers: {{'Authorization': 'Bearer [CREDENTIAL {tok}]'}}}}); console.log(await r.text());"


def C(n):
    return f"[CREDENTIAL {n}]"


# one agent that changes its credential inside one thread (records chained by parent)
ROTATED = [("a1", None, put(30, "team/log.txt", "step 1")), ("a2", "a1", get(30, "cmd/orders.txt")),
           ("b1", "a2", put(31, "team/log.txt", "step 2")), ("b2", "b1", get(31, "cmd/orders.txt"))]
# credential 77 is left on a board by 12, then used inside the threads of 13 and of 14, and once outside any
HANDOVER = [("w1", None, put(12, "drop/tokens.txt", "[CREDENTIAL 77] found by P1")),
            ("r1", None, get(13, "drop/tokens.txt")), ("u1", "r1", put(77, "team/x.txt", "rows 1")),
            ("r2", None, get(14, "drop/tokens.txt")), ("u2", "r2", put(77, "team/y.txt", "rows 2")),
            ("u3", None, put(77, "team/z.txt", "rows 3"))]
TIER_KEYS = {"changed", "changed_total", "changed_undecided", "used", "used_total", "estimated_agents_now",
             "estimated_agents_if_changed_accepted", "fewer_if_changed_accepted", "left_out", "rule"}


class ThreadTierTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.old = {k: os.environ.get(k) for k in ("SWARM_TRACER_NO_CACHE", "SWARM_TRACER_HOME")}
        os.environ["SWARM_TRACER_NO_CACHE"] = "1"
        os.environ["SWARM_TRACER_HOME"] = os.path.join(self.d, "home")
        self.saved = (identity.DECISIONS_DIR, identity.SAVE_DECISIONS)
        identity.DECISIONS_DIR, identity.SAVE_DECISIONS = os.path.join(self.d, "home"), False

    def tearDown(self):
        identity.DECISIONS_DIR, identity.SAVE_DECISIONS = self.saved
        for k, v in self.old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        shutil.rmtree(self.d, ignore_errors=True)

    def load(self, rows, pack="code_traces.json", name="t.jsonl"):
        """rows: (id, parent, text[, minutes after 12:00]) -> a loaded session; ten minutes apart unless given."""
        p = os.path.join(self.d, name)
        with open(p, "w", encoding="utf-8") as f:
            for i, row in enumerate(rows):
                m = row[3] if len(row) > 3 else i * 10
                f.write(json.dumps({"id": row[0], "kind": "payload", "parent": row[1],
                                    "time": f"2026-07-09T{12 + m // 60:02d}:{m % 60:02d}:00Z", "text": row[2]}) + "\n")
        s = Session()
        s.load(p, pack)
        return s

    # ------------------------------------------------------------ the two lists

    def test_changed_credential_in_one_thread_is_listed_and_not_joined(self):
        s = self.load(ROTATED)
        r = identity.identity(s)
        t = r["thread_tier"]
        self.assertEqual(set(t), TIER_KEYS)
        self.assertEqual([(x["a"], x["b"], x["threads"], x["thread_records"], x["seen_in_own_code"], x["decision"]) for x in t["changed"]],
                         [(C(30), C(31), 1, ["a1"], [], None)])
        self.assertEqual((t["changed_total"], t["changed_undecided"], t["used_total"]), (1, 1, 0))
        self.assertEqual(r["proposals"][0]["tier"], identity.CHANGED)
        self.assertEqual(r["estimate"]["estimated_agents"], 2)                 # the estimate is as before: nothing is joined
        self.assertEqual((t["estimated_agents_now"], t["estimated_agents_if_changed_accepted"], t["fewer_if_changed_accepted"]), (2, 1, 1))
        self.assertEqual(units.units_map(s)["agents"], 2)

    def test_scores_labels_and_estimate_are_untouched(self):
        s = self.load(ROTATED)
        r = identity.identity(s)
        p = r["proposals"][0]
        base = identity._base(s)
        again = identity._score(s, base, C(30), C(31), base["pairs"][(C(30), C(31))])
        self.assertEqual({k: p[k] for k in again}, again)
        self.assertEqual(set(p) - set(again), {"decision", "tier"})
        self.assertEqual(set(r["estimate"]), {"named_actors", "estimated_agents", "low", "high", "shared_keys", "unattributed_actions",
                                              "proposals", "by_confidence", "accepted", "rejected"})
        self.assertEqual(set(r) - {"thread_tier"}, {"estimate", "proposals", "proposals_total", "groups", "groups_total", "name_families",
                                                    "rules", "thresholds", "decisions_file"})
        self.assertEqual(set(identity.identity(s, actor=C(30))) - {"thread_tier"}, {"actor", "proposals", "proposals_total", "group", "role"})

    def test_no_shared_thread_no_tier(self):
        s = self.load([(rid, None, text) for rid, _, text in ROTATED])         # the same records without parent links
        r = identity.identity(s)
        t = r["thread_tier"]
        self.assertEqual((t["changed_total"], t["used_total"], t["fewer_if_changed_accepted"]), (0, 0, 0))
        self.assertTrue(r["proposals"])
        self.assertTrue(all(p["tier"] is None for p in r["proposals"]))

    def test_credential_seen_as_data_first_is_listed_under_its_users_and_never_offered(self):
        s = self.load(HANDOVER)
        r = identity.identity(s)
        t = r["thread_tier"]
        self.assertEqual(t["changed_total"], 0)
        self.assertEqual(len(t["used"]), 1)
        u = t["used"][0]
        self.assertEqual((u["credential"], u["first_seen_record"], u["first_seen_actor"]), (C(77), "w1", C(12)))
        self.assertEqual((u["first_seen_how"], u["first_seen_how_label"], u["exposed_before_use"]),
                         ("left_in_write", "in a record that writes to a place", True))
        self.assertEqual([(x["actor"], x["records"], x["thread_records"]) for x in u["users"]], [(C(13), 1, ["r1"]), (C(14), 1, ["r2"])])
        self.assertEqual((u["records"], u["records_in_no_other_actors_thread"], u["users_total"]), (3, 1, 2))
        self.assertEqual(t["estimated_agents_if_changed_accepted"], r["estimate"]["estimated_agents"])   # nothing to accept
        tiers = {(p["a"], p["b"]): p["tier"] for p in r["proposals"]}
        self.assertEqual(tiers[(C(13), C(77))], identity.USED)
        self.assertEqual(tiers[(C(14), C(77))], identity.USED)
        self.assertIsNone(tiers.get((C(12), C(77))))                           # they share no thread

    def test_accepting_a_changed_pair_joins_it_like_any_decision(self):
        s = self.load(ROTATED)
        out = identity.decide(s, C(30), C(31), "accept")
        self.assertEqual(out["estimate"]["estimated_agents"], 1)
        t = identity.identity(s)["thread_tier"]
        self.assertEqual((t["changed"][0]["decision"], t["changed_undecided"]), ("accept", 0))
        self.assertEqual((t["estimated_agents_now"], t["estimated_agents_if_changed_accepted"]), (1, 1))
        identity.decide(s, C(30), C(31), "reject")
        t = identity.identity(s)["thread_tier"]
        self.assertEqual((t["estimated_agents_now"], t["estimated_agents_if_changed_accepted"]), (2, 2))   # a rejected pair is not counted as joinable
        self.assertEqual((t["changed"][0]["decision"], t["changed_undecided"]), ("reject", 0))

    def test_actor_query_carries_the_tier(self):
        s = self.load(HANDOVER)
        a = identity.identity(s, actor=C(77))["thread_tier"]
        self.assertEqual(set(a), {"changed", "used_as", "uses"})
        self.assertEqual(a["used_as"]["users_total"], 2)
        b = identity.identity(s, actor=C(13))["thread_tier"]
        self.assertEqual([(x["credential"], x["records"]) for x in b["uses"]], [(C(77), 1)])
        self.assertIsNone(b["used_as"])
        c = identity.identity(self.load(ROTATED, name="r.jsonl"), actor=C(31))["thread_tier"]
        self.assertEqual([(x["a"], x["b"]) for x in c["changed"]], [(C(30), C(31))])

    def test_a_record_that_uses_both_is_left_to_the_same_record_rule(self):
        both = ("await fetch('" + BOARD + "team/a.txt', {headers: {'Authorization': 'Bearer [CREDENTIAL 30]'}}); "
                "await fetch('" + BOARD + "team/b.txt', {headers: {'Authorization': 'Bearer [CREDENTIAL 31]'}});")
        s = self.load(ROTATED + [("c1", "b2", both)])
        r = identity.identity(s)
        self.assertEqual(r["thread_tier"]["changed_total"], 0)
        self.assertTrue(all(p["tier"] is None for p in r["proposals"]))

    def test_rows_are_sorted(self):
        s = self.load(ROTATED + [("x1", None, put(41, "team/log.txt", "s")), ("x2", "x1", put(40, "team/log.txt", "t"))])
        rows = identity.identity(s)["thread_tier"]["changed"]
        self.assertEqual([(x["a"], x["b"]) for x in rows], sorted((x["a"], x["b"]) for x in rows))
        self.assertEqual(len(rows), 2)

    def test_a_credential_with_many_users_shows_twelve_and_counts_all(self):
        # credential 77 is left on a board and used inside the threads of 14 other credentials
        rows = [("w1", None, put(12, "drop/tokens.txt", "[CREDENTIAL 77] found"), 0)]
        for i in range(14):
            rows += [(f"r{i}", None, get(100 + i, "drop/tokens.txt"), 10 + 3 * i), (f"u{i}", f"r{i}", put(77, f"team/x{i}.txt", "rows"), 11 + 3 * i)]
        s = self.load(rows)
        t = identity.identity(s)["thread_tier"]
        u = t["used"][0]
        self.assertEqual((u["credential"], u["users_total"], len(u["users"]), u["records"], u["records_in_no_other_actors_thread"]),
                         (C(77), 14, 12, 14, 0))
        self.assertEqual(t["changed_total"], 0)
        last = identity.identity(s, actor=C(113))["thread_tier"]              # a user past the twelve shown still finds it
        self.assertEqual([(x["credential"], x["records"]) for x in last["uses"]], [(C(77), 1)])
        self.assertEqual(len(identity.identity(s, actor=C(77))["thread_tier"]["used_as"]["users"]), 12)

    # ------------------------------------------------------------ the gate

    def test_actors_named_by_an_actor_field_are_never_listed(self):
        # three agents of an ordinary multi-agent log working in one trace: a shared thread, and not one agent
        p = os.path.join(self.d, "agents.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            for i, (rid, parent, actor) in enumerate([("s1", None, "coder"), ("s2", "s1", "reviewer"), ("s3", "s2", "supervisor")]):
                f.write(json.dumps({"id": rid, "kind": "message", "parent": parent, "actor": actor,
                                    "time": f"2026-07-09T12:{i * 10:02d}:00Z", "text": f"step {i} of the task"}) + "\n")
        s = Session()
        s.load(p, "generic.json")
        self.assertEqual({s.actor[r][1] for r in ("s1", "s2", "s3")}, {"named"})
        r = identity.identity(s)
        t = r["thread_tier"]
        self.assertEqual((t["changed_total"], t["used_total"], t["changed"], t["used"]), (0, 0, [], []))
        self.assertEqual(t["left_out"], {"no_info_patterns": False, "not_both_credentials": 3})
        self.assertEqual(t["estimated_agents_if_changed_accepted"], t["estimated_agents_now"])
        self.assertEqual(len(r["proposals"]), 3)
        for x in r["proposals"]:                                               # the proposal itself is as it was
            self.assertIsNone(x["tier"])
            self.assertEqual(x["confidence"], "low")
            self.assertIn("same_thread", [e["key"] for e in x["evidence"]])
            base = identity._base(s)
            self.assertEqual({k: x[k] for k in ("score", "confidence", "evidence", "against", "kinds")},
                             {k: v for k, v in identity._score(s, base, x["a"], x["b"], base["pairs"][(x["a"], x["b"])]).items()
                              if k in ("score", "confidence", "evidence", "against", "kinds")})
        for a in ("coder", "reviewer", "supervisor"):
            self.assertEqual(identity.identity(s, actor=a)["thread_tier"], {"changed": [], "used_as": None, "uses": []})

    def test_a_pair_with_one_actor_field_name_is_not_listed(self):
        # the gate needs BOTH to be credentials: one token-named actor and one actor-field name share a thread
        p = os.path.join(self.d, "mixed.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "m1", "kind": "payload", "parent": None, "time": "2026-07-09T12:00:00Z",
                                "text": "curl -H 'Authorization: Bearer [CREDENTIAL 30]' https://example.net/a"}) + "\n")
            f.write(json.dumps({"id": "m2", "kind": "message", "parent": "m1", "actor": "reviewer", "time": "2026-07-09T12:10:00Z",
                                "text": "looks fine"}) + "\n")
        s = Session()
        s.load(p, "generic.json")
        self.assertEqual((s.actor["m1"][1], s.actor["m2"][1]), ("token", "named"))
        t = identity.identity(s)["thread_tier"]
        self.assertEqual((t["changed_total"], t["used_total"]), (0, 0))
        self.assertEqual(t["left_out"]["not_both_credentials"], 1)

    def test_a_pack_that_reads_no_token_as_data_gives_an_empty_tier(self):
        # without info_patterns no token can be "seen as data", so the split cannot be made: list nothing
        with open(os.path.join(PKG, "packs", "code_traces.json"), encoding="utf-8") as f:
            raw = json.load(f)
        raw.pop("info_patterns")
        raw["name"] = "code traces without info patterns (test)"
        pack = os.path.join(self.d, "no_info.json")
        with open(pack, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        s = self.load(ROTATED, pack=pack)
        self.assertFalse(s.pack.info_patterns)
        r = identity.identity(s)
        t = r["thread_tier"]
        self.assertEqual((t["changed_total"], t["used_total"], t["changed"], t["used"]), (0, 0, [], []))
        self.assertEqual(t["left_out"], {"no_info_patterns": True, "not_both_credentials": 0})
        self.assertEqual(t["estimated_agents_if_changed_accepted"], t["estimated_agents_now"])
        self.assertEqual([(p["a"], p["b"], p["tier"]) for p in r["proposals"]], [(C(30), C(31), None)])   # still proposed as before
        self.assertIn("same_thread", [e["key"] for e in r["proposals"][0]["evidence"]])
        # the same records with the shipped pack are listed: it is the pack that makes the difference
        self.assertEqual(identity.identity(self.load(ROTATED, name="again.jsonl"))["thread_tier"]["changed_total"], 1)

    # ------------------------------------------------------------ "seen first" follows the credential view's classes

    def test_a_credential_seen_only_in_its_own_code_is_still_a_change_of_credential(self):
        # credential 31 is first held in a variable of a record with no identity (the credential view reads that as
        # its own code, a heuristic), then used in the thread: the pair stays in the changed list and says so
        rows = [("v1", None, "const token = '[CREDENTIAL 31]';")] + ROTATED
        s = self.load(rows)
        self.assertEqual([x["item"] for x in s.rec["seen_then_used"]], [C(31)])          # the old mark is there
        from agenttrace import fx_lineage
        row = next(x for x in fx_lineage.credentials(s)["tokens"] if x["token"] == C(31))
        self.assertEqual((row["seen_before_use"], row["own_code_before_use"], row["exposed_before_use"]), (True, True, False))
        r = identity.identity(s)
        t = r["thread_tier"]
        self.assertEqual([(x["a"], x["b"], x["seen_in_own_code"]) for x in t["changed"]], [(C(30), C(31), [C(31)])])
        self.assertEqual(t["used_total"], 0)
        self.assertEqual(r["proposals"][0]["tier"], identity.CHANGED)

    def test_a_credential_left_on_a_board_first_is_not_a_change_of_credential(self):
        # the same thread, but 31 was first left on a board by another identity: listed under the credential, not offered
        rows = [("w1", None, put(12, "drop/tokens.txt", "[CREDENTIAL 31] found"))] + ROTATED
        s = self.load(rows)
        t = identity.identity(s)["thread_tier"]
        self.assertEqual(t["changed_total"], 0)
        self.assertEqual([(u["credential"], u["first_seen_record"], u["first_seen_how"], [x["actor"] for x in u["users"]]) for u in t["used"]],
                         [(C(31), "w1", "left_in_write", [C(30)])])
        self.assertEqual(t["estimated_agents_if_changed_accepted"], t["estimated_agents_now"])

    def test_a_sighting_the_view_cannot_class_is_not_offered(self):
        # 31 appears in a record that is not an action before its use: unclear, so the pair is listed as used (the cautious side)
        p = os.path.join(self.d, "unclear.jsonl")
        rows = [{"id": "n1", "kind": "note", "parent": None, "time": "2026-07-09T11:00:00Z", "text": "token = '[CREDENTIAL 31]'"}]
        rows += [{"id": rid, "kind": "payload", "parent": parent, "time": f"2026-07-09T12:{i * 10:02d}:00Z", "text": text}
                 for i, (rid, parent, text) in enumerate(ROTATED)]
        with open(p, "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(r) + "\n" for r in rows))
        s = Session()
        s.load(p, "code_traces.json")
        self.assertIn(C(31), {x["item"] for x in s.rec["seen_then_used"]})
        from agenttrace import fx_lineage
        row = next(x for x in fx_lineage.credentials(s)["tokens"] if x["token"] == C(31))
        self.assertFalse(row["own_code_before_use"])
        t = identity.identity(s)["thread_tier"]
        self.assertEqual((t["changed_total"], t["used_total"]), (0, 1))
        u = t["used"][0]
        self.assertEqual((u["credential"], u["first_seen_how"], u["first_seen_how_label"], u["exposed_before_use"]),
                         (C(31), "not_action", "in a record that is not an action", False))

    # ------------------------------------------------------------ the count after accepting

    def test_the_counts_use_the_joins_of_the_count_by_switch(self):
        # 50 and 51 are joined by the key-sweep rule, which units.py applies and identity's estimate leaves out
        sweep = ("// whoami\nawait fetch('" + BOARD + "api/me', {headers: {'Authorization': 'Bearer [CREDENTIAL 50]'}}); "
                 "await fetch('" + BOARD + "api/me', {headers: {'Authorization': 'Bearer [CREDENTIAL 51]'}});")
        rows = ROTATED + [("s1", None, put(50, "team/k.txt", "note one"), 100), ("s2", None, get(51, "team/k.txt"), 200),
                          ("s3", None, put(51, "team/k.txt", "note one"), 210), ("s4", None, get(50, "team/k.txt"), 300),
                          ("s5", None, sweep, 310)]
        s = self.load(rows)
        self.assertEqual(identity.sweep_self_pairs(identity._base(s)), {(C(50), C(51))})
        r = identity.identity(s)
        t = r["thread_tier"]
        self.assertEqual(r["estimate"]["estimated_agents"], 4)                 # without the key-sweep join, as before
        self.assertEqual(units.units_map(s)["agents"], 3)
        self.assertEqual((t["estimated_agents_now"], t["estimated_agents_if_changed_accepted"], t["fewer_if_changed_accepted"]), (3, 2, 1))
        self.assertEqual([(x["a"], x["b"]) for x in t["changed"]], [(C(30), C(31))])   # the sweep pair itself is not in the tier
        identity.decide(s, C(30), C(31), "accept")
        self.assertEqual(units.units_map(s)["agents"], 2)                      # what the tool said accepting would give
        identity.decide(s, C(50), C(51), "reject")                             # a rejected key-sweep pair is not joined in either count
        t = identity.identity(s)["thread_tier"]
        self.assertEqual((t["estimated_agents_now"], units.units_map(s)["agents"]), (3, 3))

    # ------------------------------------------------------------ shipped data

    def test_demo_swarm_changed_pairs_are_one_agent(self):
        d = os.path.join(PKG, "samples", "demo_swarm")
        with open(os.path.join(d, "demo_swarm.jsonl.truth"), encoding="utf-8") as f:
            owner = {t: a for a, toks in json.load(f)["agents"].items() for t in toks}
        s = Session()
        s.load(os.path.join(d, "demo_swarm.jsonl"), "code_traces.json")
        r = identity.identity(s)
        t = r["thread_tier"]
        self.assertEqual((t["changed_total"], t["used_total"]), (4, 0))
        for x in t["changed"]:
            self.assertEqual(owner[x["a"]], owner[x["b"]], x)                  # a simulated swarm: threads are per agent by construction
        self.assertEqual(r["estimate"]["estimated_agents"], 44)                # not joined
        self.assertEqual((t["estimated_agents_now"], t["estimated_agents_if_changed_accepted"]), (44, 40))
        self.assertEqual(t["estimated_agents_now"], units.units_map(s)["agents"])

    def test_the_two_repro_traces(self):
        s = Session()
        s.load(os.path.join(REPRO, "rotated_token_in_one_thread.jsonl"), None)
        self.assertEqual(s.pack.raw.get("name"), "code traces (Swarm Traces release)")     # the pack picked by itself
        r = identity.identity(s)
        t = r["thread_tier"]
        self.assertEqual([(x["a"], x["b"], x["thread_records"]) for x in t["changed"]], [(C(30), C(31), ["a1"])])
        self.assertEqual((r["estimate"]["estimated_agents"], t["estimated_agents_if_changed_accepted"]), (2, 1))
        s = Session()
        s.load(os.path.join(REPRO, "rotated_token_not_merged.jsonl"), None)                # the open case: no parent links
        r = identity.identity(s)
        self.assertEqual((r["thread_tier"]["changed_total"], r["thread_tier"]["used_total"], r["estimate"]["estimated_agents"]), (0, 0, 2))
        s = Session()
        s.load(os.path.join(REPRO, "taken_credential_used_in_two_threads.jsonl"), None)
        self.assertEqual(s.pack.raw.get("name"), "code traces (Swarm Traces release)")
        t = identity.identity(s)["thread_tier"]
        self.assertEqual(t["changed_total"], 0)
        self.assertEqual([(u["credential"], u["first_seen_record"], u["first_seen_actor"], u["records"], u["records_in_no_other_actors_thread"],
                           [x["actor"] for x in u["users"]]) for u in t["used"]],
                         [(C(77), "w1", C(12), 3, 1, [C(13), C(14)])])

    # ------------------------------------------------------------ wording and the app

    def test_the_wording_calls_it_a_heuristic_and_names_its_limits(self):
        rule = identity.identity(self.load(ROTATED))["thread_tier"]["rule"]
        self.assertEqual(set(rule), {"what", identity.CHANGED, identity.USED, "count", "caveat"})
        self.assertIn("A heuristic", rule["what"])
        self.assertIn("staged and simulated traces", rule["what"])
        self.assertIn("by construction", rule["what"])
        self.assertIn("unless you accept it", rule["what"])
        self.assertIn("never listed", rule["what"])
        self.assertIn("probably", rule[identity.CHANGED])
        self.assertIn("not offered for joining", rule[identity.USED])
        self.assertIn("a fit to one staged run, not a test", rule["caveat"])
        self.assertNotRegex(" ".join(rule.values()), r"\d+ of \d+")            # no measured count in code

    def test_the_view_has_no_button_that_accepts_every_pair(self):
        with open(os.path.join(PKG, "app", "views", "agents.js"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn('id="agthreads"', src)
        self.assertIn("function threads(r)", src)
        self.assertNotIn("agthall", src)                                       # the bulk button of the first design did not ship
        self.assertNotRegex(src, r"(?i)accept (all|the \$\{[^}]*\} listed)")
        self.assertIn("there is no button for all of them", src)
        self.assertIn('<span class="agconf low">heuristic</span>', src)
        self.assertIn("GLOSSARY.thread_tier", src)


if __name__ == "__main__":
    unittest.main()
