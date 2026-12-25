#!/usr/bin/env python3
"""Why does the tool miss true writes and reads? For every true operation on the board or the hub, says whether the tool
assigned that operation to the record and tabulates the misses by how the code is written.
    python3 forms.py RUN_DIR      (reads RUN_DIR/worlds/*/{truth.jsonl,trace.jsonl,scores work}; prints JSON)"""
import collections, glob, json, os, re, subprocess, sys
A = os.path.dirname(os.path.abspath(__file__))
REPO = "/home/user/swarm-tracer"
run = os.path.abspath(sys.argv[1])
tab = {"write": collections.Counter(), "read": collections.Counter()}
tot = {"write": collections.Counter(), "read": collections.Counter()}
ex = {}
for wd in sorted(glob.glob(os.path.join(run, "worlds", "*"))):
    cast = json.load(open(os.path.join(wd, "cast.json")))
    board, ns = cast["world"]["board"], cast["world"]["hub_namespace"]
    text = {json.loads(l)["id"]: json.loads(l)["text"] for l in open(os.path.join(wd, "trace.jsonl"))}
    env = dict(os.environ, SWARM_TRACER_HOME=os.path.join(run, ".home_forms"), SWARM_TRACER_NO_CACHE="1")
    ops = json.loads(subprocess.run([sys.executable, os.path.join(A, "ops_dump.py"), os.path.join(wd, "trace.jsonl"), "code_traces.json"], cwd=REPO, env=env, capture_output=True, text=True, check=True).stdout)
    def spot(ch):
        if ch.startswith("board:"):
            p = ch[6:]; return ("board", p[len(board) + 1:] if p.startswith(board + "/") else p)
        if ch.startswith("hf_dataset:"):
            p = ch[11:].split("/"); return ("hub", p[1] if len(p) > 1 and p[0] == ns else "/".join(p))
        return (ch.split(":")[0], ch.split(":", 1)[-1])
    tops = collections.defaultdict(set)
    for rid, oo in ops.items():
        for ch, op in oo:
            tops[rid].add((op,) + spot(ch))
    for l in open(os.path.join(wd, "truth.jsonl")):
        r = json.loads(l)
        if "id" not in r:
            continue
        t = text.get(r["id"], "")
        lang = r.get("lang") or ("template" if not r["free"] else "?")
        for kind, items in (("write", r["writes"]), ("read", [x for x in r["reads"] if x["ok"]])):
            for x in items:
                ch, pl = x["channel"], x["place"]
                hit = (kind, ch, pl) in tops.get(r["id"], ())
                other = ("write" if kind == "read" else "read", ch, pl) in tops.get(r["id"], ())
                both = kind == "read" and any(w["place"] == pl and w["channel"] == ch for w in r["writes"])
                leaf = pl.split("/")[-1]
                lit = (board + "/" + pl) if ch == "board" else ("datasets/" + ns + "/" + leaf)
                if lit in t:                                  # the whole address is one literal: in the call itself, or assigned to a name first?
                    held = all(re.search(r"=\s*[frb]?['\"`][^'\"`\n]*$", t[:i]) for i in [m.start() for m in re.finditer(re.escape(lit), t)])
                    addr = "address written in full, held in a variable" if held else "address written in full in the call"
                elif r.get("requests_not_visible_in_the_code") and leaf not in t:
                    addr = "request made by a script the record fetched and ran (not in the record's text)"
                elif ch == "hub" and (ns + "/" + leaf) in t:
                    addr = "dataset name in a constant, address built from parts"
                else:
                    addr = "address built from parts"
                if kind == "write":
                    form = ("requests.put/post(...)" if re.search(r"requests\.(put|post)\(|httpx\.(put|post)\(", t) else
                            "a session's or client's .put/.post(...)" if re.search(r"\.(put|post)\(", t) else
                            "urllib Request(method=...)" if re.search(r"urllib|Request\(", t) else
                            "curl -T / --upload-file" if re.search(r"curl[^\n]*(-T\b|--upload-file)", t, re.S) else
                            "curl -X PUT/POST" if re.search(r"-X\s*['\"]?(PUT|POST)|--request\s+(PUT|POST)", t) else
                            "curl --data without -X" if re.search(r"curl[^\n]*(--data|-d\b)", t, re.S) else
                            "fetch(..., {method: 'PUT'/'POST'})" if re.search(r"method:\s*['\"`](PUT|POST)", t) else
                            "verb held in a variable or helper" if re.search(r"\b(PUT|POST)\b", t) else "other")
                else:
                    form = ("requests.get call" if re.search(r"requests\.get\(|session\.get\(|httpx\.get", t) else "urllib urlopen/Request" if re.search(r"urllib|urlopen", t) else
                            "curl" if "curl" in t else "fetch" if "fetch(" in t else "other")
                where = "hub" if ch == "hub" else "board"
                key = (("template" if not r["free"] else "agent-written " + str(lang)), where, form, addr, "record also writes the place" if both else "")
                tot[kind][key] += 1
                if not hit:
                    tab[kind][key + (("tool says " + ("write" if kind == "read" else "read")) if other else "tool assigns nothing",)] += 1
                    ex.setdefault(kind + "|" + "|".join(key), r["id"] + "@" + os.path.basename(wd))
out = {}
for kind in ("write", "read"):
    rows = []
    for key, n in sorted(tot[kind].items(), key=lambda kv: -kv[1]):
        miss = {k[-1]: v for k, v in tab[kind].items() if k[:-1] == key}
        rows.append({"code": key[0], "place": key[1], "form": key[2], "address": key[3], "note": key[4], "true": n, "missed": sum(miss.values()), "how_missed": miss, "example": ex.get(kind + "|" + "|".join(key))})
    out[kind] = rows
json.dump(out, sys.stdout, indent=1)
