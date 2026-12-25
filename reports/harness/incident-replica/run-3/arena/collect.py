#!/usr/bin/env python3
"""Truth, audit, departures and scores for finished worlds:  python3 collect.py OUT_ROOT [WORLD_ID ...]   (default: all 20)"""
import json, os, subprocess, sys
A = os.path.dirname(os.path.abspath(__file__))
root = os.path.abspath(sys.argv[1])
L = sorted((w for w in json.load(open(os.path.join(A, "launch.json"))) if w["index"] < 20), key=lambda w: w["index"])
ids = sys.argv[2:] or [w["id"] for w in L]
for wid in ids:
    o = os.path.join(root, "worlds", wid)
    run = lambda *c: subprocess.run([sys.executable] + list(c), cwd=A, capture_output=True, text=True)
    r = run("truth.py", wid, o)
    if r.returncode:
        print(wid, "truth failed", r.stderr[-300:]); continue
    run("-I", "audit3.py", wid, os.path.join(o, "analyst_audit.json"))
    d = run("-I", "depart.py", wid, os.path.join(o, "departures.json"))
    r = run("score3.py", o)
    print(wid, r.stdout.strip()[-80:] if not r.returncode else "score failed " + r.stderr[-400:], "|", d.stdout.strip()[-150:] if not d.returncode else d.stderr[-300:])
