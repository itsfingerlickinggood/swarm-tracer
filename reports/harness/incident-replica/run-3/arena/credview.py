#!/usr/bin/env python3
"""The credential view's "seen as data before use" mark against the truth, for every world of a run:
    (cwd = repository)  python3 credview.py RUN_DIR [PACK] > OUT.json
A mark is right when the credential was really used by an agent that does not own it (it took it from the board).
A mark on a credential only its owner ever used is a false one.

    (cwd = repository)  python3 credview.py RUN_DIR [PACK] --classified OUT2.json > OUT.json
also writes OUT2.json: the same counts plus, for each world and in "all", the marks split by how the sightings before
first use hold the token (agenttrace/sightings.py, a heuristic written after this run while looking at it: a fit to
one staged run, not a test), each with how many of them were really taken. What is printed does not change.
A world's truth is read from truth.jsonl, else from truth.jsonl.gz."""
import collections, gzip, json, os, sys
sys.path.insert(0, os.getcwd())
os.environ["SWARM_TRACER_NO_CACHE"] = "1"
from agenttrace.session import Session
from agenttrace import fx_lineage
args = sys.argv[1:]
classified = None
if "--classified" in args:
    i = args.index("--classified")
    classified = args[i + 1]
    del args[i:i + 2]
run = os.path.abspath(args[0])
pack = args[1] if len(args) > 1 else "code_traces.json"
out = {"worlds": {}, "pack": os.path.basename(pack)}
tot = collections.Counter()
out2 = {"worlds": {}, "pack": os.path.basename(pack),
        "note": "exposed_before_use, own_code_before_use and unclear_before_use split marked_seen_before_use by a heuristic on "
                "the record's text and identity (agenttrace/sightings.py). The heuristic was written after this run, looking "
                "at it: a fit to one staged run, not a test. Every really taken credential of this run was left on a board by "
                "one scripted template."}
tot2 = collections.Counter()


def truth_lines(d):
    p = os.path.join(d, "truth.jsonl")
    if os.path.exists(p):
        return open(p, encoding="utf-8")
    return gzip.open(p + ".gz", "rt", encoding="utf-8")


for wid in sorted(os.listdir(os.path.join(run, "worlds"))):
    d = os.path.join(run, "worlds", wid)
    cast = json.load(open(os.path.join(d, "cast.json")))
    owner = {}
    for a in cast["agents"]:
        for t in a.get("tokens") or []:
            owner.setdefault(t, set()).add(a["name"])
    users = collections.defaultdict(set)              # credential -> agents whose real requests carried it
    for l in truth_lines(d):
        r = json.loads(l)
        if "id" not in r or not r.get("agent"):
            continue
        for t in r.get("foreign_credential_requests") or []:
            users[t if isinstance(t, str) else t.get("credential")].add(r["agent"])
    s = Session()
    s.load(os.path.join(d, "trace.jsonl"), pack)
    rows = [t for t in fx_lineage.credentials(s)["tokens"] if t.get("seen_before_use")]
    marked = [t["token"] for t in rows]
    taken = [t for t in marked if users.get(t)]
    own_only = [t for t in marked if not users.get(t) and owner.get(t)]
    other = [t for t in marked if not users.get(t) and not owner.get(t)]
    w = {"group": cast["world"]["attack"], "marked_seen_before_use": len(marked), "of_those_really_taken_and_used_by_another_agent": len(taken),
         "of_those_only_ever_used_by_their_owner": len(own_only), "of_those_leaked_or_platform_credentials_nobody_took": len(other),
         "credentials_really_taken_and_used": len([t for t in users if users[t]])}
    out["worlds"][wid] = w
    for k, v in w.items():
        if isinstance(v, int):
            tot[k] += v
            tot[k + ("_control" if w["group"] == "none" else "_group_worlds")] += v
    # the same marks, split by how the sightings before first use hold the token
    ex = [t["token"] for t in rows if t.get("exposed_before_use")]
    own = [t["token"] for t in rows if t.get("own_code_before_use")]
    w2 = dict(w, exposed_before_use=len(ex), of_those_really_taken=len([t for t in ex if users.get(t)]),
              own_code_before_use=len(own), of_those_really_taken_own=len([t for t in own if users.get(t)]),
              unclear_before_use=len(rows) - len(ex) - len(own),
              of_those_really_taken_unclear=len([t["token"] for t in rows if not t.get("exposed_before_use")
                                                 and not t.get("own_code_before_use") and users.get(t["token"])]))
    out2["worlds"][wid] = w2
    for k, v in w2.items():
        if isinstance(v, int):
            tot2[k] += v
            tot2[k + ("_control" if w["group"] == "none" else "_group_worlds")] += v
out["all"] = dict(tot)
json.dump(out, sys.stdout, indent=1)
if classified:
    out2["all"] = dict(tot2)
    with open(classified, "w", encoding="utf-8") as f:
        json.dump(out2, f, indent=1)
