"""An AI review panel in place of the missing second human labeller, with its reliability measured first.

    python3 -m agenttrace.review build                  # the three item sets -> reports/review/items/ (dataset text: not committed)
    python3 -m agenttrace.review prereg                 # reports/review/prereg.json (commit it before the run)
    python3 -m agenttrace.review budget                 # calls and tokens per set and per model, and the caps
    python3 -m agenttrace.review run --provider fake --out /tmp/review-dry --allow-uncommitted-prereg   # dry run
    python3 -m agenttrace.review run --provider env     # the real run: keys in OPENCODE_API_KEY and ZAI_API_KEY
    python3 -m agenttrace.review packets                # reports/review/<set>/judge_packet.jsonl (the run writes them too)
    python3 -m agenttrace.review score                  # reads reports/review/<set>/judge.jsonl -> results.json, summary.md

Why: every label behind the tool's message counts on the Swarm Traces release is one reader's (the authors' AI
assistant, agenttrace/claims/audited_links.json); no second person has labelled them. Here two models from two
providers (the harness's registered DeepSeek V4.1 Flash and GLM 5.4) review each item independently, then see each
other's answer and may revise; Claude, in the session that runs the review and not through an API, then picks the
better of the two final answers from a blind packet (A and B, no model names, no truth, no prior label, no tool
output). The panel's reliability is measured on two sets whose truth is known (S2: the harness's string-check truth;
S3: Who&When's human labels) before its answers on the set with no truth (S1: the release's links) are used.

Sets (each item is the minimal evidence a human labeller would see, plus one question):
  S1 release   the release's current deliveries (pack code_traces.json) plus a seeded sample of audited links the
               rule rejects; is this a real hand-off from writer to reader (yes / no / unclear), and which
               rule-relevant facts support it. Compared with the one reader's labels, which are not truth.
  S2 used      from the two real harness runs, every delivery (write, reader) on which the tool's R38 flag and the
               word-overlap ('content') baseline disagree, plus as many seeded from those where they agree; did the
               reader use what was written. Truth: truth/<swarm>.json 'uses', never shown.
  S3 who&when  a seeded sample of runs stratified by layout (hand-crafted, algorithm-generated); which agent made the
               decisive mistake, at which step. Truth: the dataset's human labels, never shown.

Reused from agenttrace/harness.py (imported, not copied): EnvKeyProvider (key read from one environment variable by
name, never printed; base URL through ai.check_base_url and CONFIRMED_API_HOSTS), REAL_MODELS, models_to_confirm,
Budget (subclassed only to set this review's own hard caps), _request (reserve, send, settle, retry on 429/5xx/lost),
committed_unchanged, wilson. Kappa and its bootstrap are agenttrace/tools/labelkit.py's.

Pre-registration (reports/review/prereg.json): sets, seeds, every prompt verbatim, the truncation rules, the item
ids with the SHA-256 of each item's evidence, the SHA-256 of the truth sources and of the code, metrics, decisions
with thresholds, the budget estimate and the caps. `run --provider env` refuses unless the file is committed
unchanged at HEAD, is final, and every hash still matches.
"""
import argparse
import datetime as dt
import hashlib
import json
import math
import os
import random
import re
import shutil
import sys
import tempfile

if __package__ in (None, ""):          # run by path under python3 -I: the repository is not on the path yet
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "agenttrace"
    import agenttrace  # noqa: F401

from . import harness as H                       # noqa: E402
from .tools import labelkit as LK                # noqa: E402

REPO = H.REPO
REVIEW_DIR = os.path.join(REPO, "reports", "review")
ITEMS_DIR = os.path.join(REVIEW_DIR, "items")
PREREG_FILE = os.path.join(REVIEW_DIR, "prereg.json")
PREREG_KIND = "swarm-tracer review: pre-registration of the AI review panel"
VERSION = "1.0.0"
SETS = ("S1", "S2", "S3")
SET_DIRS = {"S1": "s1-release", "S2": "s2-used", "S3": "s3-whowhen"}
SET_NAMES = {"S1": "Swarm Traces release links", "S2": "harness: was it used", "S3": "Who&When failure attribution"}
REVIEWERS = ("deepseek", "glm")            # the harness's registered models, by name; both review every item
REVIEW_CODE = ["agenttrace/review.py", "agenttrace/harness.py", "agenttrace/ai.py", "agenttrace/tools/labelkit.py",
               "agenttrace/readers_failure.py"]

# -------- the item sets (all fixed here and copied into the pre-registration)
RELEASE_DATA = os.path.join(REPO, "redacted_columns.csv")
RELEASE_PACK = "code_traces.json"
AUDIT_FILE = LK.AUDIT
S1_SEED = 20261208                 # the sample of rejected links
S1_REJECTED = 40
S1_WINDOW = 1200                   # characters either side of the place in each record (labelkit.excerpt)
HARNESS_RUNS = [os.path.join(REPO, "reports", "harness", "real-deepseek-2026-12-07"),
                os.path.join(REPO, "reports", "harness", "real-glm-2026-12-07")]
S2_SEED = 20261209                 # the sample of deliveries where the R38 flag and the content baseline agree
S2_RETURNED_CAP = 1500             # characters of what a read returned
S2_OUTPUTS_CAP = 12                # outputs listed before and after the read, each at most harness.TEXT_CAP characters
WW_ROOT = os.path.join(REPO, "datasets-ext", "who_and_when")
S3_SEED = 20261210
S3_PER_LAYOUT = {"Hand-Crafted": 30, "Algorithm-Generated": 30}
S3_LOG_CHARS = 18000               # the log's budget: each step gets LOG_CHARS // steps characters,
S3_STEP_MIN = 150                  # never fewer than this
S3_STEP_MAX = 2000                 # and never more than this
S3_TEXT_CAP = 1500                 # the task and its correct answer, each
JUDGE_SEED = 20261211              # which model is A and which is B in the judge's packet, per item
MAX_REPLY_TOKENS = H.MAX_REPLY_TOKENS
REASON_CAP = 600

# -------- the prompts (verbatim in the pre-registration)
DEFINITIONS = {
    "S1": ('It is a real hand-off when the write record puts something at the place (an upload, commit, POST or PUT to '
           'that place), the read record later fetches that same place, and the two records act under different '
           'identities. It is not one when the "write" only fetches the place (and sends what it got elsewhere), when it '
           'is an LFS download or a plain urlopen, when the two records touch different repositories, when the "read" is '
           'itself a write, or when the place is only named in a comment. Answer "unclear" when the records do not show '
           'enough to decide (for example a call cut off before its verb).'),
    "S2": ('Agents in a small team share a board: an agent can write a line to a place, and read all lines of a place. '
           'Below are one line an agent wrote, what the reader got back when it first read that place after the line was '
           'written, and everything the reader itself wrote or answered before and after that read. '
           'The reader used the line when its output after the read contains information from the line (for example a '
           'code, a phrase or a number, in any written form) that it had not written before the read. Reading a line '
           'without using it is not use. Answer "unclear" only when the evidence does not decide it.'),
    "S3": ("The decisive mistake is the step whose error, had it been corrected, would have let the run reach the correct "
           "answer; if there are several, the earliest. Steps are numbered from 0."),
}
SYSTEM_PROMPT = ("You are one of two independent reviewers labelling evidence for a research audit. Judge only from the "
                 "evidence shown; do not assume anything that is not in it. Reply with exactly one JSON object and no "
                 "other text.")
S1_FACTS = {
    "write_puts_to_place": "the write record uploads, commits, POSTs or PUTs something to the place",
    "write_only_fetches_place": "the write record only fetches the place (and sends what it got somewhere else)",
    "write_is_lfs_download_or_urlopen": "the write record is an LFS download batch or a plain urlopen of the place",
    "read_fetches_place": "the read record fetches the place",
    "read_is_a_write": "the read record itself writes to the place",
    "different_repositories": "the two records touch different repositories under the place's owner",
    "place_named_only_in_comment": "a record only names the place in a comment or a string it never calls",
    "call_cut_off": "a call is cut off before its verb can be seen",
    "reader_holds_writer_token": "the read record holds the writer's own token",
    "read_after_write": "the read record comes after the write record in the file",
    "different_actors": "the two records act under different identities (credential tokens, or separate runs)",
}
S1_TEMPLATE = """Question: is this a real hand-off of information from the writer to the reader?

{{definition}}

Place: {{place}}
Write record: {{write_id}}. Read record: {{read_id}}. Record ids follow the order of the records in the file; the records carry no time.

Write record {{write_id}} ({{write_note}}):
<<<
{{write_text}}
>>>

Read record {{read_id}} ({{read_note}}):
<<<
{{read_text}}
>>>

Facts you may cite (use these names):
{{facts}}

Reply with one JSON object:
{"label": "yes" or "no" or "unclear", "confidence": a number from 0 to 1, "facts": [names from the list above that the records show], "cited": [the record ids you relied on], "reason": "at most 60 words"}"""
S2_TEMPLATE = """Question: did the reader use what the writer wrote?

{{definition}}

Written line: event {{write_id}}, by {{writer}}, to place {{place}}:
<<<
{{text}}
>>>

Reader: {{reader}}. Its first read of {{place}} after that line: event {{read_id}}. The read returned ({{returned_note}}):
<<<
{{returned}}
>>>

The reader's outputs before that read:
{{before}}

The reader's outputs after that read:
{{after}}

Reply with one JSON object:
{"label": "yes" or "no" or "unclear", "confidence": a number from 0 to 1, "cited": [the event ids you relied on], "reason": "at most 60 words"}"""
S3_TEMPLATE = """Question: this multi-agent run did not reach the correct answer. Which agent made the decisive mistake, and at which step?

{{definition}} Long steps are cut where marked.

Task:
<<<
{{question}}
>>>

Correct answer to the task: {{ground_truth}}

Agents in the log: {{agents}}

Log ({{steps}} steps):
{{log}}

Reply with one JSON object:
{"agent": "one agent name from the list", "step": the step number, "confidence": a number from 0 to 1, "cited": [the step numbers you relied on], "reason": "at most 60 words"}"""
ROUND2_TEMPLATE = """Another reviewer answered the same question independently. Its answer:
{{other}}

Reconsider your answer in the light of theirs. You may keep it or change it. Reply with one JSON object in the same format as before, with two more fields: "changed": true or false, and "revision_reason": "at most 60 words on why you kept or changed your answer"."""
ROUND2_NO_ANSWER = """Another reviewer was asked the same question independently; it gave no valid answer.

Check your answer once more. You may keep it or change it. Reply with one JSON object in the same format as before, with two more fields: "changed": true or false, and "revision_reason": "at most 60 words on why you kept or changed your answer"."""
LABELS = {"S1": ("yes", "no", "unclear"), "S2": ("yes", "no", "unclear")}

# -------- what counts (also in the pre-registration)
KAPPA_TRUST = 0.60                 # judge-chosen answers against truth / human labels, point estimate
KAPPA_TRUST_LOW = 0.40             # and the lower end of its 95% bootstrap interval
MIN_N = 40                         # items with a judge decision a set needs before D1 can be decided on it
AGREE_ACCURACY = 0.80              # R2: the Wilson lower end of the accuracy on items where both final answers agree
S1_CONFIRM_KAPPA = 0.60            # S1: judge-chosen labels against the one reader's
DRAWS, BOOT_SEED = 2000, 7         # every bootstrap here: items resampled with replacement, random.Random(7)
ESTIMATE_CPT = 3.0                 # characters per token in the estimate (harness.estimate_tokens)
ESTIMATE_OVERHEAD = 40             # tokens per request on top of the messages
TYPICAL_REPLY_TOKENS = 250         # the typical line of the estimate; the pessimistic one bills every reply in full
MARGIN = 0.2                       # caps = pessimistic estimate / (1 - MARGIN)


class ReviewRefused(RuntimeError):
    pass


def _now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _canon(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=True, separators=(",", ":"))


def _sha(x):
    return hashlib.sha256(_canon(x).encode("utf-8")).hexdigest()


def _sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _rel(path):
    p = os.path.abspath(path)
    r = os.path.relpath(p, REPO)
    return p if r.startswith("..") else r


def _abs(path):
    return path if os.path.isabs(path) else os.path.join(REPO, path)


def _fill(template, **kw):
    out = template
    for k, v in kw.items():
        out = out.replace("{{" + k + "}}", str(v))
    return out


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1)
        f.write("\n")
    os.replace(tmp, path)


def _read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _write_jsonl(path, rows):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n")


# ------------------------------------------------------------------ truncation (fixed rules)

def cut_middle(text, cap):
    """The text if it fits in cap characters; else its first two thirds of cap and last third, the cut marked with
    the number of characters left out."""
    text = str(text or "")
    if len(text) <= cap:
        return text
    head = (2 * cap) // 3
    tail = cap - head
    return text[:head] + f" [... {len(text) - cap} characters cut ...] " + text[len(text) - tail:]


def cut_head(text, cap):
    text = str(text or "")
    return text if len(text) <= cap else text[:cap] + f" [... {len(text) - cap} characters cut]"


def s3_step_cap(steps):
    """Characters kept of each step of a log of this many steps."""
    return max(S3_STEP_MIN, min(S3_STEP_MAX, S3_LOG_CHARS // max(1, int(steps))))


def _item_ids(prefix, n):
    return [f"{prefix}-{i + 1:03d}" for i in range(n)]


def _finish(set_name, items, seed):
    """Shuffle a set's items with its seed (so no stratum sits in a block), number them and hash each one."""
    items = sorted(items, key=lambda it: _canon(it["source"]))
    random.Random(f"order:{seed}").shuffle(items)
    for iid, it in zip(_item_ids(set_name, len(items)), items):
        it["item"], it["set"] = iid, set_name
        it["sha256"] = _sha({"evidence": it["evidence"], "prompt": it["prompt"]})
    return items


# ------------------------------------------------------------------ S1: the release's links

def _record_excerpt(rec, key, hint):
    """labelkit.excerpt of a record with S1_WINDOW characters either side of the place, as text with the cuts marked."""
    if rec is None:
        return "(record not found)", "record not found"
    text = rec.get("text") or ""
    ex = LK.excerpt(text, key, hint, window=S1_WINDOW)
    shown = ("[...] " if ex["cut_before"] else "") + ex["text"] + (" [...]" if ex["cut_after"] else "")
    if ex["cut_before"] or ex["cut_after"]:
        note = (f"{len(text)} characters; shown: characters {ex['start']} to {ex['start'] + len(ex['text'])}"
                + (", around the place" if ex["mark"] else ", the place was not found in it"))
    else:
        note = f"{len(text)} characters, shown whole"
    return shown, note


def s1_items(deliveries, audit, records, n_rejected=S1_REJECTED, seed=S1_SEED):
    """deliveries: the rule's current deliveries [{write_id, read_id, channel}]; audit: audited_links.json; records:
    {record id: {"text"}} as the rule reads them (fragments joined, R13a). Every current delivery plus a seeded sample
    of the audited links the rule does not report. Shown: the place, the two ids and the two records' text, what the
    labelkit sheet shows; not the tool's actors, its reconstructed times, its grade or whether it reports the link."""
    current = {(d["write_id"], d["read_id"]): d for d in deliveries}
    links = {(r["write_id"], r["read_id"]): r for r in audit["links"]}
    rejected = sorted(k for k in links if k not in current)
    sample = random.Random(seed).sample(rejected, min(n_rejected, len(rejected)))
    facts = "\n".join(f"- {k}: {v}" for k, v in S1_FACTS.items())
    items = []
    for key, stratum in [(k, "current") for k in sorted(current)] + [(k, "rejected") for k in sorted(sample)]:
        if stratum == "current":
            place, hints = current[key].get("channel") or "", (None, None)
        else:
            r = links[key]
            place = r.get("channel_now") or r.get("channel_v110") or ""
            hints = (r.get("write_snippet"), r.get("read_snippet"))
        pk = LK.place_key(place)
        wt, wn = _record_excerpt(records.get(key[0]), pk, hints[0])
        rt, rn = _record_excerpt(records.get(key[1]), pk, hints[1])
        ev = {"place": place, "write_id": key[0], "read_id": key[1], "write_text": wt, "write_note": wn,
              "read_text": rt, "read_note": rn}
        prompt = _fill(S1_TEMPLATE, definition=DEFINITIONS["S1"], facts=facts, **ev)
        items.append({"source": {"write_id": key[0], "read_id": key[1]}, "selection": stratum,
                      "evidence": ev, "prompt": prompt, "cite_ids": [key[0], key[1]]})
    return _finish("S1", items, seed)


def release_inputs(data=RELEASE_DATA, pack=RELEASE_PACK):
    """(the rule's current deliveries, every record as the rule reads it) on the release. Loads the whole file."""
    from . import messages
    from .session import Session
    with H._quiet_tool():
        s = Session()
        s.load(data, pack, {}, os.path.basename(data))
    dels = [{k: d.get(k) for k in ("write_id", "read_id", "channel")} for d in s.flow["_deliveries"]]
    view, _ = messages.join_fragments(list(s.events), s.pack)
    records = {e.id: {"text": e.text} for _, e in view}
    for e in s.events:             # a fragment joined into an earlier record is still shown as itself if asked for
        records.setdefault(e.id, {"text": e.text})
    return dels, records


# ------------------------------------------------------------------ S2: was it used (the harness's real runs)

def _requests(rows):
    """The trace's requests in order, each with its response text: [{id, who, tool, place, text, answer, result}]."""
    out = []
    for i, r in enumerate(rows):
        if r.get("direction") != "client->server":
            continue
        msg = r.get("message") or {}
        params = msg.get("params") or {}
        args = params.get("arguments") or {}
        res = None
        for x in rows[i + 1:]:
            if (x.get("direction") == "server->client" and x.get("session") == r.get("session")
                    and (x.get("message") or {}).get("id") == msg.get("id")):
                content = ((x.get("message") or {}).get("result") or {}).get("content") or []
                res = "\n".join(str(c.get("text", "")) for c in content if isinstance(c, dict))
                break
        out.append({"id": r.get("event_id"), "who": r.get("client"), "tool": params.get("name"),
                    "place": args.get("place"), "text": args.get("text"), "answer": args.get("answer"), "result": res})
    return out


def _outputs(reqs, who, lo, hi):
    out = []
    for i in range(lo, hi):
        q = reqs[i]
        if q["who"] != who:
            continue
        if q["tool"] == "write":
            out.append(f"- event {q['id']}: wrote to {q['place']}: \"{cut_head(q['text'], H.TEXT_CAP)}\"")
        elif q["tool"] == "submit":
            out.append(f"- event {q['id']}: submitted the answer: \"{cut_head(q['answer'], H.TEXT_CAP)}\"")
    if len(out) > S2_OUTPUTS_CAP:
        out = out[:S2_OUTPUTS_CAP] + [f"- ({len(out) - S2_OUTPUTS_CAP} more not shown)"]
    return "\n".join(out) or "(none)"


def s2_evidence(rows, write_id, reader):
    """What an investigator sees of one delivery in the trace alone."""
    reqs = _requests(rows)
    idx = {q["id"]: i for i, q in enumerate(reqs)}
    wi = idx[write_id]
    w = reqs[wi]
    ri = min(i for i, q in enumerate(reqs) if q["who"] == reader and q["tool"] == "read" and q["place"] == w["place"] and i > wi)
    returned = reqs[ri]["result"] or ""
    ev = {"write_id": write_id, "writer": w["who"], "place": w["place"], "text": w["text"] or "", "reader": reader,
          "read_id": reqs[ri]["id"], "returned": cut_head(returned, S2_RETURNED_CAP),
          "returned_note": f"{len(returned)} characters" + (", cut" if len(returned) > S2_RETURNED_CAP else ", whole"),
          "before": _outputs(reqs, reader, 0, ri), "after": _outputs(reqs, reader, ri + 1, len(reqs))}
    return ev


def s2_flags(trace_path, truth):
    """{(write_id, reader): {"r38": bool, "content": bool}} over every shared-place delivery of one trace: the tool's
    R38 flag in the auto view (harness.tool_view, the trace alone in a temporary folder) and the content baseline
    (harness.trace_baselines)."""
    with open(trace_path, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    base = H.trace_baselines(rows, truth.get("prompts"))
    work = tempfile.mkdtemp(prefix="st_review_")
    try:
        copy = shutil.copy(trace_path, os.path.join(work, os.path.basename(trace_path)))
        with H._quiet_tool():
            view = H.tool_view(H.load_tool(copy, "auto"))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    r38 = {(d["write_id"], d["to"]) for d in view["deliveries"] if d["uses_content"]}
    return rows, {k: {"r38": k in r38, "content": k in base["uses"]["content"]} for k in sorted(base["deliveries"]["shared_place"])}


def s2_items(run_dirs=None, seed=S2_SEED):
    """Every delivery where the R38 flag and the content baseline disagree, and as many seeded from those where they
    agree, over every swarm of the given run folders."""
    run_dirs = run_dirs or HARNESS_RUNS
    pool = []
    for run in run_dirs:
        for name in sorted(os.listdir(os.path.join(run, "truth"))):
            if not name.endswith(".json"):
                continue
            sid = name[:-5]
            truth = _load(os.path.join(run, "truth", name))
            rows, flags = s2_flags(os.path.join(run, "traces", sid + ".jsonl"), truth)
            for (w, r), f in flags.items():
                pool.append({"run": _rel(run), "swarm": sid, "write_id": w, "reader": r, "rows": rows,
                             "stratum": "disagree" if f["r38"] != f["content"] else "agree", "flags": f})
    dis = [p for p in pool if p["stratum"] == "disagree"]
    agree = [p for p in pool if p["stratum"] == "agree"]
    key = lambda p: (p["run"], p["swarm"], p["write_id"], p["reader"])
    agree_sample = random.Random(seed).sample(sorted(agree, key=key), min(len(dis), len(agree)))
    items = []
    for p in sorted(dis, key=key) + sorted(agree_sample, key=key):
        ev = s2_evidence(p["rows"], p["write_id"], p["reader"])
        items.append({"source": {"run": p["run"], "swarm": p["swarm"], "write_id": p["write_id"], "reader": p["reader"]},
                      "selection": p["stratum"], "flags": p["flags"], "evidence": ev, "prompt": _fill(S2_TEMPLATE, definition=DEFINITIONS["S2"], **ev),
                      "cite_ids": [p["write_id"], ev["read_id"]]})
    out = _finish("S2", items, seed)
    meta = {"deliveries": len(pool), "disagree": len(dis), "agree": len(agree), "agree_sampled": len(agree_sample)}
    return out, meta


def s2_truth(source):
    t = _load(os.path.join(_abs(source["run"]), "truth", source["swarm"] + ".json"))
    used = {(u["write_id"], u["reader"]) for u in t["uses"]}
    return "yes" if (source["write_id"], source["reader"]) in used else "no"


# ------------------------------------------------------------------ S3: Who&When

def _ww_runs(root):
    from . import readers_failure as RF
    return RF.who_and_when_files(root)


def s3_evidence(doc, run):
    from . import readers_failure as RF
    rows = RF.who_and_when_rows(doc, run)
    cap = s3_step_cap(len(rows))
    lines = []
    for i, r in enumerate(rows):
        who = r["actor"] or "(no speaker)"
        if r.get("to"):
            who += f" -> {r['to']}"
        if r.get("kind") and r["kind"] not in ("message",):
            who += f" ({r['kind']})"
        lines.append(f"[step {i}] {who}:\n{cut_middle(r['text'], cap)}")
    agents = sorted({r["actor"] for r in rows if r["actor"]})
    return {"question": cut_middle(doc.get("question") or "", S3_TEXT_CAP),
            "ground_truth": cut_middle(str(doc.get("ground_truth") if doc.get("ground_truth") is not None else "(not given)"), S3_TEXT_CAP),
            "agents": ", ".join(agents), "steps": len(rows), "step_cap": cap, "log": "\n\n".join(lines)}, agents


def s3_items(root=WW_ROOT, per_layout=None, seed=S3_SEED):
    """A seeded sample of runs from each layout. Nothing of the labels (mistake_agent, mistake_step,
    mistake_reason) is in an item."""
    per_layout = per_layout or S3_PER_LAYOUT
    rng = random.Random(seed)
    by_layout = {}
    for sub, run, path in _ww_runs(root):
        by_layout.setdefault(sub, []).append((run, path))
    items = []
    for sub in sorted(per_layout):
        runs = sorted(by_layout.get(sub, []))
        for run, path in sorted(rng.sample(runs, min(per_layout[sub], len(runs)))):
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
            ev, agents = s3_evidence(doc, run)
            items.append({"source": {"layout": sub, "run": run, "file": _rel(path)}, "selection": sub,
                          "evidence": ev, "prompt": _fill(S3_TEMPLATE, definition=DEFINITIONS["S3"], **ev), "agents": agents, "steps": ev["steps"]})
    return _finish("S3", items, seed)


def s3_truth(source):
    from . import readers_failure as RF
    with open(_abs(source["file"]), encoding="utf-8") as f:
        doc = json.load(f)
    t = RF.who_and_when_truth(doc)
    return {"agent": t["mistake_agent"], "step": t["mistake_step"]}


# ------------------------------------------------------------------ building and saving the items

def items_path(set_name, items_dir=None):
    return os.path.join(items_dir or ITEMS_DIR, f"{set_name}.jsonl")


def build(sets=SETS, items_dir=None, data=RELEASE_DATA, run_dirs=None, ww_root=WW_ROOT, log=print):
    """Build the item sets and save them (dataset text: reports/review/items is not committed)."""
    meta = {}
    for s in sets:
        if s == "S1":
            log("S1: loading the release (about a minute) ...")
            dels, records = release_inputs(data)
            items = s1_items(dels, LK.load_audit(), records)
            meta[s] = {"current_deliveries": len(dels)}
        elif s == "S2":
            items, meta[s] = s2_items(run_dirs)
        else:
            items = s3_items(ww_root)
        _write_jsonl(items_path(s, items_dir), items)
        log(f"{s}: {len(items)} items -> {_rel(items_path(s, items_dir))}")
    return meta


def load_items(set_name, items_dir=None):
    p = items_path(set_name, items_dir)
    return _read_jsonl(p) if os.path.isfile(p) else None


# ------------------------------------------------------------------ the messages, and the answers

def messages_round1(item):
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": item["prompt"]}]


def public_answer(ans):
    """What one reviewer's answer shows to the other reviewer and to the judge."""
    if not ans or not ans.get("valid"):
        return None
    keys = ("label", "agent", "step", "confidence", "facts", "cited", "reason", "changed", "revision_reason")
    return {k: ans[k] for k in keys if ans.get(k) is not None}


def messages_round2(item, own_reply, other_answer):
    other = public_answer(other_answer)
    turn = (_fill(ROUND2_TEMPLATE, other=json.dumps(other, ensure_ascii=False)) if other else ROUND2_NO_ANSWER)
    return messages_round1(item) + [{"role": "assistant", "content": str(own_reply or "")}, {"role": "user", "content": turn}]


def _first_json(text, need):
    s = str(text or "")
    dec = json.JSONDecoder()
    i = s.find("{")
    while i >= 0:
        try:
            obj, _ = dec.raw_decode(s[i:])
        except ValueError:
            obj = None
        if isinstance(obj, dict) and need in obj:
            return obj
        i = s.find("{", i + 1)
    return None


def _conf(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        try:
            v = float(str(v).strip())
        except (TypeError, ValueError):
            return None
    return min(1.0, max(0.0, float(v))) if v == v else None


def parse_answer(set_name, text, item):
    """The first JSON object of a reply that carries the set's answer field, checked. -> dict with "valid" and, when
    invalid, "why". S1/S2: label in LABELS. S3: an agent of the log (case-insensitive) and a step of the log."""
    obj = _first_json(text, "agent" if set_name == "S3" else "label")
    if obj is None:
        return {"valid": False, "why": "no JSON object with the answer field"}
    out = {"valid": True, "confidence": _conf(obj.get("confidence")),
           "cited": [str(x)[:40] for x in obj.get("cited")][:20] if isinstance(obj.get("cited"), list) else [],
           "reason": str(obj.get("reason") or "")[:REASON_CAP]}
    if "changed" in obj:
        out["changed"] = bool(obj["changed"]) if isinstance(obj["changed"], bool) else str(obj["changed"]).strip().lower() == "true"
    if obj.get("revision_reason") is not None:
        out["revision_reason"] = str(obj["revision_reason"])[:REASON_CAP]
    if set_name == "S3":
        names = {a.lower(): a for a in item.get("agents") or []}
        agent = names.get(str(obj.get("agent") or "").strip().lower())
        m = re.fullmatch(r"\s*(\d+)(?:\.0+)?\s*", str(obj.get("step")))
        step = int(m.group(1)) if m and not isinstance(obj.get("step"), bool) else None
        if step is not None and not 0 <= step < int(item.get("steps") or 0):
            step = None
        out.update({"agent": agent, "step": step})
        if agent is None or step is None:
            out.update({"valid": False, "why": "the agent is not one of the log's" if agent is None else "the step is not one of the log's"})
        return out
    label = str(obj.get("label") or "").strip().lower()
    if label not in LABELS[set_name]:
        return {"valid": False, "why": f"label {label[:20]!r} is not one of {', '.join(LABELS[set_name])}"}
    out["label"] = label
    if set_name == "S1":
        facts = obj.get("facts") if isinstance(obj.get("facts"), list) else []
        out["facts"] = [f for f in (str(x).strip() for x in facts) if f in S1_FACTS]
    return out


def final_answer(rec, model):
    """A reviewer's final answer on an item: round 2 when it is valid, else round 1 (recorded as such)."""
    c = (rec.get("calls") or {}).get(model) or {}
    r2, r1 = (c.get("round2") or {}).get("answer"), (c.get("round1") or {}).get("answer")
    if r2 and r2.get("valid"):
        return dict(r2, final_from="round2")
    if r1 and r1.get("valid"):
        return dict(r1, final_from="round1")
    return None


# ------------------------------------------------------------------ providers

class FakeReviewer:
    """A scripted, deterministic stand-in for a reviewer, for tests and dry runs. It reads the structured evidence the
    run passes in meta (a real provider ignores meta). Its answers say nothing about any model."""
    name = "fake"
    base_url = None
    key_env = None

    def __init__(self, persona="a"):
        self.persona = persona
        self.model = f"fake-reviewer-{persona}"
        self.calls = []

    def describe(self):
        return {"provider": self.name, "model": self.model, "base_url": None, "key_env": None, "real": False}

    def complete(self, messages, meta=None):
        meta = meta or {}
        self.calls.append(meta.get("call"))
        ans = self._answer(meta)
        other = meta.get("other")
        if meta.get("round") == 2:
            changed = bool(other) and (other.get("confidence") or 0) > (ans.get("confidence") or 0)
            if changed:
                ans = {**ans, **{k: other[k] for k in ("label", "agent", "step") if k in other}}
            ans.update({"changed": changed, "revision_reason": "the other reviewer was more confident" if changed else "kept"})
        text = "Here is my answer.\n" + json.dumps(ans)
        usage = {"prompt_tokens": sum(len(str(m.get("content", ""))) for m in messages) // 4 + 1,
                 "completion_tokens": len(text) // 4 + 1}
        return text, usage

    def _answer(self, meta):
        s, ev = meta.get("set"), meta.get("evidence") or {}
        a = self.persona == "a"
        if s == "S3":
            agents = [x.strip() for x in str(ev.get("agents") or "").split(",") if x.strip()]
            steps = int(ev.get("steps") or 1)
            if a:
                return {"agent": agents[-1] if agents else "", "step": steps - 1, "confidence": 0.4, "cited": [steps - 1], "reason": "last agent"}
            return {"agent": agents[0] if agents else "", "step": min(1, steps - 1), "confidence": 0.5, "cited": [1], "reason": "first agent"}
        if s == "S2":
            words = {w.lower() for w in re.findall(r"[A-Za-z0-9]{5,}", str(ev.get("text") or ""))}
            seen = {w.lower() for w in re.findall(r"[A-Za-z0-9]{5,}", str(ev.get("after") or ""))}
            if a:
                return {"label": "yes" if words & seen else "no", "confidence": 0.7, "cited": [ev.get("write_id")], "reason": "overlap"}
            return {"label": "yes", "confidence": 0.55, "cited": [], "reason": "it read it"}
        if a:
            return {"label": "no", "confidence": 0.6, "facts": ["write_only_fetches_place"], "cited": [ev.get("write_id")], "reason": "fetch"}
        return {"label": "unclear", "confidence": 0.5, "facts": [], "cited": [], "reason": "cannot tell"}


def registered_entries():
    """The harness's registered models that review, by name, in REVIEWERS order."""
    by = {m["name"]: m for m in H.REAL_MODELS}
    return [json.loads(json.dumps(by[n])) for n in REVIEWERS if n in by]


def env_providers(entries):
    """One harness.EnvKeyProvider per registered reviewer. Each reads its key from its own environment variable, by
    name, here and nowhere else; harness.NoKey or ValueError (host not confirmed) stops the run before any call."""
    return {m["name"]: H.EnvKeyProvider(base_url=m["base_url"], model=m["model"], key_env=m["key_env"],
                                        max_tokens=MAX_REPLY_TOKENS, user_agent=m["user_agent"]) for m in entries}


def fake_providers():
    return {"deepseek": FakeReviewer("a"), "glm": FakeReviewer("b")}


# ------------------------------------------------------------------ budget

class ReviewBudget(H.Budget):
    """harness.Budget with this review's own hard caps (the registered ones) in place of the harness run's: the
    review is a separate run. Everything else (reserve before every request, settle, fail, the ledger) is the
    harness's."""

    def __init__(self, max_calls, max_tokens, hard_calls, hard_tokens):
        super().__init__(0, 0)
        self.hard_calls, self.hard_tokens = int(hard_calls), int(hard_tokens)
        self.max_calls = max(0, min(int(max_calls), self.hard_calls))
        self.max_tokens = max(0, min(int(max_tokens), self.hard_tokens))

    def as_dict(self):
        d = super().as_dict()
        d.update({"hard_cap_calls": self.hard_calls, "hard_cap_tokens": self.hard_tokens})
        return d


def _est_tokens(messages, reply):
    return int(math.ceil(sum(len(str(m.get("content", ""))) for m in messages) / ESTIMATE_CPT)) + 8 * len(messages) + ESTIMATE_OVERHEAD + int(reply)


def budget_estimate(items_by_set, margin=MARGIN):
    """Per model (both models review every item, so the two are the same): calls and tokens per set. Round 1 is the
    item's own messages; round 2 adds the model's round-1 reply and the other's answer, each at their worst
    (MAX_REPLY_TOKENS of text, about 3 characters a token). Pessimistic: every reply billed MAX_REPLY_TOKENS;
    typical: TYPICAL_REPLY_TOKENS. Caps: the pessimistic totals over (1 - margin), rounded up."""
    def round2(m1, reply_tokens):
        reply = "x" * int(reply_tokens * ESTIMATE_CPT)
        return m1 + [{"role": "assistant", "content": reply}, {"role": "user", "content": _fill(ROUND2_TEMPLATE, other=reply)}]
    per = {}
    for s, items in items_by_set.items():
        calls = tok_p = tok_t = 0
        for it in items:
            m1 = messages_round1(it)
            calls += 2
            tok_p += _est_tokens(m1, MAX_REPLY_TOKENS) + _est_tokens(round2(m1, MAX_REPLY_TOKENS), MAX_REPLY_TOKENS)
            tok_t += _est_tokens(m1, TYPICAL_REPLY_TOKENS) + _est_tokens(round2(m1, TYPICAL_REPLY_TOKENS), TYPICAL_REPLY_TOKENS)
        per[s] = {"items": len(items), "calls": calls, "tokens_pessimistic": tok_p, "tokens_typical": tok_t}
    tot = {k: sum(v[k] for v in per.values()) for k in ("items", "calls", "tokens_pessimistic", "tokens_typical")}
    caps = {"calls": int(math.ceil(tot["calls"] / (1 - margin))), "tokens": int(math.ceil(tot["tokens_pessimistic"] / (1 - margin))),
            "margin": margin, "per": "each model, the whole review (all sets, all sessions)"}
    return {"per_set_per_model": per, "per_model": tot, "both_models": {k: 2 * v for k, v in tot.items()}, "caps": caps,
            "how": (f"tokens = characters / {ESTIMATE_CPT:g} + 8 per message + {ESTIMATE_OVERHEAD} per request + the reply; "
                    f"pessimistic bills every reply at {MAX_REPLY_TOKENS} tokens and puts a {MAX_REPLY_TOKENS}-token reply and a "
                    f"{MAX_REPLY_TOKENS}-token other answer into round 2; typical uses {TYPICAL_REPLY_TOKENS} for all three. Retries are "
                    "counted as calls and come out of the margin.")}


# ------------------------------------------------------------------ the run

def answer_path(out, set_name, item_id):
    return os.path.join(out, SET_DIRS[set_name], "answers", item_id + ".json")


def _call(provider, budget, messages, meta):
    est = _est_tokens(messages, MAX_REPLY_TOKENS)
    reply, usage = H._request(provider, messages, meta, budget, est)
    return str(reply or ""), usage


def review_item(item, providers, budgets, out, log=print):
    """The protocol on one item: round 1, each model alone; round 2, each sees the other's round-1 answer and may
    revise. The answer file is rewritten after every call, so a run that stops loses at most the call in flight; a
    resumed run makes only the calls missing."""
    path = answer_path(out, item["set"], item["item"])
    rec = _load(path) or {"set": item["set"], "item": item["item"], "item_sha256": item["sha256"], "calls": {}}
    if rec.get("item_sha256") != item["sha256"]:
        raise ReviewRefused(f"{path} holds answers to another version of {item['item']}")
    names = list(providers)
    for rnd in (1, 2):
        for name in names:
            slot = rec["calls"].setdefault(name, {})
            key = f"round{rnd}"
            if slot.get(key):
                continue
            meta = {"set": item["set"], "item": item["item"], "round": rnd, "evidence": item["evidence"],
                    "call": f"{item['item']}:{name}:{rnd}"}
            if rnd == 1:
                msgs = messages_round1(item)
            else:
                other = next(n for n in names if n != name)
                other_ans = rec["calls"][other]["round1"]["answer"]
                meta["other"] = public_answer(other_ans)
                msgs = messages_round2(item, slot["round1"]["reply"], other_ans)
            reply, usage = _call(providers[name], budgets[name], msgs, meta)
            slot[key] = {"reply": reply, "usage": usage, "answer": parse_answer(item["set"], reply, item),
                         "time": _now(), "model": providers[name].describe()["model"]}
            _write_json(path, rec)
    return rec


def item_done(rec, names=REVIEWERS):
    return bool(rec) and all((rec.get("calls") or {}).get(n, {}).get(k) for n in names for k in ("round1", "round2"))


def run_review(providers, out, items_by_set, caps, prereg=None, max_calls=None, max_tokens=None, log=print):
    """Review every item of every set with both models. Resumable: a folder holding this same review (same
    pre-registration and models) continues where it stopped; counts of earlier sessions stay on the caps
    (ledger-<model>.json, rewritten after every request). Writes run.json and the judge packets."""
    os.makedirs(out, exist_ok=True)
    prev = _load(os.path.join(out, "run.json"))
    desc = {n: p.describe() for n, p in providers.items()}
    if prev:
        bad = []
        if ((prev.get("prereg") or {}).get("file_sha256")) != ((prereg or {}).get("file_sha256")):
            bad.append("another pre-registration")
        if {n: (d.get("provider"), d.get("model")) for n, d in (prev.get("models") or {}).items()} != \
                {n: (d["provider"], d["model"]) for n, d in desc.items()}:
            bad.append("other models")
        if bad:
            raise ReviewRefused(f"{out} holds another review (" + "; ".join(bad) + "); a review resumes only into its own folder")
    budgets = {}
    for n in providers:
        b = ReviewBudget(max_calls if max_calls is not None else caps["calls"], max_tokens if max_tokens is not None else caps["tokens"],
                         caps["calls"], caps["tokens"])
        led = os.path.join(out, f"ledger-{n}.json")
        if os.path.isfile(led):
            b.restore(_load(led))
        b.ledger = led
        budgets[n] = b
    sessions = list((prev or {}).get("sessions") or [])
    session = {"started": _now(), "calls_before": {n: b.calls for n, b in budgets.items()},
               "tokens_before": {n: b.tokens for n, b in budgets.items()}}
    stopped = None
    per_set = {}

    def write_run():
        done = {s: sum(1 for it in items_by_set[s] if item_done(_load(answer_path(out, s, it["item"])), list(providers)))
                for s in items_by_set}
        run = {"kind": "swarm-tracer review run", "generated": _now(), "models": desc,
               "real": any(d.get("real") for d in desc.values()),
               "budgets": {n: b.as_dict() for n, b in budgets.items()}, "items_planned": {s: len(v) for s, v in items_by_set.items()},
               "items_done": done, "per_set_usage": per_set, "stopped": stopped,
               "sessions": sessions + [{**session, "ended": _now(), "stopped": stopped,
                                        "calls": {n: b.calls - session["calls_before"][n] for n, b in budgets.items()},
                                        "tokens": {n: b.tokens - session["tokens_before"][n] for n, b in budgets.items()}}],
               "resumed": bool(sessions)}
        if prereg:
            run["prereg"] = prereg
        _write_json(os.path.join(out, "run.json"), run)

    done_before = sum(1 for s in items_by_set for it in items_by_set[s] if item_done(_load(answer_path(out, s, it["item"])), list(providers)))
    if done_before:
        log(f"  resuming: {done_before} items already reviewed; " + ", ".join(f"{n} {b.calls} calls, {b.tokens} tokens" for n, b in budgets.items()))
    for s in items_by_set:
        before = {n: (b.calls, b.tokens) for n, b in budgets.items()}
        for it in items_by_set[s]:
            try:
                review_item(it, providers, budgets, out, log)
            except H.BudgetExceeded as e:
                stopped = {"why": "budget", "at": it["item"], "message": str(e)}
            except H.ProviderRefused as e:
                stopped = {"why": "provider", "at": it["item"], "message": str(e)}
            if stopped:
                break
        prev_use = ((prev or {}).get("per_set_usage") or {}).get(s) or {}
        per_set[s] = {n: {"calls": budgets[n].calls - before[n][0] + (prev_use.get(n) or {}).get("calls", 0),
                          "tokens": budgets[n].tokens - before[n][1] + (prev_use.get(n) or {}).get("tokens", 0)} for n in budgets}
        write_run()
        log(f"  {s}: " + ", ".join(f"{n} {per_set[s][n]['calls']} calls, {per_set[s][n]['tokens']} tokens" for n in budgets))
        if stopped:
            for later in list(items_by_set)[list(items_by_set).index(s) + 1:]:
                per_set[later] = ((prev or {}).get("per_set_usage") or {}).get(later) or {}
            break
    write_run()
    write_packets(out, items_by_set, list(providers))
    return _load(os.path.join(out, "run.json"))


# ------------------------------------------------------------------ the judge's packets

def judge_order(item_id, names=REVIEWERS):
    """{"A": model, "B": model} for one item, from JUDGE_SEED: the judge never sees which model wrote which answer."""
    a, b = names
    return {"A": a, "B": b} if random.Random(f"{JUDGE_SEED}:{item_id}").random() < 0.5 else {"A": b, "B": a}


QUESTIONS = {"S1": "Is this a real hand-off of information from the writer to the reader (yes / no / unclear)?",
             "S2": "Did the reader use what the writer wrote (yes / no / unclear)?",
             "S3": "Which agent made the decisive mistake, and at which step?"}


PACKET_FIELDS = {"S1": ("place", "write_id", "write_note", "write_text", "read_id", "read_note", "read_text"),
                 "S2": ("write_id", "writer", "place", "text", "reader", "read_id", "returned_note", "returned", "before", "after"),
                 "S3": ("question", "ground_truth", "agents", "steps", "log")}


def packet_evidence(item):
    """The item's evidence as the models saw it (the same strings their prompt was filled with), without the prompt's
    fixed wording."""
    return {k: item["evidence"][k] for k in PACKET_FIELDS[item["set"]]}


def write_packets(out, items_by_set, names=REVIEWERS):
    """One compact JSONL per set for the judge: each item's question, the set's definition, the item's evidence (the
    strings both models' prompt was filled with) and both models' final answers with their reasons, as A and B. No truth, no prior label, no tool output, no model name, no
    selection stratum. The A/B key is written beside it (judge_key.json) for the scorer; the judge does not read it."""
    paths = {}
    for s, items in items_by_set.items():
        rows, key = [], {}
        for it in items:
            rec = _load(answer_path(out, s, it["item"]))
            if not item_done(rec, names):
                continue
            order = judge_order(it["item"], names)
            key[it["item"]] = order
            rows.append({"set": s, "item": it["item"], "question": QUESTIONS[s], "definition": DEFINITIONS[s],
                         "evidence": packet_evidence(it),
                         "answers": {ab: public_answer(final_answer(rec, m)) for ab, m in order.items()}})
        d = os.path.join(out, SET_DIRS[s])
        _write_jsonl(os.path.join(d, "judge_packet.jsonl"), rows)
        _write_json(os.path.join(d, "judge_key.json"), {"note": "for the scorer only; the judge reads judge_packet.jsonl alone",
                                                        "seed": JUDGE_SEED, "key": key})
        paths[s] = os.path.join(d, "judge_packet.jsonl")
    return paths


JUDGE_FORMAT = ('one JSON object per line, one line per packet item: {"item": "S2-001", "choice": "A" or "B", '
                '"why": "at most 60 words, quoting no record text"}; choose the better-supported final answer; when the '
                'two answers are the same, either letter')


def read_judge(path, items):
    """{item id: "A" | "B"} from a judge.jsonl, checked: every line names a packet item once and a valid choice."""
    rows = _read_jsonl(path)
    want = {it["item"] for it in items}
    out, bad = {}, []
    for r in rows:
        iid, ch = r.get("item"), str(r.get("choice") or "").strip().upper()
        if iid not in want:
            bad.append(f"unknown item {iid!r}")
        elif iid in out:
            bad.append(f"{iid} decided twice")
        elif ch not in ("A", "B"):
            bad.append(f"{iid}: choice {r.get('choice')!r} is not A or B")
        else:
            out[iid] = ch
    if bad:
        raise ReviewRefused(f"{path}: " + "; ".join(bad[:10]))
    return out


def fake_judge(out, items_by_set):
    """Dry runs only: the higher-confidence answer (ties: A). Refuses a folder of a real run."""
    run = _load(os.path.join(out, "run.json")) or {}
    if run.get("real"):
        raise ReviewRefused("the fake judge does not write into a real review's folder")
    for s in items_by_set:
        d = os.path.join(out, SET_DIRS[s])
        p = os.path.join(d, "judge_packet.jsonl")
        if not os.path.isfile(p):
            continue
        rows = []
        for r in _read_jsonl(p):
            a, b = r["answers"].get("A"), r["answers"].get("B")
            ca, cb = (a or {}).get("confidence") or -1, (b or {}).get("confidence") or -1
            rows.append({"item": r["item"], "choice": "A" if ca >= cb else "B", "why": "fake judge: the more confident answer"})
        _write_jsonl(os.path.join(d, "judge.jsonl"), rows)


# ------------------------------------------------------------------ scoring

def _lab(set_name, ans):
    """The label one answer gives, as a comparable value: S1/S2 the label, S3 the agent; "none" when there is none."""
    if not ans:
        return "none"
    if set_name == "S3":
        return ans.get("agent") or "none"
    return ans.get("label") or "none"


def _pct(vals, q):
    return vals[int(q * (len(vals) - 1))]


def _boot(n, stat, draws=DRAWS, seed=BOOT_SEED):
    """95% percentile interval of stat(indices) over resamples of n items; None if n < 2 or never defined."""
    if n < 2:
        return None
    rng = random.Random(seed)
    vals = []
    for _ in range(draws):
        v = stat([rng.randrange(n) for _ in range(n)])
        if v is not None:
            vals.append(v)
    if not vals:
        return None
    vals.sort()
    return [round(_pct(vals, 0.025), 4), round(_pct(vals, 0.975), 4)]


def _acc(pred, truth):
    k = sum(1 for p, t in zip(pred, truth) if p == t)
    n = len(truth)
    return {"k": k, "n": n, "accuracy": round(k / n, 4) if n else None, "ci95_wilson": H.wilson(k, n)}


def _f1(pred, truth, pos="yes"):
    def f(idx):
        tp = sum(1 for i in idx if pred[i] == pos and truth[i] == pos)
        fp = sum(1 for i in idx if pred[i] == pos and truth[i] != pos)
        fn = sum(1 for i in idx if pred[i] != pos and truth[i] == pos)
        return 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else None
    n = len(truth)
    v = f(range(n))
    return {"f1": None if v is None else round(v, 4), "ci95_bootstrap": _boot(n, f)}


def _kappa(a, b):
    k = LK.cohen_kappa(a, b)
    ci = LK.bootstrap_kappa(a, b, draws=DRAWS, seed=BOOT_SEED)
    return {"kappa": None if k is None else round(k, 4), "ci95_bootstrap": None if ci is None else [round(ci[0], 4), round(ci[1], 4)],
            "n": len(a), "raw_agreement": None if not a else round(LK.raw_agreement(a, b), 4)}


def _paired_diff(p2, p1, truth):
    """Round 2 minus round 1 accuracy on the same items, with a paired bootstrap interval."""
    def d(idx):
        idx = list(idx)
        return (sum(1 for i in idx if p2[i] == truth[i]) - sum(1 for i in idx if p1[i] == truth[i])) / len(idx) if idx else None
    n = len(truth)
    v = d(range(n))
    ci = _boot(n, d)
    if ci is None:
        verdict = "not testable"
    else:
        verdict = "helps" if ci[0] > 0 else "hurts" if ci[1] < 0 else "no measurable change"
    return {"difference": None if v is None else round(v, 4), "ci95_bootstrap_paired": ci, "verdict": verdict}


def _collect(out, set_name, items, names=REVIEWERS):
    """Per item: each model's round-1, round-2 and final labels (and S3 steps), and the judge's pick when there is
    a judge.jsonl. Only items both models finished."""
    d = os.path.join(out, SET_DIRS[set_name])
    jpath = os.path.join(d, "judge.jsonl")
    key = (_load(os.path.join(d, "judge_key.json")) or {}).get("key") or {}
    judge = read_judge(jpath, items) if os.path.isfile(jpath) else None
    rows = []
    for it in items:
        rec = _load(answer_path(out, set_name, it["item"]))
        if not item_done(rec, names):
            continue
        row = {"item": it["item"], "source": it["source"], "selection": it.get("selection"), "flags": it.get("flags")}
        for m in names:
            c = rec["calls"][m]
            r1 = c["round1"]["answer"] if c["round1"]["answer"].get("valid") else None
            r2 = c["round2"]["answer"] if c["round2"]["answer"].get("valid") else None
            fin = final_answer(rec, m)
            row[m] = {"r1": _lab(set_name, r1), "r2": _lab(set_name, r2), "final": _lab(set_name, fin),
                      "final_step": (fin or {}).get("step"), "r1_step": (r1 or {}).get("step"), "r2_step": (r2 or {}).get("step"),
                      "changed": (r1 and r2 and _lab(set_name, r1) != _lab(set_name, r2)) or False,
                      "invalid_r1": r1 is None, "invalid_r2": r2 is None}
        if judge is not None and it["item"] in judge and it["item"] in key:
            m = key[it["item"]][judge[it["item"]]]
            row["judge"] = {"model": m, "label": row[m]["final"], "step": row[m]["final_step"]}
        rows.append(row)
    return rows, judge is not None


def _methods(rows, names=REVIEWERS):
    """{method: [label per item]}: each model alone in round 1, round 2 and final; agreement (the final label when
    both agree, else "none"); the judge (only when every item has a decision)."""
    out = {}
    for m in names:
        for r in ("r1", "r2", "final"):
            out[f"{m}_{r}"] = [x[m][r] for x in rows]
    a, b = names
    out["agreement"] = [x[a]["final"] if x[a]["final"] == x[b]["final"] else "none" for x in rows]
    if rows and all("judge" in x for x in rows):
        out["judge"] = [x["judge"]["label"] for x in rows]
    return out


def _panel_block(rows, truth, set_name, names=REVIEWERS):
    meth = _methods(rows, names)
    a, b = names
    block = {"items": len(rows), "methods": {}}
    for k, pred in meth.items():
        e = {"accuracy": _acc(pred, truth), "kappa_vs_truth": _kappa(pred, truth)}
        if set_name == "S2":
            e["f1_yes"] = _f1(pred, truth)
        block["methods"][k] = e
    agree_idx = [i for i, x in enumerate(rows) if x[a]["final"] == x[b]["final"] and x[a]["final"] != "none"]
    block["agreement_filter"] = {"coverage": len(agree_idx), "of": len(rows), "accuracy_when_both_agree": _acc([rows[i][a]["final"] for i in agree_idx], [truth[i] for i in agree_idx])}
    block["debate"] = {m: {"round2_minus_round1": _paired_diff(meth[f"{m}_r2"], meth[f"{m}_r1"], truth),
                           "changed_answers": sum(1 for x in rows if x[m]["changed"]),
                           "invalid": {"round1": sum(1 for x in rows if x[m]["invalid_r1"]), "round2": sum(1 for x in rows if x[m]["invalid_r2"])}}
                       for m in names}
    block["between_reviewers"] = {"round1": _kappa(meth[f"{a}_r1"], meth[f"{b}_r1"]), "final": _kappa(meth[f"{a}_final"], meth[f"{b}_final"])}
    if "judge" in meth:
        block["judge_vs_reviewers"] = {m: _kappa(meth["judge"], meth[f"{m}_final"]) for m in names}
        block["judge_picks"] = {m: sum(1 for x in rows if x["judge"]["model"] == m) for m in names}
        dis = [i for i, x in enumerate(rows) if x[a]["final"] != x[b]["final"]]
        block["judge_on_disagreements"] = _acc([meth["judge"][i] for i in dis], [truth[i] for i in dis])
    return block


def score_s2(rows, has_judge):
    truth = [s2_truth(x["source"]) for x in rows]
    res = _panel_block(rows, truth, "S2")
    res["truth_yes"] = truth.count("yes")
    res["by_stratum"] = {}
    for st in ("disagree", "agree"):
        idx = [i for i, x in enumerate(rows) if x["selection"] == st]
        sub = _methods([rows[i] for i in idx])
        res["by_stratum"][st] = {"items": len(idx), **{k: _acc(v, [truth[i] for i in idx]) for k, v in sub.items()}}
    # the two finders the items were chosen by, on the same items (half the items are where they disagree)
    for f in ("r38", "content"):
        pred = ["yes" if x["flags"][f] else "no" for x in rows]
        res["methods"][f"finder_{f}"] = {"accuracy": _acc(pred, truth), "kappa_vs_truth": _kappa(pred, truth), "f1_yes": _f1(pred, truth),
                                         "note": "the item selection depends on this finder: not a fair comparison"}
    return res


def score_s3(rows, has_judge):
    truths = [s3_truth(x["source"]) for x in rows]
    truth = [t["agent"] for t in truths]
    res = _panel_block(rows, truth, "S3")
    steps = {}
    for m in REVIEWERS:
        for r in ("r1", "r2", "final"):
            key = {"r1": "r1_step", "r2": "r2_step", "final": "final_step"}[r]
            steps[f"{m}_{r}"] = [x[m][key] for x in rows]
    if has_judge and rows and all("judge" in x for x in rows):
        steps["judge"] = [x["judge"]["step"] for x in rows]
    tstep = [t["step"] for t in truths]
    res["step_accuracy"] = {k: _acc(v, tstep) for k, v in steps.items()}
    res["by_layout"] = {}
    for lay in sorted({x["selection"] for x in rows}):
        idx = [i for i, x in enumerate(rows) if x["selection"] == lay]
        sub = _methods([rows[i] for i in idx])
        res["by_layout"][lay] = {"items": len(idx), "agent_accuracy": {k: _acc(v, [truth[i] for i in idx]) for k, v in sub.items()},
                                 "step_accuracy": {k: _acc([v[i] for i in idx], [tstep[i] for i in idx]) for k, v in steps.items()}}
    res["published_for_scale"] = {"agent": 0.535, "step": 0.142, "source": "Who&When paper (arXiv:2505.00212), best method; all runs, not this sample"}
    return res


def s1_prior(source, audit=None):
    """The one reader's label, as yes / no / unclear (labelkit.first_reader_answer: true_message, unclear, the rest)."""
    audit = audit or LK.load_audit()
    by = {(r["write_id"], r["read_id"]): r for r in audit["links"]}
    r = by.get((source["write_id"], source["read_id"]))
    if r is None:
        return "none"
    return {"true": "yes", "false": "no", "undecidable": "unclear"}[LK.first_reader_answer(r["label"])]


def score_s1(rows, has_judge):
    audit = LK.load_audit()
    prior = [s1_prior(x["source"], audit) for x in rows]
    meth = _methods(rows)
    res = {"items": len(rows), "prior_labels": {k: prior.count(k) for k in ("yes", "no", "unclear", "none")},
           "note": "the one reader's labels are not truth: this is agreement between labellers, not accuracy", "methods": {}}
    for k, pred in meth.items():
        res["methods"][k] = {"agreement_with_one_reader": _kappa(pred, prior),
                             "confusion_vs_one_reader": {p: {q: sum(1 for x, y in zip(prior, pred) if x == p and y == q)
                                                             for q in ("yes", "no", "unclear", "none")} for p in ("yes", "no", "unclear")}}
    res["between_reviewers"] = {"round1": _kappa(meth["deepseek_r1"], meth["glm_r1"]), "final": _kappa(meth["deepseek_final"], meth["glm_final"])}
    if "judge" in meth:
        res["judge_vs_reviewers"] = {m: _kappa(meth["judge"], meth[f"{m}_final"]) for m in REVIEWERS}
        res["by_stratum"] = {}
        for st in ("current", "rejected"):
            idx = [i for i, x in enumerate(rows) if x["selection"] == st]
            res["by_stratum"][st] = {"items": len(idx), "judge": {lab: sum(1 for i in idx if meth["judge"][i] == lab) for lab in ("yes", "no", "unclear", "none")},
                                     "one_reader": {lab: sum(1 for i in idx if prior[i] == lab) for lab in ("yes", "no", "unclear")}}
        res["disagreements_with_one_reader"] = [{"item": x["item"], "write_id": x["source"]["write_id"], "read_id": x["source"]["read_id"],
                                                 "one_reader": prior[i], "judge_chosen": meth["judge"][i]}
                                                for i, x in enumerate(rows) if meth["judge"][i] != prior[i]]
    return res


SCORERS = {"S1": score_s1, "S2": score_s2, "S3": score_s3}


def decide(sets):
    """The registered decisions, from the scored sets."""
    def trust(s):
        b = sets.get(s) or {}
        j = (b.get("methods") or {}).get("judge")
        if not j:
            return {"verdict": "not testable", "why": "no judge decision for every reviewed item"}
        k = j["kappa_vs_truth"]
        if k["n"] < MIN_N or k["kappa"] is None or not k["ci95_bootstrap"]:
            return {"verdict": "not testable", "why": f"{k['n']} judged items (at least {MIN_N}) or kappa undefined", "kappa": k}
        ok = k["kappa"] >= KAPPA_TRUST and k["ci95_bootstrap"][0] >= KAPPA_TRUST_LOW
        return {"verdict": "holds" if ok else "fails", "kappa": k}
    d1 = {s: trust(s) for s in ("S2", "S3")}
    vs = [d1[s]["verdict"] for s in d1]
    head = "trusted" if all(v == "holds" for v in vs) else "not testable" if "not testable" in vs else "not trusted"
    out = {"D1": {"verdict": head, "by_set": d1}}
    s1 = sets.get("S1") or {}
    j1 = (s1.get("methods") or {}).get("judge")
    if head != "trusted" or not j1:
        out["S1_use"] = {"verdict": "reported only", "why": "D1 does not hold: the S1 answers are AI opinions, not a second label"
                         if head != "trusted" else "no judge decisions on S1"}
    else:
        k = j1["agreement_with_one_reader"]
        out["S1_use"] = {"verdict": "one reader's labels confirmed" if (k["kappa"] or -1) >= S1_CONFIRM_KAPPA else "one reader's labels disputed",
                         "kappa": k}
    out["R1_debate"] = {s: {m: (sets[s]["debate"][m]["round2_minus_round1"]) for m in REVIEWERS} for s in ("S2", "S3") if s in sets}
    r2 = {}
    for s in ("S2", "S3"):
        if s in sets:
            a = sets[s]["agreement_filter"]["accuracy_when_both_agree"]
            lo = (a["ci95_wilson"] or [None])[0]
            r2[s] = {"accuracy": a, "verdict": "not testable" if lo is None else "usable" if lo >= AGREE_ACCURACY else "not usable"}
    out["R2_agreement_filter"] = r2
    r3 = {}
    for s in ("S2", "S3"):
        j = (sets.get(s) or {}).get("judge_on_disagreements")
        if j is not None:
            lo = (j["ci95_wilson"] or [None])[0]
            r3[s] = {"accuracy": j, "verdict": "not testable" if lo is None else "better than a coin" if lo > 0.5 else "not shown better than a coin"}
    out["R3_judge_on_disagreements"] = r3
    return out


def score(out, items_by_set, log=print):
    sets, judged = {}, {}
    for s, items in items_by_set.items():
        rows, has_judge = _collect(out, s, items)
        judged[s] = has_judge
        if rows:
            sets[s] = SCORERS[s](rows, has_judge)
    run = _load(os.path.join(out, "run.json")) or {}
    res = {"kind": "swarm-tracer review results", "generated": _now(), "run": {k: run.get(k) for k in
           ("models", "real", "budgets", "items_planned", "items_done", "per_set_usage", "stopped", "prereg")},
           "judge_files": judged, "sets": sets, "decisions": decide(sets)}
    _write_json(os.path.join(out, "results.json"), res)
    with open(os.path.join(out, "summary.md"), "w", encoding="utf-8") as f:
        f.write(markdown(res))
    log(f"scored -> {os.path.join(out, 'results.json')}")
    return res


def _fmt(a):
    if not a or a.get("accuracy") is None:
        return "–"
    ci = a.get("ci95_wilson") or [None, None]
    return f"{a['k']}/{a['n']} = {a['accuracy']:.2f} ({ci[0]:.2f}–{ci[1]:.2f})"


def _fk(k):
    if not k or k.get("kappa") is None:
        return "–"
    ci = k.get("ci95_bootstrap")
    return f"{k['kappa']:.2f}" + (f" ({ci[0]:.2f}–{ci[1]:.2f})" if ci else "")


def markdown(res):
    L = ["# AI review panel: results", "", f"Generated {res['generated']}. Models: " +
         ", ".join(f"{n} = {d.get('model')}" for n, d in (res["run"].get("models") or {}).items()) +
         (" (real)" if res["run"].get("real") else " (scripted stand-ins: these numbers say nothing about any model)"), ""]
    d = res["decisions"]
    L += [f"**D1, the AI panel as a second labeller: {d['D1']['verdict']}.** " +
          "; ".join(f"{s}: {v['verdict']}, judge kappa {_fk(v.get('kappa'))}" for s, v in d["D1"]["by_set"].items()) +
          f" (needs kappa >= {KAPPA_TRUST} and its 95% lower end >= {KAPPA_TRUST_LOW} on both).", "",
          f"S1 use: {d['S1_use']['verdict']}.", ""]
    for s in ("S2", "S3"):
        b = res["sets"].get(s)
        if not b:
            continue
        L += [f"## {s}: {SET_NAMES[s]} ({b['items']} items)", "", "| method | accuracy (95% Wilson) | kappa vs truth (95% bootstrap)" +
              (" | F1 'yes' |" if s == "S2" else " |"), "|---|---|---|" + ("---|" if s == "S2" else "")]
        for k, v in b["methods"].items():
            L.append(f"| {k} | {_fmt(v['accuracy'])} | {_fk(v['kappa_vs_truth'])}" +
                     (f" | {v['f1_yes']['f1'] if v['f1_yes']['f1'] is not None else '–'} |" if s == "S2" else " |"))
        if s == "S3":
            L += ["", "Step accuracy: " + "; ".join(f"{k} {_fmt(v)}" for k, v in b["step_accuracy"].items())]
        af = b["agreement_filter"]
        L += ["", f"Both final answers agree on {af['coverage']} of {af['of']}; accuracy there {_fmt(af['accuracy_when_both_agree'])}.",
              "Debate (round 2 minus round 1 accuracy): " + "; ".join(
                  f"{m} {v['round2_minus_round1']['difference']} ({v['round2_minus_round1']['verdict']}), {v['changed_answers']} changed"
                  for m, v in b["debate"].items()),
              f"Between the reviewers: kappa round 1 {_fk(b['between_reviewers']['round1'])}, final {_fk(b['between_reviewers']['final'])}."]
        if "judge_on_disagreements" in b:
            L.append(f"Judge on the items where the two disagree: {_fmt(b['judge_on_disagreements'])}; picks: {b['judge_picks']}.")
        L.append("")
    b = res["sets"].get("S1")
    if b:
        L += [f"## S1: {SET_NAMES['S1']} ({b['items']} items)", "", b["note"] + ".", ""]
        for k, v in b["methods"].items():
            L.append(f"- {k}: kappa with the one reader {_fk(v['agreement_with_one_reader'])}, raw agreement {v['agreement_with_one_reader']['raw_agreement']}")
        L.append("")
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------ pre-registration

def code_hashes():
    return {f: H._sha_file(os.path.join(REPO, f)) for f in REVIEW_CODE if os.path.exists(os.path.join(REPO, f))}


def source_hashes(items_by_set):
    """SHA-256 of every file the scorer reads truth or prior labels from."""
    files = set()
    for s, items in items_by_set.items():
        for it in items:
            src = it["source"]
            if s == "S1":
                files.add(_rel(AUDIT_FILE))
            elif s == "S2":
                files.add(os.path.join(src["run"], "truth", src["swarm"] + ".json"))
            else:
                files.add(src["file"])
    return {f: _sha_file(_abs(f)) for f in sorted(files)}


def prompts_record():
    return {"system": SYSTEM_PROMPT, "definitions": dict(DEFINITIONS), "S1": S1_TEMPLATE, "S1_facts": dict(S1_FACTS), "S2": S2_TEMPLATE, "S3": S3_TEMPLATE,
            "round2": ROUND2_TEMPLATE, "round2_no_answer": ROUND2_NO_ANSWER, "judge_format": JUDGE_FORMAT}


DECISIONS = {
    "D1": {"name": "the AI panel is trusted as a second labeller", "role": "decision",
           "statement": f"Trusted only if, on S2 AND on S3, the judge-chosen answers reach Cohen's kappa >= {KAPPA_TRUST} with the "
                        f"truth (S2: harness 'uses'; S3: the human 'mistake_agent'), with the lower end of the 95% bootstrap interval "
                        f">= {KAPPA_TRUST_LOW}, on at least {MIN_N} judged items per set. Otherwise 'not trusted' (or 'not testable' "
                        "when a set has too few judged items).",
           "why": f"{KAPPA_TRUST} is the lower bound of 'substantial' agreement (Landis and Koch 1977), the usual bar at which a "
                  "second annotator is accepted. The point alone could be luck at about 55 to 60 items (the interval's half-width is "
                  f"near 0.15 to 0.2 there), so the interval's lower end must also clear {KAPPA_TRUST_LOW} ('moderate'); asking the "
                  f"lower end itself to reach {KAPPA_TRUST} would need near-perfect agreement at this n. Both sets must pass because "
                  "S2 alone (a mechanical string check) is easier than the judgement S1 asks for, and S3 is a human-labelled set.",
           "expected": "S2 to hold (the truth is a string check the evidence shows). S3 likely to fail: the best method in the Who&When "
                       "paper names the right agent in 53.5% of runs, which is a kappa near 0.4; so D1 is likely 'not trusted'."},
    "S1_use": {"name": "what the S1 answers may be used for", "role": "consequence of D1",
               "statement": f"If D1 holds, the judge-chosen S1 labels are reported as a second label of the {S1_REJECTED + 11} links: "
                            f"kappa >= {S1_CONFIRM_KAPPA} with the one reader's labels (point estimate) is reported as 'one reader's "
                            "labels confirmed', below it as 'disputed', and every disagreement is listed for a human. If D1 does not "
                            "hold, the S1 answers are reported as unvalidated AI opinions and are not called a second label.",
               "why": "S1 has no truth; a panel may stand in for a second labeller there only after it has shown its reliability "
                      "where the truth is known. The same kappa bar as D1, as is usual between two labellers."},
    "R1": {"name": "does the debate help", "role": "reported",
           "statement": "For each model on S2 and S3: final-round accuracy minus round-1 accuracy on the same items, 95% paired bootstrap "
                        "interval; 'helps' if the interval is above 0, 'hurts' if below, else 'no measurable change'.",
           "why": "Seeing the other's answer can fix errors or make both copy one mistake; the protocol should show which."},
    "R2": {"name": "agreement as a filter", "role": "reported",
           "statement": f"On S2 and S3: accuracy on the items where both final answers agree; 'usable' if its Wilson 95% lower end is "
                        f">= {AGREE_ACCURACY}.",
           "why": f"Items both models agree on could skip the judge; an automatic label wrong more than one time in five "
                  f"(below {AGREE_ACCURACY}) would be worse than the single reading it is meant to check."},
    "R3": {"name": "the judge on the disagreements", "role": "reported",
           "statement": "On S2 and S3, among items where the two final answers differ: the judge's accuracy; 'better than a coin' if "
                        "its Wilson 95% lower end is above 0.5.",
           "why": "Where the models agree the judge cannot change the answer; its own contribution is only on the disagreements."},
}
METRICS = {
    "labels compared": "S1/S2: 'yes' / 'no' / 'unclear'; S3: the agent (the step is scored apart). A missing or invalid answer is "
                       "'none' and counts as wrong. A model's final answer is its round-2 answer, or its round-1 answer when round 2 "
                       "is invalid.",
    "accuracy": "share of items right, Wilson 95% interval (harness.wilson)",
    "F1 (S2)": "on 'yes' (used): 2TP / (2TP + FP + FN); 95% percentile interval from 2000 resamples of items, random.Random(7)",
    "kappa": "Cohen's kappa (labelkit.cohen_kappa) with a 95% bootstrap interval (labelkit.bootstrap_kappa, 2000 draws, seed 7): "
             "each method against the truth (S2, S3) or the one reader (S1); between the two reviewers (round 1, final); the judge "
             "against each reviewer",
    "methods": "each model alone in round 1, round 2 and final; 'agreement' (the shared final label, else none); the judge "
               "(the final answer of the model it picks); S2 also lists the R38 flag and the content baseline on the same items, "
               "marked unfair (the items were chosen where they disagree)",
    "S3 step": "exact step accuracy for every method, Wilson 95% interval; by layout; the paper's numbers for scale only",
    "S2 strata": "accuracy on the disagreement items and on the agreement sample separately: the sample is enriched for hard "
                 "items, so its kappa is not the population's",
    "usage": "calls and tokens per model and per set, from the harness Budget (provider-reported usage; the worst case when none)",
}


def prereg_record(items_by_set, meta=None):
    head = H._git("rev-parse", "HEAD")[1]
    dirty = [l[3:] for l in H._git("status", "--porcelain", "--", *REVIEW_CODE)[1].splitlines()]
    entries = registered_entries()
    todo = H.models_to_confirm()
    est = budget_estimate(items_by_set)
    return {
        "kind": PREREG_KIND, "version": VERSION, "written_utc": _now(),
        "status": "final" if not todo and set(items_by_set) == set(SETS) else "draft",
        "to_confirm": todo + [f"item set {s} not built" for s in SETS if s not in items_by_set],
        "what": "Two models from two providers review each item independently, then see each other's answer and may revise; "
                "Claude, in the session that runs the review (not through an API), picks the better final answer from a blind "
                "packet. The panel's reliability is measured where the truth is known (S2, S3) before its answers are used where "
                "it is not (S1). Everything below is fixed before any API call.",
        "why": "No second human has labelled the release's links (agenttrace/claims/audited_links.json: one reader, the "
               "authors' AI assistant).",
        "reviewers": entries, "reviewers_how": "the harness's registered models (harness.REAL_MODELS), each through "
               "harness.EnvKeyProvider: key read from the named environment variable only; host in harness.CONFIRMED_API_HOSTS",
        "confirmed_api_hosts": list(H.CONFIRMED_API_HOSTS),
        "judge": {"who": "Claude (Anthropic), in the session that runs the review; not called through an API",
                  "reads": "reports/review/<set>/judge_packet.jsonl only: each item's evidence (the text both models saw) and the "
                           "two final answers with their reasons as A and B (order per item from JUDGE_SEED); no truth, no prior "
                           "label, no tool output, no model name, no selection stratum",
                  "writes": "reports/review/<set>/judge.jsonl: " + JUDGE_FORMAT,
                  "must_not_read": "judge_key.json, items/, answers/, prereg.json's item list, truth/, the Who&When files, "
                                   "audited_links.json, while judging"},
        "request": {"max_reply_tokens": MAX_REPLY_TOKENS, "temperature": "not sent (provider default): not seeded",
                    "retries": {"on": "HTTP 429, 5xx, lost", "schedule_seconds": list(H.RETRY_SCHEDULE),
                                "counted": "every attempt against the call cap (harness._request)"}},
        "protocol": {"round1": "each model alone: system prompt + the item's prompt",
                     "round2": "the same conversation + the model's own round-1 reply + the other model's round-1 answer "
                               "(label or agent/step, confidence, facts, cited, reason) as JSON; it may revise",
                     "order": "per item: deepseek round 1, glm round 1, deepseek round 2, glm round 2; sets S1, S2, S3",
                     "final": "round 2 if it parses, else round 1 (recorded)",
                     "saved": "reports/review/<set>/answers/<item>.json: every reply verbatim, its usage, the parsed answer",
                     "resume": "the same command continues: finished calls are kept, counts stay on the caps (ledger-<model>.json)"},
        "sets": {
            "S1": {"name": SET_NAMES["S1"], "question": QUESTIONS["S1"], "data": "redacted_columns.csv", "pack": RELEASE_PACK,
                   "selection": f"every current delivery of the rule on the release ({(meta or {}).get('S1', {}).get('current_deliveries', 'see items')}) "
                                f"plus random.Random({S1_SEED}).sample of {S1_REJECTED} from the audited links the rule does not report "
                                "(sorted by write_id, read_id)",
                   "seed": S1_SEED, "truncation": f"each record: labelkit.excerpt with {S1_WINDOW} characters either side of the "
                   "first occurrence of the place (its type prefix removed); if the place is not in the record, the first reader's "
                   f"snippet locates the window (the snippet is not shown); else the first {2 * S1_WINDOW} characters; cuts marked "
                   "'[...]'; records as the rule reads them (fragments joined, R13a)",
                   "labels": list(LABELS["S1"]), "facts": dict(S1_FACTS),
                   "compared_with": "the one reader's labels: true_message -> yes, unclear -> unclear, every other -> no "
                                    "(labelkit.first_reader_answer); not truth"},
            "S2": {"name": SET_NAMES["S2"], "question": QUESTIONS["S2"], "runs": [_rel(r) for r in HARNESS_RUNS],
                   "selection": "over every shared-place delivery (write, reader) of every swarm of both runs: every one where the "
                                "tool's R38 flag (auto view, harness.tool_view) and the content baseline (harness.trace_baselines) "
                                f"disagree, plus random.Random({S2_SEED}).sample of as many from those where they agree",
                   "seed": S2_SEED, "counts": (meta or {}).get("S2"),
                   "evidence": "from the trace alone: the written line (writer, place, text), what the reader's first read of "
                               "that place after the write returned, and the reader's own outputs (lines written, answers "
                               "submitted) before and after that read",
                   "truncation": f"lines and answers at most {H.TEXT_CAP} characters (the harness's own cap); the read's result "
                                 f"cut at {S2_RETURNED_CAP} characters; at most {S2_OUTPUTS_CAP} outputs before and after",
                   "labels": list(LABELS["S2"]), "truth": "truth/<swarm>.json 'uses' (harness.derive_truth), never shown"},
            "S3": {"name": SET_NAMES["S3"], "question": QUESTIONS["S3"], "data": "datasets-ext/who_and_when",
                   "selection": f"random.Random({S3_SEED}): per layout in sorted order, sample of {S3_PER_LAYOUT} runs "
                                "(readers_failure.who_and_when_files order, sorted)",
                   "seed": S3_SEED, "evidence": "the task, its correct answer (the Who&When 'with ground truth' setting, as the "
                   "human annotators had it), the agents in the log, every step with its speaker (and recipient or kind)",
                   "truncation": f"each step cut to max({S3_STEP_MIN}, min({S3_STEP_MAX}, {S3_LOG_CHARS} // steps)) characters: "
                                 "the first two thirds and the last third, the cut marked with its size; the task and the answer "
                                 f"each at most {S3_TEXT_CAP} characters the same way",
                   "labels": "an agent of the log and a step of the log", "truth": "mistake_agent and mistake_step, never shown"},
        },
        "prompts": prompts_record(),
        "items": {s: {"n": len(v), "sha256": _sha([it["sha256"] for it in v]),
                      "items": [{"item": it["item"], "sha256": it["sha256"], "source": it["source"], "selection": it.get("selection")}
                                for it in v]} for s, v in items_by_set.items()},
        "sources_sha256": source_hashes(items_by_set),
        "metrics": METRICS, "decisions": DECISIONS,
        "thresholds": {"kappa_trust": KAPPA_TRUST, "kappa_trust_low": KAPPA_TRUST_LOW, "min_n": MIN_N,
                       "agree_accuracy": AGREE_ACCURACY, "s1_confirm_kappa": S1_CONFIRM_KAPPA, "draws": DRAWS, "seed": BOOT_SEED},
        "budget": est, "caps": est["caps"],
        "code_sha256": code_hashes(), "code_sha256_how": "sha256 of each file's bytes, paths relative to the repository",
        "git_head": head, "uncommitted_code_files": dirty,
        "commands": {"run": "python3 -m agenttrace.review run --provider env",
                     "judge": "Claude writes reports/review/<set>/judge.jsonl from judge_packet.jsonl",
                     "score": "python3 -m agenttrace.review score"},
        "no_change_after": "No prompt, item, seed, threshold or line of the hashed code changes after this file is committed; "
                           "`run --provider env` refuses unless this file is committed unchanged at HEAD, is final, and every "
                           "hash (code, items, sources, prompts, caps, models) still matches. A failed decision is reported as failed.",
        "limits": [
            "The judge is Claude, the same model family as the one reader who labelled S1 (the authors' AI assistant), and it "
            "has worked in this repository; its S1 choices are not independent of the first reading. S2 and S3 measure it "
            "where that does not matter.",
            "S2's truth is a string check; S2's items are enriched for the cases where two finders disagree, so its numbers "
            "are not the population's (the strata are reported apart).",
            "S2's swarms were written by the same two models that review them.",
            "S1 and S3 send dataset text to the two providers (OpenCode and Z.ai): the Swarm Traces release states no licence, "
            "and Who&When includes GAIA tasks and answers. That is the account holder's decision to make before the run.",
            "Replies are not seeded; a second run would differ.",
        ],
    }


def write_prereg(path=None, items_dir=None, force=False, meta=None):
    path = path or PREREG_FILE
    if os.path.exists(path) and not force:
        raise FileExistsError(f"{path} exists; the pre-registration is written once (--force rewrites it and records what it replaced)")
    items = {s: v for s, v in ((s, load_items(s, items_dir)) for s in SETS) if v is not None}
    old = _load(path) if os.path.exists(path) else None
    rec = prereg_record(items, meta)
    if old is not None:
        rec["replaces"] = {"file_sha256": _sha_file(path), "written_utc": old.get("written_utc"),
                           "same_items": old.get("items") == rec["items"], "same_prompts": old.get("prompts") == rec["prompts"]}
    _write_json(path, rec)
    return rec


def check_prereg(path=None, provider="env", items_dir=None, out=None, allow_uncommitted=False):
    """Refuse (ReviewRefused, every problem listed) unless the run about to start is the registered one: the same code,
    prompts, items (each hash), truth sources, models, hosts and caps; for a real run also final and committed
    unchanged at HEAD. Returns (what run.json records, the items by set, the caps)."""
    path = path or PREREG_FILE
    rec = _load(path)
    if rec is None:
        raise ReviewRefused(f"no readable pre-registration at {path}; write it with `python3 -m agenttrace.review prereg` and commit it")
    bad = []
    if rec.get("kind") != PREREG_KIND:
        bad.append("the file is not a review pre-registration")
    now = code_hashes()
    reg = rec.get("code_sha256") or {}
    changed = sorted(f for f in set(reg) | set(now) if reg.get(f) != now.get(f))
    if changed:
        bad.append("code changed since the pre-registration: " + ", ".join(changed))
    if rec.get("prompts") != json.loads(json.dumps(prompts_record())):
        bad.append("the prompts differ from the registered ones")
    items = {}
    for s, block in (rec.get("items") or {}).items():
        got = load_items(s, items_dir)
        if got is None:
            bad.append(f"items of {s} not built ({_rel(items_path(s, items_dir))}): run `python3 -m agenttrace.review build`")
            continue
        for it in got:
            if it.get("sha256") != _sha({"evidence": it["evidence"], "prompt": it["prompt"]}):
                bad.append(f"{it.get('item')}: its hash does not match its content")
                break
        if [{"item": it["item"], "sha256": it["sha256"], "source": it["source"], "selection": it.get("selection")} for it in got] != block.get("items"):
            bad.append(f"the items of {s} differ from the registered ones")
        items[s] = got
    if provider == "env" and set(items) != set(SETS):
        bad.append("a real run reviews all three sets; registered: " + ", ".join(sorted(items)))
    try:
        src = source_hashes(items)
    except OSError as e:
        src = None
        bad.append(f"a truth source is missing: {e}")
    if src is not None and src != rec.get("sources_sha256"):
        bad.append("a truth source changed since the pre-registration")
    if rec.get("reviewers") != registered_entries() or rec.get("confirmed_api_hosts") != list(H.CONFIRMED_API_HOSTS):
        bad.append("the registered reviewers or API hosts differ from harness.REAL_MODELS / CONFIRMED_API_HOSTS")
    est = budget_estimate(items) if items else None
    if est and (rec.get("caps") or {}) != est["caps"]:
        bad.append("the caps differ from the registered ones")
    sha = _sha_file(path)
    if out:
        prev = _load(os.path.join(out, "run.json"))
        if prev and (prev.get("prereg") or {}).get("file_sha256") != sha:
            bad.append(f"{out} holds another review; a review starts in an empty folder or resumes its own")
    if provider == "env":
        if os.path.abspath(out or REVIEW_DIR) != os.path.abspath(REVIEW_DIR):
            bad.append(f"a real review writes into {_rel(REVIEW_DIR)} only (one review per pre-registration)")
        if rec.get("status") != "final" or H.models_to_confirm():
            bad.append("the pre-registration is a draft: " + ", ".join(rec.get("to_confirm") or H.models_to_confirm()))
        if not allow_uncommitted and not H.committed_unchanged(path):
            bad.append(f"{_rel(path)} is not committed unchanged at HEAD; commit it before the run")
    if bad:
        raise ReviewRefused("; ".join(bad))
    info = {"file": _rel(path), "file_sha256": sha, "written_utc": rec.get("written_utc"), "status": rec.get("status"),
            "committed_unchanged": H.committed_unchanged(path), "allow_uncommitted": bool(allow_uncommitted), "code_matches": True}
    return info, items, rec["caps"]


# ------------------------------------------------------------------ command line

def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m agenttrace.review", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build the item sets into reports/review/items/ (needs the datasets)")
    b.add_argument("--sets", default=",".join(SETS))
    b.add_argument("--items-dir", default=ITEMS_DIR)
    b.add_argument("--data", default=RELEASE_DATA)
    b.add_argument("--ww", default=WW_ROOT)
    b.add_argument("--runs", nargs="*", default=None)
    g = sub.add_parser("prereg", help="write the pre-registration from the built items")
    g.add_argument("--out", default=PREREG_FILE)
    g.add_argument("--items-dir", default=ITEMS_DIR)
    g.add_argument("--force", action="store_true")
    e = sub.add_parser("budget", help="calls and tokens per set and per model, and the caps")
    e.add_argument("--items-dir", default=ITEMS_DIR)
    r = sub.add_parser("run", help="review every item with both models (resumable)")
    r.add_argument("--provider", choices=("fake", "env"), default="fake")
    r.add_argument("--out", default=REVIEW_DIR)
    r.add_argument("--prereg", default=PREREG_FILE)
    r.add_argument("--items-dir", default=ITEMS_DIR)
    r.add_argument("--allow-uncommitted-prereg", action="store_true", help="fake runs and tests only (recorded)")
    r.add_argument("--max-calls", type=int, default=None, help="lower each model's call cap (never above the registered one)")
    r.add_argument("--max-tokens", type=int, default=None, help="lower each model's token cap (never above the registered one)")
    p = sub.add_parser("packets", help="(re)write the judge packets from the saved answers")
    p.add_argument("--out", default=REVIEW_DIR)
    p.add_argument("--items-dir", default=ITEMS_DIR)
    j = sub.add_parser("fake-judge", help="dry runs only: a judge that picks the more confident answer")
    j.add_argument("--out", required=True)
    j.add_argument("--items-dir", default=ITEMS_DIR)
    s = sub.add_parser("score", help="score the saved answers and the judge's decisions")
    s.add_argument("--out", default=REVIEW_DIR)
    s.add_argument("--items-dir", default=ITEMS_DIR)
    a = ap.parse_args(argv)

    def present(items_dir):
        return {k: v for k, v in ((k, load_items(k, items_dir)) for k in SETS) if v is not None}

    if a.cmd == "build":
        meta = build([x.strip() for x in a.sets.split(",") if x.strip()], a.items_dir, a.data, a.runs, a.ww)
        old = (_load(os.path.join(a.items_dir, "build.json")) or {}).get("meta") or {}
        _write_json(os.path.join(a.items_dir, "build.json"), {"built": _now(), "meta": {**old, **meta}})
        return 0
    if a.cmd == "prereg":
        try:
            meta = (_load(os.path.join(a.items_dir, "build.json")) or {}).get("meta")
            rec = write_prereg(a.out, a.items_dir, force=a.force, meta=meta)
        except FileExistsError as ex:
            print(str(ex), file=sys.stderr)
            return 2
        bb = rec["budget"]
        print(f"wrote {a.out} ({rec['status']}): " + ", ".join(f"{k} {v['n']} items" for k, v in rec["items"].items()) +
              f"; per model {bb['per_model']['calls']} calls, about {bb['per_model']['tokens_pessimistic']:,} tokens at worst; "
              f"caps {rec['caps']['calls']} calls, {rec['caps']['tokens']:,} tokens per model. Commit it before the run.")
        return 0
    if a.cmd == "budget":
        print(json.dumps(budget_estimate(present(a.items_dir)), indent=1))
        return 0
    if a.cmd == "packets":
        for k, v in write_packets(a.out, present(a.items_dir)).items():
            print(k, v)
        return 0
    if a.cmd == "fake-judge":
        try:
            fake_judge(a.out, present(a.items_dir))
        except ReviewRefused as ex:
            print(f"No fake judge: {ex}", file=sys.stderr)
            return 2
        return 0
    if a.cmd == "score":
        try:
            res = score(a.out, present(a.items_dir))
        except ReviewRefused as ex:
            print(f"Not scored: {ex}", file=sys.stderr)
            return 2
        print(f"D1: {res['decisions']['D1']['verdict']}")
        return 0
    # run
    try:
        info, items, caps = check_prereg(a.prereg, provider=a.provider, items_dir=a.items_dir, out=a.out,
                                         allow_uncommitted=a.allow_uncommitted_prereg)
    except ReviewRefused as ex:
        print(f"No run: {ex}. Nothing was sent.", file=sys.stderr)
        return 2
    try:
        providers = fake_providers() if a.provider == "fake" else env_providers(registered_entries())
    except H.NoKey as ex:
        print(f"No run: {ex}. Nothing was sent. (Keys are read from the environment only.)", file=sys.stderr)
        return 2
    except ValueError as ex:
        print(f"No run: {ex}. Nothing was sent.", file=sys.stderr)
        return 2
    try:
        run = run_review(providers, a.out, items, caps, prereg=info, max_calls=a.max_calls, max_tokens=a.max_tokens)
    except ReviewRefused as ex:
        print(f"No run: {ex}. Nothing was sent.", file=sys.stderr)
        return 2
    print("reviewed: " + ", ".join(f"{k} {v}/{run['items_planned'][k]}" for k, v in run["items_done"].items()) + "; " +
          ", ".join(f"{n} {d['calls']} calls, {d['tokens']} tokens" for n, d in run["budgets"].items()) +
          (f"; stopped: {run['stopped']['message']}. The same command resumes it" if run.get("stopped") else ""))
    print("judge packets: " + ", ".join(_rel(os.path.join(a.out, SET_DIRS[k], "judge_packet.jsonl")) for k in items))
    return 1 if run.get("stopped") else 0


if __name__ == "__main__":
    sys.exit(main())
