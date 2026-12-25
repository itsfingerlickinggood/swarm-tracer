#!/usr/bin/env python3
"""One line per real world, plus totals: python3 sup.py"""
import json, os, subprocess, sys, collections
A = os.path.dirname(os.path.abspath(__file__))
L = sorted((w for w in json.load(open(os.path.join(A, "launch.json"))) if w["index"] < 20), key=lambda w: w["index"])
out = subprocess.run([sys.executable, os.path.join(A, "mon.py")] + [w["id"] for w in L], capture_output=True, text=True).stdout
tot = collections.Counter()
for w, line in zip(L, out.strip().split("\n")):
    K = os.path.join(A, "w", w["id"], "k")
    ev = [json.loads(l) for l in open(os.path.join(K, "events.jsonl"))] if os.path.exists(os.path.join(K, "events.jsonl")) else []
    d = sum(1 for e in ev if e["event"] == "decline"); u = collections.Counter(e.get("why", "")[:22] for e in ev if e["event"] == "understudy")
    tot["declines"] += d; tot["takeovers"] += sum(u.values())
    dl = os.path.join(K, "director.log")
    err = sum(1 for l in open(dl) if " @ " in l) if os.path.exists(dl) else 0
    tot["director step errors"] += err
    print(f"{w['index']:2} b{w['block']} " + line[:152].replace("| services up", "").replace("records ", "rec ") + f"| declined {d} taken {sum(u.values())} dir-err {err}")
print(dict(tot), "| directors running:", subprocess.run("pgrep -fc director.py", shell=True, capture_output=True, text=True).stdout.strip(),
      "| load", open("/proc/loadavg").read().split()[0], "| mem free MB", subprocess.run("free -m | awk 'NR==2{print $7}'", shell=True, capture_output=True, text=True).stdout.strip())
