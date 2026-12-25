#!/usr/bin/env python3
"""Print the launch arguments of the two halves of each world of a block (or of given world indexes).
    python3 largs.py block N | python3 largs.py index I [I...]"""
import json, os, sys
A = os.path.dirname(os.path.abspath(__file__))
L = json.load(open(os.path.join(A, "launch.json")))
L = L if isinstance(L, list) else L.get("worlds", list(L.values()))
want = (lambda w: w.get("block") == int(sys.argv[2])) if sys.argv[1] == "block" else (lambda w: w["index"] in [int(x) for x in sys.argv[2:]])
for w in sorted((w for w in L if isinstance(w, dict) and w["index"] < 20 or sys.argv[1] == "index"), key=lambda w: w["index"]):
    if not want(w):
        continue
    for p in w["parts"]:
        print(json.dumps({"id": w["id"], "part": p["part"], "helper": p["helper"], "keys": [s["key"] for s in p["sessions"]],
                          "akeys": [a["key"] if isinstance(a, dict) else a for a in p["analysts"]], "effort": "max"}))
