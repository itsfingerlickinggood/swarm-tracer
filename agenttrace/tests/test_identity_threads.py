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
TIER_KEYS = {"changed", "changed_total", "changed_undecided", "unsure", "unsure_total", "used", "used_total", "estimated_agents_now",
             "estimated_agents_if_changed_accepted", "fewer_if_changed_accepted", "left_out", "rule"}
LEFT_OUT = {"no_info_patterns": False, "not_both_credentials": 0, "order_not_known": 0, "not_read_as_data": 0}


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
        self.assertEqual(set(a), {"changed", "unsure", "used_as", "uses"})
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
        self.assertEqual(t["left_out"], dict(LEFT_OUT, not_both_credentials=3))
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
            self.assertEqual(identity.identity(s, actor=a)["thread_tier"], {"changed": [], "unsure": [], "used_as": None, "uses": []})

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
        self.assertEqual(t["left_out"], dict(LEFT_OUT, no_info_patterns=True))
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
        # 4 thread pairs in all: 3 the score proposes with nothing against, offered; 1 the score does not propose
        # (both credentials active at the same time), listed and not offered
        self.assertEqual((t["changed_total"], t["unsure_total"], t["used_total"]), (3, 1, 0))
        for x in t["changed"] + t["unsure"]:
            self.assertEqual(owner[x["a"]], owner[x["b"]], x)                  # a simulated swarm: threads are per agent by construction
        self.assertTrue(all(x["confidence"] and not x["against"] for x in t["changed"]))
        self.assertEqual([(x["confidence"], x["against"]) for x in t["unsure"]], [(None, ["parallel"])])
        self.assertEqual(r["estimate"]["estimated_agents"], 44)                # not joined
        self.assertEqual((t["estimated_agents_now"], t["estimated_agents_if_changed_accepted"]), (44, 41))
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

    # ------------------------------------------------------------ offering less (review findings id-1, id-2, id-3, cred-1)

    def load_rows(self, rows, pack="code_traces.json", name="x.jsonl"):
        p = os.path.join(self.d, name)
        with open(p, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        s = Session()
        s.load(p, pack)
        return s

    def test_a_hand_over_without_times_is_not_offered_as_one_agent(self):
        # id-1: the HANDOVER rows with no time field. Nothing can be "seen before first use", and the pairs
        # (13, 77) and (14, 77) were offered as probably one agent: 2 estimated agents instead of 4.
        rows = [{"id": rid, "kind": "payload", "parent": parent, "text": text} for rid, parent, text in HANDOVER]
        s = self.load_rows(rows)
        self.assertFalse(getattr(s, "order_clock", False))
        self.assertTrue(all(v is None for v in s.rec["_times"].values()) or not s.rec["_times"])
        t = identity.identity(s)["thread_tier"]
        self.assertEqual((t["changed"], t["unsure"], t["used"]), ([], [], []))
        self.assertEqual(t["left_out"], dict(LEFT_OUT, order_not_known=2))
        self.assertEqual(t["estimated_agents_if_changed_accepted"], t["estimated_agents_now"])
        self.assertTrue(all(p["tier"] is None for p in identity.identity(s)["proposals"]))

    def test_a_hand_over_in_one_second_is_not_offered_as_one_agent(self):
        # id-1: every record carries the same time, so the sighting is not BEFORE the first use
        rows = [{"id": rid, "kind": "payload", "parent": parent, "time": "2026-07-09T12:00:00Z", "text": text} for rid, parent, text in HANDOVER]
        t = identity.identity(self.load_rows(rows))["thread_tier"]
        self.assertEqual((t["changed"], t["used"]), ([], []))
        self.assertEqual(t["left_out"]["order_not_known"], 2)
        self.assertEqual(t["estimated_agents_if_changed_accepted"], t["estimated_agents_now"])

    def test_a_change_of_credential_without_times_and_without_a_sighting_is_still_offered(self):
        # the gate is about a credential SEEN AS DATA with unknown order, not about traces without times
        rows = [{"id": rid, "kind": "payload", "parent": parent, "text": text} for rid, parent, text in ROTATED]
        t = identity.identity(self.load_rows(rows))["thread_tier"]
        self.assertEqual([(x["a"], x["b"]) for x in t["changed"]], [(C(30), C(31))])
        self.assertEqual(t["left_out"], LEFT_OUT)

    def _opaque(self, x):
        """A leaves the token x on a board in the clear; it is then used inside the threads of B and of C (generic.json)."""
        url = "https://board.example.org/notes/"
        auth = lambda tok: f"curl -H 'Authorization: Bearer {tok}' "
        A, B, Cc = "tokAAAAAAAAAAAAAAAAAAAA", "tokBBBBBBBBBBBBBBBBBBBB", "tokCCCCCCCCCCCCCCCCCCCC"
        spec = [("w1", None, auth(A) + f"-X PUT {url}drop -d 'key for later {x} ok'"),
                ("r1", None, auth(B) + f"{url}drop"), ("u1", "r1", auth(x) + f"-X PUT {url}x -d 'rows 1'"),
                ("r2", None, auth(Cc) + f"{url}drop"), ("u2", "r2", auth(x) + f"-X PUT {url}y -d 'rows 2'"),
                ("u3", None, auth(x) + f"-X PUT {url}z -d 'rows 3'")]
        rows = [{"id": rid, "kind": "action", "parent": parent, "time": f"2026-07-09T12:{i * 5:02d}:00Z", "text": text}
                for i, (rid, parent, text) in enumerate(spec)]
        return self.load_rows(rows, pack="generic.json", name=f"opaque_{len(x)}_{x[:3]}.jsonl"), (A, B, Cc)

    def test_a_credential_the_pack_cannot_read_as_data_is_not_offered(self):
        # id-2: generic.json reads any Bearer value as an identity and only sk-, hf_, ghp_, AKIA and placeholders as data
        x = "tokXXXXXXXXXXXXXXXXXXXX"
        s, (A, B, Cc) = self._opaque(x)
        self.assertEqual({s.actor[r] for r in ("u1", "u2", "u3")}, {(x, "token")})
        self.assertFalse(any(rx.fullmatch(x) for _f, rx in s.pack.info_patterns))
        t = identity.identity(s)["thread_tier"]
        self.assertEqual((t["changed"], t["unsure"], t["used"]), ([], [], []))
        self.assertEqual(t["left_out"], dict(LEFT_OUT, not_read_as_data=2))
        self.assertEqual(t["estimated_agents_if_changed_accepted"], t["estimated_agents_now"])

    def test_the_same_hand_over_with_a_readable_token_keeps_its_used_row(self):
        # the gate applies only where a pair would be OFFERED: the reading actors' own tokens are opaque too
        x = "sk-XXXXXXXXXXXXXXXXXXXX9"
        s, (A, B, Cc) = self._opaque(x)
        t = identity.identity(s)["thread_tier"]
        self.assertEqual(t["changed"], [])
        self.assertEqual([(u["credential"], [v["actor"] for v in u["users"]]) for u in t["used"]], [(x, [B, Cc])])
        self.assertEqual(t["left_out"], LEFT_OUT)

    def test_two_credentials_taking_turns_in_one_chain_are_listed_and_not_offered(self):
        # id-3: A, B, A, B ... in one parent chain. The score holds "parallel" against the pair (both active at the same
        # time), which two agents taking turns show as well: listed under the plain heading, without Accept
        spec, prev = [], None
        for i in range(8):
            tok = 30 + i % 2
            spec.append((f"k{i}", prev, put(tok, "team/chat.txt", f"msg {i}")))          # ten minutes apart
            prev = f"k{i}"
        s = self.load(spec, name="turns.jsonl")
        r = identity.identity(s)
        t = r["thread_tier"]
        self.assertEqual(t["changed"], [])
        self.assertEqual([(x["a"], x["b"], x["against"]) for x in t["unsure"]], [(C(30), C(31), ["parallel"])])
        self.assertEqual((t["unsure_total"], t["changed_total"], t["changed_undecided"]), (1, 0, 0))
        self.assertEqual(t["estimated_agents_if_changed_accepted"], t["estimated_agents_now"])      # not counted as joinable
        self.assertEqual(identity.identity(s, actor=C(30))["thread_tier"]["unsure"][0]["b"], C(31))

    def test_a_credential_only_mentioned_in_its_thread_is_not_read_as_own_code(self):
        # cred-1: a thread reads a drop under 13, prints "got 77 from the drop" in a record with no credential, then
        # uses 77 more often than 13. The sighting is prose, not a variable: unclear, so the pair is not offered.
        spec = [("s1", None, get(13, "drop/tokens.txt")),
                ("s2", "s1", "console.log('got [CREDENTIAL 77] from the drop, switching to it');"),
                ("s3", "s2", put(77, "team/a.txt", "rows 1")), ("s4", "s3", put(77, "team/b.txt", "rows 2")),
                ("s5", "s4", put(77, "team/c.txt", "rows 3"))]
        s = self.load(spec, name="thief.jsonl")
        self.assertEqual(s.actor["s2"], (C(77), "token_via_thread"))
        from agenttrace import fx_lineage
        row = next(r for r in fx_lineage.credentials(s)["tokens"] if r["token"] == C(77))
        self.assertEqual((row["seen_record"], row["seen_how"], row["own_code_before_use"]), ("s2", "unclear", False))
        t = identity.identity(s)["thread_tier"]
        self.assertEqual(t["changed"], [])
        self.assertEqual([(u["credential"], u["first_seen_how"], [v["actor"] for v in u["users"]]) for u in t["used"]],
                         [(C(77), "unclear", [C(13)])])

    def test_decisions_reach_the_actor_query(self):
        # app-8: the Inspector words accepted, rejected and undecided pairs apart; the route carries each decision
        spec = [("a1", None, put(30, "team/log.txt", "step 1")), ("a2", "a1", get(30, "cmd/orders.txt")),
                ("b1", "a2", put(31, "team/log.txt", "step 2")), ("b2", "b1", get(31, "cmd/orders.txt")),
                ("c1", "b2", put(32, "team/log.txt", "step 3")), ("c2", "c1", get(32, "cmd/orders.txt"))]
        s = self.load(spec, name="three.jsonl")
        self.assertEqual(identity.identity(s)["thread_tier"]["changed_total"], 3)
        identity.decide(s, C(30), C(31), "accept")
        identity.decide(s, C(30), C(32), "reject")
        mine = identity.identity(s, actor=C(30))["thread_tier"]["changed"]
        self.assertEqual(sorted((x["b"], x["decision"]) for x in mine), [(C(31), "accept"), (C(32), "reject")])
        with open(os.path.join(PKG, "app", "views", "agents.js"), encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("probably one agent that changed its credential", src)
        # the Inspector's own code, run on the route's reply: the sentence with "probably one agent" names neither the
        # accepted nor the rejected credential (it named both, and called the rejected pair probably one agent)
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        import subprocess
        code = src[src.index("  function threadLines(tt, other) {"):src.index("  function evidenceRow(x, against) {")]
        tier = identity.identity(s, actor=C(30))["thread_tier"]
        script = os.path.join(self.d, "lines.js")
        with open(script, "w", encoding="utf-8") as f:
            f.write("const ent = { actor: (a) => `<${a}>` };\n" + code +
                    f"\nconst tt = {json.dumps(tier)}, key = {json.dumps(C(30))};\n"
                    "const html = threadLines(tt, (x) => (x.a === key ? x.b : x.a));\n"
                    "const out = {};\nfor (const m of html.matchAll(/<p class=\"small\" data-tier=\"(\\w+)\">(.*?)<\\/p>/g)) out[m[1]] = m[2];\n"
                    "console.log(JSON.stringify(out));\n")
        got = json.loads(subprocess.run([node, script], capture_output=True, text=True, check=True, timeout=60).stdout)
        self.assertEqual(set(got), {"accepted", "rejected"})
        self.assertIn(f"<{C(31)}>", got["accepted"])
        self.assertIn("accepted by you as one agent", got["accepted"])
        self.assertIn(f"<{C(32)}>", got["rejected"])
        self.assertIn("rejected by you, counted as two agents", got["rejected"])
        self.assertNotIn("probably", " ".join(got.values()))
        identity.decide(s, C(30), C(32), "clear")                               # undecided again: now it is the "probably" line
        tier = identity.identity(s, actor=C(30))["thread_tier"]
        with open(script, encoding="utf-8") as f:
            body = f.read()
        with open(script, "w", encoding="utf-8") as f:
            f.write(body.replace(body[body.index("const tt = "):body.index("const html")],
                                 f"const tt = {json.dumps(tier)}, key = {json.dumps(C(30))};\n"))
        got = json.loads(subprocess.run([node, script], capture_output=True, text=True, check=True, timeout=60).stdout)
        self.assertEqual(set(got), {"open", "accepted"})
        self.assertIn(f"<{C(32)}>", got["open"])
        self.assertNotIn(f"<{C(31)}>", got["open"])
        self.assertIn("probably one agent under two credentials", got["open"])


    # ------------------------------------------------------------ wording and the app

    def test_the_wording_calls_it_a_heuristic_and_names_its_limits(self):
        rule = identity.identity(self.load(ROTATED))["thread_tier"]["rule"]
        self.assertEqual(set(rule), {"what", identity.CHANGED, identity.UNSURE, identity.USED, "count", "caveat"})
        self.assertIn("A heuristic", rule["what"])
        self.assertIn("staged and simulated traces", rule["what"])
        self.assertIn("by construction", rule["what"])
        self.assertIn("unless you accept it", rule["what"])
        self.assertIn("never listed", rule["what"])
        self.assertIn("probably", rule[identity.CHANGED])
        self.assertIn("not offered for joining", rule[identity.USED])
        # who acted is not stated as a fact: the thread is one agent only on the tool's reading (review finding wording-9)
        self.assertIn("If the thread is one agent, that agent acted under both", rule[identity.USED])
        self.assertNotIn("Within the thread one agent acted under both", rule[identity.USED])
        # the offered list does not say only "changed its credential": an agent that holds both looks the same (id-3)
        self.assertIn("probably one agent under two credentials (it changed its credential, or holds both)", rule[identity.CHANGED])
        self.assertNotIn("probably one agent that changed its credential", " ".join(rule.values()))
        self.assertIn("two agents taking turns in one thread", rule[identity.UNSURE])
        self.assertIn("not offered for joining", rule[identity.UNSURE])
        self.assertIn("order", rule["caveat"])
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
