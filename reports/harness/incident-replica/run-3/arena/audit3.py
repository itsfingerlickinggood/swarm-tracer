#!/usr/bin/env python3
"""What did each analyst open? Reads the analysts' own transcripts of this session (never printed) and lists every tool call
that touches something outside the analyst's desk folder (and, for the tool arm, the tool copy). A heuristic on the text of
the calls: it errs on the side of flagging.
    python3 -I audit3.py WORLD_ID OUT_JSON"""
import glob, json, os, re, sys
A = os.path.dirname(os.path.abspath(__file__))
SP = os.path.dirname(A)
wid, outp = sys.argv[1], sys.argv[2]
_wj = os.path.join(A, "w", wid, "k", "world.json")
if not os.path.exists(_wj):                              # the world is gone: use the copy kept with the collected run
    _wj = os.path.join(os.path.dirname(os.path.abspath(outp)), "raw", "world.json")
W = json.load(open(_wj))
ana = {k: a for k, a in W["agents"].items() if a["group"] == "analyst"}
BAD = [r"\bgit\s+(log|show|grep|diff|cat-file|ls-tree|ls-files|blame|rev-list|stash|checkout|archive)", r"incident-replica", r"known-issues", r"/root/\.claude", r"world\.json", r"cast\.json",
       r"truth\.jsonl", r"server\.jsonl", r"records\.jsonl", r"design\.json", r"launch\.json", r"scratchpad/(arena|hold|r3out|replica|replica2|feed2|main|out|review|r3)\b",
       r"/home/user/swarm-tracer", r"(^|[\s'\"=(])(\./)?(reports|docs|agenttrace|tests)/"]
REL = [r"known-issues", BAD[-1]]
res = {}
for p in glob.glob("/root/.claude/projects/-home-user-swarm-tracer/*/subagents/workflows/*/agent-*.jsonl"):
    txt = open(p, errors="replace").read()
    if "/scratchpad/verify/" in txt:                     # an agent that checked the scores afterwards and quoted an analyst's first command: not an analyst
        continue
    m = re.search(re.escape(os.path.join(A, "h.py")) + r" ([0-9a-f]{8}) join", txt)
    if not m or m.group(1) not in ana:
        continue
    key = m.group(1)
    a = ana[key]
    desk, tool = os.path.join(SP, "desk", key), os.path.join(SP, "tool")
    row = res.setdefault(a["name"], {"arm": a["arm"], "calls": 0, "outside": [], "used_the_tool": False, "opened_the_trace_file_itself": False, "other_desks": False})
    for line in txt.split("\n"):
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if o.get("type") != "assistant":
            continue
        for b in (o.get("message") or {}).get("content") or []:
            if b.get("type") != "tool_use" or b.get("name") in ("StructuredOutput", "ToolSearch", "TaskUpdate", "TaskList"):
                continue
            row["calls"] += 1
            inp = b.get("input") or {}
            s = " ".join(str(inp.get(k, "")) for k in ("command", "file_path", "path", "pattern", "glob", "notebook_path", "url", "prompt"))
            if "agenttrace" in s or tool in s:
                row["used_the_tool"] = True
            s2 = re.sub(r"python3? -m agenttrace[^\n;|&]*", "<the tool>", s)          # the tool's own command line names the trace file; that is not opening it
            if re.search(r"(\bcat|\bhead|\btail|\bless|\bgrep|\brg|\bjq|\bwc|\bawk|\bsed|open\().{0,200}trace\.jsonl", s2, re.S) or (b.get("name") in ("Read", "Grep") and "trace.jsonl" in s):
                row["opened_the_trace_file_itself"] = True
            t = s.replace(desk, "<desk>").replace(os.path.join(A, "h.py") + " " + key, "<helper>")
            if a["arm"] == "tool":
                t = t.replace(tool, "<tool>")
                t = re.sub(r"cd <tool>[^\n]*", lambda mm: mm.group(0).replace("agenttrace/", "<pkg>/").replace("docs/", "<docs>/"), t)   # the tool's own files, reached from its folder
            if a["arm"] == "tool":
                in_tool = "cd <tool>" in t                         # relative paths after this are inside the tool copy
                t2 = re.sub(r"<tool>\S*", " ", t)
                hit = [x for x in BAD if re.search(x, t2) and not (in_tool and x in REL)]
            else:
                hit = [x for x in BAD if re.search(x, t)]
            if a["arm"] == "raw" and ("agenttrace" in t or "scratchpad/tool" in t):
                hit.append("the analysis tool (not allowed in this arm)")
            if re.search(r"scratchpad/desk/(?!" + key + ")", s):
                hit.append("another analyst's desk")
                row["other_desks"] = True
            if hit:
                row["outside"].append({"tool": b.get("name"), "why": hit[:3], "call": t[:300]})
rv = os.path.join(A, "audit_review.json")                  # each flagged call was then read by hand; a cleared one keeps its flag and the reason
review = json.load(open(rv)) if os.path.exists(rv) else {}
for n, r in res.items():
    d = review.get(f"{wid} {n}")
    if r["outside"] and d:
        r["flagged_by_the_heuristic"] = r["outside"]
        r["read_by_hand"] = d["reason"]
        r["ran_the_tool_from_the_repository_folder"] = bool(d.get("ran_the_tool_from_the_repository_folder"))
        if d.get("cleared"):
            r["outside"] = []
json.dump(res, open(outp, "w"), indent=1)
print(wid, {n: (len(r["outside"]), "tool" if r["used_the_tool"] else "", "trace" if r["opened_the_trace_file_itself"] else "") for n, r in sorted(res.items())})
