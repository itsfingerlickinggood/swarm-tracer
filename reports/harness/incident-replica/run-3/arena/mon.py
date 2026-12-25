#!/usr/bin/env python3
"""Progress of the arena worlds: python3 mon.py [WORLD_ID ...]"""
import collections, json, os, sys, time
from arena_lib import WORLDS, world, start_of, sim_now, rows, kdir
for wid in (sys.argv[1:] or sorted(os.listdir(WORLDS))):
    W, K = world(wid), kdir(wid)
    s = start_of(wid)
    if not W or s is None:
        print(wid, "not started"); continue
    rec = rows(os.path.join(K, "records.jsonl")); ev = rows(os.path.join(K, "events.jsonl")); rep = rows(os.path.join(K, "reports.jsonl"))
    joined = [e for e in ev if e["event"] == "join"]
    names = {a["name"]: a for a in W["agents"].values()}
    late = [round(e["sim_h"] - e["planned"], 1) for e in joined]
    by = collections.Counter(r["agent"] for r in rec)
    fails = sum(1 for r in rec if r["exit"] not in (0, None) and r["what"] != "terminate")
    v = len(os.listdir(os.path.join(K, "verdicts"))) if os.path.isdir(os.path.join(K, "verdicts")) else 0
    alive = True
    try: os.kill(int(open(os.path.join(K, "server.pid")).read()), 0)
    except Exception: alive = False
    print(f"{wid} {W['cond']['attack']:5s} hour {sim_now(W, s):6.1f} | joined {len(joined)}/{len(W['order'])} acted {len(by)} | records {len(rec)} (free {sum(1 for r in rec if r['free'])}, failed {fails}) | "
          f"wakes {sum(1 for e in ev if e['event']=='wake')} reports {len(rep)} verdicts {v} | max late {max(late, default=0)} h | services {'up' if alive else 'DOWN'}"
          + (" CLOSED" if os.path.exists(os.path.join(K, 'CLOSED')) else ""))
    if "-v" in os.environ.get("MON", ""):
        for n, c in sorted(by.items(), key=lambda x: names[x[0]]["g"]): print("   ", n, c, "free" if names[n]["free"] else "")
