#!/usr/bin/env python3
"""Feed each committed world of the staged run 3 to live mode in pieces and count what the feed announces and
what it later revises:
    python3 reports/harness/incident-replica/run-3/arena/live_cuts.py [--worlds N] [--pack PACK]

Each world's trace.jsonl is appended to a temporary file with a cut wherever the hour of a record's own time
differs from the hour of the record before it (file order), and live.check is called after each piece, as live
mode does on a growing file. With the default rules and the shipped pack code_traces.json this prints, for all 20
worlds (about 20 minutes): the main-alarm lines announced, the lines that say an alarm or an alert moved or was
withdrawn, and how many announced alarms carry the time of the finished trace.

docs/early-warning.md section 0f quotes these counts. They are counts on one staged run in which every record
has its own time; they are not a rule (agenttrace/tests/test_live.py holds a trace, every record with a time
field, on which the distinct-actor alarm is announced and then withdrawn). It writes only into a temporary folder.
"""
import argparse
import collections
import glob
import json
import os
import shutil
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", "..", ".."))
sys.path.insert(0, ROOT)
os.environ.setdefault("SWARM_TRACER_NO_CACHE", "1")

from agenttrace import baselines, live                      # noqa: E402
from agenttrace.session import Session                      # noqa: E402

KINDS = ("alarm", "alarm_revised", "alert", "alert_revised", "reset", "error")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--worlds", type=int, default=0, help="only the first N worlds (default: all)")
    ap.add_argument("--pack", default="code_traces.json")
    a = ap.parse_args(argv)
    work = tempfile.mkdtemp(prefix="st-live-cuts-")
    os.environ["SWARM_TRACER_RULES"] = os.path.join(work, "no_rules.json")      # the default rules
    os.environ.pop(live.PRESET_ENV, None)
    paths = sorted(glob.glob(os.path.join(HERE, "..", "worlds", "*", "trace.jsonl")))
    paths = paths[:a.worlds] if a.worlds else paths
    tot, fired, same = collections.Counter(), 0, 0
    try:
        for p in paths:
            w = os.path.basename(os.path.dirname(p))
            with open(p, encoding="utf-8") as f:
                lines = f.read().splitlines()
            hours = [str(json.loads(l).get("time") or "")[:13] for l in lines]
            cuts = [i for i in range(1, len(lines)) if hours[i] != hours[i - 1]] + [len(lines)]
            feed = os.path.join(work, w + ".jsonl")
            open(feed, "w").close()
            state = {"session": Session(), "busy": False, "error": None, "lock": threading.Lock()}
            live.LIVE.update({"path": feed, "pack": a.pack, "mapping": {}, "interval": 1, "watching": True, "session": None,
                              "sig": None, "pending": None, "loads": 0, "error": None, "note": None, "inc": None,
                              "incremental": None, "reanalyze_s": 0, "reanalyze_auto": False, "pending_records": 0,
                              "records_read": 0, "read_offset": 0, "last_analysis": 0.0, "analysis_s": None, "facts": None,
                              "rules_now": None, "stop": None, "rules_fp": None, "alarms": 0, "guard": None,
                              "session_at_start": state["session"], "after_reset": False, "events": [], "seq": 0})
            done = 0
            for c in cuts:
                with open(feed, "a", encoding="utf-8") as f:
                    f.write("\n".join(lines[done:c]) + "\n")
                done = c
                live.check(state)
            evs = live.LIVE["events"]
            n = collections.Counter(e["type"] for e in evs if e["type"] in KINDS)
            fin = {r["id"]: r["time"] for r in baselines.early_warning(state["session"])["alarms"] if r["fired"]}
            told = {e["alarm"]: e["time"] for e in evs if e["type"] == "alarm" and e["alarm"] in fin}
            n["cuts"] = len(cuts)
            n["alarm lines that say the alarm can still move"] = sum(
                1 for e in evs if e["type"] == "alarm" and "can still move or be withdrawn" in (e.get("why") or ""))
            fired += len(fin)
            same += sum(1 for k in fin if told.get(k) == fin[k])
            tot.update(n)
            print(w, dict(n), flush=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(f"{len(paths)} worlds, pack {a.pack}, {tot['cuts']:,} cuts: {tot['alarm']} main-alarm lines, "
          f"{tot['alarm_revised']} alarm moved or withdrawn, {tot['alert']} alerts of the default rules, "
          f"{tot['alert_revised']} alert moved or withdrawn, {tot['reset']} resets, {tot['error']} errors")
    print(f"main alarms that fire on the finished traces: {fired}; announced at the finished trace's time: {same}; "
          f"alarm lines that say the alarm can still move or be withdrawn: {tot['alarm lines that say the alarm can still move']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
