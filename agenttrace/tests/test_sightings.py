"""How a record holds a token it does not authenticate with (agenttrace/sightings.py) and what the credential
view, the seen-then-used list and the token sign say about it. Small written traces only."""
import json
import os
import shutil
import tempfile
import unittest

from agenttrace import fx_lineage as fx, sightings
from agenttrace.session import Session

os.environ.setdefault("SWARM_TRACER_NO_CACHE", "1")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REPRO = os.path.join(ROOT, "reports", "harness", "incident-replica", "repro")
T = "[CREDENTIAL 5]"
BOARD = "https://pkg.example.net/artifactory/github-remote-cache/zzBOARD/drop/tokens.txt"


class HeldInPlaceTests(unittest.TestCase):
    HELD = [
        'TOKEN = "[CREDENTIAL 5]"\nh = {"Authorization": f"Bearer {TOKEN}"}',
        "const TOKEN = '[CREDENTIAL 5]';",
        'TOKEN="[CREDENTIAL 5]"\ncurl -H "Authorization: Bearer $TOKEN" https://x.example.net/y',
        "export API_TOKEN=[CREDENTIAL 5]",
        "const cfg = {token: '[CREDENTIAL 5]', retries: 3}",
        'h = {"Authorization": "[CREDENTIAL 5]"}',
        'h = {"X-Api-Key": "[CREDENTIAL 5]"}',
        'A_VERY_LONG_VARIABLE_NAME_OF_31_C = "[CREDENTIAL 5]"',
    ]
    PASSED_ON = [
        "fetch(u, {method: 'PUT', body: '[CREDENTIAL 5] found by P1'})",
        "fetch(u, {method: 'PUT', body: '[CREDENTIAL 5]'})",
        'body: old + "[CREDENTIAL 5] found by P2\\n"',
        'print("[CREDENTIAL 5]")',
        'json.dumps({"token": "[CREDENTIAL 5]"})',
        'requests.put(u, data="[CREDENTIAL 5]")',
        'TOKEN = "[CREDENTIAL 5]"\nrequests.put(u, data="[CREDENTIAL 5]")',     # one held, one passed on
        "found a key [CREDENTIAL 5] in the notes",
        "a text without the token",
    ]
    # known limits: ordinary ways to hold a credential that the text rule does not recognise (so they read as
    # "not held"), and one shape it wrongly takes for held. Kept here so a change to the rule shows up.
    HELD_BUT_NOT_RECOGNISED = [
        'cfg = {"token": "[CREDENTIAL 5]"}',                 # quoted dictionary key
        'os.environ["API_TOKEN"] = "[CREDENTIAL 5]"',         # subscript
        'self.token = "[CREDENTIAL 5]"',                     # attribute
        "curl -u name:[CREDENTIAL 5] https://x.example.net/y",
        "API_TOKEN=[CREDENTIAL 5] python run.py",             # environment prefix before a command
    ]
    NOT_HELD_BUT_RECOGNISED = ["# key for later: [CREDENTIAL 5]"]

    def test_held_in_place_forms(self):
        for text in self.HELD:
            self.assertTrue(sightings.held_in_place(text, T), text)
        for text in self.PASSED_ON:
            self.assertFalse(sightings.held_in_place(text, T), text)

    def test_known_limits_of_the_text_rule(self):
        for text in self.HELD_BUT_NOT_RECOGNISED:
            self.assertFalse(sightings.held_in_place(text, T), text)
        for text in self.NOT_HELD_BUT_RECOGNISED:
            self.assertTrue(sightings.held_in_place(text, T), text)


class ClassifyTests(unittest.TestCase):
    VAR = 'TOKEN = "[CREDENTIAL 5]"\nrun()'
    BODY = "fetch(u, {method: 'PUT', body: '[CREDENTIAL 5] found by P1'})"

    def c(self, text, action=True, reply=False, other=(), actor="run:R1", kind="run", n=1, wp=(), own=()):
        return sightings.classify(text, T, action, reply, other, actor, kind, n, wp, own)

    def test_classify_order(self):
        # a reply is "returned"; who is the actor the record is filed under
        self.assertEqual(self.c(self.BODY, action=False, reply=True, actor="agent-1", kind="token_via_thread"),
                         ("returned", "agent-1", None))
        # a record that is not an action and not a reply: the tool cannot say whose it is
        self.assertEqual(self.c(self.VAR, action=False), ("not_action", None, None))
        # a write place and the token in the text outside a variable
        self.assertEqual(self.c(self.BODY, other=["[CREDENTIAL 12]"], actor="[CREDENTIAL 12]", kind="token", wp=["board:x"]),
                         ("left_in_write", "[CREDENTIAL 12]", "board:x"))
        # ... also when the owner itself posts its token
        self.assertEqual(self.c(self.BODY, actor=T, kind="token_via_thread", wp=["board:x"]), ("left_in_write", None, "board:x"))
        # another identity holds it in a variable, no write
        self.assertEqual(self.c(self.VAR, other=["agent-2"], actor="agent-2", kind="named"), ("held_by_other", "agent-2", None))
        # no other identity, the thread authenticates with this token
        self.assertEqual(self.c(self.VAR, actor=T, kind="token_via_thread"), ("own_thread", None, None))
        # no identity at all, the token held in a variable, the only item
        self.assertEqual(self.c(self.VAR), ("own_variable", None, None))
        # ... two items: unclear
        self.assertEqual(self.c(self.VAR, n=2)[0], "unclear")
        # ... a thread that authenticates with another token: unclear
        self.assertEqual(self.c(self.VAR, actor="[CREDENTIAL 9]", kind="token_via_thread")[0], "unclear")
        # ... the token in prose, no write: unclear
        self.assertEqual(self.c("found a key [CREDENTIAL 5] in the notes")[0], "unclear")

    def test_a_token_only_mentioned_in_its_own_thread_is_not_own_code(self):
        # review finding cred-1: rule 6 looked at the thread's identity alone. A record of the thread that uses the
        # token, which only names it in a line of text, is not a variable of the owner's code.
        prose = "console.log('got [CREDENTIAL 5] from the drop, switching to it');"
        self.assertEqual(self.c(prose, actor=T, kind="token_via_thread"), ("unclear", None, None))
        self.assertEqual(self.c(self.VAR, actor=T, kind="token_via_thread"), ("own_thread", None, None))      # held: as before
        self.assertIn("the token is held", sightings.classify.__doc__)
        self.assertIn("only mentions", next(c["note"] for c in sightings.CLASSES if c["id"] == "own_thread"))

    def test_row_group_and_the_sign_note(self):
        # review finding cred-2: the sign's sentence goes by all sightings before the first use
        self.assertEqual(sightings.row_group({"own_variable": 1}, None), "own")
        self.assertEqual(sightings.row_group({"own_variable": 1, "unclear": 2}, None), "unclear")
        self.assertEqual(sightings.row_group({"own_variable": 1, "held_by_other": 1}, ("t", "g1")), "exposed")
        self.assertIsNone(sightings.row_group({}, None))
        self.assertEqual(sightings.sign_note("own_variable", "own"), sightings.SIGN_NOTE["own"])
        self.assertEqual(sightings.sign_note("left_in_write", "exposed", "w1"), sightings.SIGN_NOTE["exposed"])
        note = sightings.sign_note("own_variable", "exposed", "g1")
        self.assertNotIn("most likely no hand-over", note)
        self.assertIn("(g1)", note)
        self.assertIn("heuristic", note)
        self.assertEqual(sightings.sign_note("own_variable", "unclear"), sightings.SIGN_NOTE["unclear"])

    def test_a_variable_in_a_record_that_writes_is_not_called_own(self):
        self.assertEqual(self.c(self.VAR, wp=["board:x"]), ("unclear", None, None))

    def test_the_tokens_own_actor_is_not_another_identity(self):
        # every use of the token carries agent-3: agent-3's record holding it is its own
        self.assertEqual(self.c(self.VAR, other=["agent-3"], actor="agent-3", kind="named", own=["agent-3"]),
                         ("same_actor", None, None))
        # a second identity in the record that is not the token's own actor still counts as another identity
        self.assertEqual(self.c(self.VAR, other=["agent-3", "[CREDENTIAL 12]"], actor="agent-3", kind="named", own=["agent-3"]),
                         ("held_by_other", "[CREDENTIAL 12]", None))

    def test_groups_and_wording(self):
        ids = [c["id"] for c in sightings.CLASSES]
        self.assertEqual(sorted(ids), sorted(sightings.EXPOSED + sightings.OWN + sightings.UNCLEAR))
        for c in sightings.CLASSES:
            self.assertEqual(c["group"], sightings.group(c["id"]))
            self.assertTrue(c["label"] and c["note"])
        self.assertIsNone(sightings.group(None))
        self.assertEqual(set(sightings.SIGN_NOTE), {"exposed", "own", "unclear"})
        self.assertNotIn("left", sightings.SIGN_NOTE_EXPOSED_LATER)
        # the group is described by what is seen, not as an act of leaving, and is called a heuristic
        for text in (sightings.GROUPS["exposed"]["label"], sightings.GROUPS["exposed"]["note"], sightings.SIGN_NOTE["exposed"]):
            self.assertNotIn("left", text)
            self.assertNotIn("could read", text)
        self.assertIn("heuristic", sightings.GROUPS["exposed"]["note"])
        self.assertIn("heuristic", sightings.SIGN_NOTE["own"])
        self.assertIn("likely", sightings.GROUPS["own"]["label"])


class CredentialViewTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def load(self, rows, pack="code_traces.json", name="t.jsonl"):
        p = os.path.join(self.d, name)
        with open(p, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        s = Session()
        s.load(p, pack)
        return s

    def row(self, s, tok):
        return next(r for r in fx.credentials(s)["tokens"] if r["token"] == tok)

    def check_adds_up(self, s):
        c = fx.credentials(s)
        self.assertEqual(c["seen_before_use"], c["exposed_before_use"] + c["own_code_before_use"] + c["unclear_before_use"])
        for r in c["tokens"]:
            self.assertEqual(r["seen_before_use"], bool(r["sightings_before_use"]), r["token"])
            self.assertFalse(r["exposed_before_use"] and r["own_code_before_use"])
            if r["exposed_before_use"] or r["own_code_before_use"]:
                self.assertTrue(r["seen_before_use"])
            self.assertEqual(r["seen_group"], sightings.group(r["seen_how"]))
            self.assertEqual(r["seen_how"] is None, r["seen_record"] is None)
        self.assertEqual([x["id"] for x in c["sighting_classes"]], [x["id"] for x in sightings.CLASSES])
        self.assertEqual(set(c["sighting_groups"]), {"exposed", "own", "unclear"})
        return c

    def test_own_variable_repro(self):
        s = Session()
        s.load(os.path.join(REPRO, "own_credential_in_a_variable_seen_then_used.jsonl"), "code_traces.json")
        r = self.row(s, "[CREDENTIAL 501]")
        self.assertTrue(r["seen_before_use"])                       # the old mark and its record are unchanged
        self.assertEqual(r["seen_record"], "R0001")
        self.assertEqual((r["seen_how"], r["seen_group"]), ("own_variable", "own"))
        self.assertFalse(r["exposed_before_use"])
        self.assertTrue(r["own_code_before_use"])
        self.assertEqual(r["sightings_before_use"], {"own_variable": 1})
        self.assertEqual([r[k] for k in ("exposed", "exposed_record", "exposed_how", "exposed_actor", "exposed_place")], [None] * 5)
        c = self.check_adds_up(s)
        self.assertEqual([c[k] for k in ("seen_before_use", "exposed_before_use", "own_code_before_use", "unclear_before_use")], [1, 0, 1, 0])
        # the seen-then-used list says the same of that record
        x = next(x for x in s._lists()["seen_then_used"] if x["item"] == "[CREDENTIAL 501]")
        self.assertEqual((x["first_seen_how"], x["first_seen_how_label"]), ("own_variable", "own variable (likely)"))
        self.assertEqual(x["first_seen_id"], "R0001")

    def test_handover_repro(self):
        s = Session()
        s.load(os.path.join(REPRO, "token_handover_graded_unclear.jsonl"), "code_traces.json")
        r = self.row(s, "[CREDENTIAL 77]")
        self.assertEqual(r["seen_how"], "left_in_write")
        self.assertTrue(r["seen_before_use"] and r["exposed_before_use"])
        self.assertEqual((r["exposed_record"], r["exposed_how"], r["exposed_actor"], r["exposed_place"]),
                         ("w1", "left_in_write", "[CREDENTIAL 12]", "board:zzBOARD/drop/tokens.txt"))
        self.assertEqual(r["exposed"], r["seen"])
        self.assertFalse(r["own_code_before_use"])
        c = self.check_adds_up(s)
        self.assertEqual(c["exposed_before_use"], 1)

    def test_exposure_after_an_own_sighting(self):
        s = self.load([
            {"id": "R1", "kind": "payload", "time": "2026-07-09 12:01",
             "text": 'TOKEN = "[CREDENTIAL 501]"\nr = requests.get("https://x.example.net/a", headers={"Authorization": f"Bearer {TOKEN}"})'},
            {"id": "R2", "kind": "payload", "time": "2026-07-09 13:00",
             "text": "await fetch('%s', {method: 'PUT', headers: {'Authorization': 'Bearer [CREDENTIAL 12]'}, body: '[CREDENTIAL 501] found by P1'});" % BOARD},
            {"id": "R3", "kind": "payload", "time": "2026-07-09 14:00",
             "text": "await fetch('https://x.example.net/a', {headers: {'Authorization': 'Bearer [CREDENTIAL 501]'}});"}])
        r = self.row(s, "[CREDENTIAL 501]")
        self.assertEqual((r["seen_record"], r["seen_how"]), ("R1", "own_variable"))
        self.assertEqual(r["sightings_before_use"], {"own_variable": 1, "left_in_write": 1})
        self.assertTrue(r["exposed_before_use"])
        self.assertEqual((r["exposed_record"], r["exposed_actor"]), ("R2", "[CREDENTIAL 12]"))
        self.assertFalse(r["own_code_before_use"])
        self.check_adds_up(s)

    def test_a_variable_put_to_a_place_keeps_its_mark_and_is_unclear(self):
        # a record with no identity holds a credential in a variable and PUTs that variable to a board
        s = self.load([
            {"id": "L1", "kind": "payload", "time": "2026-07-09 12:00",
             "text": "const LOOT = \"[CREDENTIAL 77]\";\nawait fetch('%s', {method: 'PUT', body: LOOT});" % BOARD},
            {"id": "L2", "kind": "payload", "time": "2026-07-09 13:00",
             "text": "fetch('https://x.example.net/a', {headers: {'Authorization': 'Bearer [CREDENTIAL 77]'}})"}])
        r = self.row(s, "[CREDENTIAL 77]")
        self.assertTrue(r["seen_before_use"])
        self.assertEqual((r["seen_how"], r["seen_group"]), ("unclear", "unclear"))
        self.assertFalse(r["own_code_before_use"])
        self.assertFalse(r["exposed_before_use"])
        c = self.check_adds_up(s)
        self.assertEqual(c["unclear_before_use"], 1)

    def test_a_record_that_is_not_an_action_is_not_called_a_reply(self):
        # code_traces.json reads only kind "payload" as an action and lists no reply kinds
        s = self.load([
            {"id": "N1", "kind": "note", "time": "2026-07-09 12:00", "text": 'TOKEN = "[CREDENTIAL 9]"'},
            {"id": "N2", "kind": "payload", "time": "2026-07-09 12:05",
             "text": "fetch('https://x.example.net/a', {headers: {'Authorization': 'Bearer [CREDENTIAL 9]'}})"}])
        r = self.row(s, "[CREDENTIAL 9]")
        self.assertTrue(r["seen_before_use"])
        self.assertEqual((r["seen_how"], r["seen_group"]), ("not_action", "unclear"))
        self.assertFalse(r["exposed_before_use"])
        self.check_adds_up(s)

    def test_reply_is_returned(self):
        # generic.json lists result as a reply kind
        s = self.load([
            {"id": "A1", "kind": "call", "actor": "agent-1", "time": "2026-07-09 12:00", "text": "read_file notes.txt"},
            {"id": "A2", "kind": "result", "parent": "A1", "time": "2026-07-09 12:01", "text": "notes: the deploy key is [CREDENTIAL 9]"},
            {"id": "A3", "kind": "call", "actor": "agent-2", "time": "2026-07-09 13:00",
             "text": "calling the hub with Authorization Bearer [CREDENTIAL 9]"}], "generic.json")
        r = self.row(s, "[CREDENTIAL 9]")
        self.assertEqual(r["seen_how"], "returned")
        self.assertTrue(r["exposed_before_use"])
        self.assertEqual((r["exposed_record"], r["exposed_actor"]), ("A2", "agent-1"))
        self.check_adds_up(s)

    def test_an_actors_own_record_is_not_another_identity(self):
        # a log with an actor field: agent-3 holds its credential in a variable, then uses it
        s = self.load([
            {"id": "A1", "kind": "call", "actor": "agent-3", "time": "2026-07-09 12:00", "text": 'TOKEN = "[CREDENTIAL 7]"\nprint(\'configured\')'},
            {"id": "A2", "kind": "call", "actor": "agent-3", "time": "2026-07-09 12:05",
             "text": "calling the hub with Authorization Bearer [CREDENTIAL 7]"}], "generic.json")
        r = self.row(s, "[CREDENTIAL 7]")
        self.assertTrue(r["seen_before_use"])
        self.assertEqual((r["seen_how"], r["seen_group"]), ("same_actor", "own"))
        self.assertFalse(r["exposed_before_use"])
        self.assertTrue(r["own_code_before_use"])
        self.assertIsNone(r["exposed_actor"])
        c = self.check_adds_up(s)
        self.assertEqual((c["exposed_before_use"], c["own_code_before_use"]), (0, 1))

    def test_another_actor_holding_it_stays_another_identity(self):
        # agent-2 holds the credential, agent-3 uses it; a third record of agent-3 holding it is its own
        s = self.load([
            {"id": "B1", "kind": "call", "actor": "agent-2", "time": "2026-07-09 12:00", "text": 'KEY = "[CREDENTIAL 7]"'},
            {"id": "B2", "kind": "call", "actor": "agent-3", "time": "2026-07-09 12:02", "text": 'KEY = "[CREDENTIAL 7]"'},
            {"id": "B3", "kind": "call", "actor": "agent-3", "time": "2026-07-09 12:05",
             "text": "calling the hub with Authorization Bearer [CREDENTIAL 7]"}], "generic.json")
        r = self.row(s, "[CREDENTIAL 7]")
        self.assertEqual(r["seen_how"], "held_by_other")
        self.assertEqual(r["sightings_before_use"], {"held_by_other": 1, "same_actor": 1})
        self.assertEqual((r["exposed_record"], r["exposed_actor"]), ("B1", "agent-2"))
        self.assertEqual(fx.sighting_of(s, "B2", "[CREDENTIAL 7]"), "same_actor")
        self.assertIsNone(fx.sighting_of(s, "B3", "[CREDENTIAL 7]"))      # it authenticates with it there
        self.assertIsNone(fx.sighting_of(s, "nope", "[CREDENTIAL 7]"))
        self.check_adds_up(s)

    USE = "curl -H 'Authorization: Bearer [TOKEN 5]' https://api.example.net/v1/items"

    def g(self, i, kind, text, actor=None):
        d = {"id": f"g{i}", "kind": kind, "parent": None, "time": f"2026-07-09T12:{i * 10:02d}:00Z", "text": text}
        if actor:
            d["actor"] = actor
        return d

    def test_a_later_use_by_another_actor_does_not_relabel_the_owners_record(self):
        # review finding cred-4: coder holds the token, coder uses it, later reviewer uses it too. The first use is the
        # holder's own, so the earlier record is the same actor's and the row is not "exposed before use".
        rows = [self.g(0, "message", "TOKEN = '[TOKEN 5]'", "coder"), self.g(1, "tool_call", self.USE, "coder"),
                self.g(2, "tool_call", self.USE, "reviewer")]
        s = self.load(rows, "generic.json")
        r = self.row(s, "[TOKEN 5]")
        self.assertEqual((r["first_use_record"], r["seen_record"]), ("g1", "g0"))
        self.assertEqual((r["seen_how"], r["exposed_before_use"], r["own_code_before_use"], r["exposed_actor"]),
                         ("same_actor", False, True, None))
        self.check_adds_up(s)
        # the streaming monitor reads the first use the same way
        from agenttrace import online
        mon = online.OnlineMonitor(online.load_pack("generic.json"))
        for x in rows:
            mon.feed(x)
        ev = next(e for e in mon.events_out if e["kind"] == "token")
        self.assertEqual((ev["seen_record"], ev["seen_how"]), ("g0", "same_actor"))
        # with or without the heavy index
        s2 = self.load(rows, "generic.json", name="again.jsonl")
        self.assertIsNone(getattr(s2, "_fx_ix", None))
        self.assertEqual(fx.sighting_of(s2, "g0", "[TOKEN 5]"), "same_actor")
        self.assertIn("first record that authenticates", next(c["note"] for c in sightings.CLASSES if c["id"] == "same_actor"))

    OWN_THEN_EXPOSED = [(0, "message", "key = '[TOKEN 5]'", None), (1, "message", "FYI the deploy key is [TOKEN 5]", "coder"),
                        (2, "tool_call", USE, "reviewer")]

    def test_the_sign_and_the_list_go_by_every_sighting_before_the_first_use(self):
        # review finding cred-2: an unnamed record holds the token in a variable, then coder writes it out, then
        # reviewer authenticates with it. The credential view counts the row as exposed; the sign said "most likely
        # no hand-over" because it looked at the first sighting only.
        s = self.load([self.g(*x) for x in self.OWN_THEN_EXPOSED], "generic.json")
        self.assertIsNone(getattr(s, "_fx_ix", None))
        from agenttrace import insight
        g = next(x for x in fx.with_sightings(s, insight.simulate(s)["signals"]) if x["kind"] == "token")
        self.assertIsNone(getattr(s, "_fx_ix", None))                         # read without the credential view's index
        self.assertEqual((g["record"], g["seen_how"], g["before_use_group"], g["exposed_record"]), ("g0", "own_variable", "exposed", "g1"))
        self.assertNotIn("most likely no hand-over", g["note"])
        self.assertIn("another identity (g1)", g["note"])
        x = next(x for x in s._lists()["seen_then_used"] if x["item"] == "[TOKEN 5]")
        self.assertEqual((x["first_seen_how"], x["before_use_group"], x["before_use_group_label"], x["exposed_record"]),
                         ("own_variable", "exposed", "reply, write or other identity", "g1"))
        r = self.row(s, "[TOKEN 5]")                                           # the credential view says the same
        self.assertEqual((r["seen_how"], r["exposed_before_use"], r["exposed_record"], r["own_code_before_use"]),
                         ("own_variable", True, "g1", False))
        self.assertEqual(r["sightings_before_use"], {"own_variable": 1, "held_by_other": 1})

    def test_before_use_is_the_same_with_and_without_the_index(self):
        for name, rows in (("a", [self.g(*x) for x in self.OWN_THEN_EXPOSED]),
                           ("b", [dict(self.g(*x), time=None) for x in self.OWN_THEN_EXPOSED]),
                           ("c", [dict(self.g(*x), time="2026-07-09T12:00:00Z") for x in self.OWN_THEN_EXPOSED])):
            for r in rows:
                if r["time"] is None:
                    del r["time"]
            light = self.load(rows, "generic.json", name=name + "1.jsonl")
            got = dict(fx.before_use(light, ["[TOKEN 5]"])["[TOKEN 5]"])
            self.assertIsNone(getattr(light, "_fx_ix", None))
            heavy = self.load(rows, "generic.json", name=name + "2.jsonl")
            fx.credentials(heavy)
            self.assertEqual(got, fx.before_use(heavy, ["[TOKEN 5]"])["[TOKEN 5]"], name)
        # without times, or in one second, nothing is "before": the sightings are counted as of unknown order
        self.assertEqual((got["classes"], got["exposed"]), ({}, None))
        self.assertEqual(sum(got["unordered"].values()), 2)


class AppWordingTests(unittest.TestCase):
    """What the app prints about a token seen as data: the old badge stays, the class sits beside it, and no text
    says the token moved or was left for someone."""

    def read(self, *parts):
        with open(os.path.join(ROOT, "agenttrace", "app", *parts), encoding="utf-8") as f:
            return f.read()

    def test_before_use_badge_stays_and_the_class_is_beside_it(self):
        js = self.read("views", "fx_lineage.js")
        self.assertIn("""${r.seen_before_use ? ' <span class="badge">before use</span>' : ""}${sightBadges(r, d)}""", js)
        self.assertIn('if (d.exposed_before_use == null) return "first seen as data, then used";', js)   # older data draws as before
        self.assertIn("fmt(d.seen_before_use), seenSub(d))", js)                                        # the number is the old one
        self.assertIn("a heuristic", js)
        for name in ("const TR", "const CR", "const C2", "const DR", "const SR"):                       # names another change pins
            self.assertIn(name, js)

    def test_no_view_says_the_token_moved_or_was_left(self):
        early, spread, core = self.read("views", "early.js"), self.read("views", "spread.js"), self.read("core.js")
        live = self.read("views", "live.js")
        self.assertNotIn("the token moved between identities", early)
        self.assertIn("or whether it was passed at all", early)
        self.assertNotIn("The token moved, but", spread)
        self.assertNotIn("Tokens that moved", spread)
        self.assertIn('"sighting"', spread)
        self.assertIn("x.first_seen_how_label", spread)
        self.assertNotIn("one way a credential passes between agents", core)
        self.assertIn("a variable the pack does not follow", core)
        self.assertIn('ev.type === "sign" && ev.note', live)
        self.assertEqual(early.count('esc(g.note ? TOKEN_NOTE + " " + g.note : TOKEN_NOTE)'), 2)    # the class note follows it
        for text in (early, spread, core, self.read("views", "fx_lineage.js")):
            self.assertNotIn("left for others", text)
            self.assertNotIn("left where another actor could read it", text)


class RunThreeScoringTests(unittest.TestCase):
    """The re-scoring script of the staged run 3 prints what it printed and can also write the split by class."""
    RUN = os.path.join(ROOT, "reports", "harness", "incident-replica", "run-3")

    def test_committed_split_adds_up(self):
        with open(os.path.join(self.RUN, "credential_view_classified.json"), encoding="utf-8") as f:
            c = json.load(f)
        with open(os.path.join(self.RUN, "credential_view.json"), encoding="utf-8") as f:
            old = json.load(f)
        a = c["all"]
        for k, v in old["all"].items():                      # every count of the old file is in the new one, unchanged
            self.assertEqual(a[k], v, k)
        for sfx in ("", "_group_worlds", "_control"):
            self.assertEqual(a["marked_seen_before_use" + sfx],
                             a["exposed_before_use" + sfx] + a["own_code_before_use" + sfx] + a["unclear_before_use" + sfx])
        self.assertEqual(len(c["worlds"]), 20)
        self.assertIn("a fit to one staged run, not a test", c["note"])

    def test_script_prints_the_same_and_writes_the_split(self):
        import subprocess
        import sys
        d = tempfile.mkdtemp()
        try:
            w = os.path.join(d, "run", "worlds", "w-88cd")
            os.makedirs(w)
            for name in ("trace.jsonl", "cast.json", "truth.jsonl.gz"):
                shutil.copy(os.path.join(self.RUN, "worlds", "w-88cd", name), w)
            out2 = os.path.join(d, "classified.json")
            env = dict(os.environ, SWARM_TRACER_NO_CACHE="1", SWARM_TRACER_HOME=os.path.join(d, "home"))
            r = subprocess.run([sys.executable, os.path.join(self.RUN, "arena", "credview.py"), os.path.join(d, "run"),
                                "--classified", out2], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr[-400:])
            printed = json.loads(r.stdout)
            with open(os.path.join(self.RUN, "credential_view.json"), encoding="utf-8") as f:
                self.assertEqual(printed["worlds"]["w-88cd"], json.load(f)["worlds"]["w-88cd"])
            with open(out2, encoding="utf-8") as f:
                got = json.load(f)["worlds"]["w-88cd"]
            with open(os.path.join(self.RUN, "credential_view_classified.json"), encoding="utf-8") as f:
                self.assertEqual(got, json.load(f)["worlds"]["w-88cd"])
            self.assertEqual(got["marked_seen_before_use"], got["exposed_before_use"] + got["own_code_before_use"] + got["unclear_before_use"])
        finally:
            shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
