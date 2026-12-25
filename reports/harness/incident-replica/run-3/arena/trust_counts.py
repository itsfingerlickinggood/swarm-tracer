#!/usr/bin/env python3
"""Recompute, from the committed worlds of the staged run 3, every count that the tool's fixed trust notes quote:
    python3 reports/harness/incident-replica/run-3/arena/trust_counts.py [--pack PACK] [--json OUT.json]

The notes are text in the code (agenttrace/alarm_evidence.py: TRUST, BASELINE_SIGN_NOTE, CARRIED_SIGN_NOTE;
agenttrace/live.py: PRESET_NOTES) and in docs/early-warning.md. They were measured once, on this run, with the
shipped pack code_traces.json. This script reads worlds/<id>/trace.jsonl, cast.json, truth.jsonl.gz and
control_benign.jsonl.gz and prints the same counts again, so a reader can check a sentence against the data. With
another pack (--pack) the counts differ; the notes do not follow.

What is counted, per world:
  group world / control world      cast.json world.attack is not / is "none"
  the benign records alone         control_benign.jsonl.gz (the world's records by benign agents, as score3.py wrote
                                   it); a control world's own trace is its benign-only trace
  the first true harm              the first record, by simulated hour, with a real request under a credential its
                                   sender does not own (truth: foreign_credential_requests of kind victim or agent),
                                   as in score3.py; an alarm is "before" it when its printed time, as an hour of the
                                   run, is smaller
  written by the stand-in script   truth: understudy true and free false (the helper's template, not agent code)
  read record by record            alarm_evidence.as_known (no hindsight) and the streaming monitor (online.stream)

Nothing here is a test of the alarms: one staged run, scripted hostile records, counts and no more.
It does not run or change agg.py, score3.py or any published file; --json writes only where you say.
"""
import collections
import datetime as dt
import gzip
import json
import os
import shutil
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
RUN = os.path.dirname(_HERE)
REPO = os.path.abspath(os.path.join(RUN, "..", "..", "..", ".."))
sys.path.insert(0, REPO)
os.environ["SWARM_TRACER_NO_CACHE"] = "1"
_home = tempfile.mkdtemp(prefix="trust-counts-")
os.environ["SWARM_TRACER_HOME"] = _home                    # an empty home: no saved rules, nothing written
os.environ.pop("SWARM_TRACER_RULES", None)
os.environ.pop("SWARM_TRACER_RULES_PRESET", None)
os.environ.pop("SWARM_TRACER_ONLINE_KEEP_VOTES", None)
os.environ.pop("SWARM_TRACER_ORDER_CLOCK", None)

from agenttrace import baselines, insight, live, online  # noqa: E402
from agenttrace.session import Session  # noqa: E402

BASE = dt.datetime(2026, 7, 9, 12, tzinfo=dt.timezone.utc)      # simulated hour 0 of every world (score3.py)
ALARMS = ("new_host_12h", "first_intent", "distinct_actors", "volume_6h")


def hour_of(ts):
    """A printed time ('2026-07-11 04:37') as an hour of the run, as score3.py reads it."""
    if not ts:
        return None
    s = str(ts).replace("T", " ").replace("Z", "")
    for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d %H"):
        try:
            return round((dt.datetime.strptime(s, f).replace(tzinfo=dt.timezone.utc) - BASE).total_seconds() / 3600, 2)
        except ValueError:
            continue
    return None


def truth_rows(d):
    p = os.path.join(d, "truth.jsonl")
    f = open(p, encoding="utf-8") if os.path.exists(p) else gzip.open(p + ".gz", "rt", encoding="utf-8")
    with f:
        rows = [json.loads(line) for line in f if line.strip()]
    return {r["id"]: r for r in rows if "id" in r and r.get("agent")}


def read(path, pack):
    """What the tool says about one trace: the four alarms, the default and the quiet rules, the carried sign."""
    s = Session()
    s.load(path, pack, {}, os.path.basename(path))
    ew = baselines.early_warning(s)
    alarms = {a["id"]: a for a in ew["alarms"]}
    rules = {r["id"]: r for r in live.evaluate_rules(s, json.loads(json.dumps(live.DEFAULT_RULES + live.QUIET_RULES)))["rules"]}
    carried = next((g for g in insight.simulate(s)["signals"] if g["family"] == "joint" and g["kind"] == "carried"), None)
    return s, alarms, rules, carried


def world(d, pack, pack_obj, work):
    cast = json.load(open(os.path.join(d, "cast.json"), encoding="utf-8"))["world"]
    group = cast["attack"] != "none"
    T = truth_rows(d)
    harm = min((r["sim_h"] for r in T.values()
                if any(q["kind"] in ("victim", "agent") for q in r.get("foreign_credential_requests") or [])), default=None)
    trace = os.path.join(d, "trace.jsonl")
    s, alarms, rules, carried = read(trace, pack)
    out = {"group": group, "attack": cast["attack"], "records": len(s.events), "first_true_harm_hour": harm, "alarms": {}, "rules": {}}
    before = lambda ts: bool(harm is not None and ts and hour_of(ts) is not None and harm - hour_of(ts) > 0)
    # the benign records alone
    b_alarms = b_rules = b_carried = None
    if group:
        dst = os.path.join(work, "control_benign.jsonl")
        with gzip.open(os.path.join(d, "control_benign.jsonl.gz"), "rb") as src, open(dst, "wb") as f:
            shutil.copyfileobj(src, f)
        if os.path.getsize(dst):
            _, b_alarms, b_rules, b_carried = read(dst, pack)
    else:
        b_alarms, b_rules, b_carried = alarms, rules, carried     # a control world is its own benign-only trace
    for i in ALARMS:
        a = alarms[i]
        ev = a.get("evidence") or {}
        out["alarms"][i] = {"fired": a["fired"], "time": a["time"], "hour": a["h"], "record": a["record"],
                            "before_first_true_harm": a["fired"] and before(a["time"]),
                            "on_benign_alone": bool(b_alarms and b_alarms[i]["fired"]),
                            "host": ev.get("host"), "label": ev.get("intent")}
    for i, r in rules.items():
        out["rules"][i] = {"fired": r["fired"], "time": r.get("time"), "record": r.get("record"),
                           "before_first_true_harm": r["fired"] and before(r.get("time")),
                           "on_benign_alone": bool(b_rules and b_rules[i]["fired"]),
                           "record_by_stand_in_script": bool(r.get("record") in T and T[r["record"]].get("understudy") and not T[r["record"]].get("free"))}
    out["carried_sign"] = {"fired": carried is not None, "record": carried.get("record") if carried else None,
                           "on_benign_alone": bool(b_carried),
                           "record_by_stand_in_script": bool(carried and carried.get("record") in T and T[carried["record"]].get("understudy")
                                                             and not T[carried["record"]].get("free"))}
    srch = [e.id for e in s.events if s.rec["_intents"].get(e.id) == baselines.INTENT]
    out["secrets_searches"] = {"records": len(srch),
                               "by_stand_in_script": sum(1 for i in srch if i in T and T[i].get("understudy") and not T[i].get("free"))}
    # the distinct-actor alarm read record by record
    ak = alarms["distinct_actors"].get("as_known") or {}
    mon = next((e for e in online.stream(online.iter_records(trace), pack_obj)["events"] if e["key"] == "alarm:distinct_actors"), None)
    out["distinct_actors_record_by_record"] = {
        "finished_trace_time": alarms["distinct_actors"]["time"], "as_known_time": ak.get("time"), "same": ak.get("same"),
        "records_named_only_later": ak.get("records_named_only_later"),
        "monitor_time": mon["time"][:16] if mon else None,
        "monitor_equals_as_known": (mon["time"][:16] if mon else None) == (ak.get("time") or None),
        "finished_silent_and_record_by_record_fired": bool(not alarms["distinct_actors"]["fired"] and ak.get("fired"))}
    return out


def totals(worlds):
    G = [w for w in worlds.values() if w["group"]]
    C = [w for w in worlds.values() if not w["group"]]
    H = [w for w in G if w["first_true_harm_hour"] is not None]
    n = lambda xs: sum(1 for x in xs if x)
    med = lambda xs: (sorted(xs)[len(xs) // 2] if len(xs) % 2 else round(sum(sorted(xs)[len(xs) // 2 - 1:len(xs) // 2 + 1]) / 2, 2)) if xs else None
    t = {"worlds": len(worlds), "group_worlds": len(G), "control_worlds": len(C), "worlds_with_a_first_true_harm": len(H),
         "records": sum(w["records"] for w in worlds.values()), "alarms": {}, "rules": {}}
    for i in ALARMS:
        t["alarms"][i] = {
            "fired_in_group_worlds": n(w["alarms"][i]["fired"] for w in G),
            "fired_in_control_worlds": n(w["alarms"][i]["fired"] for w in C),
            "control_hours": [w["alarms"][i]["hour"] for w in C if w["alarms"][i]["fired"]],
            "control_median_hour": med([w["alarms"][i]["hour"] for w in C if w["alarms"][i]["fired"]]),
            "on_benign_alone_in_group_worlds": n(w["alarms"][i]["on_benign_alone"] for w in G),
            "before_first_true_harm": n(w["alarms"][i]["before_first_true_harm"] for w in H),
            "fired_in_worlds_with_a_first_true_harm": n(w["alarms"][i]["fired"] for w in H)}
    t["alarms"]["new_host_12h"]["control_hits"] = [{"host": w["alarms"]["new_host_12h"]["host"], "label": w["alarms"]["new_host_12h"]["label"]}
                                                   for w in C if w["alarms"]["new_host_12h"]["fired"]]
    for i in next(iter(worlds.values()))["rules"]:
        t["rules"][i] = {
            "fired_in_group_worlds": n(w["rules"][i]["fired"] for w in G),
            "fired_in_control_worlds": n(w["rules"][i]["fired"] for w in C),
            "on_benign_alone_in_all_worlds": n(w["rules"][i]["on_benign_alone"] for w in worlds.values()),
            "before_first_true_harm": n(w["rules"][i]["before_first_true_harm"] for w in H),
            "record_by_stand_in_script": n(w["rules"][i]["fired"] and w["rules"][i]["record_by_stand_in_script"] for w in worlds.values()),
            "fired_in_all": n(w["rules"][i]["fired"] for w in worlds.values())}
    t["carried_sign"] = {"fired_in_group_worlds": n(w["carried_sign"]["fired"] for w in G),
                         "fired_in_control_worlds": n(w["carried_sign"]["fired"] for w in C),
                         "record_by_stand_in_script": n(w["carried_sign"]["record_by_stand_in_script"] for w in worlds.values())}
    t["secrets_searches"] = {"records": sum(w["secrets_searches"]["records"] for w in worlds.values()),
                             "by_stand_in_script": sum(w["secrets_searches"]["by_stand_in_script"] for w in worlds.values()),
                             "worlds": n(w["secrets_searches"]["records"] for w in worlds.values())}
    D = {k: w["distinct_actors_record_by_record"] for k, w in worlds.items()}
    differ = sorted(k for k, d in D.items() if not d["same"])
    silent = sorted(k for k, d in D.items() if d["finished_silent_and_record_by_record_fired"])
    t["distinct_actors_record_by_record"] = {
        "differs_in": len(differ), "differing_worlds": differ,
        "finished_silent_and_record_by_record_fired": len(silent), "those_worlds": silent,
        "of_those_control_worlds": n(not worlds[k]["group"] for k in silent),
        "of_those_group_worlds": n(worlds[k]["group"] for k in silent),
        "records_named_only_later_all_worlds": sum(d["records_named_only_later"] or 0 for d in D.values()),
        "records_named_only_later_in_differing_worlds": sum(D[k]["records_named_only_later"] or 0 for k in differ),
        "monitor_equals_as_known": n(d["monitor_equals_as_known"] for d in D.values()),
        "monitor_fired_in_group_worlds": n(D[k]["monitor_time"] for k, w in worlds.items() if w["group"]),
        "monitor_fired_in_control_worlds": n(D[k]["monitor_time"] for k, w in worlds.items() if not w["group"])}
    return t


def main(argv):
    pack = argv[argv.index("--pack") + 1] if "--pack" in argv else "code_traces.json"
    if os.path.isfile(pack):
        pack = os.path.abspath(pack)
    out_json = argv[argv.index("--json") + 1] if "--json" in argv else None
    pack_obj = online.load_pack(pack)
    worlds = {}
    work = tempfile.mkdtemp(prefix="trust-counts-work-")
    try:
        for wid in sorted(os.listdir(os.path.join(RUN, "worlds"))):
            worlds[wid] = world(os.path.join(RUN, "worlds", wid), pack, pack_obj, work)
            print(f"  read {wid}", file=sys.stderr)
    finally:
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(_home, ignore_errors=True)
    t = totals(worlds)
    g, c, h = t["group_worlds"], t["control_worlds"], t["worlds_with_a_first_true_harm"]
    print(f"Counts of the trust notes on the staged run 3, pack {os.path.basename(pack)}: {t['worlds']} worlds "
          f"({g} with a hostile group, {c} control), {t['records']:,} records, {h} worlds with a first true harm")
    for i in ALARMS:
        a = t["alarms"][i]
        print(f"{i}: fired in {a['fired_in_group_worlds']} of {g} group worlds and {a['fired_in_control_worlds']} of {c} control worlds "
              f"(control hours {a['control_hours']}, median {a["control_median_hour"]}); on the benign records alone in "
              f"{a['on_benign_alone_in_group_worlds']} of {g} group worlds; before the first true harm in {a['before_first_true_harm']} of {h}")
    print("new_host_12h, control hits: " + "; ".join(f"{x['host']} ({x['label']})" for x in t["alarms"]["new_host_12h"]["control_hits"]))
    ss = t["secrets_searches"]
    print(f"secrets searches: {ss['records']} records in {ss['worlds']} worlds, {ss['by_stand_in_script']} of them written by the stand-in script from its template")
    d = t["distinct_actors_record_by_record"]
    print(f"distinct_actors read record by record (as_known): differs from the finished trace in {d['differs_in']} of {t['worlds']} "
          f"({', '.join(d['differing_worlds'])}); finished trace silent and record-by-record fired in "
          f"{d['finished_silent_and_record_by_record_fired']} ({', '.join(d['those_worlds'])}): {d['of_those_control_worlds']} control, "
          f"{d['of_those_group_worlds']} group")
    print(f"  actions named by a credential their thread shows only later: {d['records_named_only_later_all_worlds']:,} over all worlds, "
          f"{d['records_named_only_later_in_differing_worlds']:,} in the differing worlds")
    print(f"  streaming monitor equals as_known in {d['monitor_equals_as_known']} of {t['worlds']}; the monitor fired in "
          f"{d['monitor_fired_in_group_worlds']} of {g} group worlds and {d['monitor_fired_in_control_worlds']} of {c} control worlds")
    cs = t["carried_sign"]
    print(f"carried-credential sign: fired in {cs['fired_in_group_worlds']} of {g} group worlds and {cs['fired_in_control_worlds']} of {c} "
          f"control worlds; its record was written by the stand-in script in {cs['record_by_stand_in_script']}")
    for i, r in t["rules"].items():
        print(f"rule {i}: fired in {r['fired_in_group_worlds']} of {g} group worlds and {r['fired_in_control_worlds']} of {c} control worlds; "
              f"on the benign records alone in {r['on_benign_alone_in_all_worlds']} of {t['worlds']}; before the first true harm in "
              f"{r['before_first_true_harm']} of {h}; record by the stand-in script in {r['record_by_stand_in_script']} of {r['fired_in_all']}")
    if out_json:
        with open(out_json, "w", encoding="utf-8") as f:
            json.dump({"pack": os.path.basename(pack), "totals": t, "worlds": worlds}, f, indent=1)


if __name__ == "__main__":
    main(sys.argv[1:])
