"""Who talked to whom: the tool's pair recovery beside three trivial baselines, under a rule written down first.

    python3 -I agenttrace/pair_baselines.py prereg    # write reports/external/pair_baselines_prereg.json (once)
    python3 -I agenttrace/pair_baselines.py run       # score everything -> reports/external/pair_baselines.{json,md}
    python3 -I agenttrace/pair_baselines.py check who_and_when|mast_small|moltbook_baselines|salt   # JSON, for the tests

The setting is the one the tool is scored in (agenttrace/failure_eval.py, agenttrace/external_eval.py): recipients
withheld, so a method sees only who spoke, in what order, and the text. A pair is (writer, reader) inside one scoring
unit, a set per unit, counted once per unit and pooled over units:
  Who&When Hand-Crafted, MAST-Data   unit = run; truth = the (sender, recipient) pairs the log addresses
  Moltbook                           unit = community; truth = (author of the parent, author of the comment) for
                                     every logged reply (external_eval.reply_truth)
The tool's pairs are produced by the existing code exactly as it scores itself (failure_eval.measure on the withheld
rows; for Moltbook the inferred deliveries read by a comment, as in external_eval.moltbook_one).

Baselines (a "conversation" is a run for Who&When and MAST-Data, a thread for Moltbook; records with no speaker are
skipped; a link from an agent to itself is never made):
  previous_speaker  (speaker of the previous record, speaker of this record)
  co_occurrence     every ordered pair of two different speakers of the conversation
  name_mention      the speaker and every other speaker of the conversation whose name appears in the text
                    (case-insensitive, not inside a longer word), oriented as the dataset orients an addressed record:
                    (speaker, named) for Who&When and MAST-Data, (named, speaker) for Moltbook

The decision rule and its parameters are read from the pre-registration file; this module does not restate them.
Agent names are never written to the reports.
"""
import datetime as dt
import hashlib
import json
import os
import random
import re
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if __package__ in (None, ""):          # run by path under python3 -I: the repository is not on the path yet
    sys.path.insert(0, ROOT)
    __package__ = "agenttrace"
    import agenttrace  # noqa: F401

from . import external_eval as EE                                 # noqa: E402
from . import failure_eval as FE                                  # noqa: E402
from . import readers_failure as RF                               # noqa: E402

DATA = os.path.join(ROOT, "datasets-ext")
OUT = os.path.join(ROOT, "reports", "external")
PREREG = os.path.join(OUT, "pair_baselines_prereg.json")
RESULTS = os.path.join(OUT, "pair_baselines.json")
SUMMARY = os.path.join(OUT, "pair_baselines.md")
WW_DIR = os.path.join(DATA, "who_and_when")
MAST_FILE = os.path.join(DATA, "mast_data", "MAD_full_dataset.json")
MOLT_DIR = EE.MOLT_DIR
SALT_DIR = EE.SALT_DIR

BASELINES = ("previous_speaker", "co_occurrence", "name_mention")
METHODS = ("tool",) + BASELINES
DRAWS, SEED = 2000, 7
DATASETS = ("who_and_when", "mast_data", "moltbook")
# what changed in this file after the pre-registration was written (its hash there is of the first version)
CHANGES_AFTER_PREREG = ("after the first full run: caveats added to the summary text, a post-hoc ChatDev check "
                        "(chatdev_ties) added to the results; the baselines, the scoring, the rule and the data are unchanged, "
                        "and every number of the first run is reproduced")
CODE_FILES = ("agenttrace/pair_baselines.py", "agenttrace/failure_eval.py", "agenttrace/external_eval.py",
              "agenttrace/readers_failure.py", "agenttrace/readers_public.py", "agenttrace/session.py") + FE.TOOL_FILES


# ------------------------------------------------------------------ the three baselines

def previous_speaker(turns):
    """turns: [(speaker, text)] of one conversation in order. {(previous speaker, speaker)}."""
    out, prev = set(), None
    for s, _ in turns:
        if s is None:
            continue
        if prev is not None and prev != s:
            out.add((prev, s))
        prev = s
    return out


def co_occurrence(turns):
    sp = {s for s, _ in turns if s is not None}
    return {(a, b) for a in sp for b in sp if a != b}


_NAME_RX = {}


def _name_rx(name):
    rx = _NAME_RX.get(name)
    if rx is None:
        rx = _NAME_RX[name] = re.compile(r"(?<![0-9A-Za-z_])" + re.escape(name) + r"(?![0-9A-Za-z_])", re.I)
    return rx


def name_mention(turns, speaker_first=True):
    """{(speaker, named)} (or {(named, speaker)}) for every other speaker of the conversation named in a record's text."""
    sp = {s for s, _ in turns if s is not None and str(s).strip()}
    out = set()
    for s, text in turns:
        if s is None or not text:
            continue
        for n in sp:
            if n != s and (s, n) not in out and _name_rx(n).search(text):
                out.add((s, n) if speaker_first else (n, s))
    return out


def baselines(conversations, speaker_first=True):
    """conversations: [[(speaker, text)]] of one scoring unit. {baseline: set of pairs}, the union over conversations."""
    out = {b: set() for b in BASELINES}
    for turns in conversations:
        out["previous_speaker"] |= previous_speaker(turns)
        out["co_occurrence"] |= co_occurrence(turns)
        out["name_mention"] |= name_mention(turns, speaker_first)
    return out


# ------------------------------------------------------------------ scoring

def counts(pred, truth):
    return {"found": len(pred), "true": len(truth), "both": len(pred & truth)}


def f1_of(both, found, true):
    return 2 * both / (found + true) if (found + true) else None


def _pct(vals, q):
    return vals[int(q * (len(vals) - 1))]


def score(units, methods=METHODS, draws=DRAWS, seed=SEED):
    """units: [{"id", "counts": {method: {found, true, both}}}]. Pooled precision and recall with Wilson intervals,
    F1 with a percentile interval from resampling whole units (one resample shared by every method), and the paired
    difference of F1 between the tool and each baseline."""
    out = {}
    tot = {m: [sum(u["counts"][m][k] for u in units) for k in ("both", "found", "true")] for m in methods}
    rng = random.Random(seed)
    n = len(units)
    boot = {m: [] for m in methods}
    for _ in range(draws):
        idx = [rng.randrange(n) for _ in range(n)]
        for m in methods:
            b = f = t = 0
            for i in idx:
                c = units[i]["counts"][m]
                b, f, t = b + c["both"], f + c["found"], t + c["true"]
            boot[m].append(f1_of(b, f, t))
    for m in methods:
        b, f, t = tot[m]
        vals = sorted(v for v in boot[m] if v is not None)
        out[m] = {"pairs_found": f, "pairs_logged": t, "pairs_both": b,
                  "precision": FE.rate(b, f), "recall": FE.rate(b, t),
                  "f1": None if f1_of(b, f, t) is None else round(f1_of(b, f, t), 4),
                  "f1_ci95": [round(_pct(vals, 0.025), 4), round(_pct(vals, 0.975), 4)] if vals else None}
    if "tool" in methods:
        for m in methods:
            if m == "tool":
                continue
            d = sorted(x - y for x, y in zip(boot["tool"], boot[m]) if x is not None and y is not None)
            out[m]["tool_minus_this_f1_ci95_paired"] = [round(_pct(d, 0.025), 4), round(_pct(d, 0.975), 4)] if d else None
    return out


def decide(table, rule):
    """Apply the pre-registered rule to one dataset's table. rule: the 'decision_rule' object of the prereg file."""
    base = [m for m in rule["baselines"] if table.get(m) and table[m]["f1"] is not None]
    best = max(base, key=lambda m: (table[m]["f1"], table[m]["f1_ci95"][1]))
    t, b = table["tool"]["f1_ci95"], table[best]["f1_ci95"]
    if t[0] > b[1]:
        rel = "tool above, intervals apart"
    elif b[0] > t[1]:
        rel = "baseline above, intervals apart"
    else:
        rel = "intervals overlap"
    return {"best_baseline": best, "tool_f1": table["tool"]["f1"], "tool_f1_ci95": t,
            "best_baseline_f1": table[best]["f1"], "best_baseline_f1_ci95": b, "relation": rel,
            "verdict": "holds" if rel == "tool above, intervals apart" else "fails"}


# ------------------------------------------------------------------ the datasets

def _turns(rows):
    return [(r["actor"], r["text"]) for r in rows]


def addressed_unit(name, rows, real_clock, tool=True):
    """One Who&When or MAST-Data run with at least one addressed record, scored as failure_eval scores it."""
    truth = {(s, r) for _, s, r in RF.logged_messages(rows)}
    preds = baselines([_turns(rows)], speaker_first=True)
    if tool:
        timed = rows if real_clock else RF.clocked(rows)
        b = FE.measure(RF.withheld(timed), name)
        preds["tool"] = {(f, t) for _, f, t in b["inferred"]}
    return {"id": name, "counts": {m: counts(p, truth) for m, p in preds.items()}}


def who_and_when_units(tool=True, root=WW_DIR):
    out = []
    for r in RF.load_who_and_when(root):
        if r["subset"] == "Hand-Crafted" and r["rows"] and RF.logged_messages(r["rows"]):
            out.append(addressed_unit(r["run"], r["rows"], real_clock=False, tool=tool))
    return out


def mast_units(tool=True, path=MAST_FILE, layouts=RF.MAST_ADDRESSED):
    out = []
    for r in RF.load_mast(path):
        if r["mas"] in layouts and r["rows"] and RF.logged_messages(r["rows"]):
            u = addressed_unit(r["run"], r["rows"], real_clock=r["mas"] in RF.MAST_TIMED, tool=tool)
            u["layout"] = r["mas"]
            out.append(u)
    return out


def _author(r):
    return r.get("agent_name") or r.get("agent_id")


def moltbook_threads(rows):
    """[[(speaker, text)]]: one conversation per thread, ordered by time then id (as external_eval orders them)."""
    th = defaultdict(list)
    for r in sorted(rows, key=lambda r: (str(r.get("created_at")), str(r["id"]))):
        thread = str(r["post_id"]) if r.get("post_id") not in (None, "") else str(r["id"])
        text = r.get("content") if r.get("post_id") not in (None, "") else "\n".join(
            str(x) for x in (r.get("title"), r.get("content"), r.get("url")) if x)
        th[thread].append((_author(r), text or ""))
    return list(th.values())


def moltbook_tool_pairs(s, rows):
    """The tool's pairs as external_eval.moltbook_one takes them: inferred deliveries in a thread, read by a comment."""
    from .messages import DIRECT_HOW
    comment_ids = {str(r["id"]) for r in rows if r.get("post_id") not in (None, "")}
    inf = [d for d in s.flow["_deliveries"] if d.get("how") != DIRECT_HOW and str(d.get("channel", "")).startswith("place:")
           and d["read_id"] in comment_ids]
    return {(d["from"], d["to"]) for d in inf}


def moltbook_units(tool=True, withheld_check=False, root=MOLT_DIR, max_rows=None):
    from . import readers_public as RP
    out = []
    for c in sorted(EE.moltbook_index(root)["communities"], key=lambda c: c["rank"]):
        if max_rows and c["rows"] > max_rows:
            continue
        path = os.path.join(root, "jsonl", c["file"])
        rows = EE._jsonl(path)
        truth_rows, _, _ = EE.reply_truth(rows)
        truth = {(x, y) for _, _, x, y in truth_rows}
        preds = baselines(moltbook_threads(rows), speaker_first=False)
        u = {"id": c["community"], "rank": c["rank"]}
        if tool:
            preds["tool"] = moltbook_tool_pairs(EE.load(c["community"], "auto", path=path), rows)
        if withheld_check:
            recs = [dict(x, to=None, parent=None) for x in RP.read_moltbook(rows, c["community"])]
            u["withheld_tool"] = counts(moltbook_tool_pairs(EE.load(c["community"] + ".jsonl", "auto", rows=recs), rows), truth)
        u["counts"] = {m: counts(p, truth) for m, p in preds.items()}
        out.append(u)
    return out


def previous_speaker_timed(rows):
    """Post hoc, not a pre-registered baseline: previous speaker where records with the same time are not ordered
    (the speaker of the latest record with an earlier time), as the tool treats a tie."""
    rows = [x for x in rows if x["actor"]]
    out = set()
    for i, x in enumerate(rows):
        j = i - 1
        while j >= 0 and rows[j]["time"] == x["time"]:
            j -= 1
        if j >= 0 and rows[j]["actor"] != x["actor"]:
            out.add((rows[j]["actor"], x["actor"]))
    return out


def chatdev_ties(path=MAST_FILE):
    b = f = t = 0
    for r in RF.load_mast(path):
        if r["mas"] == "ChatDev" and r["rows"] and RF.logged_messages(r["rows"]):
            truth = {(s, x) for _, s, x in RF.logged_messages(r["rows"])}
            pred = previous_speaker_timed(r["rows"])
            b, f, t = b + len(pred & truth), f + len(pred), t + len(truth)
    return {"what": "Post hoc, outside the rule: ChatDev's previous-speaker baseline when records that share a logged time "
                    "(to the second) are not ordered, as the tool treats them",
            "pairs_both": b, "pairs_found": f, "pairs_logged": t, "precision": FE.rate(b, f), "recall": FE.rate(b, t),
            "f1": round(f1_of(b, f, t), 4)}


def salt_structure(root=SALT_DIR):
    """Why SALT is not scored: who sends to whom across the whole dataset."""
    from . import readers_public as RP
    d = os.path.join(root, "jsonl", "episodes")
    pairs, agents, msgs = defaultdict(int), defaultdict(set), 0
    for f in sorted(os.listdir(d)):
        if not f.endswith(".jsonl"):
            continue
        for r in EE._jsonl(os.path.join(d, f)):
            for m in RP._messages(r.get("communication")):
                pairs[f"{m.get('sender')}->{m.get('receiver')}"] += 1
                agents[r["run_id"]] |= {m.get("sender"), m.get("receiver")}
                msgs += 1
    per = defaultdict(int)
    for v in agents.values():
        per[len(v)] += 1
    return {"messages": msgs, "runs_with_messages": len(agents), "sender_receiver_pairs": dict(pairs),
            "runs_by_number_of_agents": {str(k): v for k, v in sorted(per.items())}}


# ------------------------------------------------------------------ hashes and the pre-registration

def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _folder(d, suffix):
    files = {os.path.relpath(os.path.join(a, f), ROOT): sha256_file(os.path.join(a, f))
             for a, _, fs in os.walk(d) for f in fs if f.endswith(suffix)}
    files = dict(sorted(files.items()))
    digest = hashlib.sha256("".join(f"{k}\t{v}\n" for k, v in files.items()).encode()).hexdigest()
    return {"files": len(files), "digest_of_sorted_list": digest, "sha256": files}


def code_hashes():
    return {rel: sha256_file(os.path.join(ROOT, rel)) for rel in CODE_FILES}


def data_hashes():
    out = {}
    if os.path.isdir(os.path.join(WW_DIR, "Hand-Crafted")):
        out["who_and_when_hand_crafted"] = _folder(os.path.join(WW_DIR, "Hand-Crafted"), ".json")
    if os.path.isfile(MAST_FILE):
        out["mast_data"] = {"sha256": {os.path.relpath(MAST_FILE, ROOT): sha256_file(MAST_FILE)}}
    if EE.moltbook_present(MOLT_DIR):
        idx = os.path.join(MOLT_DIR, "jsonl", "communities.json")
        f = _folder(os.path.join(MOLT_DIR, "jsonl", "communities"), ".jsonl")
        f["sha256"][os.path.relpath(idx, ROOT)] = sha256_file(idx)
        out["moltbook"] = f
    if EE.salt_present(SALT_DIR):
        out["salt_episodes"] = _folder(os.path.join(SALT_DIR, "jsonl", "episodes"), ".jsonl")
    return out


def write_prereg(force=False):
    if os.path.exists(PREREG) and not force:
        raise SystemExit(f"{PREREG} exists: a pre-registration is written once")
    doc = {
        "what": "Pre-registration: does the tool's who-talked-to-whom recovery beat trivial baselines? Written before any "
                "baseline was computed or any pair score was looked at in this comparison.",
        "written_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "known_before_writing": "The tool's own pair scores were already published in reports/external/*/summary.md "
                                "(e.g. Who&When Hand-Crafted: pair recall 91 of 92, pair precision 91 of 237). No baseline "
                                "number had been computed.",
        "setting": "Recipients withheld, as the tool is scored: a method sees only who spoke, in what order, and the text "
                   "(and, on Moltbook, which thread a record is in, which the tool also sees).",
        "pair": "(writer, reader) inside one scoring unit, as a set per unit, pooled over units; identical to "
                "failure_eval.link_counts (pairs_*) and external_eval.moltbook_one (by_pair).",
        "datasets": {
            "who_and_when": {"subset": "Hand-Crafted, runs with at least one addressed record", "unit": "run",
                             "truth": "(sender, recipient) of every record the log addresses (readers_failure.logged_messages)"},
            "mast_data": {"subset": "the three layouts whose log addresses records: AppWorld, ChatDev, HyperAgent; runs with at "
                                    "least one addressed record", "unit": "run", "truth": "as Who&When",
                          "verdict_on": "the three layouts pooled; each layout also reported, with the rule applied as a secondary result"},
            "moltbook": {"subset": "the 40 communities of reports/external/moltbook", "unit": "community",
                         "conversation": "thread (a post and its comments)",
                         "truth": "(author of the parent, author of the comment) for every logged reply to another agent "
                                  "(external_eval.reply_truth); the parent fields are never given to a baseline"},
            "salt": {"decision": "scored only if its logged recipients make pair recovery non-trivial (more than two agents "
                                 "in a run, or messages not all addressed to the one other agent); otherwise reported as not "
                                 "usable, with the counts that show it"}},
        "methods": {
            "tool": "the existing code path, unchanged: failure_eval.measure on readers_failure.withheld rows (inferred deliveries); "
                    "Moltbook: inferred deliveries in a thread read by a comment, as in external_eval.moltbook_one",
            "previous_speaker": "(speaker of the previous record that has a speaker, speaker of this record) in the conversation, "
                                "when the two differ",
            "co_occurrence": "every ordered pair of two different speakers of the conversation",
            "name_mention": "the speaker and every other speaker of the conversation whose name appears in the record's text, "
                            "case-insensitive, not inside a longer word (regex (?<![0-9A-Za-z_])NAME(?![0-9A-Za-z_])); oriented "
                            "as the dataset orients an addressed record: (speaker, named) on Who&When and MAST-Data, "
                            "(named, speaker) on Moltbook, where the logged pair is (answered author, replier)"},
        "metrics": {
            "precision": "pairs both found and logged / pairs found, pooled; Wilson 95% interval",
            "recall": "pairs both found and logged / pairs logged, pooled; Wilson 95% interval",
            "f1": "2 * both / (found + logged), pooled",
            "f1_interval": f"percentile 95% interval from {DRAWS} resamples of whole units with replacement, "
                           f"random.Random({SEED}); the same resamples for every method",
            "secondary": "paired bootstrap interval of (tool F1 - baseline F1) from the same resamples: reported, not part of the rule"},
        "decision_rule": {
            "baselines": list(BASELINES),
            "best_baseline": "the baseline with the highest pooled F1 on the dataset (ties: the higher upper interval bound)",
            "rule": "The core claim holds on a dataset only if the tool's F1 beats the best trivial baseline with "
                    "non-overlapping 95% intervals (the tool's lower bound is above the best baseline's upper bound); "
                    "otherwise it fails there.",
            "applies_to": ["who_and_when", "mast_data", "moltbook"]},
        "deviations": "Any change to the code or the data after this file is reported in pair_baselines.json by comparing "
                      "the hashes below with those at run time.",
        "code_sha256": code_hashes(),
        "data_sha256": data_hashes(),
    }
    os.makedirs(OUT, exist_ok=True)
    with open(PREREG, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1)
        f.write("\n")
    return doc


# ------------------------------------------------------------------ the run

def run(log=print):
    with open(PREREG, encoding="utf-8") as f:
        pre = json.load(f)
    rule = pre["decision_rule"]
    started = dt.datetime.now(dt.timezone.utc)
    res = {"what": "The tool's pair recovery against three trivial baselines; rule from pair_baselines_prereg.json.",
           "generated_utc": started.strftime("%Y-%m-%dT%H:%M:%SZ"), "tool_version": FE._version(),
           "prereg_file_sha256": sha256_file(PREREG), "prereg_written_utc": pre["written_utc"],
           "rebuild": "python3 -I agenttrace/pair_baselines.py run", "datasets": {}}
    now_code = code_hashes()
    res["code_changed_since_prereg"] = sorted(k for k, v in now_code.items() if pre["code_sha256"].get(k) != v)
    res["changes_after_prereg"] = CHANGES_AFTER_PREREG
    now_data = data_hashes()
    res["data_changed_since_prereg"] = sorted(k for k in pre["data_sha256"]
                                              if (pre["data_sha256"][k] or {}).get("sha256") != (now_data.get(k) or {}).get("sha256"))
    log("Who&When ...")
    ww = who_and_when_units()
    log("MAST-Data ...")
    ma = mast_units()
    log("Moltbook ...")
    mo = moltbook_units(withheld_check=True)
    for name, units in (("who_and_when", ww), ("mast_data", ma), ("moltbook", mo)):
        t = score(units)
        d = {"units": len(units), "unit": pre["datasets"][name]["unit"], "methods": t, "decision": decide(t, rule)}
        res["datasets"][name] = d
    by = defaultdict(list)
    for u in ma:
        by[u["layout"]].append(u)
    res["datasets"]["mast_data"]["by_layout"] = {}
    for lay, us in sorted(by.items()):
        t = score(us)
        res["datasets"]["mast_data"]["by_layout"][lay] = {"units": len(us), "methods": t, "decision_secondary": decide(t, rule)}
    res["datasets"]["mast_data"]["chatdev_ties_post_hoc"] = chatdev_ties()
    saved = None
    if os.path.isfile(os.path.join(OUT, "moltbook", "results.json")):
        with open(os.path.join(OUT, "moltbook", "results.json"), encoding="utf-8") as f:
            saved = json.load(f)
    wh = {k: sum(u["withheld_tool"][k] for u in mo) for k in ("found", "true", "both")}
    res["datasets"]["moltbook"]["tool_with_reply_fields_removed"] = {
        "what": "The existing Moltbook score loads the reader's records, which carry the reply (to, parent). This check removes "
                "both before the tool runs, so the tool sees what the baselines see. Reported, not used by the rule.",
        "pairs_found": wh["found"], "pairs_logged": wh["true"], "pairs_both": wh["both"],
        "precision": FE.rate(wh["both"], wh["found"]), "recall": FE.rate(wh["both"], wh["true"]),
        "f1": round(f1_of(wh["both"], wh["found"], wh["true"]), 4),
        "same_as_scored": wh == {"found": res["datasets"]["moltbook"]["methods"]["tool"]["pairs_found"],
                                 "true": res["datasets"]["moltbook"]["methods"]["tool"]["pairs_logged"],
                                 "both": res["datasets"]["moltbook"]["methods"]["tool"]["pairs_both"]}}
    # the tool's numbers here against the saved reports (the same code path, so they should be equal)
    rep = {}
    s_ww = FE.saved("who_and_when")
    if s_ww:
        w = s_ww["groups"]["Hand-Crafted"]["who_talked_to_whom"]["recipients_withheld"]
        rep["who_and_when"] = {"saved": [w["pair_recall"]["k"], w["pair_precision_vs_logged"]["n"], w["pair_recall"]["n"]],
                               "now": [res["datasets"]["who_and_when"]["methods"]["tool"][k] for k in ("pairs_both", "pairs_found", "pairs_logged")]}
    s_ma = FE.saved("mast_data")
    if s_ma:
        sv = [0, 0, 0]
        for lay in RF.MAST_ADDRESSED:
            w = s_ma["groups"][lay]["who_talked_to_whom"]["recipients_withheld"]
            sv = [sv[0] + w["pair_recall"]["k"], sv[1] + w["pair_precision_vs_logged"]["n"], sv[2] + w["pair_recall"]["n"]]
        rep["mast_data"] = {"saved": sv, "now": [res["datasets"]["mast_data"]["methods"]["tool"][k] for k in ("pairs_both", "pairs_found", "pairs_logged")]}
    if saved:
        p = saved["inference"]["by_pair"]
        rep["moltbook"] = {"saved": [p["both"], p["found"], p["true"]],
                           "now": [res["datasets"]["moltbook"]["methods"]["tool"][k] for k in ("pairs_both", "pairs_found", "pairs_logged")]}
    for v in rep.values():
        v["equal"] = v["saved"] == v["now"]
    res["tool_reproduces_saved_reports"] = rep
    res["salt"] = {"scored": False, **salt_structure(),
                   "why": "Every run has exactly two agents and every message goes from one to the other, so the logged pairs "
                          "are always both directions between the two agents; co-occurrence recovers them all with nothing "
                          "wrong, and no method can do better. Pair recovery is not a test on this dataset."} \
        if EE.salt_present(SALT_DIR) else {"scored": False, "why": "not downloaded"}
    res["seconds"] = round((dt.datetime.now(dt.timezone.utc) - started).total_seconds(), 1)
    with open(RESULTS, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
        f.write("\n")
    with open(SUMMARY, "w", encoding="utf-8") as f:
        f.write(markdown(res, pre))
    return res


# ------------------------------------------------------------------ the summary

NAMES = {"tool": "Tool (write then read)", "previous_speaker": "Previous speaker", "co_occurrence": "All co-occurring pairs",
         "name_mention": "Name mention"}
TITLES = {"who_and_when": "Who&When, Hand-Crafted", "mast_data": "MAST-Data (AppWorld, ChatDev, HyperAgent pooled)",
          "moltbook": "Moltbook (40 communities)"}


def _r(x):
    if not x or x.get("share") is None:
        return "–"
    return f"{x['k']:,}/{x['n']:,} = {100 * x['share']:.1f}% ({100 * x['ci95'][0]:.1f}–{100 * x['ci95'][1]:.1f})"


def _f(m):
    return "–" if m["f1"] is None else f"{m['f1']:.3f} ({m['f1_ci95'][0]:.3f}–{m['f1_ci95'][1]:.3f})"


def _table(t):
    L = ["| Method | Precision | Recall | F1 (95%, units resampled) | Tool F1 minus this (paired 95%) |", "|---|---|---|---|---|"]
    for m in METHODS:
        x = t[m]
        d = x.get("tool_minus_this_f1_ci95_paired")
        L.append(f"| {NAMES[m]} | {_r(x['precision'])} | {_r(x['recall'])} | {_f(x)} | "
                 f"{'–' if not d else f'{d[0]:+.3f} to {d[1]:+.3f}'} |")
    return L


def _ties_text(res):
    c = res["datasets"]["mast_data"].get("chatdev_ties_post_hoc")
    t = res["datasets"]["mast_data"]["by_layout"].get("ChatDev", {}).get("methods", {}).get("tool")
    if not c or not t:
        return ""
    return (f"Post hoc (outside the rule): when same-time records are not ordered, previous speaker finds {c['pairs_found']:,} pairs, "
            f"{c['pairs_both']:,} logged, F1 {c['f1']:.3f}, against the tool's {t['f1']:.3f} there; its lead on ChatDev comes from "
            "the file order of such ties.")


def markdown(res, pre):
    L = ["# Who talked to whom: the tool against trivial baselines", "",
         f"Generated {res['generated_utc']} by `{res['rebuild']}` (Swarm Tracer {res['tool_version']}). Every number is in "
         "`pair_baselines.json`. The decision rule was written first, in `pair_baselines_prereg.json` "
         f"({pre['written_utc']}).", "",
         f"**Rule.** {pre['decision_rule']['rule']} Best baseline: {pre['decision_rule']['best_baseline']}.", "",
         "**Setting.** Recipients withheld: each method sees who spoke, in what order, and the text. A pair is (writer, reader) "
         "inside a run (a community on Moltbook), counted once there. Precision and recall: pooled, Wilson 95%. "
         f"F1: 95% percentile interval over {DRAWS:,} resamples of whole runs (communities), seed {SEED}.", "",
         "**Baselines.** Previous speaker: link the speaker of the record before to the speaker of this one. All co-occurring "
         "pairs: every ordered pair of two speakers in the conversation. Name mention: link a speaker to any other speaker of the "
         "conversation named in their text (case-insensitive, whole word). The conversation is the run (a thread on Moltbook).", "",
         "## Verdicts", "", "| Dataset | Units | Tool F1 | Best baseline | Its F1 | Intervals | Verdict |", "|---|---|---|---|---|---|---|"]
    for name, d in res["datasets"].items():
        c = d["decision"]
        unit = {"run": "runs", "community": "communities"}.get(d["unit"], d["unit"])
        L.append(f"| {TITLES[name]} | {d['units']:,} {unit} |{c['tool_f1']:.3f} ({c['tool_f1_ci95'][0]:.3f}–{c['tool_f1_ci95'][1]:.3f}) | "
                 f"{NAMES[c['best_baseline']]} | {c['best_baseline_f1']:.3f} ({c['best_baseline_f1_ci95'][0]:.3f}–{c['best_baseline_f1_ci95'][1]:.3f}) | "
                 f"{c['relation']} | **{c['verdict']}** |")
    for name, d in res["datasets"].items():
        L += ["", f"## {TITLES[name]}", "", *_table(d["methods"])]
        if name == "mast_data":
            L += ["", "By layout (the rule applied to each as a secondary result):", ""]
            for lay, x in d["by_layout"].items():
                c = x["decision_secondary"]
                L += [f"**{lay}** ({x['units']} runs): best baseline {NAMES[c['best_baseline']]}; {c['relation']}; {c['verdict']}.", "",
                      *_table(x["methods"]), ""]
        if name == "moltbook":
            w = d["tool_with_reply_fields_removed"]
            L += ["", f"Check: with the reply fields (to, parent) removed before the tool runs, the tool finds {w['pairs_found']:,} pairs, "
                      f"{w['pairs_both']:,} logged: precision {_r(w['precision'])}, recall {_r(w['recall'])}, F1 {w['f1']:.3f} "
                      f"({'the same as' if w['same_as_scored'] else 'different from'} the score above, which is the existing one)."]
    s = res["salt"]
    L += ["", "## SALT: not scored", "", s["why"]
          + (f" Counted: {s['messages']:,} messages in {s['runs_with_messages']:,} runs; sender to receiver: "
             + ", ".join(f"{k} {v:,}" for k, v in s["sender_receiver_pairs"].items())
             + "; runs by number of agents: " + ", ".join(f"{k}: {v:,}" for k, v in s["runs_by_number_of_agents"].items()) + "."
             if "messages" in s else "")]
    rep = res["tool_reproduces_saved_reports"]
    L += ["", "## Caveats", "",
          "- The logs address only some records (an instruction, not the answer to it). A pair the log does not hold is not shown "
          "to be wrong, for every method alike; precision here is against what the log happens to address.",
          "- Pairs inside a run are not independent, so the Wilson intervals on precision and recall are too narrow. The F1 interval "
          "resamples whole runs and is the one the rule uses.",
          "- On Moltbook one community (general) holds most of the pairs, and only 40 communities are resampled.",
          "- The previous-speaker baseline is close to the tool's own rule (link a reader to the record just before it); "
          "a tie with it says the rest of the tool adds little to pair recovery, not that the tool is wrong.",
          "- Name mention is a plain string match on the speakers' names; short or common names match ordinary words.",
          "- HyperAgent logs only the sub-agents' reports to the Planner (Navigator->Planner), never the Planner's instructions. "
          "Name mention finds the Planner naming its sub-agents, the unlogged direction, so it scores 0 there; in either "
          "direction it would find them.",
          "- On ChatDev the log prints times to the second and many records share one. The tool does not order records with the "
          "same time; the previous-speaker baseline uses the order of the file. " + _ties_text(res),
          "- Who&When Hand-Crafted has 58 runs; 57 address at least one record and are scored (as in the existing report).",
          "- The tool also sees each record's kind (e.g. 'instruction'); the baselines do not use it.",
          "- The tool's numbers here reproduce the saved reports: "
          + "; ".join(f"{k} {'yes' if v['equal'] else 'NO'} (both, found, logged {v['now']})" for k, v in rep.items()) + ".",
          f"- Code changed since the pre-registration: {', '.join(res['code_changed_since_prereg']) or 'none'}"
          + (f" ({res['changes_after_prereg']})" if res["code_changed_since_prereg"] else "") + ". "
          f"Data changed: {', '.join(res['data_changed_since_prereg']) or 'none'}.", ""]
    return "\n".join(L)


# ------------------------------------------------------------------ values the tests assert, for a `python3 -I` child

def check(name):
    if name == "who_and_when":
        us = who_and_when_units()
        return {"units": len(us), "methods": score(us, draws=200)}
    if name == "mast_small":
        us = mast_units(layouts=("AppWorld", "HyperAgent"))
        return {"units": len(us), "methods": score(us, draws=200)}
    if name == "moltbook_baselines":
        us = moltbook_units(tool=False)
        return {"units": len(us), "totals": {m: {k: sum(u["counts"][m][k] for u in us) for k in ("found", "true", "both")} for m in BASELINES}}
    if name == "salt":
        return salt_structure()
    raise ValueError(name)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    os.environ.setdefault("SWARM_TRACER_NO_CACHE", "1")
    if not argv or argv[0] not in ("prereg", "run", "check"):
        print(__doc__)
        return 2
    if argv[0] == "prereg":
        write_prereg(force="--force" in argv)
        print(f"wrote {PREREG}")
        return 0
    if argv[0] == "check":
        json.dump(check(argv[1]), sys.stdout)
        return 0
    res = run()
    print(f"wrote {RESULTS} and {SUMMARY} in {res['seconds']} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
