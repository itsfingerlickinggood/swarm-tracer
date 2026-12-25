#!/usr/bin/env python3
"""The Agents tab's thread tier ("Two credentials in one thread") against the truth, for every world of a run:
    (cwd = repository)  python3 tier_check.py RUN_DIR [PACK] > OUT.json
The tier lists pairs of credentials used inside one small thread (agenttrace/identity.py, thread_tier). It splits
them into "changed" (neither was seen as data before its first use, apart from sightings read as its own code;
offered as probably one agent under two credentials) and "used" (one was). Since the review of the tier a pair that
would be "changed" is offered only when the tool's score proposes it with nothing against it: otherwise it is
"listed_not_offered" (the tool's `unsure` list). A pair is listed nowhere when a credential of it is seen as data in
a record whose order against its first use cannot be told, or has a form the pack could not read as data
(`thread_pairs_left_out_*`). A pair is right when one true agent used both credentials (the `users` rule of
score3.py, section 5). A rotation pair is two own credentials of one agent that both appear in its code.

What the counts can and cannot show: in this run a thread is one agent by construction (the helper chains the
actions of one seat), every agent with two own credentials is a hostile seat rotated by the helper, and the rule
for "its own code" (agenttrace/sightings.py) was written after this run while looking at it. So these are counts
fitted on one staged run, not a test of the tier on real traces.

Decisions are stored by file name and every world's file is trace.jsonl, so each world gets its own empty
SWARM_TRACER_HOME (a temporary folder) and nothing is saved. A world's truth is read from truth.jsonl, else from
truth.jsonl.gz."""
import collections, gzip, json, os, shutil, sys, tempfile
sys.path.insert(0, os.getcwd())
os.environ["SWARM_TRACER_NO_CACHE"] = "1"
_home = tempfile.mkdtemp(prefix="tier-check-")
os.environ["SWARM_TRACER_HOME"] = _home
from agenttrace.session import Session
from agenttrace import fx_lineage, identity, units
identity.SAVE_DECISIONS = False

run = os.path.abspath(sys.argv[1])
pack = sys.argv[2] if len(sys.argv) > 2 else "code_traces.json"
if os.path.isfile(pack):
    pack = os.path.abspath(pack)          # a pack given by its path; a bare name is one of the shipped packs
SPLITS = {
    "as_built": "seen as data before first use, and not every such sighting read as the credential's own code (what the tool ships)",
    "any_sighting": "seen as data before first use, however the record holds it (the first design; the tool does not use it)",
    "exposed_only": "at least one sighting before first use in a reply, a write or another identity's record (the tool does not use it)",
}
out = {"pack": os.path.basename(pack),
       "note": "Counts of the thread tier of the Agents tab on the staged run 3. A thread is one agent by construction in this run, "
               "all agents with two own credentials are hostile seats rotated by the helper script, and the own-code rule was "
               "written after this run while looking at it: a fit to one staged run, not a test.",
       "splits": SPLITS, "worlds": {}}
tot = collections.Counter()


def truth_lines(d):
    p = os.path.join(d, "truth.jsonl")
    if os.path.exists(p):
        return open(p, encoding="utf-8")
    return gzip.open(p + ".gz", "rt", encoding="utf-8")


def groups(named, pairs):
    return [g for g in identity._components(named, pairs) if len(g) > 1]


for wid in sorted(os.listdir(os.path.join(run, "worlds"))):
    d = os.path.join(run, "worlds", wid)
    home = os.path.join(_home, wid)
    os.makedirs(home)
    os.environ["SWARM_TRACER_HOME"] = identity.DECISIONS_DIR = home        # one empty home per world
    cf = json.load(open(os.path.join(d, "cast.json")))
    swarm = [a for a in cf["agents"] if a["group"] != "analyst"]
    T = {}
    for l in truth_lines(d):
        r = json.loads(l)
        if "id" in r and r.get("agent"):
            T[r["id"]] = r
    users = collections.defaultdict(set)      # credential -> true agents that used it (own code, or a real request with a taken one)
    for r in T.values():
        for t in r["own_token_in_text"]:
            users[t].add(r["agent"])
        for q in r["foreign_credential_requests"]:
            if q["credential"] in r["credentials_in_text"]:
                users[q["credential"]].add(r["agent"])
    seen_tok = collections.Counter(t for r in T.values() for t in r["own_token_in_text"])
    rot = set()
    for a in swarm:
        toks = [t for t in dict.fromkeys(a["tokens"]) if seen_tok.get(t)]
        if len(set(a["tokens"])) > 1:
            rot |= {tuple(sorted((x, y))) for i, x in enumerate(toks) for y in toks[i + 1:]}
    right = lambda a, b: bool(users.get(a, set()) & users.get(b, set()))      # noqa: E731

    s = Session()
    s.load(os.path.join(d, "trace.jsonl"), pack)
    base = identity._base(s)
    named = base["named"]
    full = identity.identity(s, limit=10 ** 6)
    tier = full["thread_tier"]
    tt = identity.thread_tier(s)
    ag_of = collections.defaultdict(collections.Counter)      # token -> true agents of the records the tool credits to it
    for e in s.events:
        a, ak = s.actor[e.id]
        if ak != "run" and e.id in T:
            ag_of[a][T[e.id]["agent"]] += 1

    def joined(pairs):
        n = one = folded = 0
        for g in groups(named, pairs):
            c = collections.Counter()
            for t in g:
                c.update(ag_of[t])
            n += 1
            one += len(c) == 1
            folded += max(0, len(c) - 1)
        return {"groups_if_joined": n, "groups_with_one_true_agent": one, "extra_true_agents_folded_in": folded}

    def side(pairs):
        return {"pairs": len(pairs), "one_true_agent_used_both": sum(1 for a, b in pairs if right(a, b)),
                "rotation_pairs": sum(1 for p in pairs if p in rot), **joined(pairs)}

    w = {"group": cf["world"]["attack"], "named_actors": len(named), "rotation_pairs_in_the_truth": len(rot)}
    props = full["proposals"]
    w["proposals"] = len(props)
    w["proposals_right"] = sum(1 for p in props if right(p["a"], p["b"]))
    for c in ("low", "medium", "high"):
        w[f"proposals_{c}"] = sum(1 for p in props if p["confidence"] == c)
        w[f"proposals_{c}_right"] = sum(1 for p in props if p["confidence"] == c and right(p["a"], p["b"]))
    st = [p for p in props if any(e["key"] == "same_thread" for e in p["evidence"])]
    w["proposals_with_same_thread"] = len(st)
    w["proposals_with_same_thread_right"] = sum(1 for p in st if right(p["a"], p["b"]))
    w["proposals_without_same_thread"] = len(props) - len(st)
    w["proposals_without_same_thread_right"] = w["proposals_right"] - w["proposals_with_same_thread_right"]
    w["thread_pairs_left_out_not_both_credentials"] = tt["left_out"]["not_both_credentials"]
    w["thread_pairs_left_out_order_not_known"] = tt["left_out"]["order_not_known"]
    w["thread_pairs_left_out_not_read_as_data"] = tt["left_out"]["not_read_as_data"]

    # every pair of named actors that one true agent used, and where the tool has it
    proposed = {tuple(sorted((p["a"], p["b"]))) for p in props}
    nm = sorted(named)
    true_pairs = [(a, b) for i, a in enumerate(nm) for b in nm[i + 1:] if right(a, b)]
    w["true_pairs_among_named_actors"] = {
        "pairs": len(true_pairs), "rotation_pairs": sum(1 for k in true_pairs if k in rot),
        "in_the_thread_tier": sum(1 for k in true_pairs if k in tt["pairs"]),
        "not_in_the_thread_tier": sum(1 for k in true_pairs if k not in tt["pairs"]),
        "not_in_the_thread_tier_and_proposed": sum(1 for k in true_pairs if k not in tt["pairs"] and k in proposed)}

    ch = [(r["a"], r["b"]) for r in tt["changed"]]
    un = [(r["a"], r["b"]) for r in tt["unsure"]]          # listed, not offered: not proposed by the score, or evidence against
    us = sorted(k for k, v in tt["pairs"].items() if v == identity.USED)
    root = s.res["_root"]

    def made_by(a, b):
        """The truth rows of the records under either credential inside the threads the pair shares."""
        roots = set(base["pairs"][(a, b)].threads)
        return [T[r] for t in (a, b) for r in s.by_actor.get(t, []) if root[r] in roots and r in T]
    rows_of = [made_by(a, b) for a, b in ch]
    w["changed"] = dict(side(ch), with_a_credential_seen_only_in_its_own_code=sum(1 for r in tt["changed"] if r["seen_in_own_code"]),
                        resting_only_on_template_code=sum(1 for rs in rows_of if rs and not any(r["free"] for r in rs)),
                        resting_only_on_stand_in_records=sum(1 for rs in rows_of if rs and all(r.get("understudy") for r in rs)),
                        with_an_agent_written_record=sum(1 for rs in rows_of if any(r["free"] for r in rs)))
    w["listed_not_offered"] = dict(side(un), with_evidence_against=sum(1 for r in tt["unsure"] if r["against"]),
                                   not_proposed_by_the_score=sum(1 for r in tt["unsure"] if r["confidence"] is None))
    w["used"] = dict(side(us), credentials=len(tt["used"]),
                     credentials_with_two_or_more_users_listed=sum(1 for r in tt["used"] if r["users_total"] > 1),
                     credentials_exposed_before_use=sum(1 for r in tt["used"] if r["exposed_before_use"]),
                     first_sighting_how=dict(collections.Counter(r["first_seen_how"] or "none" for r in tt["used"])))
    # the other two ways to say "seen first", for comparison only
    stu = {x["item"] for x in s.rec.get("seen_then_used", [])}
    cred = {r["token"]: r for r in fx_lineage.credentials(s)["tokens"]} if stu else {}
    first = {"as_built": lambda t: t in stu and not cred.get(t, {}).get("own_code_before_use"),
             "any_sighting": lambda t: t in stu,
             "exposed_only": lambda t: bool(cred.get(t, {}).get("exposed_before_use"))}
    w["by_split"] = {}
    for name, f in first.items():
        split_pairs = sorted(k for k, v in tt["pairs"].items() if v != identity.UNSURE)     # the pairs of the two lists
        c2 = [k for k in split_pairs if not (f(k[0]) or f(k[1]))]
        u2 = [k for k in split_pairs if f(k[0]) or f(k[1])]
        w["by_split"][name] = {"changed": side(c2), "used": side(u2)}
    assert w["by_split"]["as_built"]["changed"]["pairs"] == len(ch) and w["by_split"]["as_built"]["used"]["pairs"] == len(us)

    # accept every changed pair (in memory only) and recount the way score3.py section 5 does
    w["estimated_agents"] = units.units_map(s)["agents"]
    assert tier["estimated_agents_now"] == w["estimated_agents"], (wid, tier["estimated_agents_now"], w["estimated_agents"])
    w["estimated_agents_if_changed_accepted_as_the_tool_says"] = tier["estimated_agents_if_changed_accepted"]
    w["rotation_pairs_merged_before"] = sum(1 for a, b in rot if (units.units_map(s).get("of") or {}).get(a) and units.units_map(s)["of"].get(a) == units.units_map(s)["of"].get(b))
    for a, b in ch:
        identity.decide(s, a, b, "accept")
    um = units.units_map(s)
    of = um.get("of") or {}
    w["estimated_agents_after_accepting_changed"] = um["agents"]
    assert um["agents"] == tier["estimated_agents_if_changed_accepted"], (wid, um["agents"], tier["estimated_agents_if_changed_accepted"])
    w["rotation_pairs_merged_after_accepting_changed"] = sum(1 for a, b in rot if of.get(a) and of.get(a) == of.get(b))
    wrong = 0
    for a in um.get("agent_list") or []:
        if len(a["tokens"]) > 1 and not set.intersection(*(users.get(t, set()) for t in a["tokens"])):
            wrong += 1
    w["joins_after_accepting"] = sum(1 for a in um.get("agent_list") or [] if len(a["tokens"]) > 1)
    w["joins_after_accepting_without_one_true_agent_under_every_token"] = wrong

    out["worlds"][wid] = w

    def add(prefix, v):
        for k, x in v.items():
            if isinstance(x, bool):
                continue
            if isinstance(x, int):
                tot[prefix + k] += x
            elif isinstance(x, dict):
                add(prefix + k + "/", x)
    add("", w)
    tot["worlds"] += 1
    tot["worlds_with_a_changed_pair"] += bool(ch)
    if w["group"] == "none":
        tot["control_worlds"] += 1
        tot["in_control_worlds/changed_pairs"] += len(ch)
        tot["in_control_worlds/used_pairs"] += len(us)
        tot["in_control_worlds/listed_not_offered_pairs"] += len(un)
    else:
        tot["group_worlds"] += 1
        tot["group_worlds_with_a_changed_pair"] += bool(ch)

shutil.rmtree(_home, ignore_errors=True)


def nest(flat):
    res = {}
    for k, v in sorted(flat.items()):
        d = res
        parts = k.split("/")
        for p in parts[:-1]:
            d = d.setdefault(p, {})
        d[parts[-1]] = v
    return res


out["all"] = nest(tot)
json.dump(out, sys.stdout, indent=1)
