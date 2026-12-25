"""Identity merging (tokens and names that are probably one agent) and agent roles.

A token is not an agent: one agent can hold several tokens or self-chosen names, and a shared
key stands for many agents. This module proposes pairs of named actors that are probably one
agent, from evidence that is counted in the data, never guessed, and classifies each named
actor's role in the message graph.

Scoring rule (additive; every item lists the record ids behind it):

  for one agent                                                          points
  (a) both identities used inside one record (records with 2-3 tokens)   +3, +1 more if 3+ records
      only inside records that use 4+ tokens at once (a key sweep?)      +1
      both inside one small thread (2-3 named actors), never one record  +2, +1 more if 3+ threads
  (b) one carries the other's token before its first use                 +3
  (c) same self-chosen place (exact name)                                +2
      same place family or self-chosen name family written in the code   +1
      numbered names with the same stem (Helper12, Helper57)             +2 if the stem has 2-5 names,
                                                                         +1 if 6-40
  (d) handoffs: one stops and the other starts within 15 minutes,
      without overlapping, 2+ times                                       +2 (1 time: +1)
  (e) the same programs (identical masked code) run by both, among
      programs run by at most 12 named actors                             +2 if 2+ programs or one run
                                                                         by only 2-3 actors, else +1
  (f) messages between the two (one may be talking to itself), counted
      only when they share no record or thread (there it is implied)     +1

  against                                                                points
      active at the same time (parallel sessions overlap 30%+ of the
      shorter one's active time) and never inside one record              -2
      both write self-chosen names in their code, none in common          -1

Confidence: high at 6+, medium at 4-5, low at 2-3. Pairs under 2 are not proposed. High and medium
also need direct evidence: the same record, a small shared thread, or a carried token. Without it a
pair stays low, because shared places, handoffs, shared programs and names also happen between
different agents that coordinate (see docs/validation.md).
Agent groups join every pair that is high or accepted (and never a rejected pair). The estimate
range: low end also joins medium pairs; high end joins only accepted pairs.

The thread tier (thread_tier; new keys only, see THREAD_TIER) lists the pairs of credentials that share
a small thread apart from the other proposals, split by whether one of the two was seen as data before
its first use. It is a heuristic label for the investigator: it changes no score, no confidence and
not the estimate, and it joins nothing unless a pair is accepted. It offers a pair for joining only
where the tool has something for it: a pair whose order of sighting and first use cannot be told, or
with a credential the pack could not read as data, is not listed; a pair the score does not propose
or holds evidence against is listed and not offered.
"""
import json
import os
import re
from collections import Counter, defaultdict

from . import reconstruct
from .reconstruct import iso

SESSION_GAP = 30 * 60      # a break longer than this ends an activity session
HANDOFF_MAX = 15 * 60      # one stops, the other starts within this
OVERLAP_AGAINST = 0.30     # share of the shorter active time both were active at once
PARALLEL_MIN = 600         # ... and at least this many seconds of it, for the evidence "parallel"
SMALL_THREAD = 3           # threads with at most this many named actors count as shared use
PROGRAM_MAX_ACTORS = 12    # programs run by more named actors are templates, not identity evidence
NAME_FAMILY_MAX = 40       # numbered-name stems with more names than this are not paired
SWEEP_TOKENS = 4           # a record that uses this many tokens at once may be trying collected keys
SWEEP_TEXT = re.compile(r"whoami|/api/me\b|token.{0,20}(valid|check|test)|(valid|check|test).{0,20}token", re.I)  # trying out collected keys
MAX_PROPOSALS = 400
HIGH, MEDIUM, LOW = 6, 4, 2

DECISIONS_DIR = os.environ.get("SWARM_TRACER_HOME") or os.path.join(os.path.expanduser("~"), ".swarm-tracer")
SAVE_DECISIONS = True

RULES = [
    {"key": "same_record", "points": "+3 (+1 if 3+ records)", "what": "Both identities used inside one record."},
    {"key": "key_sweep", "points": "+1", "what": f"Both only inside records that use {SWEEP_TOKENS}+ tokens at once (maybe trying collected keys)."},
    {"key": "same_thread", "points": "+2 (+1 if 3+ threads)", "what": f"Both inside one thread with at most {SMALL_THREAD} named actors."},
    {"key": "carried", "points": "+3", "what": "One holds the other's token before that token's first use."},
    {"key": "same_place", "points": "+2", "what": "Both use the same self-chosen place name."},
    {"key": "same_family", "points": "+1", "what": "Both use names from the same self-chosen name or place family."},
    {"key": "numbered_names", "points": "+2 / +1", "what": "Names differ only by trailing digits (stem with 2-5 names: +2; 6-40: +1)."},
    {"key": "handoff", "points": "+2 (1 handoff: +1)", "what": "One stops and the other starts within 15 minutes, without overlap."},
    {"key": "same_programs", "points": "+2 / +1", "what": f"Run the same programs (identical masked code), among programs run by at most {PROGRAM_MAX_ACTORS} named actors."},
    {"key": "messages", "points": "+1", "what": "Messages pass between the two (one may be talking to itself); only when they share no record or thread."},
    {"key": "parallel", "points": "-2", "what": "Active at the same time (overlap 30%+ of the shorter active time), never inside one record."},
    {"key": "different_names", "points": "-1", "what": "Both write self-chosen names in their code, none in common."},
]


# The thread tier (additive: it changes no score, no confidence label and not the estimate). A pair of credentials
# that the same_thread rule fires on is split by one more thing the trace holds: was one of the two seen as data
# in a record before its first use as an identity (reconstruct's seen_then_used), other than in what the
# credential view reads as the credential's own code (fx_lineage's own_code_before_use, a heuristic)?
# The wording a user reads is here; the measured counts are in docs/known-issues.md, not in code.
CHANGED, USED, UNSURE = "changed_credential", "credential_used_in_thread", "two_credentials_not_offered"
THREAD_TIER_MAX = 200
TOKEN_KINDS = frozenset({"token", "token_via_thread"})     # how messages.actor_of names an actor read from an identity pattern
THREAD_TIER = {
    "what": f"Pairs of credentials used inside one small thread (named actors in it: {SMALL_THREAD} at most) and never inside one record. "
            "Both must be tokens the pack read from an identity pattern: an actor named by an actor field or a handle is "
            "never listed. The tool reads a thread (records chained by their parent field) as the work of one agent; it "
            "cannot check that. A heuristic, checked only on staged and simulated traces, where a thread is one agent by "
            "construction: nothing here is joined into the estimate unless you accept it.",
    CHANGED: "Neither credential was seen as data in a record before its first use, apart from sightings the credential view "
             "reads as the credential's own code (itself a heuristic on the record's text), and the score below proposes "
             "the pair with nothing against it: probably one agent under two credentials (it changed its credential, or "
             "holds both).",
    UNSURE: "As above, but the score below does not propose the pair or holds evidence against it. A pair marked "
            "'against: parallel' was active under both credentials at the same time: one agent that holds both shows "
            "that, and so do two agents taking turns in one thread. The tool cannot tell which, so these pairs are listed "
            "and not offered for joining here. Two parties taking turns are caught by that overlap in time and by nothing "
            f"else: the records under each credential, read as sessions (records at most {SESSION_GAP // 60} minutes "
            f"apart), must overlap for at least {PARALLEL_MIN // 60} minutes and for {round(OVERLAP_AGAINST * 100)}% of the "
            "shorter one's active time. An exchange that is over sooner, parties whose own records are more than "
            f"{SESSION_GAP // 60} minutes apart (each record is then a session of its own), and records with no times or "
            "one shared time show no such overlap: that pair has nothing against it and is offered above as probably one "
            "agent. The order of the turns (A, B, A) is not used: one agent that holds two credentials alternates them "
            "the same way.",
    USED: "One credential was seen as data in a record before its first use, and not only in what reads as its own code; it "
          "was then used inside this actor's thread. If the thread is one agent, that agent acted under both; others may "
          "hold that credential too, so it is not offered for joining. A credential that was seen as data, outside what "
          "reads as its own code, only after its first use is judged pair by pair: it is listed here with the actors "
          "whose threads first used it after that sighting, and may still be offered above with an actor whose thread "
          "used it before.",
    "count": "The counts before and after accepting use the joins of the Count-by switch: high-confidence and accepted "
             "pairs, and the key-sweep rule.",
    "caveat": "Real threads can mix agents. A credential that reached the agent outside the trace, or was passed in a "
              "way the pack does not read as data (split or encoded, say), is listed as one agent under two credentials "
              "here when nothing else in the trace speaks against the pair. A pair is listed nowhere when the order of "
              "a sighting and the first use cannot be told (the trace has no times, or both carry the same time), or when "
              "one of the two credentials has a form the pack could not read as data at all. What came first is read "
              "from the times of the records: a sighting stamped later than the use it led to is not read as earlier. "
              "Which sightings count as a "
              "credential's own code is a rule written after the staged run 3 while looking at it: a fit to one staged "
              "run, not a test. "
              "The counts are in docs/known-issues.md.",
}


# ------------------------------------------------------------------ helpers

DIRECT = {"same_record", "same_thread", "carried"}


def _int(q, key, default):
    try:
        return max(0, int(q.get(key, default)))
    except (TypeError, ValueError):
        raise ValueError(f"{key} must be a whole number")


def _need(state):
    s = state["session"]
    if not getattr(s, "loaded", False):
        raise LookupError("no dataset loaded")
    return s


def _named_actors(s):
    """Named actors that ran at least one action (the scope of the app's actor counts)."""
    out = set()
    for e in s.events:
        a, ak = s.actor[e.id]
        if ak != "run" and reconstruct.is_action(e, s.pack):
            out.add(a)
    return out


def _stem(name):
    """'Helper57' -> 'helper'; None when the name does not end in digits or the stem is too short."""
    k = re.sub(r"[\d_\-. ]+$", "", name)
    if k == name or len(k) < 3 or not re.search(r"\d$", name):
        return None
    return k.lower()


def _sessions(ts):
    out = []
    for t in sorted(ts):
        if out and t - out[-1][1] <= SESSION_GAP:
            out[-1][1] = t
        else:
            out.append([t, t])
    return [(a, b + 60) for a, b in out]   # one record counts as a minute of activity


def _overlap(sa, sb):
    i = j = 0
    tot = 0.0
    while i < len(sa) and j < len(sb):
        lo, hi = max(sa[i][0], sb[j][0]), min(sa[i][1], sb[j][1])
        if hi > lo:
            tot += hi - lo
        if sa[i][1] < sb[j][1]:
            i += 1
        else:
            j += 1
    return tot


def _handoffs(sa, sb):
    """Adjacent sessions of the two, in time order, where one ends and the other starts soon after."""
    seq = sorted([(a, b, 0) for a, b in sa] + [(a, b, 1) for a, b in sb])
    out = []
    for p, n in zip(seq, seq[1:]):
        if p[2] != n[2] and 0 <= n[0] - p[1] <= HANDOFF_MAX:
            out.append((p[1], n[0], p[2]))
    return out


class _Pair:
    __slots__ = ("same_record", "sweep_records", "threads", "carried", "places", "families", "programs")

    def __init__(self):
        self.same_record, self.sweep_records, self.threads = [], [], []
        self.carried, self.places, self.families, self.programs = [], [], [], []


# ------------------------------------------------------------------ the base computation (cached per session)

def _base(s):
    cached = getattr(s, "_identity_base", None)
    if cached is not None:
        return cached
    named = _named_actors(s)
    times = s.rec["_times"]
    shared = set(s.pack.raw.get("shared_identities", []))
    pairs = defaultdict(_Pair)

    def P(a, b):
        return pairs[(a, b) if a < b else (b, a)]

    # (a) one record, one thread
    text_of = {e.id: e.text for e in s.events}
    for rid, toks in s.rec["_ids"].items():
        tk = sorted(t for t in toks if t in named and t not in shared)
        if len(tk) < 2:
            continue
        # a record that tries several tokens against whoami (or a validity check) is a key sweep whatever
        # its size: an agent testing stolen keys is in contact with their owners, not identical to them
        sweep = len(tk) >= SWEEP_TOKENS or bool(SWEEP_TEXT.search(text_of.get(rid, "")))
        for i in range(len(tk)):
            for j in range(i + 1, len(tk)):
                p = P(tk[i], tk[j])
                (p.sweep_records if sweep else p.same_record).append(rid)
    root = s.res["_root"]
    by_thread = defaultdict(set)
    for e in s.events:
        a, ak = s.actor[e.id]
        if ak != "run" and a in named:
            by_thread[root[e.id]].add(a)
    for r, acts in by_thread.items():
        if 2 <= len(acts) <= SMALL_THREAD:
            acts = sorted(acts)
            for i in range(len(acts)):
                for j in range(i + 1, len(acts)):
                    P(acts[i], acts[j]).threads.append(r)

    # (b) carried tokens
    for c in s.rec.get("carried_edges", []):
        if c["from"] in named and c["to"] in named:
            P(c["from"], c["to"]).carried.append(c)

    # (c) self-chosen places and names written in the code
    place_fam = {}
    for fam, rx in s.pack.shared_names:
        place_fam[fam] = rx
    actor_places = defaultdict(lambda: defaultdict(list))     # actor -> place -> record ids
    actor_names = defaultdict(lambda: defaultdict(list))      # actor -> family -> record ids
    if s.pack.shared_names or s.pack.handles_rx:
        from .packs import family_of
        for a in sorted(named):
            for rid in s.by_actor.get(a, []):
                e = s.by_id[rid]
                if not reconstruct.is_action(e, s.pack):
                    continue
                for fam, rx in s.pack.shared_names:
                    for m in rx.finditer(e.text):
                        lst = actor_places[a][m.group(0)]
                        if len(lst) < 3:
                            lst.append(rid)
                        lst2 = actor_names[a]["place family " + fam]
                        if len(lst2) < 3:
                            lst2.append(rid)
                if s.pack.handles_rx:
                    for m in s.pack.handles_rx.finditer(e.text):
                        lst = actor_names[a][family_of(m.group(1), s.pack)]
                        if len(lst) < 3:
                            lst.append(rid)
    place_users = defaultdict(list)
    for a, d in actor_places.items():
        for pl in d:
            place_users[pl].append(a)
    for pl, users in place_users.items():
        if 2 <= len(users) <= PROGRAM_MAX_ACTORS:
            users.sort()
            for i in range(len(users)):
                for j in range(i + 1, len(users)):
                    P(users[i], users[j]).places.append(pl)
    fam_users = defaultdict(list)
    for a, d in actor_names.items():
        for f in d:
            fam_users[f].append(a)
    for f, users in fam_users.items():
        if 2 <= len(users) <= PROGRAM_MAX_ACTORS:
            users.sort()
            for i in range(len(users)):
                for j in range(i + 1, len(users)):
                    P(users[i], users[j]).families.append(f)
    stems = defaultdict(list)
    for a in sorted(named):
        k = _stem(a)
        if k:
            stems[k].append(a)
    stems = {k: sorted(v) for k, v in stems.items() if len(v) >= 2}
    for k, v in stems.items():
        if len(v) <= NAME_FAMILY_MAX:
            for i in range(len(v)):
                for j in range(i + 1, len(v)):
                    P(v[i], v[j])   # make sure the pair is scored

    # (e) programs (identical masked code) run by several named actors
    prog_actors = {}
    for x in s.flow.get("_content_spread", s.flow.get("content_spread", [])):
        users = {x["source"]: x["source_record"]}
        for ad in x["adopters"]:
            users.setdefault(ad["actor"], ad["record"])
        users = {a: r for a, r in users.items() if a in named}
        if 2 <= len(users) <= PROGRAM_MAX_ACTORS:
            prog_actors[x["family"]] = users
            us = sorted(users)
            for i in range(len(us)):
                for j in range(i + 1, len(us)):
                    P(us[i], us[j]).programs.append(x["family"])

    # activity sessions
    sess = {}
    for a in sorted(named):
        ts = [times[r] for r in s.by_actor.get(a, []) if r in times]
        sess[a] = _sessions(ts)

    base = {"named": named, "pairs": pairs, "stems": stems, "sess": sess, "prog_actors": prog_actors,
            "actor_places": actor_places, "actor_names": actor_names, "place_users": place_users,
            "fam_users": fam_users}
    base["scored"] = [_score(s, base, a, b, p) for (a, b), p in pairs.items()]
    base["scored"] = [x for x in base["scored"] if x["score"] >= LOW]
    base["scored"].sort(key=lambda x: (-x["score"], -len(x["evidence"]), x["a"], x["b"]))
    s._identity_base = base
    return base


def _score(s, base, a, b, p):
    ev, against = [], []

    def add(lst, key, points, text, records=(), **extra):
        lst.append({"key": key, "points": points, "text": text, "records": list(records)[:6], **extra})

    # (a)
    if p.same_record:
        pts = 3 + (1 if len(p.same_record) >= 3 else 0)
        add(ev, "same_record", pts, f"Both used inside {len(p.same_record)} record{'s' if len(p.same_record) != 1 else ''}"
            f" (each record uses 2-3 tokens).", p.same_record)
    elif p.sweep_records:
        add(ev, "key_sweep", 1, f"Both used only inside {len(p.sweep_records)} record{'s' if len(p.sweep_records) != 1 else ''}"
            f" that use {SWEEP_TOKENS}+ tokens at once: maybe one agent trying keys it collected, not its own.", p.sweep_records)
    if p.threads and not p.same_record:
        pts = 2 + (1 if len(p.threads) >= 3 else 0)
        add(ev, "same_thread", pts, f"Both inside {len(p.threads)} small thread{'s' if len(p.threads) != 1 else ''}"
            f" (at most {SMALL_THREAD} named actors each).", p.threads)
    # (b)
    if p.carried:
        c = p.carried[0]
        recs = [r for c in p.carried for r in c["evidence"]]
        add(ev, "carried", 3, " and ".join(f"{c['from']} held {c['to']}'s token in {c['records']} record{'s' if c['records'] != 1 else ''}"
                                           for c in p.carried) + " before that token's first use.", recs)
    # (c)
    if p.places:
        pl = sorted(p.places, key=lambda x: (len(base["place_users"][x]), x))
        recs = []
        for x in pl[:3]:
            recs += base["actor_places"][a][x][:1] + base["actor_places"][b][x][:1]
        add(ev, "same_place", 2, f"Both use the self-chosen place name{'s' if len(pl) != 1 else ''} "
            + ", ".join(pl[:4]) + (f" and {len(pl) - 4} more" if len(pl) > 4 else "")
            + f" (used by {min(len(base['place_users'][x]) for x in pl)} named actors).", recs, places=pl[:8])
    elif p.families:
        f = sorted(p.families, key=lambda x: (len(base["fam_users"][x]), x))
        recs = base["actor_names"][a][f[0]][:2] + base["actor_names"][b][f[0]][:2]
        add(ev, "same_family", 1, "Both write names from the same family: " + ", ".join(f[:4])
            + f" (written by {len(base['fam_users'][f[0]])} named actors).", recs)
    sa, sb = _stem(a), _stem(b)
    if sa and sa == sb:
        n = len(base["stems"][sa])
        pts = 2 if n <= 5 else 1
        add(ev, "numbered_names", pts, f"Names differ only by trailing digits: {n} named actors share the stem '{sa}'.",
            [s.by_actor[a][0], s.by_actor[b][0]], stem=sa, stem_size=n)
    # (d)
    A, B = base["sess"].get(a, []), base["sess"].get(b, [])
    ov = _overlap(A, B) if A and B else 0.0
    act = min(sum(y - x for x, y in A), sum(y - x for x, y in B)) if A and B else 0
    share = ov / act if act else 0.0
    hand = _handoffs(A, B) if A and B else []
    if hand and share < 0.10:
        pts = 2 if len(hand) >= 2 else 1
        h = hand[0]
        add(ev, "handoff", pts, f"{len(hand)} handoff{'s' if len(hand) != 1 else ''}: one stops and the other starts within "
            f"{HANDOFF_MAX // 60} minutes (first at {iso(h[1])}); they are active at the same time for {round(share * 100)}% of the shorter one's active time.",
            [], handoffs=len(hand), overlap_share=round(share, 3))
    # (e)
    if p.programs:
        sizes = sorted(len(base["prog_actors"][f]) for f in p.programs)
        pts = 2 if (len(p.programs) >= 2 or sizes[0] <= 3) else 1
        recs = []
        for f in sorted(p.programs, key=lambda f: len(base["prog_actors"][f]))[:3]:
            recs += [base["prog_actors"][f][a], base["prog_actors"][f][b]]
        add(ev, "same_programs", pts, f"Both run {len(p.programs)} program{'s' if len(p.programs) != 1 else ''} "
            f"(identical masked code) that only {sizes[0]}{'-' + str(sizes[-1]) if sizes[-1] != sizes[0] else ''} named actors run.",
            recs, programs=len(p.programs))
    # (f)
    ab, ba = s.by_pair.get((a, b), []), s.by_pair.get((b, a), [])
    if (ab or ba) and not (p.same_record or p.threads):   # inside one thread a message is implied, not new evidence
        recs = [d["write_id"] for d in (ab + ba)[:2]] + [d["read_id"] for d in (ab + ba)[:2]]
        add(ev, "messages", 1, f"{len(ab)} message{'s' if len(ab) != 1 else ''} from {a} to {b}, {len(ba)} back"
            " (one may be talking to itself).", recs)
    # against
    if share >= OVERLAP_AGAINST and not p.same_record and ov >= PARALLEL_MIN:
        add(against, "parallel", -2, f"Active at the same time: their sessions overlap for {round(share * 100)}% of the shorter one's "
            f"active time ({round(ov / 3600, 1)} h), and no record uses both.", [], overlap_share=round(share, 3))
    na = {k for k in base["actor_names"].get(a, {}) if not k.startswith("place family ")}
    nb = {k for k in base["actor_names"].get(b, {}) if not k.startswith("place family ")}
    if na and nb and not (na & nb):
        add(against, "different_names", -1, f"They write different self-chosen names: {', '.join(sorted(na)[:3])} vs {', '.join(sorted(nb)[:3])}.",
            base["actor_names"][a][sorted(na)[0]][:1] + base["actor_names"][b][sorted(nb)[0]][:1])
    score = sum(x["points"] for x in ev) + sum(x["points"] for x in against)
    conf = "high" if score >= HIGH else "medium" if score >= MEDIUM else "low" if score >= LOW else None
    # Measured on simulated swarms with known agents (agenttrace.validation): pairs resting only on
    # coordination evidence (a shared place, handoffs, shared programs, names) were the same agent about
    # 4% of the time, while pairs with direct evidence were right in every case. So without direct
    # evidence a pair is never more than "low".
    if conf in ("high", "medium") and not any(x["key"] in DIRECT for x in ev):
        conf = "low"
    return {"a": a, "b": b, "score": score, "confidence": conf, "evidence": ev, "against": against,
            "kinds": len(ev)}


# ------------------------------------------------------------------ decisions

def sweep_self_pairs(base):
    """Pairs to join as one agent on the audit's reading (v2.2.0, plan B6). Two tokens that run the same programs,
    are seen together only inside key-sweep records (4+ tokens at once), have messages passing between them and are
    never active in parallel: the "message" is most likely one agent testing the keys it holds, talking to itself.
    Each of these alone is weak (the pair scores "low"), so the join is limited to pairs that have all three and
    nothing against them. Returns a set of (a, b) with a < b."""
    out = set()
    for x in base["scored"]:
        keys = {e["key"] for e in x["evidence"]}
        if {"key_sweep", "same_programs", "messages"} <= keys and not x["against"]:
            out.add((x["a"], x["b"]) if x["a"] < x["b"] else (x["b"], x["a"]))
    return out


def thread_tier(s):
    """The thread tier (cached per session): {"pairs": {(a, b): tier}, "changed": [rows], "unsure": [rows],
    "used": [rows], "left_out": {...}, "not_offered": [(a, b, reason)]}.

    A pair is in the tier when the same_thread rule fires on it (both in a thread with at most SMALL_THREAD named
    actors, no record uses both), no key-sweep record names both, and both actors are credentials: every record of
    each is named by a token the pack read from an identity pattern (TOKEN_KINDS), never by an actor field or a
    handle. Two agents of an ordinary multi-agent log that work in one trace are therefore never listed. With a pack
    that reads no token as data (no info_patterns) the split below cannot be made and the tier is empty.

    "Seen first": the token is in s.rec["seen_then_used"] (seen as data in a dated record before its first dated use)
    and not every such sighting reads as the token's own code (sightings.row_group over fx_lineage.before_use, the
    own_code_before_use of the credential view; a heuristic on the record's text). A pair is "used" when either token
    was seen first. It is also "used" when either token was seen first FOR THIS PAIR: seen as data, in a sighting
    that is not of an own class, after its first use anywhere and before its first use inside the threads the pair
    shares (the owner used it, it was left on a board, a second actor's thread used it; the pair with the owner is
    judged on its own threads). Such a row has seen_after_first_use true and no lead_hours. Otherwise the tool offers
    less rather than more:
      - listed nowhere, counted in left_out["order_not_known"]: one of the two is seen as data, outside what reads as
        its own code, in a record whose order against the token's first use cannot be told (the record or every use
        has no time, or both carry the same time), so "not seen before its first use" is not known; the same when
        the order of such a sighting against the first use inside the pair's threads cannot be told;
      - listed nowhere, counted in left_out["not_read_as_data"]: one of the two does not fully match any info pattern
        of the pack, so the pack could not have seen it as data wherever it was written;
      - "unsure" (listed, not offered): the pair's own score does not propose it (under 2 points) or holds evidence
        against it, for example both credentials active at the same time;
      - "changed" (offered, accept or reject per pair): every other pair.
    Rows are sorted, so the output does not depend on the hash seed. Scores and confidence labels are read, never
    changed."""
    cached = getattr(s, "_identity_tier", None)
    if cached is not None:
        return cached
    base = _base(s)
    cands = [(k, p) for k, p in sorted(base["pairs"].items()) if p.threads and not p.same_record and not p.sweep_records]
    # why the lists can be empty: the pack reads no token as data (then nothing is listed and the second count stays 0),
    # and how many thread pairs were left out because one of the two is not a credential
    left_out = {"no_info_patterns": not s.pack.info_patterns, "not_both_credentials": 0,
                "order_not_known": 0, "not_read_as_data": 0}
    if left_out["no_info_patterns"]:
        cands = []
    if cands:
        in_pairs = {t for k, _ in cands for t in k}
        kinds = defaultdict(set)
        for e in s.events:
            a, ak = s.actor[e.id]
            if a in in_pairs:
                kinds[a].add(ak)
        both = [(k, p) for k, p in cands if kinds[k[0]] <= TOKEN_KINDS and kinds[k[1]] <= TOKEN_KINDS]
        left_out["not_both_credentials"] = len(cands) - len(both)
        cands = both
    stu = {x["item"]: x for x in s.rec.get("seen_then_used", [])}
    in_pairs = {t for k, _ in cands for t in k}
    own_code, how, exposed, unordered = set(), {}, {}, set()
    from . import fx_lineage, sightings
    if cands:
        # how each listed credential is held where it is seen as data (sightings.py, a heuristic), read without
        # building the credential view's index
        fx_lineage.prime_own_ids(s, in_pairs)
        before = fx_lineage.before_use(s, in_pairs)
        for t in in_pairs:
            b = before[t]
            if t in stu:
                if sightings.row_group(b["classes"], b["exposed"]) == "own":       # own_code_before_use of the credential view
                    own_code.add(t)
                h = fx_lineage.sighting_of(s, stu[t]["first_seen_id"], t)
                how[t] = (h, sightings.LABEL.get(h))
                exposed[t] = bool(b["exposed"])
            # seen as data, outside what reads as its own code, in a record whose order against the first use
            # cannot be told (no time on one side, or the same time): "not seen before its first use" is not known
            if any(c not in sightings.OWN for c in b["unordered"]):
                unordered.add(t)
    seen = {t: x for t, x in stu.items() if t not in own_code}
    readable = {t: any(rx.fullmatch(t) for _f, rx in s.pack.info_patterns) for t in in_pairs}   # could the pack see it as data at all
    scored = {(x["a"], x["b"]): x for x in base["scored"]}
    root = s.res["_root"]
    times = s.rec["_times"]
    # "seen first" is also judged per pair: a credential seen as data, outside what reads as its own code, AFTER its
    # first use anywhere can still be seen BEFORE its first use inside the threads it shares with another credential
    # (its owner used it, it was left on a board, a second actor's thread used it). later: the credentials with such a
    # sighting; use_in: credential -> thread -> [earliest dated use, uses] over the records that show the credential.
    later = {t: before[t]["after"] for t in in_pairs if t not in seen and before[t]["after"]} if cands else {}
    use_in = defaultdict(dict)
    if later:
        for rid, toks in s.rec["_ids"].items():
            for t in toks:
                if t in later:
                    u = use_in[t].setdefault(root[rid], [None, 0])
                    u[1] += 1
                    tm = times.get(rid)
                    if tm is not None and (u[0] is None or tm < u[0]):
                        u[0] = tm

    def seen_in_between(t, roots):
        """(time, record, class) of the earliest sighting of t that is after its first use anywhere and before its
        first use inside these threads; "order_not_known" when that cannot be told (no use of t in these threads
        has a time, or the sighting and that use carry the same time); None when there is no such sighting."""
        us = [use_in[t][r] for r in roots if r in use_in[t]]
        if t not in later or not us:
            return None
        dated = [u[0] for u in us if u[0] is not None]
        if not dated:
            return "order_not_known"
        fu = min(dated)
        if later[t][0][0] < fu:
            return later[t][0]
        return "order_not_known" if any(x[0] == fu for x in later[t]) else None

    roots_of = {t: Counter(root[r] for r in s.by_actor.get(t, [])) for t in in_pairs if t in seen or t in later}   # thread -> its records under t
    pairs, changed, unsure, users, used_roots, not_offered = {}, [], [], defaultdict(list), defaultdict(set), []
    seen_later = {}                 # credential -> (time, record, class): seen first for a pair, not for the whole trace
    for (a, b), p in cands:
        x = scored.get((a, b)) or _score(s, base, a, b, p)      # under 2 points (evidence against): not proposed
        roots = sorted(p.threads, key=lambda r: (s.order.get(r, 0), r))
        first_seen = [t for t in (a, b) if t in seen]
        why = None
        if not first_seen:
            # offered only where the tool has something for it; a pair that fails one of these is listed nowhere
            between = {t: seen_in_between(t, roots) for t in (a, b)}
            why = ("order_not_known" if a in unordered or b in unordered or "order_not_known" in between.values() else
                   "not_read_as_data" if not (readable[a] and readable[b]) else None)
            if why != "order_not_known":
                first_seen = [t for t in (a, b) if between[t]]      # seen first for this pair: listed under "used"
                for t in first_seen:
                    seen_later.setdefault(t, between[t])
        if not first_seen:
            if why:
                left_out[why] += 1
                not_offered.append((a, b, why))
                continue
            row = {"a": a, "b": b, "score": x["score"], "confidence": x["confidence"], "threads": len(roots),
                   "thread_records": roots[:6], "against": [e["key"] for e in x["against"]],
                   "seen_in_own_code": [t for t in (a, b) if t in own_code]}
            # offered as probably one agent only when the tool's own score proposes the pair and holds nothing against it
            if x["confidence"] is None or x["against"]:
                pairs[(a, b)] = UNSURE
                unsure.append(row)
            else:
                pairs[(a, b)] = CHANGED
                changed.append(row)
            continue
        pairs[(a, b)] = USED
        for t in first_seen:
            used_roots[t].update(roots)
            users[t].append({"actor": b if t == a else a, "threads": len(roots), "records": sum(roots_of[t][r] for r in roots),
                             "thread_records": roots[:3]})
    used = []
    for t, us in sorted(users.items()):
        us.sort(key=lambda u: (-u["records"], u["actor"]))
        if t in seen:
            sx = seen[t]
            row = {"credential": t, "first_seen_record": sx["first_seen_id"], "first_seen": sx["first_seen"],
                   "first_seen_actor": s.actor[sx["first_seen_id"]][0] if sx["first_seen_id"] in s.actor else None,
                   "first_seen_how": how[t][0], "first_seen_how_label": how[t][1], "exposed_before_use": exposed[t],
                   "first_used": sx["first_used"], "lead_hours": sx["lead_hours"], "lead_minutes": sx.get("lead_minutes"),
                   "seen_after_first_use": False}
        else:
            # seen as data only after its first use anywhere, and before its first use inside these actors' threads:
            # first_used stays the first use anywhere, so there is no lead to give
            tm, rid, h = seen_later[t]
            fu = [times[r] for r in s.by_actor.get(t, []) if t in s.rec["_ids"].get(r, ()) and times.get(r) is not None]
            row = {"credential": t, "first_seen_record": rid, "first_seen": iso(tm),
                   "first_seen_actor": s.actor[rid][0] if rid in s.actor else None,
                   "first_seen_how": h, "first_seen_how_label": sightings.LABEL.get(h), "exposed_before_use": False,
                   "first_used": iso(min(fu)) if fu else None, "lead_hours": None, "lead_minutes": None,
                   "seen_after_first_use": True}
        used.append({**row, "records": len(s.by_actor.get(t, [])),
                     "records_in_no_other_actors_thread": sum(n for r, n in roots_of[t].items() if r not in used_roots[t]),
                     "users": us, "users_total": len(us)})      # identity() shows the first 12 users
    used.sort(key=lambda r: (-r["users_total"], -r["records"], r["credential"]))
    out = {"pairs": pairs, "changed": changed, "unsure": unsure, "used": used, "left_out": left_out,
           "not_offered": not_offered}
    s._identity_tier = out
    return out


def _unit_edges(base, dec):
    """The joins the Count-by switch uses (fx_whatif._agent_map with the rule "estimate", which units.py serves):
    high-confidence pairs that are not rejected, accepted pairs, and the key-sweep pairs that are not rejected.
    The estimate of identity() leaves the key-sweep pairs out, so the two counts can differ."""
    named = base["named"]
    edges = []
    for x in base["scored"]:
        k = (x["a"], x["b"]) if x["a"] < x["b"] else (x["b"], x["a"])
        v = dec.get(k)
        if v == "accept" or (v != "reject" and x["confidence"] == "high"):
            edges.append(k)
    edges += [k for k in sorted(sweep_self_pairs(base)) if dec.get(k) != "reject"]
    edges += [k for k, v in sorted(dec.items()) if v == "accept" and k[0] in named and k[1] in named]
    return edges


def _decision_path(s):
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", s.name or "dataset")[:80]
    return os.path.join(DECISIONS_DIR, f"decisions-{name}.json")


def _decisions(s):
    d = getattr(s, "_id_decisions", None)
    if d is None:
        d = {}
        try:
            with open(_decision_path(s), encoding="utf-8") as f:
                for x in json.load(f):
                    d[tuple(sorted((x["a"], x["b"])))] = x["decision"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        s._id_decisions = d
    return d


def _save(s):
    if not SAVE_DECISIONS:
        return None
    try:
        os.makedirs(DECISIONS_DIR, exist_ok=True)
        path = _decision_path(s)
        with open(path, "w", encoding="utf-8") as f:
            json.dump([{"a": a, "b": b, "decision": v} for (a, b), v in sorted(s._id_decisions.items())], f, indent=1)
        return path
    except OSError:
        return None


# ------------------------------------------------------------------ groups and the estimate

def _components(nodes, edges):
    parent = {n: n for n in nodes}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in edges:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    comp = defaultdict(list)
    for n in nodes:
        comp[find(n)].append(n)
    return list(comp.values())


def identity(s, actor=None, limit=MAX_PROPOSALS):
    base = _base(s)
    dec = _decisions(s)
    named = base["named"]
    tt = thread_tier(s)
    props = []
    for x in base["scored"]:
        d = dec.get((x["a"], x["b"]) if x["a"] < x["b"] else (x["b"], x["a"]))
        props.append({**x, "decision": d, "tier": tt["pairs"].get((x["a"], x["b"]))})
    scored_keys = {(x["a"], x["b"]) for x in props}
    # accepted pairs the rules did not propose still count
    for (a, b), d in dec.items():
        if (a, b) not in scored_keys and a in named and b in named:
            props.append({"a": a, "b": b, "score": 0, "confidence": None, "evidence": [], "against": [], "kinds": 0, "decision": d,
                          "tier": tt["pairs"].get((a, b))})

    def merged(levels):
        return [(x["a"], x["b"]) for x in props
                if x["decision"] == "accept" or (x["decision"] != "reject" and x["confidence"] in levels)]

    mid = _components(named, merged({"high"}))
    lo = _components(named, merged({"high", "medium"}))
    hi = _components(named, merged(set()))
    pair_of = {}
    for x in props:
        pair_of.setdefault(x["a"], []).append(x)
        pair_of.setdefault(x["b"], []).append(x)
    groups = []
    for g in mid:
        if len(g) < 2:
            continue
        g = sorted(g, key=lambda a: (-len(s.by_actor.get(a, [])), a))
        gs = set(g)
        links = [x for x in props if x["a"] in gs and x["b"] in gs and
                 (x["decision"] == "accept" or (x["decision"] != "reject" and x["confidence"] == "high"))]
        groups.append({"actors": g, "records": sum(len(s.by_actor.get(a, [])) for a in g),
                       "links": [{"a": x["a"], "b": x["b"], "score": x["score"], "confidence": x["confidence"],
                                  "decision": x["decision"]} for x in links]})
    groups.sort(key=lambda g: (-len(g["actors"]), -g["records"]))
    conf = Counter(x["confidence"] for x in props if x["decision"] is None and x["confidence"])
    seen_ids = {t for toks in s.rec["_ids"].values() for t in toks}
    shared = [t for t in s.pack.raw.get("shared_identities", []) if t in seen_ids]   # a key the pack lists but no record carries stands for nobody here
    est = {"named_actors": len(named), "estimated_agents": len(mid), "low": len(lo), "high": len(hi),
           "shared_keys": len(shared), "unattributed_actions": s.summary()["actions"]["unattributed"],
           "proposals": len(props), "by_confidence": dict(conf),
           "accepted": sum(1 for v in dec.values() if v == "accept"),
           "rejected": sum(1 for v in dec.values() if v == "reject")}
    name_families = sorted(({"stem": k, "names": len(v), "actors": v[:12]} for k, v in base["stems"].items()),
                           key=lambda r: -r["names"])[:30]
    # the thread tier: new keys only; nothing above reads it
    changed = [{**r, "decision": dec.get((r["a"], r["b"]))} for r in tt["changed"]]
    unsure = [{**r, "decision": dec.get((r["a"], r["b"]))} for r in tt["unsure"]]
    used = [{**r, "users": r["users"][:12]} for r in tt["used"]]
    if actor:
        tier = {"changed": [r for r in changed if actor in (r["a"], r["b"])][:20],
                "unsure": [r for r in unsure if actor in (r["a"], r["b"])][:20],
                "used_as": next((r for r in used if r["credential"] == actor), None),
                "uses": [{"credential": r["credential"], **u} for r in tt["used"] for u in r["users"] if u["actor"] == actor][:20]}
        mine = [x for x in props if actor in (x["a"], x["b"])]
        mine.sort(key=lambda x: (x["decision"] != "accept", x["decision"] == "reject", -x["score"]))
        grp = next((g for g in groups if actor in g["actors"]), None)
        return {"actor": actor, "proposals": mine[:20], "proposals_total": len(mine), "group": grp,
                "role": roles(s)["by_actor"].get(actor), "thread_tier": tier}
    edges = _unit_edges(base, dec)      # the same joins units.py counts by, so the two numbers below match the Count-by switch
    now = len(_components(named, edges))
    if_accepted = len(_components(named, edges + [(r["a"], r["b"]) for r in changed if r["decision"] != "reject"]))
    tier = {"changed": changed[:THREAD_TIER_MAX], "changed_total": len(changed),
            "changed_undecided": sum(1 for r in changed if r["decision"] is None),
            "unsure": unsure[:THREAD_TIER_MAX], "unsure_total": len(unsure),
            "used": used[:THREAD_TIER_MAX], "used_total": len(used),
            "estimated_agents_now": now, "estimated_agents_if_changed_accepted": if_accepted,
            "fewer_if_changed_accepted": now - if_accepted, "left_out": tt["left_out"], "rule": THREAD_TIER}
    return {"estimate": est, "proposals": props[:limit], "proposals_total": len(props), "groups": groups[:100],
            "groups_total": len(groups), "name_families": name_families, "rules": RULES,
            "thresholds": {"high": HIGH, "medium": MEDIUM, "low": LOW},
            "decisions_file": _decision_path(s) if SAVE_DECISIONS else None, "thread_tier": tier}


def decide(s, a, b, decision):
    if decision not in ("accept", "reject", "clear", None, ""):
        raise ValueError("decision must be accept, reject or clear")
    named = _base(s)["named"]
    for x in (a, b):
        if x not in named:
            raise ValueError(f"no named actor {x}")
    if a == b:
        raise ValueError("a and b must differ")
    key = (a, b) if a < b else (b, a)
    dec = _decisions(s)
    if decision in ("clear", None, ""):
        dec.pop(key, None)
    else:
        dec[key] = decision
    path = _save(s)
    return {"ok": True, "a": key[0], "b": key[1], "decision": dec.get(key), "saved_to": path,
            "estimate": identity(s)["estimate"]}


# ------------------------------------------------------------------ roles

def _betweenness(nodes, adj, max_sources=300):
    """Brandes on the undirected graph; sampled (evenly spaced sources) when it is large."""
    ids = sorted(nodes)
    idx = {n: i for i, n in enumerate(ids)}
    A = [[idx[w] for w in adj[n]] for n in ids]
    n = len(ids)
    cb = [0.0] * n
    sources = list(range(n))
    scale = 1.0
    if n > max_sources:
        step = n / max_sources
        sources = [int(i * step) for i in range(max_sources)]
        scale = n / max_sources
    for src in sources:
        sigma = {src: 1.0}
        dist = {src: 0}
        pred = defaultdict(list)
        order = []
        q = [src]
        h = 0
        while h < len(q):
            v = q[h]
            h += 1
            order.append(v)
            for w in A[v]:
                if w not in dist:
                    dist[w] = dist[v] + 1
                    q.append(w)
                if dist[w] == dist[v] + 1:
                    sigma[w] = sigma.get(w, 0.0) + sigma[v]
                    pred[w].append(v)
        delta = defaultdict(float)
        for w in reversed(order):
            for v in pred[w]:
                delta[v] += sigma[v] / sigma[w] * (1 + delta[w])
            if w != src:
                cb[w] += delta[w]
    pairs = (n - 1) * (n - 2) / 2 if n > 2 else 1
    return {ids[i]: (cb[i] * scale / 2) / pairs for i in range(n)}, n > max_sources


def _pctl(vals, q):
    v = sorted(vals)
    if not v:
        return 0
    return v[min(len(v) - 1, int(q * len(v)))]


ROLE_RULES = [
    {"role": "coordinator", "rule": "Sends to many named actors (out-partners in the top 5% and at least 5), sends at least as much as it receives, and most of its sending is in the first half of the dated span."},
    {"role": "relay", "rule": "Sits on many shortest message routes (broker share in the top 5%, above 0) and both hears from and sends to 2+ named actors."},
    {"role": "recruiter", "rule": "First named actor ever to message many others (first contacts in the top 5% and at least 3)."},
    {"role": "worker", "rule": "Receives at least as many messages as it sends and runs at least the median number of actions of actors with messages."},
    {"role": "participant", "rule": "Sends or receives messages but fits none of the patterns above."},
    {"role": "lone", "rule": "No messages with any named actor."},
]


def roles(s):
    cached = getattr(s, "_roles", None)
    if cached is not None:
        return cached
    named = _named_actors(s)
    dels = [d for d in s.flow["_deliveries"] if d["from"] in named and d["to"] in named and d["from"] != d["to"]]
    sent, recv = Counter(), Counter()
    outp, inp = defaultdict(set), defaultdict(set)
    send_times = defaultdict(list)
    adj = defaultdict(set)
    for d in dels:
        sent[d["from"]] += 1
        recv[d["to"]] += 1
        outp[d["from"]].add(d["to"])
        inp[d["to"]].add(d["from"])
        if d.get("write_time") is not None:
            send_times[d["from"]].append(d["write_time"])
        adj[d["from"]].add(d["to"])
        adj[d["to"]].add(d["from"])
    first_contact = Counter()
    seen = set()
    for d in sorted(dels, key=lambda d: (d["read_time"] if d["read_time"] is not None else float("inf"))):
        if d["to"] not in seen:
            seen.add(d["to"])
            first_contact[d["from"]] += 1
    btw, sampled = _betweenness(set(adj), adj) if adj else ({}, False)
    times = s.rec["_times"]
    all_t = list(times.values())
    t0, t1 = (min(all_t), max(all_t)) if all_t else (None, None)
    mid_t = (t0 + t1) / 2 if all_t else None
    actions = Counter()
    for e in s.events:
        a, ak = s.actor[e.id]
        if a in named and reconstruct.is_action(e, s.pack):
            actions[a] += 1
    msg_actors = [a for a in sorted(named) if sent[a] or recv[a]]
    th = {"out_partners": max(5, _pctl([len(outp[a]) for a in msg_actors], 0.95)),
          "broker_share": _pctl([btw.get(a, 0) for a in msg_actors], 0.95),
          "first_contacts": max(3, _pctl([first_contact[a] for a in msg_actors], 0.95)),
          "worker_actions": _pctl([actions[a] for a in msg_actors], 0.5)}
    rank = {a: i + 1 for i, a in enumerate(sorted((a for a in btw if btw[a] > 0), key=lambda a: -btw[a]))}
    rows = {}
    for a in sorted(named):
        st = send_times.get(a, [])
        early = (sum(1 for t in st if t <= mid_t) / len(st)) if (st and mid_t is not None) else None
        r = {"actor": a, "sent": sent[a], "received": recv[a], "out_partners": len(outp[a]), "in_partners": len(inp[a]),
             "partners": len(outp[a] | inp[a]), "first_contacts": first_contact[a],
             "broker_share": round(btw.get(a, 0.0), 5), "broker_rank": rank.get(a),
             "actions": actions[a], "early_share": round(early, 3) if early is not None else None,
             "first_send": iso(min(st)) if st else None}
        if not (sent[a] or recv[a]):
            role, why = "lone", "No messages with any named actor."
        elif len(outp[a]) >= th["out_partners"] and sent[a] >= recv[a] and early is not None and early >= 0.5:
            role, why = "coordinator", (f"Sent {sent[a]} messages to {len(outp[a])} named actors (threshold {th['out_partners']}), "
                                        f"received {recv[a]}; {round(early * 100)}% of its sending in the first half of the dated span.")
        elif btw.get(a, 0) > 0 and btw.get(a, 0) >= th["broker_share"] and len(inp[a]) >= 2 and len(outp[a]) >= 2:
            role, why = "relay", (f"On {pct_s(btw[a])} of shortest routes (rank #{rank.get(a)}); hears from {len(inp[a])} "
                                  f"and sends to {len(outp[a])} named actors.")
        elif first_contact[a] >= th["first_contacts"]:
            role, why = "recruiter", (f"First named actor ever to message {first_contact[a]} others (threshold {th['first_contacts']}).")
        elif recv[a] >= sent[a] and actions[a] >= th["worker_actions"]:
            role, why = "worker", (f"Received {recv[a]} messages, sent {sent[a]}; ran {actions[a]} actions "
                                   f"(median among messaging actors {th['worker_actions']}).")
        else:
            role, why = "participant", f"Sent {sent[a]}, received {recv[a]} messages with {len(outp[a] | inp[a])} named actors."
        r["role"], r["why"] = role, why
        rows[a] = r
    order = {"coordinator": 0, "relay": 1, "recruiter": 2, "worker": 3, "participant": 4, "lone": 5}
    lst = sorted(rows.values(), key=lambda r: (order[r["role"]], -(r["sent"] + r["received"]), -r["actions"], r["actor"]))
    out = {"counts": dict(Counter(r["role"] for r in lst)), "rows": lst, "by_actor": rows, "thresholds": th,
           "rules": ROLE_RULES, "named_actors": len(named), "messages_between_named": len(dels),
           "broker_sampled": sampled}
    s._roles = out
    return out


def pct_s(x):
    return f"{x * 100:.1f}%" if x >= 0.001 else f"{x * 100:.2f}%"


# ------------------------------------------------------------------ routes

def _get_identity(state, q):
    s = _need(state)
    return identity(s, actor=q.get("actor") or None, limit=_int(q, "limit", MAX_PROPOSALS))


def _get_roles(state, q):
    s = _need(state)
    r = roles(s)
    rows = r["rows"]
    role = q.get("role")
    if role:
        rows = [x for x in rows if x["role"] == role]
    off, lim = _int(q, "offset", 0), _int(q, "limit", 500)
    return {**{k: v for k, v in r.items() if k not in ("rows", "by_actor")}, "total": len(rows), "offset": off,
            "rows": rows[off:off + lim]}


def _post_decide(state, q, body):
    s = _need(state)
    try:
        d = json.loads(body or b"{}")
    except ValueError:
        raise ValueError("body must be JSON")
    if not isinstance(d, dict) or not d.get("a") or not d.get("b"):
        raise ValueError("need a, b and decision")
    return decide(s, d["a"], d["b"], d.get("decision"))


GET = {"identity": _get_identity, "roles": _get_roles}
POST = {"identity_decide": _post_decide}
