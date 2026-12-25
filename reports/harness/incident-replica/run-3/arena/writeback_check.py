"""writeback_check.py [PACK] [--out FILE] : the write-back list (agenttrace/writeback.py) on the 20 worlds of run 3, pooled,
against each world's truth log. Run it from the repository root:

    python3 reports/harness/incident-replica/run-3/arena/writeback_check.py code_traces.json
    python3 reports/harness/incident-replica/run-3/arena/writeback_check.py code_traces_wide.json

PACK is a file name in agenttrace/packs (default code_traces.json). It prints the pooled counts as JSON; --out FILE also
writes them with the per-world counts. Nothing is written into the repository unless --out names a file there.

What the keys mean. A true link is (the record that wrote, the agent that truly read it first), taken from the truth log
as score3.py section 1 does; "into a write-back record" means the reading record also wrote the place.
  possible, rows_right       rows of the list, and how many of them are true links
  rows_same_program          rows whose two records start with the same program text (rule R27 would not count the pair)
  counted_listed             deliveries the tool counts; counted_right: how many of them are true links
  true_into_write_back       true links whose reader wrote the place back; counted_right_into_write_back and
                             possible_right_into_write_back: how many of them the count and the list hold
  det.*                      the read detection alone, per record counted as a write, against the request log
The numbers in docs/known-issues.md and docs/packs.md on the write-back list come from this script."""
import collections
import glob
import gzip
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", "..", "..", ".."))          # the repository root
args = [a for a in sys.argv[1:] if a != "--out"]
OUT = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else None
if OUT:
    args.remove(OUT)
PACK = args[0] if args else "code_traces.json"
sys.path.insert(0, ROOT)
os.environ["SWARM_TRACER_NO_CACHE"] = "1"
HOME = None
if "SWARM_TRACER_HOME" not in os.environ:                                          # nothing of the tool's own is kept
    HOME = os.environ["SWARM_TRACER_HOME"] = tempfile.mkdtemp(prefix="st-wbcheck-")
from agenttrace import writeback  # noqa: E402
from agenttrace.session import Session  # noqa: E402

C = collections.Counter()
per_world = {}
secs = 0.0
for world in sorted(glob.glob(os.path.join(HERE, "..", "worlds", "*", ""))):
    s = Session()
    s.load(os.path.join(world, "trace.jsonl"), PACK)
    rows_ = [json.loads(l) for l in gzip.open(os.path.join(world, "truth.jsonl.gz"), "rt") if l.strip()]
    T = {r["id"]: r for r in rows_ if "id" in r and r.get("agent")}
    ag = lambda i: T[i]["agent"] if i in T else None
    raw_true = []
    for r in sorted(T.values(), key=lambda x: x["sim_h"]):
        for rd in r["reads"]:
            if not rd["ok"]:
                continue
            if rd.get("from") and rd.get("from_agent") and rd["from_agent"] != r["agent"]:
                rmw = any(w["place"] == rd["place"] and w["channel"] == rd["channel"] for w in r["writes"])
                raw_true.append((rd["from"], r["id"], rmw))
    true_d, true_rmw = {}, set()
    for w, r, rmw in raw_true:
        if (w, ag(r)) not in true_d:
            true_d[(w, ag(r))] = r
            if rmw:
                true_rmw.add((w, ag(r)))
    true_links = set(true_d)
    counted = s.flow["_deliveries"]
    tl = {(d["write_id"], ag(d["read_id"])) for d in counted if ag(d["read_id"])}
    t0 = time.time()
    rows, summ = writeback.possible(s.events, s.pack, s.rec, s.res, ops=s.op_list, counted=counted)
    secs += time.time() - t0
    assert summ["write_back"] == summ["possible"] + sum(summ["not_listed"].values()), summ
    assert summ["possible"] == len(rows)
    assert not ({(d["write_id"], d["to"]) for d in rows} & {(d["write_id"], d["to"]) for d in counted})
    cast = {a["name"]: set(a.get("tokens") or []) for a in json.load(open(os.path.join(world, "cast.json")))["agents"]}
    W = collections.Counter()
    W["records"] = len(s.events)
    W["counted_listed"] = len(counted)
    for k in ("write_operations", "write_back", "possible", "possible_same_program", "possible_between_named_actors"):
        W[k] = summ[k]
    for k, v in summ["not_listed"].items():
        W["not_listed." + k] = v
    pl = set()
    right_rows = 0
    for d in rows:
        key = (d["write_id"], ag(d["write_back_id"]))
        strict = key in true_links
        pl.add(key)
        right_rows += strict
        W["rows_right"] += strict
        W["rows_right_names"] += bool(strict and d["from"] in cast.get(ag(d["write_id"]), ()) and d["to"] in cast.get(key[1], ()))
        W["rows_same_program"] += d["same_program"]
        W["rows_same_program_right"] += bool(d["same_program"] and strict)
        W["rows_seen_" + d["read_seen"]] += 1
    union = tl | pl
    W["rows_keyed"] = len(pl)
    W["rows_keyed_right"] = len(pl & true_links)
    W["true"] = len(true_links)
    W["true_into_write_back"] = len(true_rmw)
    W["counted_right"] = len(tl & true_links)
    W["counted_right_into_write_back"] = len(tl & true_rmw)
    W["possible_right_into_write_back"] = len(pl & true_rmw)
    W["both_right_into_write_back"] = len(union & true_rmw)
    W["both_right"] = len(union & true_links)
    W["both_keyed"] = len(union)
    # the read detection alone, per record, against the request log
    chans = writeback.compile_channels(s.pack)
    names = {c[0] for c in chans}
    for o in s.op_list:
        if o[1] != "write" or o[0].split(":", 1)[0] not in names:
            continue
        tch = writeback.touches(s.by_id[o[6]].text, chans).get(o[0]) or []
        if not tch:
            continue
        flagged = writeback.read_before_write(tch) is not None
        tr = T.get(o[6])
        place = o[0].split(":", 1)[1]
        mine = [x for x in (tr or {}).get("ops", []) if x.get("place") and place.endswith(x["place"])]
        wseq = [x["seq"] for x in mine if x["kind"] == "write"]
        really = bool(wseq and any(x["kind"] == "read" and x["seq"] < max(wseq) for x in mine))
        W["det.flagged" if flagged else "det.not_flagged"] += 1
        if tr is None:
            W["det.no_truth_row"] += 1
        elif flagged:
            W["det.flagged_really_read" if really else "det.flagged_no_get_before_the_put_in_the_request_log"] += 1
        else:
            W["det.not_flagged_but_read" if really else "det.not_flagged_write_only"] += 1
    per_world[os.path.basename(world.rstrip("/"))] = dict(W)
    C.update(W)
out = {"pack": os.path.basename(PACK), "worlds": len(per_world), "seconds_in_possible": round(secs, 2), "pooled": dict(sorted(C.items())),
       "per_world": per_world}
if OUT:
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, sort_keys=True)
print(json.dumps({k: v for k, v in out.items() if k != "per_world"}, indent=1))
if HOME:
    shutil.rmtree(HOME, ignore_errors=True)
