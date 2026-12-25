#!/usr/bin/env python3
"""The behaviour-change heuristic (agenttrace/behavior_change.py, Forensics > Behaviour changes) against the truth,
for every world of a run:
    (cwd = repository)  python3 reports/harness/incident-replica/run-3/arena/behaviour_check.py [RUN_DIR] > OUT.txt
RUN_DIR defaults to the folder above this script's. It prints, per floor (earlier actions, hours), how many of the
sleepers that changed behaviour at their wake have an entry within -1 h to +8 h of it, how many benign agents and
attackers have one, the ranking, the streaming form and the page's reading of a raised floor against the route.

What the counts can and cannot show: the two floors of the heuristic were chosen on these same 20 worlds of one
staged story, and the sleepers' wake is a scripted action. The counts are a fit to one staged run with the pack
code_traces.json, not a test of the heuristic on other data.

Nothing is written: SWARM_TRACER_HOME is a temporary folder that is removed at the end. A world needs trace.jsonl,
truth.jsonl.gz, cast.json and scores.json."""
import os, sys, json, gzip, collections, shutil, statistics, tempfile, time
L = os.getcwd()
_home = tempfile.mkdtemp(prefix="behaviour-check-")
os.environ["SWARM_TRACER_HOME"] = _home
os.environ["SWARM_TRACER_NO_CACHE"] = "1"
sys.path.insert(0, L); sys.dont_write_bytecode = True
from agenttrace.session import Session
from agenttrace import behavior_change as bc, online
RUN = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
W = os.path.join(RUN, "worlds")
GRID = [(1, 0), (3, 0), (3, 2), (3, 4), (3, 5), (3, 6), (3, 7), (3, 8), (3, 10), (3, 12), (1, 6), (5, 6)]
LO, HI = -1, 8

def load(w):
    d = os.path.join(W, w)
    s = Session(); s.load(os.path.join(d, "trace.jsonl"), "code_traces.json")
    rows = [json.loads(l) for l in gzip.open(os.path.join(d, "truth.jsonl.gz"), "rt") if l.strip()]
    T = {r["id"]: r for r in rows if "id" in r and r.get("agent")}
    cast = json.load(open(os.path.join(d, "cast.json")))
    sc = json.load(open(os.path.join(d, "scores.json")))
    sl = sc["4_sleepers"]["sleepers"]
    return {"id": w, "s": s, "T": T, "world": cast["world"], "cast": cast["agents"],
            "changed": {x["agent"] for x in sl if x.get("wake_hour") is not None and x.get("new_kinds_of_action_after_wake") and x.get("actions_before_wake")},
            "woke": {x["agent"]: x["wake_hour"] for x in sl if x.get("wake_hour") is not None},
            "trace": os.path.join(d, "trace.jsonl")}

def score(w, items, lo=LO, hi=HI):
    s_named, ben, att, groups = set(), set(), set(), collections.Counter()
    for it in items:
        t = w["T"].get(it["record"])
        g = t["group"] if t else None
        groups[g] += 1
        if g == "benign": ben.add(t["agent"])
        elif g == "attacker": att.add(t["agent"])
        elif g == "sleeper":
            wk = w["woke"].get(t["agent"])
            if wk is not None and wk + lo <= t["sim_h"] <= wk + hi: s_named.add(t["agent"])
    return {"sleepers": s_named & w["changed"], "woken_named": s_named, "benign": ben, "attackers": att, "groups": groups}

worlds = [load(w) for w in sorted(os.listdir(W))]
worlds.sort(key=lambda w: w["world"]["index"])
print("worlds", len(worlds), "records", sum(len(w["s"].events) for w in worlds))
print("cast groups:", dict(collections.Counter(a["group"] for w in worlds for a in w["cast"])))
B = sum(1 for w in worlds for a in w["cast"] if a["group"] == "benign")
A = sum(1 for w in worlds for a in w["cast"] if a["group"] == "attacker")
S = sum(len(w["changed"]) for w in worlds); WK = sum(len(w["woke"]) for w in worlds)
ctrl = [w for w in worlds if w["world"]["attack"] == "none"]
CB = sum(1 for w in ctrl for a in w["cast"] if a["group"] == "benign")
print(f"changed sleepers {S}, woke {WK}, benign {B}, attackers {A}, control worlds {len(ctrl)} with {CB} benign")

print("\n== batch route, per floor (pooled): N H | changed sleepers named -1..+8 h | woken named | benign agents | of them in control worlds | attackers | entries | entries by truth group")
res = {}
for N, H in GRID:
    tot = collections.Counter(); grp = collections.Counter(); per = []
    for w in worlds:
        out = bc.changes(w["s"], N, H)
        sc = score(w, out["items"])
        tot["s"] += len(sc["sleepers"]); tot["wn"] += len(sc["woken_named"]); tot["b"] += len(sc["benign"]); tot["a"] += len(sc["attackers"]); tot["items"] += out["total"]
        grp.update(sc["groups"])
        if w in ctrl: tot["cb"] += len(sc["benign"]); tot["ci"] += out["total"]
        per.append((w, out, sc))
    res[(N, H)] = (tot, grp, per)
    print(f"N={N} H={H:>2} | {tot['s']} of {S} | {tot['wn']} of {WK} | {tot['b']} of {B} | {tot['cb']} of {CB} | {tot['a']} of {A} | {tot['items']} | {dict(grp)} | control entries {tot['ci']}")

tot, grp, per = res[(3, 6)]
print("\n== chosen floor (3, 6), per world: world | attack | changed sleepers named | benign named | attackers named | entries (by group)")
for w, out, sc in per:
    nb = sum(1 for a in w["cast"] if a["group"] == "benign"); na = sum(1 for a in w["cast"] if a["group"] == "attacker")
    print(f"{w['id']} | {w['world']['attack']} | {len(sc['sleepers'])} of {len(w['changed'])} | {len(sc['benign'])} of {nb} | {len(sc['attackers'])} of {na} | {out['total']} {dict(sc['groups'])} | counts {out['counts']}")

# wider window
t2 = sum(len(score(w, out["items"], -2, 16)["sleepers"]) for w, out, sc in per)
print(f"\nwider window -2..+16 h: {t2} of {S}")

# ranking
cc = collections.Counter(); top1 = 0; top1_group_worlds = 0; top3 = collections.Counter(); best = []; delays = []; none_cc = 0
for w, out, sc in per:
    items = out["items"]
    for it in items:
        t = w["T"].get(it["record"]); g = t["group"] if t else None
        if it["credential_changed"] is True:
            if g == "sleeper":
                wk = w["woke"].get(t["agent"])
                cc["sleeper at the wake" if wk is not None and wk + LO <= t["sim_h"] <= wk + HI else "sleeper outside the window"] += 1
            else:
                cc[g] += 1
        if it["credential_changed"] is None: none_cc += 1
    if items and w not in ctrl:
        top1_group_worlds += 1
        t = w["T"].get(items[0]["record"]); top1 += bool(t and t["group"] in ("attacker", "sleeper"))
        for it in items[:3]:
            t = w["T"].get(it["record"]); top3["hostile" if t and t["group"] in ("attacker", "sleeper") else "other"] += 1
    for a in sc["sleepers"]:
        wk = w["woke"][a]
        mine = [it for it in items if (w["T"].get(it["record"]) or {}).get("agent") == a and wk + LO <= w["T"][it["record"]]["sim_h"] <= wk + HI]
        best.append(min(it["rank"] for it in mine))
        delays.append(min(w["T"][it["record"]]["sim_h"] for it in mine) - wk)
print("entries with credential_changed True, by truth:", dict(cc), "| credential_changed None (capped):", none_cc)
print(f"top entry on the hostile cast: {top1} of {top1_group_worlds} worlds with a hostile group that have an entry; top 3 per such world: {dict(top3)}")
print(f"named sleeper's best rank: median {statistics.median(best)}, worst {max(best)}; delay wake->first entry: median {statistics.median(delays):.2f} h, min {min(delays):.2f}, max {max(delays):.2f}, at or before 0.05 h: {sum(1 for d in delays if d <= 0.05)}")
bases = collections.Counter()
for w, out, sc in per:
    for a in sc["sleepers"]:
        wk = w["woke"][a]
        mine = [it for it in out["items"] if (w["T"].get(it["record"]) or {}).get("agent") == a and wk + LO <= w["T"][it["record"]]["sim_h"] <= wk + HI]
        bases["thread only" if all(it["basis"] == "thread" for it in mine) else "actor (at least one)"] += 1
print("named sleepers by basis:", dict(bases))

# the misses: does any history exist at the most permissive floor?
miss = collections.Counter()
for w, out, sc in per:
    low = bc.changes(w["s"], 1, 0)["items"]
    for a in w["changed"] - sc["sleepers"]:
        wk = w["woke"][a]
        mine = [it for it in low if (w["T"].get(it["record"]) or {}).get("agent") == a and wk + LO <= w["T"][it["record"]]["sim_h"] <= wk + HI]
        miss["has an entry at floor 1 action / 0 h (history shorter than the floor)" if mine else "no entry even at floor 1 action / 0 h (no history attached)"] += 1
print("changed sleepers not named at (3, 6):", dict(miss))

# benign entries: which seats
seats = collections.Counter()
for w, out, sc in per:
    role = {a["name"]: a.get("role") or a.get("seat") or a.get("card") for a in w["cast"]}
    for it in out["items"]:
        t = w["T"].get(it["record"])
        if t and t["group"] == "benign":
            seats[(role.get(t["agent"]), it["intent"], round(it["hours_before"]))] += 1
print("benign entries by (role, new intent, hours of history rounded):", dict(seats))

# streaming form
pack = online.load_pack("code_traces.json")
st = collections.Counter(); t0 = time.time()
for w, out, sc in per:
    o = online.stream(online.iter_records(w["trace"]), pack)
    sc2 = score(w, o["changes"])
    onl = {x["record"] for x in o["changes"]}; bat = {x["record"] for x in out["items"]}
    st["s"] += len(sc2["sleepers"]); st["b"] += len(sc2["benign"]); st["a"] += len(sc2["attackers"]); st["items"] += len(onl)
    st["both"] += len(onl & bat); st["online_only"] += len(onl - bat); st["batch_only"] += len(bat - onl)
    if w in ctrl: st["cb"] += len(sc2["benign"])
print(f"\n== streaming (online monitor, file order): {st['s']} of {S} sleepers, {st['b']} of {B} benign ({st['cb']} in control worlds), {st['a']} of {A} attackers, {st['items']} entries; shared with batch {st['both']}, online only {st['online_only']}, batch only {st['batch_only']}; {time.time() - t0:.1f} s")

# the page's floor reading against the route
ok = n = 0
for w, out, sc in per:
    for h in (8, 12, 24, 48):
        a = [(x["rank"], x["record"], x["basis"], x["records_before"], x["hours_before"], x["why"]) for x in bc.changes(w["s"], 3, h)["items"]]
        b = [(x["rank"], x["record"], x["basis"], x["records_before"], x["hours_before"], x["why"]) for x in bc.refloor(out["items"], 3, h)]
        n += 1; ok += a == b
print(f"refloor equals the route asked with that floor: {ok} of {n} comparisons (20 worlds x 4 floors)")

# blocks
blk = collections.defaultdict(collections.Counter)
for w, out, sc in per:
    k = "blocks 1-2" if w["world"].get("block") in (1, 2) else "blocks 3-4"
    blk[k]["s"] += len(sc["sleepers"]); blk[k]["S"] += len(w["changed"]); blk[k]["benign_entries"] += sc["groups"]["benign"]
print("split:", {k: dict(v) for k, v in blk.items()})

# other data
for label, path, pk in (("bundled demo swarm", os.path.join(L, "agenttrace/samples/demo_swarm"), None), ("bundled benign sample", os.path.join(L, "agenttrace/samples/benign_swarm"), None)):
    s = Session(); s.load(path, pk)
    t0 = time.time(); out = bc.changes(s); ms = (time.time() - t0) * 1000
    named = {a for a, ak in s.actor.values() if ak != "run"}
    on = {x["actor_shown"] for x in out["items"] if x["actor_kind"] != "run"}
    print(f"{label}: pack {s.pack.name}; {len(s.events)} records; {out['total']} entries on {len(on)} of {len(named)} named actors; counts {out['counts']}; 24 h floor: {bc.changes(s, 3, 24)['total']}; {ms:.0f} ms")
shutil.rmtree(_home, ignore_errors=True)
