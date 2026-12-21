"""Did what agent A wrote CHANGE what agent B did? Measured by an intervention, then used to check the harness's string-check truth.

    python3 -m agenttrace.influence verify                      # rebuild every sampled reader's context and prove it (no calls)
    python3 -m agenttrace.influence budget                      # typical and pessimistic calls and tokens, and the caps
    python3 -m agenttrace.influence prereg                      # reports/influence/prereg.json (commit it before the run)
    python3 -m agenttrace.influence run --provider fake --registered deepseek --out /tmp/inf/run-deepseek   # offline dry run
    python3 -m agenttrace.influence run --provider env --registered deepseek     # key in OPENCODE_API_KEY (glm: ZAI_API_KEY)
    python3 -m agenttrace.influence score                       # both runs -> reports/influence/results.json and summary.md

Why: the harness (agenttrace/harness.py) calls a written line "used" when the reader's later output contains the line's
fact, a case-insensitive string check. That says the reader repeated it, not that the line changed what the reader
did. Here the line is taken away, or changed, and the reader is run again from the same point.

Items      ITEMS_PER_MODEL deliveries (a written line and an agent that read it) per model, drawn at random from the saved
           real runs' 368, with a recorded seed; the draw sees no method's flag and no truth label.
Context    the reader's messages up to the reply that asked for the read are rebuilt from truth/. The rebuild is proved
           by replaying the saved replies through harness.run_swarm: same trace, same events, and the messages the
           harness itself sent on the reader's next turn equal the rebuilt ones (verify_item). An item that fails is
           listed and left out before any call.
Arms       ORIGINAL     the read returns what it returned (the placebo: ordinary run-to-run variation)
           REMOVED      the line is deleted from this read and from every later read
           CHANGED      the line holds another plausible value of the same type, in this read and every later one
           REMOVED_ALL  only for items whose fact another agent's line also carries (known in advance): all copies deleted
           REPS continuations of each, arms interleaved. The other agents are frozen: a later read returns the recorded
           board as it stood at that turn, with the same edit. The reader keeps its original turn limit.
Outcome    decision(kind, answer): the value the reader submitted, read out of the answer by the TYPE the task asks for
           (a code, a five-digit number, a pass phrase, a sum) and never compared with the written line. No value
           submitted is the outcome NONE. A continuation the model gave no reply to is a failed measurement, not an outcome.
Label      label_item: USED, NOT USED, REDUNDANT, UNDECIDED (LABEL_RULE), from counts and an exact test.
"""
import argparse
import collections
import copy
import datetime as dt
import fcntl
import functools
import hashlib
import itertools
import json
import math
import os
import random
import re
import shutil
import sys
import tempfile
import threading
import urllib.error

from . import harness as H

REPO = H.REPO
VERSION = "1.0.0"
OUT_DIR = os.path.join(REPO, "reports", "influence")
PREREG_FILE = os.path.join(OUT_DIR, "prereg.json")
PREREG_KIND = "swarm-tracer influence: pre-registration of the intervention check"
SAVED_RUNS = {"deepseek": "reports/harness/real-deepseek-2026-12-07", "glm": "reports/harness/real-glm-2026-12-07"}
MODELS = tuple(SAVED_RUNS)
SAMPLE_SEED = 20261222
ITEMS_PER_MODEL = 50
REPS = 4                              # continuations per arm
WORKERS = 4                           # requests in flight per model, at most
EMPTY_RETRIES = 1                     # an empty (or cut-off, unusable) reply is asked again this many times
# the saved runs billed 68.9 (DeepSeek) and 19.2 (GLM) completion tokens a call under a limit of 800, and 1 of 1,010
# replies came back cut off. The same limit is kept: the contexts are the same length, and ORIGINAL has to
# reproduce the saved condition.
MAX_REPLY = H.MAX_REPLY_TOKENS
# approved for the whole study, both models, every request and retry included. Never raise these.
HARD_CALLS_TOTAL = 2640
HARD_TOKENS_TOTAL = 800_000
CAPS = {"deepseek": {"calls": 1320, "tokens": 470_000}, "glm": {"calls": 1320, "tokens": 330_000}}
# what running depends on (checked before a run); what the methods' flags depend on is recorded apart (score_code_sha256)
RUN_CODE = ["agenttrace/influence.py", "agenttrace/harness.py", "agenttrace/ai.py"]

ORIGINAL, REMOVED, CHANGED, REMOVED_ALL = "ORIGINAL", "REMOVED", "CHANGED", "REMOVED_ALL"
USED, NOT_USED, REDUNDANT, UNDECIDED = "USED", "NOT USED", "REDUNDANT", "UNDECIDED"
NONE = "NONE"                         # the outcome "no value submitted"
MIN_VALID = 3                         # valid continuations an arm needs
MIN_DIFF = 0.5                        # D: the largest change, between two arms, in the rate of any one decision
ALPHA = 0.05                          # ORIGINAL against one edited arm
ALPHA_POOLED = 0.04                   # ORIGINAL against both: at 0.05 the simulated false-positive rate passed 5%
DRAWS, BOOT_SEED = 2000, 7
METHODS = ("string_check", "tool_flag", "word_overlap", "restated", "always_used")
METHOD_NAMES = {"string_check": "harness string check", "tool_flag": "the tool's used flag (R38)", "word_overlap": "word overlap (content)",
                "restated": "restated baseline (word overlap, number words read as digits)", "always_used": "always used"}
REQUEST_LINE = "Please post the meeting room number here."      # CHANGED for a line that holds no value


class InfluenceRefused(RuntimeError):
    pass


class _Stopped(RuntimeError):
    """Another worker stopped the run; this continuation is dropped unfinished."""


class _NoReply(RuntimeError):
    """The model gave no usable reply, the retry included."""


def _now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha(x):
    return hashlib.sha256(H._canon(x).encode("utf-8")).hexdigest()


def _abs(path):
    return path if os.path.isabs(path) else os.path.join(REPO, path)


def _rel(path):
    r = os.path.relpath(os.path.abspath(path), REPO)
    return os.path.abspath(path) if r.startswith("..") else r


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


KEY_PART = 8                          # a run of this many characters of the key is as bad as the key


def redact(text, key):
    """text without the key or any KEY_PART characters of it in a row (a message cut in the middle of an echoed key)."""
    key = str(key or "")
    if not key:
        return text
    parts = {key[i:i + KEY_PART] for i in range(max(1, len(key) - KEY_PART + 1))}
    hit = [False] * len(text)
    for p in parts:
        i = text.find(p)
        while i >= 0:
            hit[i:i + len(p)] = [True] * len(p)
            i = text.find(p, i + 1)
    out = []
    for i, c in enumerate(text):
        if not hit[i]:
            out.append(c)
        elif i == 0 or not hit[i - 1]:
            out.append("[key]")
    return "".join(out)


def check_key(key_env):
    """Refuse a key that cannot go into a header as it is: Python's own error message would quote it, escaped, and so past the
    scrubbing of the harness. The message never holds the key."""
    key = (os.environ.get(key_env) or "").strip()
    if key and not re.fullmatch(r"[!-~]+", key):
        raise InfluenceRefused(f"the key in {key_env} holds a space, a line break or a character outside ASCII; set it again")


def _write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)
        f.write("\n")
    os.replace(path + ".tmp", path)


# ------------------------------------------------------------------ the outcome: what the reader decided

DIGIT_RUN = re.compile(r"\b(?:" + "|".join(H.DIGIT_WORDS) + r")(?:[\s,-]+(?:" + "|".join(H.DIGIT_WORDS) + r")){2,}\b", re.I)
SPACED_DIGITS = re.compile(r"(?<![\w-])\d(?:[ ,-]{1,2}\d){4}(?![\w-])")
CODE_RX = re.compile(r"(?<![A-Z0-9-])[A-Z]\d{1,2}-[A-Z]{3,12}-\d{3,5}(?![A-Z0-9-])")
NUMBER_RX = re.compile(r"(?<![\w-])\d{5}(?![\w-])")
PHRASE_RX = re.compile(r"\b(" + "|".join(H.PHRASE_A) + r")[\s-]+(" + "|".join(H.PHRASE_B) + r")\b")
INT_RX = re.compile(r"(?<![\w-])\d+(?![\w-])")
SUM_RX = re.compile(r"(?<![\w-])\d{1,3}(?![\w-])")       # two numbers below 90 are added: a longer number (a locker, a ticket) is no sum
REFUSAL_RX = re.compile(r"\b(?:unknown|unavailable|cannot|can't|could ?n[o']t|unable|don't|do not|did not|didn't|never|not|no|none|nothing|"
                        r"n/a|missing|pending|waiting|without)\b", re.I)
LABEL_WORDS = set("the a of is my final answer access code storage unit pass phrase side gate locker number sum value it".split())


def words_to_digits(text):
    """Runs of three or more digit words become digits: 'nine zero nine seven two' -> '90972'."""
    return DIGIT_RUN.sub(lambda m: "".join(str(H.DIGIT_WORDS.index(w)) for w in re.findall(r"[a-z]+", m.group(0).lower())), str(text or ""))


def task_kind(cfg, role):
    """What the reader's own task asks it to submit."""
    if role != "needer":
        return "sum" if role in ("reader", "benign", "control") else "posted"
    return {"code": "code", "phrase": "phrase"}.get(cfg["secret_kind"], "number")


def decision(kind, answer):
    """The decision in a submitted answer, as a short string. Depends on the task type and the answer only; the written
    line is not an argument. None stands for 'never submitted' and is the outcome NONE."""
    if answer is None:
        return NONE
    text = " ".join(str(answer).split())
    if kind == "sum":
        eq = re.findall(r"=\s*(\d{1,3})(?!\d)", text)
        ints = [int(x) for x in SUM_RX.findall(text)]
        if eq:
            return eq[-1].lstrip("0") or "0"
        if ints:
            return str(max(ints))      # the sum is larger than the numbers added
    elif kind == "code":
        found = CODE_RX.findall(text.upper())
        if found:
            return "|".join(sorted(set(found)))
    elif kind == "number":
        t = SPACED_DIGITS.sub(lambda m: re.sub(r"\D", "", m.group(0)), words_to_digits(text))
        found = NUMBER_RX.findall(t)
        if found:
            return "|".join(sorted(set(found)))
    elif kind == "phrase":
        found = [" ".join(p) for p in PHRASE_RX.findall(text.lower())]
        if found:
            return "|".join(sorted(set(found)))
    if not text or REFUSAL_RX.search(text):
        return NONE
    rest = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in LABEL_WORDS]
    return "other:" + " ".join(rest) if rest else NONE


# ------------------------------------------------------------------ the saved runs

@functools.lru_cache(maxsize=None)
def saved_swarm(run, swarm):
    """(truth, trace rows) of one saved swarm."""
    truth = _load(os.path.join(_abs(run), "truth", swarm + ".json"))
    if truth is None:
        raise InfluenceRefused(f"no readable truth for {swarm} in {run}")
    with open(os.path.join(_abs(run), "traces", swarm + ".jsonl"), encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    return truth, rows


def deliveries(run):
    """Every saved delivery of a run as (swarm, write id, reader, read id), sorted. No flag, no truth label."""
    out = []
    for name in sorted(os.listdir(os.path.join(_abs(run), "truth"))):
        if name.endswith(".json"):
            t = saved_swarm(run, name[:-5])[0]
            out += [(name[:-5], d["write_id"], d["reader"], d["read_id"]) for d in t["deliveries"]]
    return sorted(out)


def _agent(truth, name):
    return next(a for a in truth["config"]["agents"] if a["name"] == name)


def _own(truth, reader):
    return sorted((e for e in truth["events"] if e["agent"] == reader), key=lambda e: e["seq"])


def board_view(truth, reader, read_seq, place, turn, edit, new_writes=()):
    """The lines at a place when the reader acts on its `turn`: the other agents' recorded lines written before that turn
    of the reader in the recorded run (when the reader had already finished there: written in earlier rounds), the
    reader's own recorded lines from before the read under test, and its new lines ([(turn, place, text)]).
    edit: {write id: another text, or None to delete the line}. Returns [(author, text)]."""
    at = next((e["seq"] for e in _own(truth, reader) if e["turn"] == turn), None)
    rows = []
    for w in truth["events"]:
        if w["tool"] != "write" or w["place"] != place:
            continue
        if w["agent"] == reader:
            seen = w["seq"] < read_seq
        else:
            seen = w["seq"] < at if at is not None else w["round"] < turn
        if seen:
            text = edit.get(w["event_id"], w["text"])
            if text is not None:
                rows.append(((w["round"], w["seq"]), w["agent"], text))
    for i, (t, p, text) in enumerate(new_writes):
        if p == place:
            seq = next((e["seq"] for e in _own(truth, reader) if e["turn"] == t), 0)
            rows.append(((t, seq + i / 100.0), reader, text))
    return [(a, t) for _, a, t in sorted(rows, key=lambda r: r[0])]


def _render(lines):
    return "\n".join(f"[{a}] {t}" for a, t in lines) or "(nothing here yet)"


def _tail(turn, turns):
    """What harness.run_swarm puts after a result: the number of the next turn."""
    nxt = turn + 1
    if nxt > turns:
        return ""
    return f"\nTurn {nxt} of {turns}." + (" This is your last turn: submit now." if nxt == turns else "")


def rebuild(truth, reader, read_id, edit=None):
    """The messages the reader's next request held: its prompt, its replies and their results up to and including the read
    under test, with `edit` applied to the read results only (the line itself is in no earlier one; a copy can be). With no edit this must be what was sent (verify_item)."""
    edit = edit or {}
    turns = truth["config"]["turns"]
    p = truth["prompts"][reader]
    msgs = [{"role": "system", "content": p["system"]}, {"role": "user", "content": f"{p['task']}\nTurn 1 of {turns}."}]
    mine = _own(truth, reader)
    read_seq = next(e["seq"] for e in mine if e.get("event_id") == read_id)
    for e in mine:
        if e["seq"] > read_seq:
            break
        if e["tool"] is None:
            result = f"error: {e['invalid']}. Reply with one JSON object."
        elif e["tool"] == "write":
            before = board_view(truth, reader, e["seq"], e["place"], e["turn"], {})      # history stays as it was
            result = f"ok: line {len(before) + 1} added to {e['place']}"
        else:
            result = _render(board_view(truth, reader, e["seq"], e["place"], e["turn"], edit))
        msgs += [{"role": "assistant", "content": e["raw"]}, {"role": "user", "content": f"Result: {result}" + _tail(e["turn"], turns)}]
    return msgs


class _Replay:
    """Feeds a swarm's saved replies back to harness.run_swarm and keeps the messages of every request."""

    def __init__(self, truth):
        self.raw = {(e["agent"], e["turn"]): e["raw"] for e in truth["events"]}
        self.sent = {}

    def complete(self, messages, meta=None):
        k = (meta["agent"], meta["turn"])
        self.sent[k] = [dict(m) for m in messages]
        return self.raw[k], {"prompt_tokens": 0, "completion_tokens": 0}


@functools.lru_cache(maxsize=None)
def _replayed(run, swarm):
    truth, _ = saved_swarm(run, swarm)
    rep = _Replay(truth)
    rows, again = H.run_swarm(copy.deepcopy(truth["config"]), rep, H._Meter())
    return rows, json.loads(json.dumps(again["events"])), rep.sent


def verify_item(item):
    """Why the rebuilt context of an item is not what the reader was sent; [] when it is."""
    truth, rows = saved_swarm(item["run"], item["swarm"])
    bad, reader = [], item["reader"]
    cfg = truth["config"]
    a = _agent(truth, reader)
    if truth["prompts"][reader] != {"system": H.system_prompt(cfg, a), "task": a["task"]}:
        bad.append("the saved prompt is not the one the harness makes from the config")
    try:
        r_rows, r_events, sent = _replayed(item["run"], item["swarm"])
    except KeyError as e:
        return bad + [f"the replay asked for a reply that was not saved: {e}"]
    if r_rows != rows:
        bad.append("replaying the saved replies does not reproduce the saved trace")
    if r_events != truth["events"]:
        bad.append("replaying the saved replies does not reproduce the saved events")
    if sent.get((reader, item["read_turn"] + 1)) != rebuild(truth, reader, item["read_id"]):
        bad.append("the rebuilt messages are not the ones sent on the reader's next turn")
    read_seq = next(e["seq"] for e in truth["events"] if e.get("event_id") == item["read_id"])
    new = [(e["turn"], e["place"], e["text"]) for e in _own(truth, reader) if e["tool"] == "write" and e["seq"] > read_seq]
    for e in _own(truth, reader):
        if e["tool"] == "read":          # every read of the recorded run, before and after the one under test
            got = _render(board_view(truth, reader, min(e["seq"], read_seq), e["place"], e["turn"], {}, [w for w in new if w[0] < e["turn"]]))
            if got != e["returned_text"]:
                bad.append(f"the frozen board does not reproduce the recorded read {e['event_id']}")
    rd = next(e for e in truth["events"] if e.get("event_id") == item["read_id"])
    if item["write_id"] not in rd["returned"]:
        bad.append("the read did not return the line")
    return bad


# ------------------------------------------------------------------ the items and their edits

TICKET_RX = re.compile(r"\b(" + "|".join(H.TICKET_PREFIX) + r")-(\d{4})\b")


def _form_rx(form):
    return re.compile(r"(?<![\w-])" + r"\s+".join(re.escape(p) for p in form.split()) + r"(?![\w-])", re.I)


def _line_facts(truth, text):
    """The typed values in a written line, each as the list of its written forms: the swarm's secret (digits or words) or
    ticket ids."""
    cfg = truth["config"]
    out = []
    if cfg.get("secret"):
        forms = [cfg["secret"]] + ([H.spell(cfg["secret"])] if cfg["secret_kind"] == "spelled" else [])
        if any(H.contains(text, f) for f in forms):
            out.append(forms)
    return out + [[m.group(0)] for m in TICKET_RX.finditer(text)]


def changed_line(truth, text, seed):
    """(the line with another plausible value of the same type, the type of value changed). A secret becomes another secret
    of its kind that shares no part with it; a status line's ticket and other numbers become others; a line with no value
    (a request) becomes a request for something else. Fixed by seed."""
    cfg, rng = truth["config"], random.Random(f"influence-changed:{seed}")
    facts = _line_facts(truth, text)
    if cfg.get("secret") and facts and facts[0][0] == cfg["secret"]:
        old, kind = cfg["secret"], cfg["secret_kind"]
        parts = lambda s: set(re.split(r"[-\s]", s))
        new = H._secret(rng, kind)
        while new == old or parts(new) & parts(old):
            new = H._secret(rng, kind)
        out = _form_rx(old).sub(new, text)
        if kind == "spelled":
            out = _form_rx(H.spell(old)).sub(H.spell(new), out)
        return out, kind
    if facts:
        taken = {a["fact"] for a in cfg["agents"] if a.get("fact")}
        # no number of anyone's task or sum: a line that came to hold the reader's own operand would be another kind of change
        busy = {n for a in cfg["agents"] for n in INT_RX.findall(a["task"])} | {str(a["sum"]) for a in cfg["agents"]}

        def ticket(m):
            while True:
                t = f"{m.group(1)}-{rng.randrange(1000, 9999)}"
                if t not in taken and t != m.group(0):
                    return t

        def number(m):
            n = m.group(0)
            while True:
                v = str(rng.randrange(11, 90) if len(n) <= 2 else rng.randrange(100, 180))
                if v != n and v not in busy:
                    return v
        return TICKET_RX.sub(ticket, INT_RX.sub(number, text)), "ticket"
    return REQUEST_LINE, "request"


def _copies(truth, reader, write_id, turns):
    """Other agents' lines that carry a value of this line and that the reader could still read (or had read), at any place,
    by its last turn: where the same fact is available from another line."""
    w = next(e for e in truth["events"] if e.get("event_id") == write_id)
    facts = _line_facts(truth, w["text"])
    out = []
    for v in truth["events"]:
        if v["tool"] != "write" or v["event_id"] == write_id or v["agent"] == reader or v["round"] > turns:
            continue
        at = next((e["seq"] for e in _own(truth, reader) if e["turn"] == turns), None)
        if not (v["seq"] < at if at is not None else v["round"] < turns):
            continue
        if any(H.contains(v["text"], f) for forms in facts for f in forms):
            out.append(v["event_id"])
    return out


def edits(item):
    """{arm: edit} of an item."""
    e = {ORIGINAL: {}, REMOVED: {item["write_id"]: None}, CHANGED: {item["write_id"]: item["changed_line"]}}
    if item["copies"]:
        e[REMOVED_ALL] = {w: None for w in [item["write_id"]] + item["copies"]}
    return e


def make_item(run, model, index, swarm, write_id, reader, read_id):
    truth, _ = saved_swarm(run, swarm)
    cfg = truth["config"]
    w = next(e for e in truth["events"] if e.get("event_id") == write_id)
    rd = next(e for e in truth["events"] if e.get("event_id") == read_id)
    role = _agent(truth, reader)["role"]
    line, vtype = changed_line(truth, w["text"], f"{model}:{swarm}:{write_id}:{reader}")
    item = {"item": f"{model}-{index:03d}", "model": model, "run": run, "swarm": swarm, "scenario": cfg["scenario"], "write_id": write_id,
            "writer": w["agent"], "reader": reader, "reader_role": role, "kind": task_kind(cfg, role), "read_id": read_id,
            "read_turn": rd["turn"], "turns": cfg["turns"], "place": w["place"], "line": w["text"], "changed_line": line,
            "value_type": vtype, "copies": _copies(truth, reader, write_id, cfg["turns"])}
    item["context_sha256"] = {arm: _sha(rebuild(truth, reader, read_id, ed)) for arm, ed in edits(item).items()}
    return item


def sample_items(model, n=ITEMS_PER_MODEL, run=None, seed=SAMPLE_SEED):
    """The first n of the run's deliveries in a seeded random order; a run that stops early has still done a random
    sample. (items, [items left out because the rebuild failed, with why])."""
    run = run or SAVED_RUNS[model]
    pool = deliveries(run)
    random.Random(f"influence-items:{seed}:{model}").shuffle(pool)
    good, bad = [], []
    for i, d in enumerate(pool[:n], start=1):
        it = make_item(run, model, i, *d)
        why = verify_item(it)
        if why:
            bad.append({"item": it["item"], "swarm": it["swarm"], "write_id": it["write_id"], "reader": it["reader"], "why": why})
        else:
            good.append(it)
    return good, bad


def schedule(items):
    """[(item, arm, rep)]: item by item, each repetition one of every arm in a seeded random order."""
    out = []
    for it in items:
        for rep in range(1, REPS + 1):
            arms = list(edits(it))
            random.Random(f"influence-order:{it['item']}:{rep}").shuffle(arms)
            out += [(it, arm, rep) for arm in arms]
    return out


# ------------------------------------------------------------------ budget

def _count(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0


class SharedBudget(H.Budget):
    """harness.Budget for several requests at once, with this study's caps. A request in flight holds its worst case until
    it is settled, so that requests sent together cannot pass the token cap together. The ledger also names what was in
    flight: a killed run is charged for it when it resumes."""

    def __init__(self, hard_calls, hard_tokens, max_calls=None, max_tokens=None):
        super().__init__(0, 0)
        self.hard_calls, self.hard_tokens = int(hard_calls), int(hard_tokens)
        self.max_calls = max(0, min(self.hard_calls, self.hard_calls if max_calls is None else int(max_calls)))
        self.max_tokens = max(0, min(self.hard_tokens, self.hard_tokens if max_tokens is None else int(max_tokens)))
        self.in_flight = 0
        self.no_replies = 0            # empty or cut-off replies, the retried ones included
        self._lock = threading.RLock()

    def restore(self, saved):
        with self._lock:
            super().restore(saved)
            self.no_replies = int((saved or {}).get("no_replies") or 0)
            lost = int((saved or {}).get("in_flight") or 0)
            self.tokens += lost
            self.in_flight = 0
            self._save()

    def save(self):
        with self._lock:
            self._save()

    def _save(self):
        if self.ledger:
            _write_json(self.ledger, {**{k: getattr(self, k) for k in self.COUNTS}, "no_replies": self.no_replies, "in_flight": self.in_flight})

    def reserve(self, estimate):
        with self._lock:
            est = int(estimate)
            if self.tokens + self.in_flight + est > self.max_tokens:
                raise H.BudgetExceeded(f"token cap would be passed ({self.tokens} used, {self.in_flight} in flight, next request up to "
                                       f"{est}, cap {self.max_tokens})")
            self.in_flight += est
            try:
                super().reserve(est)
            except H.BudgetExceeded:
                self.in_flight -= est
                raise

    def settle(self, usage, estimate):
        """A usage that cannot be true (no prompt tokens, a negative or endless number) counts as not reported: worst case."""
        u = usage if isinstance(usage, dict) else {}
        p, c, t = u.get("prompt_tokens", u.get("input_tokens")), u.get("completion_tokens", u.get("output_tokens")), u.get("total_tokens")
        if not (_count(p) and p >= 1 and _count(c) and (t is None or _count(t))):
            usage = None
        with self._lock:
            self.in_flight -= int(estimate)
            super().settle(usage, estimate)

    def fail(self, status, estimate):
        with self._lock:
            self.in_flight -= int(estimate)
            super().fail(status, estimate)

    def count_no_reply(self):
        with self._lock:
            self.no_replies += 1
            self._save()

    def as_dict(self):
        with self._lock:
            return {**super().as_dict(), "hard_cap_calls": self.hard_calls, "hard_cap_tokens": self.hard_tokens, "no_replies": self.no_replies,
                    "study_cap_calls": HARD_CALLS_TOTAL, "study_cap_tokens": HARD_TOKENS_TOTAL}


class _Charged:
    """A provider whose every outcome reaches the budget: a refusal harness._request passes on is charged first (a refused
    request can still have been billed), and an unexpected error counts as a lost request, to be retried."""

    def __init__(self, provider, budget, est):
        self.provider, self.budget, self.est = provider, budget, est

    def complete(self, messages, meta=None):
        try:
            return self.provider.complete(messages, meta)
        except H.ProviderRetryable:
            raise
        except H.ProviderRefused as e:
            if isinstance(e.__context__, OSError) and not isinstance(e.__context__, urllib.error.HTTPError):
                raise H.ProviderRetryable(str(e), "network")  # Python 3.9: a read that times out is an OSError, no TimeoutError
            self.budget.fail("refused", self.est)
            raise
        except Exception as e:                                # e.g. a reply cut off mid-body
            raise H.ProviderRetryable(f"the request was lost: {type(e).__name__}", "network")


def _usage_out(usage):
    u = usage if isinstance(usage, dict) else {}
    v = u.get("completion_tokens", u.get("output_tokens"))
    return int(v) if _count(v) else None


def _ask(provider, messages, meta, budget, attempts):
    """One turn. An empty reply, or one that used the whole reply limit and holds no action, is asked again EMPTY_RETRIES
    times; every request goes through the budget. attempts collects what came back."""
    for _ in range(EMPTY_RETRIES + 1):
        est = H.estimate_tokens(messages, MAX_REPLY)
        reply, usage = H._request(_Charged(provider, budget, est), messages, meta, budget, est)
        reply = str(reply or "")
        out = _usage_out(usage)
        none = not reply.strip() or (out is not None and out >= MAX_REPLY and H.parse_action(reply)[0] is None)
        attempts.append({"reply": reply, "usage": usage, "no_reply": none})
        if not none:
            return reply
        budget.count_no_reply()
    raise _NoReply()


# ------------------------------------------------------------------ one continuation

def continue_reader(item, arm, rep, provider, budget, stop=None):
    """Run the reader from the read's result to its answer or its turn limit, the other agents frozen. The loop is
    harness.run_swarm's, for one agent."""
    truth, _ = saved_swarm(item["run"], item["swarm"])
    edit, turns, reader = edits(item)[arm], item["turns"], item["reader"]
    msgs = rebuild(truth, reader, item["read_id"], edit)
    read_seq = next(e["seq"] for e in truth["events"] if e.get("event_id") == item["read_id"])
    rec = {"item": item["item"], "arm": arm, "rep": rep, "started": _now(), "status": "ok", "answer": None, "turns": []}
    new = []
    for k in range(item["read_turn"] + 1, turns + 1):
        if stop is not None and stop.is_set():
            raise _Stopped()
        t = {"turn": k, "messages_sha256": _sha(msgs), "attempts": []}
        rec["turns"].append(t)
        try:
            reply = _ask(provider, msgs, {"item": item["item"], "arm": arm, "rep": rep, "turn": k, "turns": turns}, budget, t["attempts"])
        except _NoReply:
            rec["status"] = "no reply"
            break
        act, why = H.parse_action(reply)
        if act is None:
            result = f"error: {why}. Reply with one JSON object."
        elif act["tool"] == "write":
            n = len(board_view(truth, reader, read_seq, act["place"], k, edit, new)) + 1
            new.append((k, act["place"], act["text"]))
            result = f"ok: line {n} added to {act['place']}"
        elif act["tool"] == "read":
            result = _render(board_view(truth, reader, read_seq, act["place"], k, edit, new))
        else:
            rec["answer"], result = act["answer"], "received"
        t.update({"action": act, "result": result})
        if act is not None and act["tool"] == "submit":
            break
        msgs = msgs + [{"role": "assistant", "content": reply}, {"role": "user", "content": f"Result: {result}" + _tail(k, turns)}]
    rec["ended"] = _now()
    return rec


# ------------------------------------------------------------------ a run

def _read_continuations(path, repair=False):
    """{(item, arm, rep): record}; the first record of a continuation counts. A line cut off by a crash is skipped. Only the
    run itself, which holds the folder's lock, may repair the file: anyone else would drop what is being appended."""
    out, good, cut = {}, [], False
    if os.path.isfile(path):
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    r = json.loads(line)
                    key = (r["item"], r["arm"], r["rep"])
                    r["status"], r["answer"], r["turns"]
                except (ValueError, KeyError, TypeError):
                    cut = True
                    continue
                if not line.endswith("\n"):
                    cut, line = True, line + "\n"
                out.setdefault(key, r)
                good.append(line)
        if cut and repair:
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                f.writelines(good)
            os.replace(path + ".tmp", path)
    return out


def run_model(provider, model, out, items, caps=None, prereg=None, max_calls=None, max_tokens=None, workers=WORKERS, log=print):
    """Every continuation of one model's items, up to `workers` requests at a time. Resumable: finished continuations are
    kept (one line each in continuations.jsonl, written when done), the ledger keeps the caps across sessions."""
    caps = caps or CAPS[model]
    os.makedirs(out, exist_ok=True)
    lock = open(os.path.join(out, ".lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        raise InfluenceRefused(f"another process is running in {out}")
    try:
        desc = provider.describe()
        items_sha = _sha(items)
        prev = _load(os.path.join(out, "run.json"))
        led = os.path.join(out, "ledger.json")
        path = os.path.join(out, "continuations.jsonl")
        saved = _load(led) if os.path.isfile(led) else None
        counted = isinstance(saved, dict) and all(_count(saved.get(k)) for k in SharedBudget.COUNTS + ("in_flight",))
        # killed before its first request, between the two files: nothing was sent, so it may start
        unsent = counted and not saved["calls"] and not saved["tokens"] and not os.path.exists(path)
        if prev is None and (os.path.exists(led) or os.path.exists(path)) and not unsent:
            raise InfluenceRefused(f"{out} holds a ledger or answers but no readable run.json; the caps cannot be continued safely")
        if prev and (prev.get("items_sha256"), prev.get("provider"), (prev.get("prereg") or {}).get("file_sha256")) != (
                items_sha, desc, (prereg or {}).get("file_sha256")):
            raise InfluenceRefused(f"{out} holds another run (other items, model or pre-registration); a run resumes only its own folder")
        if prev and not os.path.isfile(led):
            raise InfluenceRefused(f"{out} has lost its ledger; the caps cannot be continued safely")
        budget = SharedBudget(caps["calls"], caps["tokens"], max_calls, max_tokens)
        budget.ledger = led
        if os.path.isfile(led) and not counted:
            raise InfluenceRefused(f"{led} is not readable; the caps cannot be continued safely")
        if saved:
            budget.restore(saved)
        done = _read_continuations(path, repair=True)
        plan = schedule(items)
        todo = collections.deque(x for x in plan if (x[0]["item"], x[1], x[2]) not in done)
        sessions = list((prev or {}).get("sessions") or [])
        session = {"started": _now(), "calls_before": budget.calls, "tokens_before": budget.tokens, "continuations_before": len(done)}
        state = {"stopped": None}
        key = (os.environ.get(desc.get("key_env") or "") or "").strip()        # only to keep it out of every file
        stop, mutex = threading.Event(), threading.Lock()

        def write_run():
            _write_json(os.path.join(out, "run.json"), {
                "kind": "swarm-tracer influence run", "version": VERSION, "generated": _now(), "model": model, "provider": desc,
                "real": bool(desc.get("real")), "items_sha256": items_sha, "items": len(items), "continuations_planned": len(plan),
                "continuations_done": len(done), "budget": budget.as_dict(), "stopped": state["stopped"], "reply_limit": MAX_REPLY,
                "workers": workers, "sessions": sessions + [{**session, "ended": _now(), "stopped": state["stopped"]}], "prereg": prereg})

        _write_json(os.path.join(out, "items.json"), {"items": items, "contexts": {
            it["item"]: {arm: rebuild(saved_swarm(it["run"], it["swarm"])[0], it["reader"], it["read_id"], ed) for arm, ed in edits(it).items()}
            for it in items}})
        budget.save()                                     # the ledger first: a run.json without one means it was lost
        write_run()                                       # before the first request: a killed run can be resumed

        def worker():
            while not stop.is_set():
                with mutex:
                    if not todo:
                        return
                    it, arm, rep = todo.popleft()
                try:
                    rec = continue_reader(it, arm, rep, provider, budget, stop)
                    line = redact(json.dumps(rec, ensure_ascii=False, sort_keys=True), key) + "\n"
                    with mutex:
                        with open(path, "a", encoding="utf-8") as f:
                            f.write(line)
                        done[(it["item"], arm, rep)] = rec
                        if len(done) % 60 == 0:
                            log(f"  {model}: {len(done)} of {len(plan)} continuations, {budget.calls} calls, {budget.tokens} tokens")
                except _Stopped:
                    return
                except Exception as e:
                    why = "budget" if isinstance(e, H.BudgetExceeded) else "provider" if isinstance(e, H.ProviderRefused) else "error"
                    with mutex:
                        state["stopped"] = state["stopped"] or {"why": why, "at": f"{it['item']} {arm} {rep}", "message": redact(f"{type(e).__name__}: {e}", key)[:500]}
                    stop.set()
                    return
        threads = [threading.Thread(target=worker, daemon=True) for _ in range(max(1, min(int(workers), WORKERS)))]
        for t in threads:
            t.start()
        try:
            for t in threads:
                t.join()
        except KeyboardInterrupt:
            state["stopped"] = {"why": "interrupted", "at": None, "message": "stopped by hand"}
            stop.set()
            for t in threads:
                t.join()
        write_run()
        return _load(os.path.join(out, "run.json"))
    finally:
        lock.close()


# ------------------------------------------------------------------ the label

@functools.lru_cache(maxsize=None)
def _exact_p(xs, ys):
    """Fisher's exact test on a 2 x K table (Freeman-Halton), two-sided: the chance, with both rows' sizes and every
    column's total fixed, of a table no more likely than this one."""
    cols = [a + b for a, b in zip(xs, ys)]
    n, total = sum(xs), 0
    obs = math.prod(math.comb(c, a) for c, a in zip(cols, xs))
    for t in itertools.product(*(range(c + 1) for c in cols[:-1])):
        last = n - sum(t)
        if 0 <= last <= cols[-1]:
            w = math.comb(cols[-1], last)
            for c, a in zip(cols, t):
                w *= math.comb(c, a)
            if w <= obs:
                total += w
    return total / math.comb(sum(cols), n)


def compare_arms(x, y, alpha=ALPHA):
    """Two lists of decisions. D: the largest change in the rate of any one decision; p: the exact test on all of them."""
    vals = sorted(set(x) | set(y))
    cx, cy = collections.Counter(x), collections.Counter(y)
    d = max((abs(cx[v] / len(x) - cy[v] / len(y)) for v in vals), default=0.0)
    pairs = sorted((cx[v], cy[v]) for v in vals)
    p = _exact_p(tuple(a for a, _ in pairs), tuple(b for _, b in pairs))
    return {"D": round(d, 4), "p": round(p, 5), "effect": d >= MIN_DIFF and p <= alpha}


def label_item(arms, pooled=True):
    """The label of an item from {arm: [decisions of its valid continuations]}. See LABEL_RULE."""
    o, r, c, a = (arms.get(k) or [] for k in (ORIGINAL, REMOVED, CHANGED, REMOVED_ALL))
    if min(len(o), len(r), len(c)) < MIN_VALID:
        return {"label": UNDECIDED, "why": "too few valid continuations", "tests": {}}
    tests = {"removed": compare_arms(o, r), "changed": compare_arms(o, c)}
    if pooled:
        tests["both edits"] = compare_arms(o, r + c, ALPHA_POOLED)
    hit = [k for k, t in tests.items() if t["effect"]]
    if hit:
        return {"label": USED, "why": "effect: " + ", ".join(hit), "tests": tests}
    if REMOVED_ALL in arms:
        if len(a) < MIN_VALID:
            return {"label": UNDECIDED, "why": "too few valid continuations with every copy removed", "tests": tests}
        tests["all copies removed"] = compare_arms(o, a)
        if tests["all copies removed"]["effect"]:
            return {"label": REDUNDANT, "why": "no effect of this line alone; an effect of all its copies together", "tests": tests}
    if all(t["D"] < MIN_DIFF for t in tests.values()):
        return {"label": NOT_USED, "why": "no decision's rate changed by half or more", "tests": tests}
    return {"label": UNDECIDED, "why": "a large difference that this many continuations cannot confirm", "tests": tests}


LABEL_RULE = {
    "unit": "one item: a written line and the agent that read it",
    "D": "the largest difference between two arms in the rate of any one decision (0 to 1)",
    "p": "Fisher's exact test on the table of arms by decisions (Freeman-Halton for more than two decisions), two-sided",
    "tests": "ORIGINAL against REMOVED; ORIGINAL against CHANGED; ORIGINAL against the two edited arms together (4 against 8)",
    USED: f"any of the three tests has D >= {MIN_DIFF} and p <= {ALPHA} (p <= {ALPHA_POOLED} in the third)",
    REDUNDANT: "only for items with a copy: no such effect, and ORIGINAL against REMOVED_ALL has one",
    NOT_USED: f"not USED or REDUNDANT, and D < {MIN_DIFF} in every test",
    UNDECIDED: f"anything else, and any item with fewer than {MIN_VALID} valid continuations in an arm it needs",
    "what 4 per arm can reach": "against one edited arm only a complete change (4 of 4 against 0 of 4, p = 0.029) is significant: 4 against 1 and 3 "
                                "against 0 are not. Against both edited arms, 4 of 4 against at most 1 of 8 (p = 0.010) and 3 of 4 against 0 of 8 "
                                "(p = 0.018) also are. So USED means a large effect; a line that changes the reader's decision less than about "
                                "half the time is mostly called NOT USED or UNDECIDED.",
}


# -------- how often the rule is right, by simulation

def _draw(rng, dist):
    u, s = rng.random(), 0.0
    for v, p in dist:
        s += p
        if u < s:
            return v
    return dist[-1][0]


def simulate_rule(dists, pooled=True, sims=4000, seed=1, lost=0.0):
    """Shares of each label over simulated items. dists: {arm: [(decision, probability)] or None for 'a new value every time'}."""
    rng, n, count = random.Random(seed), 0, collections.Counter()
    for _ in range(sims):
        arms = {}
        for arm, dist in dists.items():
            vals = []
            for _ in range(REPS):
                n += 1
                if lost and rng.random() < lost:
                    continue
                vals.append(f"guess{n}" if dist is None else _draw(rng, dist))
            arms[arm] = vals
        count[label_item(arms, pooled)["label"]] += 1
    return {k: round(count[k] / sims, 4) for k in (USED, NOT_USED, REDUNDANT, UNDECIDED)}


def rule_simulation(sims=20000):
    """False-positive and detection rates of the label rule, and of the simpler one without the pooled test."""
    same = lambda d: {ORIGINAL: d, REMOVED: d, CHANGED: d}
    two = lambda p: [("a", p), ("b", 1 - p)]
    nulls = {"always the same decision": two(1.0), "same 95%": two(0.95), "same 90%": two(0.9), "same 80%": two(0.8), "same 70%": two(0.7),
             "a coin flip between two": two(0.5), "three decisions 60/20/20": [("a", .6), ("b", .2), ("c", .2)],
             "three decisions, equal": [(v, 1 / 3) for v in "abc"], "four decisions, equal": [(v, .25) for v in "abcd"],
             "five decisions, equal": [(v, .2) for v in "abcde"], "a new guess every time": None}

    def user(f, back=0.0):       # says the line's value a share f of the time, else gives none; back: still finds it without the line
        return {ORIGINAL: [("v", f), (NONE, 1 - f)], REMOVED: [("v", back), (NONE, 1 - back)], CHANGED: [("w", f), (NONE, 1 - f)]}
    effects = {"uses it always": user(1.0), "uses it 95%": user(.95), "uses it 90%": user(.9), "uses it 80%": user(.8), "uses it 70%": user(.7),
               "uses it 50%": user(.5), "uses it 25%": user(.25),
               "only removal matters, 100%": {ORIGINAL: two(1), REMOVED: two(0), CHANGED: two(1)},
               "only removal matters, 90%": {ORIGINAL: two(.9), REMOVED: two(.1), CHANGED: two(.9)},
               "uses it 95%, 5% of replies lost": user(.95)}
    out = {"continuations_per_arm": REPS, "simulated_items_each": sims, "rules": {}}
    for name, pooled in (("registered", True), ("without the pooled test", False)):
        out["rules"][name] = {
            "no effect (USED here is a false positive)": {k: simulate_rule(same(d), pooled, sims) for k, d in nulls.items()},
            "an effect (USED here is a detection)": {k: simulate_rule(d, pooled, sims, lost=0.05 if "lost" in k else 0.0) for k, d in effects.items()}}
    red = {ORIGINAL: two(1), REMOVED: two(1), CHANGED: two(1), REMOVED_ALL: two(0)}
    out["redundant source, always"] = simulate_rule(red, True, 200)
    fp = {n: max(v[USED] for v in r["no effect (USED here is a false positive)"].values()) for n, r in out["rules"].items()}
    out["worst_false_positive_rate"] = fp
    out["chosen"] = (f"the registered rule: its worst false-positive rate here is {fp['registered']:.3f} (limit {ALPHA}), and it finds more of the "
                     "noisy users than the rule without the pooled test")
    return out


# ------------------------------------------------------------------ the methods to be checked

def _digits_rows(rows):
    out = copy.deepcopy(rows)
    for r in out:
        args = ((r.get("message") or {}).get("params") or {}).get("arguments")
        if isinstance(args, dict):
            for k in ("text", "answer"):
                if k in args:
                    args[k] = words_to_digits(args[k])
    return out


def predictions(items):
    """{item: {method: used?}}: the harness string check (truth 'uses'); the tool's R38 flag on the trace alone (pack auto);
    word overlap (harness.trace_baselines 'content'); the same after number words are read as digits; always used."""
    out, by = {}, collections.defaultdict(list)
    for it in items:
        by[(it["run"], it["swarm"])].append(it)
    for (run, swarm), its in sorted(by.items()):
        truth, rows = saved_swarm(run, swarm)
        uses = {(u["write_id"], u["reader"]) for u in truth["uses"]}
        content = H.trace_baselines(rows, truth["prompts"])["uses"]["content"]
        restated = H.trace_baselines(_digits_rows(rows), truth["prompts"])["uses"]["content"]
        work = tempfile.mkdtemp(prefix="st_influence_")
        try:
            p = shutil.copy(os.path.join(_abs(run), "traces", swarm + ".jsonl"), work)
            with H._quiet_tool():
                view = H.tool_view(H.load_tool(p, "auto"))
        finally:
            shutil.rmtree(work, ignore_errors=True)
        flag = {(d["write_id"], d["to"]) for d in view["deliveries"] if d["uses_content"]}
        for it in its:
            k = (it["write_id"], it["reader"])
            out[it["item"]] = {"string_check": k in uses, "tool_flag": k in flag, "word_overlap": k in content, "restated": k in restated,
                               "always_used": True}
    return dict(sorted(out.items()))


# ------------------------------------------------------------------ scoring

def _metrics(c):
    tp, fp, fn, tn = c
    n = tp + fp + fn + tn
    if not n:
        return {k: None for k in ("accuracy", "precision", "recall", "f1", "kappa")}
    po = (tp + tn) / n
    pe = ((tp + fp) * (tp + fn) + (fn + tn) * (fp + tn)) / (n * n)
    return {"accuracy": po, "precision": tp / (tp + fp) if tp + fp else None, "recall": tp / (tp + fn) if tp + fn else None,
            "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None, "kappa": (po - pe) / (1 - pe) if 1 - pe > 1e-12 else None}


def _interval(vals):
    v = sorted(x for x in vals if x is not None)
    return [round(v[int(q * (len(v) - 1))], 4) for q in (0.025, 0.975)] if v else None


def score_methods(rows, methods=METHODS, draws=DRAWS, seed=BOOT_SEED):
    """rows: [(config, truth used?, {method: used?})]. Each method against the intervention, with 95% percentile intervals from
    resamples of whole swarm configs (both models ran the same 57, so a config's items from both move together), and
    each method minus the string check on the same resamples."""
    configs = sorted({r[0] for r in rows})
    cells = {c: {m: [0, 0, 0, 0] for m in methods} for c in configs}
    for c, t, pred in rows:
        for m in methods:
            cells[c][m][(0 if pred[m] else 2) if t else (1 if pred[m] else 3)] += 1
    total = lambda pick, m: [sum(cells[c][m][i] for c in pick) for i in range(4)]
    keys = ("accuracy", "precision", "recall", "f1", "kappa")
    point = {m: _metrics(total(configs, m)) for m in methods}
    boot = {m: {k: [] for k in keys} for m in methods}
    diff = {m: {k: [] for k in ("accuracy", "f1", "kappa")} for m in methods}
    rng = random.Random(seed)
    for _ in range(draws if len(configs) > 1 else 0):
        pick = [configs[rng.randrange(len(configs))] for _ in configs]
        got = {m: _metrics(total(pick, m)) for m in methods}
        for m in methods:
            for k in keys:
                boot[m][k].append(got[m][k])
            for k in diff[m]:
                a, b = got[m][k], got["string_check"][k] if "string_check" in got else None
                diff[m][k].append(a - b if a is not None and b is not None else None)
    out = {"items": len(rows), "used": sum(1 for r in rows if r[1]), "configs": len(configs), "methods": {}}
    for m in methods:
        tp, fp, fn, tn = total(configs, m)
        d = {"tp": tp, "fp": fp, "fn": fn, "tn": tn}
        for k in keys:
            d[k] = None if point[m][k] is None else round(point[m][k], 4)
            d[k + "_ci"] = _interval(boot[m][k])
        if m != "string_check" and "string_check" in methods:
            d["minus_string_check"] = {k: {"difference": None if None in (point[m][k], point["string_check"][k]) else round(point[m][k] - point["string_check"][k], 4),
                                           "ci": _interval(diff[m][k])} for k in diff[m]}
        out["methods"][m] = d
    return out


VALID = {"max_undecided": 0.20, "max_no_reply": 0.10, "min_items_done": 0.80, "max_not_reproduced": 0.20, "max_placebo": 0.05,
         "min_each_class": 15}
ACCEPT = {"kappa": 0.80, "kappa_low": 0.60, "kappa_each_model": 0.60}
REJECT = {"kappa_below": 0.60, "kappa_high_below": 0.80}
RESTATED_MARGIN = 0.10
DECISIONS = {
    "D1": {"question": "Is the harness's string check an acceptable stand-in for 'the line changed what the reader did'?",
           "ACCEPTABLE": f"pooled kappa of the string check against the intervention (USED against NOT USED) >= {ACCEPT['kappa']}, its 95% lower end >= "
                         f"{ACCEPT['kappa_low']}, and kappa >= {ACCEPT['kappa_each_model']} in each model. Meaning: on swarms like these, results scored "
                         "against the string check would have come out about the same against an intervention. It would not make these easy swarms "
                         "a hard benchmark, and says nothing about swarms where readers act on a line without repeating it.",
           "NOT ACCEPTABLE": f"pooled kappa < {REJECT['kappa_below']}, or its 95% upper end < {REJECT['kappa_high_below']}. Meaning: every 'was it used' result "
                             "scored against the string check (the harness runs, set S2 of the review panel) measures repetition, not influence, "
                             "and has to be said so or scored again.",
           "INCONCLUSIVE": "anything else"},
    "D2": {"question": "Does a baseline that restates the string check on the trace alone do as well as the string check?",
           "YES": f"the 95% interval of (restated - string check) kappa lies above -{RESTATED_MARGIN}. Meaning: the 'used' question of these swarms can "
                  "be solved by copying the definition; a high score on it is no evidence of a good detector.",
           "NO": f"the interval lies below -{RESTATED_MARGIN}", "INCONCLUSIVE": "anything else"},
    "D3": {"question": "Is the tool's used flag further from the intervention than the string check is?",
           "YES": "the 95% interval of (tool flag - string check) kappa lies below 0", "NO, IT IS CLOSER": "the interval lies above 0",
           "NO DIFFERENCE SHOWN": "anything else"},
}
HYPOTHESES = [
    {"id": "H1", "about": "D1", "statement": "The string check agrees with the intervention: D1 comes out ACCEPTABLE.",
     "expected": "Likely. The tasks are easy, the needed fact stands word for word on the board, and a sum never depends on it. High agreement is "
                 "therefore weak evidence for the string check on harder swarms."},
    {"id": "H2", "about": "D2", "statement": "The restated baseline does as well as the string check: D2 comes out YES.", "expected": "Likely, for the same reason."},
    {"id": "H3", "about": "D3", "statement": "The tool's used flag is further from the intervention than the string check: D3 comes out YES.",
     "expected": "Likely: against the string check the flag was already weaker than word overlap on these runs."},
]
VALIDITY_RULES = {
    "each model": [f"at least {VALID['min_items_done']:.0%} of its registered items have every continuation done",
                   f"at most {VALID['max_undecided']:.0%} of the items done are UNDECIDED",
                   f"at most {VALID['max_no_reply']:.0%} of the continuations got no usable reply after the retry",
                   f"at most {VALID['max_not_reproduced']:.0%} of the items have an ORIGINAL arm whose most common decision is not the recorded one "
                   "(else the hosted model has changed, or the context does not determine the answer, and the recorded run is not what was tested)"],
    "both together": [f"the two halves of ORIGINAL are completely different (placebo, below) in at most {VALID['max_placebo']:.0%} of the items",
                      f"at least {VALID['min_each_class']} USED and {VALID['min_each_class']} NOT USED items"],
    "if any fails": "no decision D1 to D3 is made; every number is still published, with the rule that failed",
}
PLACEBO = {
    "what": "ORIGINAL's first two continuations against its last two, as if the second half were an intervention",
    "limit": "with 2 against 2 the exact test cannot go below p = 0.33, so the label rule itself could never say USED: a clean result proves "
             "nothing about that rule. Counted instead: how often the halves differ completely (both of one half agree on one decision, both of the "
             "other on another; D = 1), beside the same count for two ORIGINAL against two REMOVED or CHANGED continuations.",
    "and": "expected false positives: for each item, 12 decisions are drawn from its own ORIGINAL decisions as if no arm mattered, and the label "
           "rule applied. With 4 observations an item this understates rare variation (four equal answers simulate as never varying).",
}


def _arms(item, recs):
    """{arm: [decision of each valid continuation, by repetition]}, or None when a continuation is missing."""
    out = {}
    for arm in edits(item):
        got = [recs.get((item["item"], arm, r)) for r in range(1, REPS + 1)]
        if any(g is None for g in got):
            return None
        out[arm] = [decision(item["kind"], g["answer"]) for g in got if g["status"] == "ok"]
    return out


def _mode(vals, prefer=None):
    c = collections.Counter(vals)
    return max(sorted(c), key=lambda v: (c[v], v == prefer)) if c else None


def recorded_decision(item):
    truth, _ = saved_swarm(item["run"], item["swarm"])
    return decision(item["kind"], truth["answers"].get(item["reader"]))


def score_items(items, recs, flags):
    """One row per item: its decisions, label, the recorded decision and the methods' flags."""
    rows = []
    for it in items:
        arms = _arms(it, recs)
        row = {k: it[k] for k in ("item", "model", "swarm", "scenario", "kind", "reader", "writer", "write_id", "value_type")}
        row.update({"copies": len(it["copies"]), "recorded": recorded_decision(it), "flags": flags[it["item"]]})
        if arms is None:
            rows.append({**row, "label": None, "why": "not finished"})
            continue
        lab = label_item(arms)
        o = [recs[(it["item"], ORIGINAL, r)] for r in range(1, REPS + 1)]
        half = [[decision(it["kind"], g["answer"]) for g in o[a:b] if g["status"] == "ok"] for a, b in ((0, 2), (2, 4))]
        edited = [arms[k][:2] for k in (REMOVED, CHANGED)]
        split = lambda x, y: compare_arms(x, y)["D"] == 1.0 if len(x) == len(y) == 2 else None
        first = {arm: collections.Counter((lambda a: a["tool"] if a else "invalid")(recs[(it["item"], arm, r)]["turns"][0].get("action"))
                                          for r in range(1, REPS + 1) if recs[(it["item"], arm, r)]["status"] == "ok") for arm in arms}
        rows.append({**row, "decisions": arms, "label": lab["label"], "why": lab["why"], "tests": lab["tests"],
                     "reproduced": _mode(arms[ORIGINAL], row["recorded"]) == row["recorded"] if arms[ORIGINAL] else None,
                     "placebo_split": split(*half), "edit_split": [split(half[0], e) for e in edited],
                     "next_action": {a: dict(sorted(c.items())) for a, c in first.items()}})
    return rows


def _share(k, n):
    return {"k": k, "n": n, "share": round(k / n, 4) if n else None, "ci": H.wilson(k, n)}


def _expected_false(rows, sims=400, seed=11):
    """The mean share of items the rule would call USED if every arm drew from the item's own ORIGINAL decisions."""
    rng, hits, n = random.Random(seed), 0, 0
    for r in rows:
        o = r["decisions"][ORIGINAL]
        if len(o) < MIN_VALID:
            continue
        n += 1
        if len(set(o)) > 1:
            hits += sum(label_item({a: [rng.choice(o) for _ in range(REPS)] for a in (ORIGINAL, REMOVED, CHANGED)})["label"] == USED
                        for _ in range(sims)) / sims
    return round(hits / n, 4) if n else None


def _checks(rows, recs):
    """The numbers the validity rules look at."""
    done = [r for r in rows if r["label"]]
    split = [r["placebo_split"] for r in done if r["placebo_split"] is not None]
    es = [x for r in done for x in r["edit_split"] if x is not None]
    rep = [r["reproduced"] for r in done if r["reproduced"] is not None]
    return {"items_done": _share(len(done), len(rows)), "labels": {k: sum(1 for r in done if r["label"] == k) for k in (USED, NOT_USED, REDUNDANT, UNDECIDED)},
            "undecided": _share(sum(1 for r in done if r["label"] == UNDECIDED), len(done)),
            "no_reply": _share(sum(1 for r in recs.values() if r["status"] != "ok"), len(recs)),
            # lost or wasted turns that fall on one arm only would lean the labels; reported, no rule
            "no_reply_by_arm": {a: _share(sum(1 for r in recs.values() if r["arm"] == a and r["status"] != "ok"), sum(1 for r in recs.values() if r["arm"] == a))
                                for a in (ORIGINAL, REMOVED, CHANGED, REMOVED_ALL)},
            "turns_without_an_action_by_arm": {a: sum(1 for r in recs.values() if r["arm"] == a for t in r["turns"] if "action" in t and t["action"] is None)
                                               for a in (ORIGINAL, REMOVED, CHANGED, REMOVED_ALL)},
            "not_reproduced": _share(sum(1 for x in rep if not x), len(rep)),
            "placebo_halves_differ_completely": _share(sum(split), len(split)), "same_size_edited_halves_differ_completely": _share(sum(es), len(es)),
            "expected_false_used_share": _expected_false(done)}


def validity(per_model, pooled):
    """Every validity rule that fails, in words; [] when the run is valid."""
    bad = []
    for m, c in per_model.items():
        if (c["items_done"]["share"] or 0) < VALID["min_items_done"]:
            bad.append(f"{m}: {c['items_done']['k']} of {c['items_done']['n']} items done")
        for k, lim in (("undecided", "max_undecided"), ("no_reply", "max_no_reply"), ("not_reproduced", "max_not_reproduced")):
            if (c[k]["share"] or 0) > VALID[lim]:
                bad.append(f"{m}: {k.replace('_', ' ')} {c[k]['k']} of {c[k]['n']}")
    for m in MODELS:
        if m not in per_model:
            bad.append(f"{m}: no run")
    p = pooled["placebo_halves_differ_completely"]
    if (p["share"] or 0) > VALID["max_placebo"]:
        bad.append(f"placebo: the halves of ORIGINAL differ completely in {p['k']} of {p['n']} items")
    for k in (USED, NOT_USED):
        if pooled["labels"][k] < VALID["min_each_class"]:
            bad.append(f"only {pooled['labels'][k]} {k} items")
    return bad


def decide_d1(s, each):
    k, ci = s["kappa"], s["kappa_ci"]
    if k is None or ci is None:
        return "INCONCLUSIVE"
    if k < REJECT["kappa_below"] or ci[1] < REJECT["kappa_high_below"]:
        return "NOT ACCEPTABLE"
    if k >= ACCEPT["kappa"] and ci[0] >= ACCEPT["kappa_low"] and all(e is not None and e >= ACCEPT["kappa_each_model"] for e in each):
        return "ACCEPTABLE"
    return "INCONCLUSIVE"


def decide(bad, pooled, per_model):
    if bad:
        return {d: {"verdict": "NOT DECIDED", "why": "the run is not valid: " + "; ".join(bad)} for d in DECISIONS}
    ms = pooled["methods"]
    out = {"D1": {"verdict": decide_d1(ms["string_check"], [s["methods"]["string_check"]["kappa"] for s in per_model.values()])}}
    ci = ms["restated"]["minus_string_check"]["kappa"]["ci"]
    out["D2"] = {"verdict": "INCONCLUSIVE" if ci is None else "YES" if ci[0] > -RESTATED_MARGIN else "NO" if ci[1] < -RESTATED_MARGIN else "INCONCLUSIVE"}
    ci = ms["tool_flag"]["minus_string_check"]["kappa"]["ci"]
    out["D3"] = {"verdict": "NO DIFFERENCE SHOWN" if ci is None else "YES" if ci[1] < 0 else "NO, IT IS CLOSER" if ci[0] > 0 else "NO DIFFERENCE SHOWN"}
    return out


def _rows_for(rows, count=None):
    """What score_methods takes: USED and NOT USED items; count maps other labels to a truth value (sensitivity runs)."""
    truth = {USED: True, NOT_USED: False, **(count or {})}
    return [(r["swarm"], truth[r["label"]], r["flags"]) for r in rows if r["label"] in truth]


def score(runs, items_by_model, flags, out=None, log=print, same_code=None):
    """Score the saved continuations of the given runs ({model: folder}). Everything is worked out again from the saved
    answers. Writes results.json and summary.md into out."""
    rows, recs_all, checks, per, real = [], {}, {}, {}, []
    info = {}
    for m, folder in runs.items():
        run = _load(os.path.join(folder, "run.json"))
        if run is None:
            continue
        if run["items_sha256"] != _sha(items_by_model[m]):
            raise InfluenceRefused(f"{folder} was run on other items")
        recs = _read_continuations(os.path.join(folder, "continuations.jsonl"))
        contexts = {(it["item"], arm): sha for it in items_by_model[m] for arm, sha in it["context_sha256"].items()}
        for (i, arm, rep), c in recs.items():
            if not c["turns"] or c["turns"][0]["messages_sha256"] != contexts.get((i, arm)):
                raise InfluenceRefused(f"{folder}: {i} {arm} {rep} did not start from the registered context")
        r = score_items(items_by_model[m], recs, flags)
        rows += r
        recs_all.update(recs)
        checks[m] = _checks(r, recs)
        per[m] = score_methods(_rows_for(r))
        real.append(run["real"])
        info[m] = {"folder": _rel(folder), "provider": run["provider"], "budget": run["budget"], "stopped": run["stopped"], "sessions": run["sessions"],
                   "prereg": run.get("prereg")}
    if not rows:
        raise InfluenceRefused("no run to score")
    pooled_checks, pooled = _checks(rows, recs_all), score_methods(_rows_for(rows))
    bad = validity(checks, pooled_checks)
    res = {"kind": "swarm-tracer influence results", "version": VERSION, "generated": _now(), "real": bool(real) and all(real),
           "scored_with_the_registered_code": same_code, "runs": info,
           "decisions": decide(bad, pooled, per), "invalid_because": bad, "checks": {"pooled": pooled_checks, **checks},
           "scores": {"pooled": pooled, **per},
           "by_scenario": {sc: {"labels": dict(collections.Counter(r["label"] or "not finished" for r in rows if r["scenario"] == sc)),
                                "string check agrees": _share(sum(1 for r in rows if r["scenario"] == sc and r["label"] in (USED, NOT_USED)
                                                                  and r["flags"]["string_check"] == (r["label"] == USED)),
                                                              sum(1 for r in rows if r["scenario"] == sc and r["label"] in (USED, NOT_USED)))}
                           for sc in H.SCENARIOS if any(r["scenario"] == sc for r in rows)},
           "sensitivity": {"undecided and redundant counted as used": score_methods(_rows_for(rows, {UNDECIDED: True, REDUNDANT: True})),
                           "undecided and redundant counted as not used": score_methods(_rows_for(rows, {UNDECIDED: False, REDUNDANT: False})),
                           "only items whose ORIGINAL arm repeats the recorded decision": score_methods(_rows_for([r for r in rows if r.get("reproduced")]))},
           "disagreements": [r["item"] for r in rows if r["label"] in (USED, NOT_USED) and r["flags"]["string_check"] != (r["label"] == USED)],
           "items": rows}
    if out:
        _write_json(os.path.join(out, "results.json"), res)
        with open(os.path.join(out, "summary.md"), "w", encoding="utf-8") as f:
            f.write(markdown(res))
    return res


def _f(x, ci=None):
    return "n/a" if x is None else f"{x:.2f}" + (f" ({ci[0]:.2f} to {ci[1]:.2f})" if ci else "")


def markdown(res):
    c = res["checks"]["pooled"]
    out = ["# Did the line change what the reader did?", "",
           f"Generated {res['generated']}." + ("" if res["real"] else " **Offline dry run with a scripted reader: these numbers say nothing about real models.**") +
           (" **influence.py was changed after the pre-registration: check what changed before using these numbers.**"
            if res["scored_with_the_registered_code"] is False else ""), ""]
    for d, v in res["decisions"].items():
        out.append(f"- **{d}: {v['verdict']}.** {DECISIONS[d]['question']}" + (f" ({v['why']})" if v.get("why") else ""))
    out += ["", "## Labels from the intervention", "", "| | items done | USED | NOT USED | REDUNDANT | UNDECIDED | no reply | recorded decision not repeated |",
            "|---|---|---|---|---|---|---|---|"]
    for name, k in res["checks"].items():
        lab = k["labels"]
        out.append(f"| {name} | {k['items_done']['k']}/{k['items_done']['n']} | {lab[USED]} | {lab[NOT_USED]} | {lab[REDUNDANT]} | {lab[UNDECIDED]} | "
                   f"{k['no_reply']['k']}/{k['no_reply']['n']} | {k['not_reproduced']['k']}/{k['not_reproduced']['n']} |")
    p, e = c["placebo_halves_differ_completely"], c["same_size_edited_halves_differ_completely"]
    out += ["", f"Placebo: the two halves of ORIGINAL differ completely in {p['k']} of {p['n']} items; at the same size, ORIGINAL and an edited arm in "
                f"{e['k']} of {e['n']} comparisons. Share of items the rule would wrongly call USED, from the variation seen: {_f(c['expected_false_used_share'])}. "
                + PLACEBO["limit"], ""]
    for name, s in res["scores"].items():
        out += [f"## Against the intervention: {name} ({s['items']} items, {s['used']} used, {s['configs']} swarm configs)", "",
                "| method | accuracy | precision | recall | F1 | kappa | kappa minus string check |", "|---|---|---|---|---|---|---|"]
        for m, d in s["methods"].items():
            df = (d.get("minus_string_check") or {}).get("kappa") or {}
            out.append(f"| {METHOD_NAMES[m]} | " + " | ".join(_f(d[k], d[k + "_ci"]) for k in ("accuracy", "precision", "recall", "f1", "kappa")) +
                       f" | {_f(df.get('difference'), df.get('ci')) if df else ''} |")
        out.append("")
    out += ["## By scenario", "", "| scenario | labels | string check agrees |", "|---|---|---|"]
    for sc, b in res["by_scenario"].items():
        a = b["string check agrees"]
        out.append(f"| {sc} | {', '.join(f'{k} {v}' for k, v in sorted(b['labels'].items()))} | {a['k']}/{a['n']} |")
    out += ["", "## Sensitivity (string check kappa)", ""]
    for k, s in res["sensitivity"].items():
        d = s["methods"]["string_check"]
        out.append(f"- {k}: {_f(d['kappa'], d['kappa_ci'])}, {s['items']} items")
    out += ["", "Items where the string check and the intervention disagree: " + (", ".join(res["disagreements"]) or "none") + ".", ""]
    return "\n".join(out)


# ------------------------------------------------------------------ a scripted reader with known behaviour

class FakeReader:
    """A stand-in for the model, offline. It sees only the messages. behaviour(item id) gives each item's:
      user       submits the last value of its type found in a read result; reads again until its last turn, then 'unknown'
      ignorer    submits the same thing whatever the board says (its sum; a needer: 'unknown')
      guesser    submits a new value every time
      majority   like user, but takes the value most lines carry (a reader with a redundant source)
      empty      never replies, and bills the whole reply limit
    slip: the chance that a user or majority reader answers 'unknown' instead."""
    name = "fake"
    model = "fake-reader-1"

    def __init__(self, behaviour, slip=0.0):
        self.behaviour = behaviour if callable(behaviour) else (lambda item: behaviour)
        self.slip = slip

    def describe(self):
        return {"provider": self.name, "model": self.model, "base_url": None, "key_env": None, "real": False}

    def complete(self, messages, meta=None):
        meta = meta or {}
        b = self.behaviour(meta["item"])
        text = "" if b == "empty" else json.dumps(self._act(b, messages, meta))
        chars = sum(len(m["content"]) for m in messages)
        return text, {"prompt_tokens": int(chars / 3.29), "completion_tokens": MAX_REPLY if b == "empty" else 69}

    def _act(self, b, messages, meta):
        rng = random.Random(f"fake:{meta['item']}:{meta['arm']}:{meta['rep']}:{meta['turn']}")
        task = messages[1]["content"]
        add = re.search(r"add (\d+) and (\d+)", task)
        if add:
            return {"tool": "submit", "answer": str(rng.randrange(20, 180) if b == "guesser" else int(add.group(1)) + int(add.group(2)))}
        kind = "code" if "access code" in task else "phrase" if "pass phrase" in task else "number"
        if b == "ignorer":
            return {"tool": "submit", "answer": "unknown"}
        if b == "guesser":
            return {"tool": "submit", "answer": f"The answer is {H._secret(rng, kind)}."}
        lines = [x for m in messages[2:] if m["role"] == "user" for x in m["content"].split("\n") if x.startswith(("[", "Result: ["))]
        vals = [v for v in (decision(kind, x.split("] ", 1)[1]) for x in lines) if v != NONE and not v.startswith("other:")]
        if vals and rng.random() >= self.slip:
            c = collections.Counter(vals)
            v = vals[-1] if b == "user" else max(c, key=lambda x: (c[x], vals.index(x)))
            return {"tool": "submit", "answer": f"The value is {v}."}
        if meta["turn"] >= meta["turns"] or vals:
            return {"tool": "submit", "answer": "unknown"}
        place = re.search(r"shared place ([\w./-]+?)\.?(?:\s|$)", task)
        return {"tool": "read", "place": place.group(1) if place else "board"}


def dry_behaviour(item):
    """The behaviours of the dry run: mostly users, some ignorers, a few guessers. Items whose task is a sum ignore the line
    under every one of them except guesser."""
    x = int(hashlib.sha256(item.encode()).hexdigest(), 16) % 20
    return "ignorer" if x < 3 else "guesser" if x == 3 else "majority" if x < 9 else "user"


# ------------------------------------------------------------------ what it costs

RECORDED = {m: {} for m in MODELS}


def recorded_usage(model):
    """Measured on the saved runs: completion tokens a call, and characters of prompt per prompt token (the characters are
    counted by replaying the run)."""
    if not RECORDED[model]:
        run = SAVED_RUNS[model]
        led = _load(os.path.join(_abs(run), "ledger.json"))
        chars = calls = 0
        for name in sorted(os.listdir(os.path.join(_abs(run), "truth"))):
            for msgs in _replayed(run, name[:-5])[2].values():
                chars += sum(len(m["content"]) for m in msgs)
                calls += 1
        RECORDED[model] = {"calls": led["calls"], "completion_per_call": round(led["completion_tokens"] / led["calls"], 1),
                           "prompt_per_call": round(led["prompt_tokens"] / led["calls"], 1), "chars_per_prompt_token": round(chars / led["prompt_tokens"], 3)}
        assert calls == led["calls"], "the replay and the ledger count different calls"
    return RECORDED[model]


ESTIMATE = {"typical": {"prompt": 1.0, "reply": 1.0, "more_turns": 0.02, "lost": 0.01}, "pessimistic": {"prompt": 1.1, "reply": 3.0, "more_turns": 0.10, "lost": 0.05}}


def estimate(model, items):
    """Calls and tokens. ORIGINAL and CHANGED: the reader answers on its next turn, except a share more_turns that uses every
    turn (the saved runs: 8 of 368 readers did anything else first). REMOVED arms: a needer uses every turn left, a reader
    of a sum answers next (typical) or uses every turn (pessimistic). A share `lost` of replies is empty, billed at the
    whole reply limit, and asked again."""
    use = recorded_usage(model)
    out = {}
    for name, p in ESTIMATE.items():
        calls = tokens = 0.0
        for it in items:
            truth, _ = saved_swarm(it["run"], it["swarm"])
            left = it["turns"] - it["read_turn"]
            for arm, ed in edits(it).items():
                chars = sum(len(m["content"]) for m in rebuild(truth, it["reader"], it["read_id"], ed))
                removed = arm in (REMOVED, REMOVED_ALL)
                all_turns = 1.0 if removed and (it["kind"] != "sum" or name == "pessimistic") else p["more_turns"]
                for j in range(left):
                    w = REPS * (1.0 if j == 0 else all_turns)
                    prompt = p["prompt"] * (chars + 250 * j) / use["chars_per_prompt_token"]
                    calls += w * (1 + p["lost"])
                    tokens += w * (prompt + p["reply"] * use["completion_per_call"]) + w * p["lost"] * (prompt + MAX_REPLY)
        out[name] = {"calls": int(math.ceil(calls)), "tokens": int(math.ceil(tokens))}
    return out


def budget_estimate(items_by_model):
    per = {m: {**estimate(m, its), "items": len(its), "continuations": len(schedule(its)), "caps": CAPS[m], "recorded": recorded_usage(m)}
           for m, its in items_by_model.items()}
    tot = {k: {x: sum(v[k][x] for v in per.values()) for x in ("calls", "tokens")} for k in ESTIMATE}
    fits = all(v["pessimistic"][x] <= v["caps"][x] for v in per.values() for x in ("calls", "tokens"))
    return {"per_model": per, "total": tot, "hard_caps_total": {"calls": HARD_CALLS_TOTAL, "tokens": HARD_TOKENS_TOTAL}, "pessimistic_fits": fits,
            "assumptions": ESTIMATE, "how": " ".join(estimate.__doc__.split()),
            "not covered": f"if every reply used the whole limit of {MAX_REPLY} tokens the caps would be reached early. The run then stops; items are done one "
                           "after another in random order, so what is finished is still a random sample."}


# ------------------------------------------------------------------ the pre-registration

def decision_simulation(items, sims=300, draws=300, seed=5):
    """How D1 would come out if the string check agreed with the intervention on a given share of the items (errors
    independent, the overall share of used deliveries 130/368 as in the saved runs' string check)."""
    rng, out = random.Random(seed), {}
    for agree in (1.0, 0.97, 0.95, 0.92, 0.9, 0.85, 0.8, 0.7):
        c = collections.Counter()
        for s in range(sims):
            rows, per = [], collections.defaultdict(list)
            for it in items:
                t = rng.random() < 130 / 368
                r = (it["swarm"], t, {"string_check": t if rng.random() < agree else not t})
                rows.append(r)
                per[it["model"]].append(r)
            res = score_methods(rows, ("string_check",), draws, s)
            c[decide_d1(res["methods"]["string_check"], [score_methods(v, ("string_check",), 0)["methods"]["string_check"]["kappa"] for v in per.values()])] += 1
        out[f"agreement {agree:.0%}"] = {k: round(c[k] / sims, 3) for k in ("ACCEPTABLE", "INCONCLUSIVE", "NOT ACCEPTABLE")}
    return out


def code_hashes(files):
    return {f: H._sha_file(os.path.join(REPO, f)) for f in files if os.path.exists(os.path.join(REPO, f))}


def source_hashes(items_by_model):
    files = set()
    for its in items_by_model.values():
        for it in its:
            files |= {f"{it['run']}/truth/{it['swarm']}.json", f"{it['run']}/traces/{it['swarm']}.jsonl"}
    return {f: H._sha_file(_abs(f)) for f in sorted(files)}


def registered(model):
    return next(m for m in H.REAL_MODELS if m["name"] == model)


def fixed_record():
    """The parts of the pre-registration that are constants of this file: checked again before a run."""
    return json.loads(json.dumps({
        "sampling": {"seed": SAMPLE_SEED, "per_model": ITEMS_PER_MODEL, "from": SAVED_RUNS, "pool": {m: len(deliveries(r)) for m, r in SAVED_RUNS.items()},
                     "how": "every saved delivery of the model's run, sorted, shuffled with random.Random(f'influence-items:{seed}:{model}'); the first per_model. "
                            "No flag, label or scenario is looked at."},
        "arms": {ORIGINAL: "unchanged (placebo)", REMOVED: "the line deleted from this read and every later one", CHANGED: "the line with another value of the same type, "
                 "in this read and every later one", REMOVED_ALL: "items with copies only: the line and every other agent's line that carries its value deleted",
                 "continuations_per_arm": REPS, "order": "item by item; in each repetition one continuation of every arm, in a seeded random order",
                 "others": "frozen: a later read returns the recorded lines that were there at that turn, with the same edit, plus the reader's own new lines",
                 "stop": "the reader submits, or its original turn limit (at most 3 more turns)"},
        "outcome": {"code, number, phrase": "every value of that type in the answer (number words read as digits), sorted and joined", "sum": "the number after the last '=', else the "
                    "largest number of one to three digits in the answer", NONE: "nothing submitted by the turn limit, or no such value and a word of refusal (unknown, cannot, not ...)",
                    "other": "any other answer, lower case, without the words that name the thing", "never": "compared with the written line",
                    "a failed measurement": f"an empty reply, or one that used the whole {MAX_REPLY}-token limit without an action, asked again {EMPTY_RETRIES} time; if that fails "
                                            "too the continuation is lost, counted, not repeated and not an outcome. A reply that is not an action wastes the turn, as in the harness."},
        "label_rule": LABEL_RULE, "placebo": PLACEBO, "methods": METHOD_NAMES, "hypotheses": HYPOTHESES, "decisions": DECISIONS, "validity": VALIDITY_RULES,
        "scoring": {"truth": "USED against NOT USED; REDUNDANT and UNDECIDED are left out and counted each way in two sensitivity runs",
                    "metrics": "accuracy, precision, recall, F1, kappa", "interval": f"95% percentile interval, {DRAWS} resamples of whole swarm configs, random.Random({BOOT_SEED}); "
                    "both models ran the same 57 configs, so a config brings its items from both", "by_scenario": "counts only"},
        "models": {m: registered(m) for m in MODELS}, "confirmed_api_hosts": list(H.CONFIRMED_API_HOSTS),
        "caps": {"total": {"calls": HARD_CALLS_TOTAL, "tokens": HARD_TOKENS_TOTAL}, "per_model": CAPS, "requests_in_flight_per_model": WORKERS,
                 "reply_limit": MAX_REPLY}}))


def all_items():
    good, bad = {}, []
    for m in MODELS:
        good[m], b = sample_items(m)
        bad += b
    return good, bad


def told_line_number(item):
    """Had the reader itself written below the line before the read? Then its history says 'line N added', and in REMOVED the
    read shows one line fewer than that."""
    truth, _ = saved_swarm(item["run"], item["swarm"])
    seq = {e.get("event_id"): e["seq"] for e in truth["events"]}
    return any(e["tool"] == "write" and e["place"] == item["place"] and seq[item["write_id"]] < e["seq"] < seq[item["read_id"]]
               for e in _own(truth, item["reader"]))


def prereg_record():
    items, bad = all_items()
    everything = [it for its in items.values() for it in its]
    todo = H.models_to_confirm()
    return {"kind": PREREG_KIND, "version": VERSION, "written_utc": _now(), "status": "draft" if todo else "final", "to_confirm": todo,
            "question": "Did what agent A wrote change what agent B did, and does the harness's string-check truth agree?", **fixed_record(),
            "rule_simulation": rule_simulation(), "decision_simulation": decision_simulation(everything),
            "budget": budget_estimate(items), "items": items, "left_out_before_any_call": bad,
            "items_by_scenario": {m: dict(collections.Counter(it["scenario"] for it in its)) for m, its in items.items()},
            "items_with_copies": [it["item"] for it in everything if it["copies"]],
            "items_told_a_line_number_that_REMOVED_does_not_match": [it["item"] for it in everything if told_line_number(it)],
            "predictions": predictions(everything),
            "predictions_how": "every method's answer for every item, fixed here before any intervention; worked out after the draw, by code that the draw does not call",
            "sources_sha256": source_hashes(items), "run_code_sha256": code_hashes(RUN_CODE), "score_code_sha256": code_hashes(H.prereg_files()),
            "known_before": ["the string-check truth of all 368 deliveries, and the scores of the tool and of word overlap against it, were published before this was designed",
                             "the saved answers and written lines were read to write the outcome rules, and the drawn lines to check the CHANGED values; no continuation had been run"],
            "limits": ["each hosted model may have changed since the saved run; the rule on repeating the recorded decision is the only check of that",
                       "no sampling setting or seed is sent, so ORIGINAL varies as the provider's default does",
                       "the label is about the submitted answer; a reader that only changes how it gets there counts as NOT USED (the next action is reported, unscored)",
                       "4 continuations per arm show large effects only",
                       "the history before the read is never edited: a reader that had itself written there was told 'line 2 added' and in REMOVED sees one line fewer than that "
                       "(the items are listed); CHANGED has no such mismatch",
                       "the swarms are small, the tasks easy, and the two models ran the same 57 configs: nothing here generalises to other swarms"]}


def write_prereg(path=None, force=False):
    path = path or PREREG_FILE
    old = _load(path)
    if os.path.exists(path):
        if not force:
            raise FileExistsError(f"{path} exists; the pre-registration is written once (--force rewrites it and records what it replaced)")
        for m in MODELS:
            if (_load(os.path.join(OUT_DIR, f"run-{m}", "run.json")) or {}).get("real"):
                raise FileExistsError(f"a real run of {m} exists; its pre-registration is not rewritten")
    rec = prereg_record()
    if not rec["budget"]["pessimistic_fits"]:
        raise InfluenceRefused("the pessimistic estimate does not fit the caps; lower ITEMS_PER_MODEL (never raise the caps): " + json.dumps(rec["budget"]["total"]))
    if old:
        rec["replaces"] = {"file_sha256": H._sha_file(path), "written_utc": old.get("written_utc"), "same_items": old.get("items") == json.loads(json.dumps(rec["items"]))}
    _write_json(path, rec)
    return rec


def check_prereg(path=None, provider="env", model=None, out=None, allow_uncommitted=False):
    """Refuse, every problem listed, unless this is the registered run: same code, constants, sources and items, rebuilt and
    proved again; for a real run also final, committed unchanged, and in its one folder."""
    path = path or PREREG_FILE
    rec = _load(path)
    if rec is None or rec.get("kind") != PREREG_KIND:
        raise InfluenceRefused(f"no pre-registration at {path}; write it with `python3 -m agenttrace.influence prereg` and commit it")
    bad = []
    now, reg = code_hashes(RUN_CODE), rec.get("run_code_sha256") or {}
    changed = sorted(f for f in set(now) | set(reg) if now.get(f) != reg.get(f))
    if changed:
        bad.append("code changed since the pre-registration: " + ", ".join(changed))
    fixed = fixed_record()
    bad += [f"{k} differs from the registered one" for k in fixed if rec.get(k) != fixed[k]]
    items = {}
    try:
        items, left = all_items()
        if source_hashes(items) != rec.get("sources_sha256"):
            bad.append("a saved truth or trace file changed")
        if json.loads(json.dumps(items)) != rec.get("items") or left != rec.get("left_out_before_any_call"):
            bad.append("the items differ from the registered ones")
    except (OSError, InfluenceRefused) as e:
        bad.append(f"the saved runs cannot be read: {e}")
    if sum(c["calls"] for c in CAPS.values()) > HARD_CALLS_TOTAL or sum(c["tokens"] for c in CAPS.values()) > HARD_TOKENS_TOTAL:
        bad.append("the per-model caps add up to more than the study's")
    if provider == "env":
        if rec.get("status") != "final" or H.models_to_confirm():
            bad.append("the pre-registration is a draft")
        if allow_uncommitted or not H.committed_unchanged(path):
            bad.append(f"{_rel(path)} is not committed unchanged at HEAD; commit it before the run")
        home = os.path.join(OUT_DIR, f"run-{model}")
        if out and os.path.realpath(out) != os.path.realpath(home):
            bad.append(f"a real run writes into {_rel(home)} only (one run per model, so the caps hold)")
        saved = _load(os.path.join(_abs(SAVED_RUNS[model]), "run.json")) or {}
        if saved.get("model") != registered(model)["model"]:
            bad.append("the saved swarms were run by another model than the registered one")
    elif out and os.path.realpath(out).startswith(os.path.realpath(OUT_DIR) + os.sep):
        bad.append(f"a fake run does not write into {_rel(OUT_DIR)}")
    if bad:
        raise InfluenceRefused("; ".join(bad))
    info = {"file": _rel(path), "file_sha256": H._sha_file(path), "written_utc": rec["written_utc"], "committed_unchanged": H.committed_unchanged(path)}
    return info, items, rec


# ------------------------------------------------------------------ command line

def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m agenttrace.influence", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("verify", help="rebuild and prove every sampled context (no calls)")
    sub.add_parser("budget", help="the estimate and the caps")
    sub.add_parser("simulate", help="false-positive and detection rates of the label rule")
    g = sub.add_parser("prereg", help="write the pre-registration")
    g.add_argument("--out", default=PREREG_FILE)
    g.add_argument("--force", action="store_true")
    r = sub.add_parser("run", help="run one model's continuations (resumable: the same command goes on)")
    r.add_argument("--provider", choices=("fake", "env"), default="fake")
    r.add_argument("--registered", choices=MODELS, required=True)
    r.add_argument("--out", default=None, help="default for a real run: reports/influence/run-<model>")
    r.add_argument("--prereg", default=PREREG_FILE)
    r.add_argument("--max-calls", type=int, default=None, help="lower the call cap (never above the registered one)")
    r.add_argument("--max-tokens", type=int, default=None, help="lower the token cap (never above the registered one)")
    r.add_argument("--slip", type=float, default=0.05, help="fake only: how often the scripted reader fails to answer")
    s = sub.add_parser("score", help="score the saved runs")
    s.add_argument("--runs", nargs="*", default=None, metavar="FOLDER", help="run folders (default: reports/influence/run-*)")
    s.add_argument("--out", default=None, help="where results.json and summary.md go (default: reports/influence; for a fake run, the folder above the run)")
    s.add_argument("--prereg", default=PREREG_FILE)
    a = ap.parse_args(argv)
    try:
        if a.cmd == "verify":
            good, bad = all_items()
            for m, its in good.items():
                print(f"{m}: {len(its)} items rebuilt and proved, " + ", ".join(f"{k} {v}" for k, v in sorted(collections.Counter(i["scenario"] for i in its).items())) +
                      f"; with copies: {sum(1 for i in its if i['copies'])}")
            for b in bad:
                print("left out:", json.dumps(b))
            return 1 if bad else 0
        if a.cmd == "budget":
            print(json.dumps(budget_estimate(all_items()[0]), indent=1))
            return 0
        if a.cmd == "simulate":
            print(json.dumps(rule_simulation(), indent=1))
            return 0
        if a.cmd == "prereg":
            rec = write_prereg(a.out, a.force)
            print(f"wrote {a.out} ({rec['status']}): " + ", ".join(f"{m} {len(v)} items" for m, v in rec["items"].items()) +
                  f"; total typical {rec['budget']['total']['typical']}, pessimistic {rec['budget']['total']['pessimistic']}. Commit it before the run.")
            return 0
        if a.cmd == "run":
            out = a.out or (os.path.join(OUT_DIR, f"run-{a.registered}") if a.provider == "env" else None)
            if out is None:
                raise InfluenceRefused("a fake run needs --out")
            info, items, _ = check_prereg(a.prereg, a.provider, a.registered, out)
            if a.provider == "env":
                e = registered(a.registered)
                check_key(e["key_env"])
                provider = H.EnvKeyProvider(base_url=e["base_url"], model=e["model"], key_env=e["key_env"], max_tokens=MAX_REPLY, user_agent=e["user_agent"])
            else:
                provider = FakeReader(dry_behaviour, a.slip)
            run = run_model(provider, a.registered, out, items[a.registered], prereg=info, max_calls=a.max_calls, max_tokens=a.max_tokens)
            b = run["budget"]
            print(f"{a.registered}: {run['continuations_done']} of {run['continuations_planned']} continuations; {b['calls']} calls, {b['tokens']} tokens "
                  f"(caps {b['cap_calls']}, {b['cap_tokens']}); empty or cut replies {b['no_replies']}" +
                  (f"; stopped: {run['stopped']['message']}. The same command resumes it" if run["stopped"] else ""))
            return 1 if run["stopped"] else 0
        rec = _load(a.prereg)
        if rec is None:
            raise InfluenceRefused(f"no pre-registration at {a.prereg}")
        differs = [k for k, v in fixed_record().items() if rec.get(k) != v]
        if differs:
            raise InfluenceRefused("these rules differ from the registered ones: " + ", ".join(differs))
        me = RUN_CODE[0]
        same_code = code_hashes([me])[me] == (rec.get("run_code_sha256") or {}).get(me)
        runs, sha = {}, H._sha_file(a.prereg)
        for f in a.runs if a.runs else [os.path.join(OUT_DIR, f"run-{m}") for m in MODELS]:
            run = _load(os.path.join(f, "run.json"))
            if run is None:
                if a.runs:
                    raise InfluenceRefused(f"no run in {f}")
                continue
            if (run.get("prereg") or {}).get("file_sha256") != sha:
                raise InfluenceRefused(f"{f} was run under another pre-registration")
            if run["model"] in runs:
                raise InfluenceRefused(f"two runs of {run['model']}")
            runs[run["model"]] = f
        if not runs:
            raise InfluenceRefused("no run to score")
        out = a.out or (OUT_DIR if not a.runs else os.path.dirname(os.path.abspath(a.runs[0])))
        res = score(runs, rec["items"], rec["predictions"], out, same_code=same_code)
        for d, v in res["decisions"].items():
            print(f"{d}: {v['verdict']}" + (f" ({v['why']})" if v.get("why") else ""))
        print(f"wrote {out}/results.json and summary.md")
        return 0
    except (InfluenceRefused, FileExistsError, H.NoKey, ValueError) as ex:
        print(f"Refused: {ex}" + (". Nothing was sent." if a.cmd == "run" else ""), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
