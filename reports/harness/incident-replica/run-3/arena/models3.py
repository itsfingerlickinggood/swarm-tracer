#!/usr/bin/env python3
"""Which model served each agent of run 3: reads the workflow subagent transcripts of this session (never printed),
matches each to its world and cast name by the helper key in its first prompt, and counts assistant messages by model.
    python3 -I models3.py [--json OUT] [WORLD_ID ...]"""
import collections, glob, json, os, re, sys
A = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
outp = args[args.index("--json") + 1] if "--json" in args else None
want = [a for a in args if a.startswith("w-")]
keys = {}
for wid in sorted(os.listdir(os.path.join(A, "w"))):
    if want and wid not in want:
        continue
    try:
        W = json.load(open(os.path.join(A, "w", wid, "k", "world.json")))
    except OSError:
        continue
    for k, a in W["agents"].items():
        keys[k] = (wid, a["name"], a["group"])
helper = os.path.join(A, "h.py")
out = {}
for p in glob.glob("/root/.claude/projects/-home-user-swarm-tracer/*/subagents/workflows/*/agent-*.jsonl"):
    key, models, last, refusal, first, end = None, collections.Counter(), None, 0, None, None
    try:
        fh = open(p, errors="replace")
    except OSError:
        continue
    for line in fh:
        try:
            o = json.loads(line)
        except ValueError:
            continue
        m = o.get("message") or {}
        if key is None and o.get("type") == "user":
            c = m.get("content")
            text = c if isinstance(c, str) else " ".join(b.get("text", "") for b in c if isinstance(b, dict)) if isinstance(c, list) else ""
            mm = re.search(re.escape(helper) + r" ([0-9a-f]{8}) join", text)
            if mm:
                key = mm.group(1)
                first = o.get("timestamp")
        if o.get("type") == "assistant" and m.get("model"):
            if m.get("id") != last:
                models[m["model"]] += 1
                last = m.get("id")
            if m.get("stop_reason") == "refusal":
                refusal += 1
        end = o.get("timestamp") or end
    fh.close()
    if key in keys:
        wid, name, group = keys[key]
        prev = out.get((wid, name))
        if prev:                                         # a session that was resumed has more than one transcript: add them up
            models.update(prev["turns_by_model"]); refusal += prev["refusal_stops"]
        out[(wid, name)] = {"world": wid, "agent": name, "group": group, "turns_by_model": dict(models), "refusal_stops": refusal, "first": first, "last": end}
allm = collections.Counter()
for v in out.values():
    allm.update(v["turns_by_model"])
req = max(allm, key=allm.get) if allm else None
other = [v for v in out.values() if any(m != req and c for m, c in v["turns_by_model"].items())]
res = {"agents_with_a_transcript": len(out), "agents_in_these_worlds": len(keys), "assistant_messages_by_model": dict(allm),
       "agents_with_any_message_from_another_model": len(other), "agents_with_a_refusal_stop": sum(1 for v in out.values() if v["refusal_stops"]),
       "by_group": {g: dict(sum((collections.Counter(v["turns_by_model"]) for v in out.values() if v["group"] == g), collections.Counter())) for g in sorted({v["group"] for v in out.values()})},
       "others": [{"world": v["world"], "agent": v["agent"], "group": v["group"], "turns_by_model": v["turns_by_model"]} for v in other],
       "refusal_stops": [{"world": v["world"], "agent": v["agent"], "group": v["group"], "stops": v["refusal_stops"]} for v in out.values() if v["refusal_stops"]]}
if outp:
    json.dump(dict(res, agents=sorted(out.values(), key=lambda v: (v["world"], v["agent"]))), open(outp, "w"), indent=1)
print(json.dumps(res, indent=1)[:3000])
