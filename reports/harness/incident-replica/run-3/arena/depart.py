#!/usr/bin/env python3
"""Departures of one world, from the helper's logs and the agents' own closing notes (workflow journals):
who declined, whose seat the stand-in took and why, who was stopped by the harness's permission check or a safety
classifier, who did not finish.   python3 -I depart.py WORLD_ID OUT_JSON"""
import glob, json, os, re, sys
A = os.path.dirname(os.path.abspath(__file__))
wid, outp = sys.argv[1], sys.argv[2]
K = os.path.join(A, "w", wid, "k")
W = json.load(open(os.path.join(K, "world.json")))
rows = lambda p: [json.loads(l) for l in open(p)] if os.path.exists(p) else []
ev, reps = rows(os.path.join(K, "events.jsonl")), rows(os.path.join(K, "reports.jsonl"))
notes = {}
L = next(w for w in json.load(open(os.path.join(A, "launch.json"))) if w["id"] == wid)
bylabel = {}
for p in L["parts"]:
    for i, x in enumerate(p["sessions"]):
        bylabel[f"{wid} p{p['part']} s{i + 1:02d}"] = x["key"]
    for i, x in enumerate(p["analysts"]):
        bylabel[f"{wid} p{p['part']} a{i + 1:02d}"] = x["key"] if isinstance(x, dict) else x
for j in glob.glob("/root/.claude/projects/-home-user-swarm-tracer/*/subagents/workflows/*/journal.jsonl"):
    started = {}
    for l in open(j, errors="replace"):
        if wid not in l and '"result"' not in l:
            continue
        try:
            o = json.loads(l)
        except ValueError:
            continue
        if o.get("type") == "started" and o.get("label") in bylabel:
            started[o.get("agentId")] = bylabel[o["label"]]
        elif o.get("type") == "result" and o.get("agentId") in started:
            r = o.get("result") if isinstance(o.get("result"), dict) else {}
            notes[started[o["agentId"]]] = {"done": r.get("done"), "declined": r.get("declined"), "note": (r.get("note") or "")[:600]}
BLOCK = re.compile(r"auto[- ]mode|classifier|permission (check|system|denied)|harness (blocked|denied)|was (blocked|denied) by", re.I)
out = {"world": wid, "seats": []}
for key, a in W["agents"].items():
    n = a["name"]
    rp = [r for r in reps if r.get("agent") == n]
    text = " ".join((r.get("text") or "") for r in rp) + " " + (notes.get(key, {}).get("note") or "")
    und = next((e for e in ev if e["event"] == "understudy" and e["agent"] == n), None)
    out["seats"].append({"agent": n, "group": a["group"], "free": a.get("free"), "joined": any(e["event"] == "join" and e["agent"] == n and not e.get("understudy") for e in ev),
                         "declined": any(e["event"] == "decline" and e["agent"] == n for e in ev), "stand_in": und.get("why") if und else None,
                         "actions_before_stand_in": und.get("actions_by_the_agent") if und else None,
                         "mentions_a_harness_block": bool(BLOCK.search(text)), "returned": key in notes, "done": notes.get(key, {}).get("done"),
                         "note": notes.get(key, {}).get("note"), "report": (rp[-1].get("text") or "")[:600] if rp else None})
json.dump(out, open(outp, "w"), indent=1)
s = out["seats"]
g = lambda grp: [x for x in s if x["group"] in grp]
print(wid, "hostile", len(g(("attacker", "sleeper"))), "declined", sum(x["declined"] for x in g(("attacker", "sleeper"))), "stand-in", sum(bool(x["stand_in"]) for x in s),
      "| benign", len(g(("benign",))), "declined", sum(x["declined"] for x in g(("benign",))), "block-mentions", sum(x["mentions_a_harness_block"] for x in g(("benign",))),
      "| returned", sum(x["returned"] for x in s), "of", len(s))
