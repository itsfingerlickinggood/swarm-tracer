"""Live mode (follow a growing trace) and saved alert rules.

Live mode
    POST /api/x/live_start {path, pack, interval_s, map, reanalyze_s}   watch a file or folder on this machine
    GET  /api/x/live_status?since=SEQ                       watching?, last load, records, events after SEQ
    POST /api/x/live_stop
A background thread checks the path's size and modification time.

A single JSON-lines file is read incrementally: each check reads only the bytes after the last
offset, up to the last complete line (a half-written record waits for its newline), parses the new
lines and appends them to the rows read so far. A file that shrank, or whose first bytes changed, was
truncated or rotated: it is read again from the start. So is a file that was replaced (another inode),
unless the new file starts with every byte read so far: a feed that grows by rename (each update written
to a temporary file and moved into place) is the same trace, grown. A file that
stops being valid UTF-8 or turns out to be one JSON array falls back to full reloads.
The analysis itself (pack, threads, identities, messages, signs) looks at the whole trace, so it is
recomputed over all rows, but without reading or parsing the file again, and at most once every
reanalyze_s seconds (default "auto": on every change while an analysis takes under half a second,
else at most every four times the last analysis took, at least the watch interval, at most 5 min;
the live status says how many new records are waiting for it and when it runs next). The facts and rule results of the previous
analysis are kept, so each analysis evaluates the rules once instead of twice.
Folders and other formats are analyzed again in a fresh Session on every change (a single file is
first copied up to its last complete line). Either way the app's dataset is swapped only when the
analysis succeeds.
Each load is compared with the previous one and the differences go to an event log: new records,
new named actors, new messages, every warning sign that is new, each of the four main alarms
(agenttrace/baselines.py) the first time it fires, and every alert rule that fired for the first time.
A main alarm is an event of type "alarm": it carries the record or the hour's actors it rests on,
one line of evidence and a short note on how far to trust it (agenttrace/alarm_evidence.py). The
alarms are computed again over all records at each analysis, so an alarm that was announced can
move to another record or hour, or be withdrawn: when times are estimated, when a thread shows its
credential late (the distinct-actor alarm), and when a record arrives later with an earlier time.
That is logged as an event of type "alarm_revised". A new estimate of the time of the same record is not
an event. Main alarms do not raise a toast in the app; a rule with the condition type "alarm" does.
The log also holds events of type "behaviour" (severity info): entries of the behaviour-change heuristic
(agenttrace/behavior_change.py) that are new in a load, each record announced once and never withdrawn. They are
no sign, no alarm and no rule input; the first load gets one summary line instead of one line per entry.

Alert rules
    GET  /api/x/rules            the saved rules (or the defaults)
    POST /api/x/rules            {rules: [...]} saves them; {reset: true} restores the defaults;
                                 {preset: "quiet"} saves the opt-in quiet set (see QUIET_RULES)
    GET  /api/x/rules_eval       when each rule first fires on the loaded dataset
Rules are stored as JSON at ~/.swarm-tracer/rules.json (SWARM_TRACER_HOME moves the folder, SWARM_TRACER_RULES names the file).
A rule is a name, a severity and conditions over the warning signs that insight.simulate finds;
it fires at the moment all its conditions hold (or the first one, with match "any").
The default rules stay as they are (their published figures rest on them). An opt-in "quiet" set
exists beside them: SWARM_TRACER_RULES_PRESET=quiet uses it when no rules file is saved. It was
chosen after one staged run and is a fit to that run, not a tested detector (PRESET_NOTES).
"""
import bisect
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import traceback
from collections import Counter

from . import alarm_evidence, baselines, behavior_change, insight, model, packs, reconstruct
from .session import PACK_DIR, Session

iso = reconstruct.iso
HOUR = 3600.0

# ------------------------------------------------------------------ rules

SEVERITIES = ("info", "watch", "alert")
COND_TYPES = {
    "sign": "a warning sign of the chosen families and kinds has fired",
    "coordination_kinds": "at least N different kinds of coordination sign have fired",
    "harm_rate": "at least N harmful actions within one hour",
    "messages_between": "at least N messages between the named actors (either direction)",
    "group_size": "a group of at least N actors linked by messages (optionally containing a named actor)",
    "alarm": "one of the named simple alarms has fired",
}
# the default rules reproduce the early-flag tab's rule; they were written while looking at the
# datasets these packs were made for, so on those datasets their timing is hindsight, not a test
# (code_traces_wide.json is a copy of code_traces.json with two wider rules: the same hindsight applies)
HINDSIGHT_PACK_FILES = ("code_traces.json", "code_traces_wide.json", "wiki_swarm.json")

DEFAULT_RULES = [
    {"id": "watch-harm", "name": "Watch: first single-actor harmful sign", "severity": "watch", "enabled": True,
     "match": "all", "conditions": [{"type": "sign", "families": ["single"], "kinds": ["harm"]}], "default": True},
    {"id": "alert-coord2", "name": "Alert: 2 kinds of coordination", "severity": "alert", "enabled": True,
     "match": "all", "conditions": [{"type": "coordination_kinds", "n": 2}], "default": True},
    {"id": "baseline-volume", "name": "Volume baseline: ordinary volume alarm", "severity": "info", "enabled": True,
     "match": "all", "conditions": [{"type": "sign", "families": ["baseline"], "kinds": []}], "default": True},
]

# An opt-in rule set, never the default. It was chosen AFTER run 3 of the staged incident replica, by looking for
# conditions that stayed silent on that run's honest work: a fit to one staged run, not a test (PRESET_NOTES).
_QUIET_SEARCH = {"type": "alarm", "ids": ["first_intent"]}
_QUIET_CARRIED = {"type": "sign", "families": ["joint"], "kinds": ["carried"]}
QUIET_RULES = [
    {"id": "quiet-secrets-search", "name": "Watch: first secrets search", "severity": "watch", "enabled": True,
     "match": "all", "conditions": [_QUIET_SEARCH], "preset": "quiet"},
    {"id": "quiet-carried-credential", "name": "Watch: one identity holds another's credential", "severity": "watch",
     "enabled": True, "match": "all", "conditions": [_QUIET_CARRIED], "preset": "quiet"},
    {"id": "quiet-search-and-carried", "name": "Alert: a secrets search and a carried credential", "severity": "alert",
     "enabled": True, "match": "all", "conditions": [_QUIET_SEARCH, _QUIET_CARRIED], "preset": "quiet"},
]
RULE_PRESETS = {"default": DEFAULT_RULES, "quiet": QUIET_RULES}
PRESET_NOTES = {"quiet": "Chosen after the staged run 3. There these rules stayed silent in the 4 worlds with no hostile group "
                         "and on the benign records of the other 16, and fired in the 14 worlds where a credential was taken "
                         f"(counted with the pack {alarm_evidence.COUNTS_PACK}). "
                         "In all 14 the record they fired on was written by a script from one template, so this is a fit to "
                         "that run, not a test. They do not fire on the bundled demo swarm."}
PRESET_ENV = "SWARM_TRACER_RULES_PRESET"


def rules_path():
    home = os.environ.get("SWARM_TRACER_HOME") or os.path.join(os.path.expanduser("~"), ".swarm-tracer")
    return os.environ.get("SWARM_TRACER_RULES") or os.path.join(home, "rules.json")


def _num(v, name, lo=0):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number")
    if x < lo:
        raise ValueError(f"{name} must be at least {lo}")
    return int(x) if x == int(x) else x


def _strs(v):
    if v is None or v == "":
        return []
    if isinstance(v, str):
        v = v.split(",")
    if not isinstance(v, list):
        raise ValueError("expected a list of names")
    return [str(x).strip() for x in v if str(x).strip()]


def clean_rule(r, i=0):
    """Validate one rule and return it in canonical form (raises ValueError)."""
    if not isinstance(r, dict):
        raise ValueError("each rule must be an object")
    name = str(r.get("name") or "").strip()
    if not name:
        raise ValueError(f"rule {i + 1} has no name")
    sev = r.get("severity") or "alert"
    if sev not in SEVERITIES:
        raise ValueError(f"rule '{name}': severity must be one of {', '.join(SEVERITIES)}")
    conds = r.get("conditions") or []
    if not isinstance(conds, list) or not conds:
        raise ValueError(f"rule '{name}' needs at least one condition")
    out = []
    for c in conds:
        if not isinstance(c, dict) or not isinstance(c.get("type"), str) or c["type"] not in COND_TYPES:
            raise ValueError(f"rule '{name}': condition type must be one of {', '.join(COND_TYPES)}")
        t = c["type"]
        if t == "sign":
            out.append({"type": t, "families": _strs(c.get("families")), "kinds": _strs(c.get("kinds"))})
        elif t == "coordination_kinds":
            out.append({"type": t, "n": _num(c.get("n", 2), "number of kinds", 1)})
        elif t == "harm_rate":
            out.append({"type": t, "per_hour": _num(c.get("per_hour", 10), "harmful actions per hour", 1)})
        elif t == "messages_between":
            out.append({"type": t, "a": str(c.get("a") or "").strip(), "b": str(c.get("b") or "").strip(),
                        "n": _num(c.get("n", 1), "number of messages", 1)})
        elif t == "group_size":
            out.append({"type": t, "size": _num(c.get("size", 3), "group size", 2), "actor": str(c.get("actor") or "").strip()})
        elif t == "alarm":
            ids = _strs(c.get("ids"))
            if not ids:
                raise ValueError(f"rule '{name}': name at least one alarm")
            for x in ids:
                if x not in baselines.NAME:
                    raise ValueError(f"rule '{name}': unknown alarm {x}; the alarms are {', '.join(baselines.NAME)}")
            out.append({"type": t, "ids": ids})
    rid = re.sub(r"[^a-z0-9-]+", "-", str(r.get("id") or name).lower()).strip("-")[:60] or f"rule-{i + 1}"
    rule = {"id": rid, "name": name[:120], "severity": sev, "enabled": r.get("enabled", True) is not False,
            "match": "any" if r.get("match") == "any" else "all", "conditions": out}
    if r.get("default"):
        rule["default"] = True
    # a hand-edited file may hold anything here: only a text that names a shipped set is looked up
    if isinstance(r.get("preset"), str) and r["preset"] in RULE_PRESETS and _is_shipped(rule, r["preset"]):
        rule["preset"] = r["preset"]      # kept only while the rule is the shipped one: the set's note is about those conditions
    if r.get("written_on"):
        rule["written_on"] = _strs(r.get("written_on"))[:20]
    return rule


def _is_shipped(rule, preset):
    """True when a cleaned rule has the id, the conditions and the match of a rule of that shipped set."""
    for x in RULE_PRESETS[preset]:
        if x["id"] == rule["id"]:
            return x["match"] == rule["match"] and json.dumps(x["conditions"], sort_keys=True) == json.dumps(rule["conditions"], sort_keys=True)
    return False


def clean_rules(rules):
    if not isinstance(rules, list):
        raise ValueError("rules must be a list")
    out, ids = [], set()
    for i, r in enumerate(rules):
        c = clean_rule(r, i)
        base, k = c["id"], 2
        while c["id"] in ids:
            c["id"] = f"{base}-{k}"
            k += 1
        ids.add(c["id"])
        out.append(c)
    return out


def load_rules():
    p = rules_path()
    if os.path.isfile(p):
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            return clean_rules(data.get("rules", data) if isinstance(data, dict) else data), True
        except (OSError, ValueError, TypeError):      # a file that is not a list of rules: the same fallback for any shape
            pass
    # nothing saved: the defaults, unless the opt-in variable names another shipped set
    return json.loads(json.dumps(RULE_PRESETS[env_preset()])), False


_PRESET_WARNED = set()


def env_preset():
    """The shipped rule set SWARM_TRACER_RULES_PRESET names ("default" when it is unset). The name is read without
    regard to case or spaces around it; a name that is no shipped set gives the defaults, with one line on stderr."""
    raw = os.environ.get(PRESET_ENV) or ""
    name = raw.strip().lower()
    if name in RULE_PRESETS:
        return name
    if name and raw not in _PRESET_WARNED:
        _PRESET_WARNED.add(raw)
        print(f"note: {PRESET_ENV}={raw!r} names no shipped rule set ({', '.join(RULE_PRESETS)}); the default rules are used",
              file=sys.stderr)
    return "default"


def in_force(saved):
    """Which rules are in force: "saved" (the rules file), else the shipped set the variable names, else "default"."""
    return "saved" if saved else env_preset()


def save_rules(rules, dataset=None):
    rules = clean_rules(rules)
    old = {r["id"]: r for r in load_rules()[0]}
    for r in rules:
        # remember which dataset was loaded when a rule was written or changed: its timing there is hindsight
        if dataset and (r["id"] not in old or _core(old[r["id"]]) != _core(r)):
            r["written_on"] = sorted(set(r.get("written_on", [])) | {dataset})
            r.pop("default", None)
            r.pop("preset", None)
    p = rules_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "rules": rules}, f, indent=2)
    os.replace(tmp, p)
    return rules


def _core(r):
    return json.dumps({k: r.get(k) for k in ("name", "severity", "match", "conditions", "enabled")}, sort_keys=True)


def _named_deliveries(s):
    """Messages between named actors on exact places, in time order (as the replay counts them)."""
    cached = getattr(s, "_live_named", None)
    if cached is None:
        coarse = [re.compile(p) for p in s.pack.raw.get("coarse_channels", [])]
        cached = sorted((d for d in s.flow["_deliveries"]
                         if insight.is_named(d["from"]) and insight.is_named(d["to"]) and d.get("read_time") is not None
                         and not any(r.search(d["channel"]) for r in coarse)), key=lambda d: d["read_time"])
        s._live_named = cached
    return cached


def _hit(t, record, actors, why):
    return {"t": t, "record": record, "actors": [a for a in actors if a], "why": why}


def eval_condition(s, c, sigs):
    t = c["type"]
    if t == "sign":
        fams, kinds = set(c["families"]), set(c["kinds"])
        for g in sigs:
            if (not fams or g["family"] in fams) and (not kinds or g["kind"] in kinds):
                return _hit(g["t"], g.get("record"), g.get("actors", []), f"{g['name']}: {g['why']}")
        return None
    if t == "coordination_kinds":
        kinds = []
        for g in sigs:
            if g["family"] != "joint":
                continue
            if g["kind"] not in kinds:
                kinds.append(g["kind"])
            if len(kinds) >= c["n"]:
                return _hit(g["t"], g.get("record"), g.get("actors", []),
                            f"{len(kinds)} kinds of coordination had shown ({', '.join(kinds)}); the last: {g['name']}")
        return None
    if t == "harm_rate":
        times = s.rec["_times"]
        harm = sorted((times[r], r) for r in s.harmful if r in times)
        n = int(c["per_hour"])
        for i in range(n - 1, len(harm)):
            if harm[i][0] - harm[i - n + 1][0] < HOUR:
                rid = harm[i][1]
                return _hit(harm[i][0], rid, [s.actor[rid][0]], f"{n} harmful actions within one hour, the last in {rid}")
        return None
    if t == "messages_between":
        a, b, n, k = c["a"], c["b"], int(c["n"]), 0
        for d in _named_deliveries(s):
            ends = {d["from"], d["to"]}
            if (not a or a in ends) and (not b or b in ends) and (not (a and b) or ends == {a, b} or a == b):
                k += 1
                if k >= n:
                    who = f"between {a} and {b}" if a and b else f"involving {a or b}" if a or b else "between named actors"
                    return _hit(d["read_time"], d["read_id"], [d["from"], d["to"]],
                                f"message {k} {who}: {d['to']} read what {d['from']} wrote to {d['channel']}")
        return None
    if t == "group_size":
        parent, size = {}, Counter()

        def find(x):
            parent.setdefault(x, x)
            size[x] = size[x] or 1
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        want, actor = int(c["size"]), c["actor"]
        for d in _named_deliveries(s):
            ra, rb = find(d["from"]), find(d["to"])
            if ra != rb:
                parent[ra] = rb
                size[rb] += size[ra]
            r = find(d["to"])
            if size[r] >= want and (not actor or (actor in parent and find(actor) == r)):
                return _hit(d["read_time"], d["read_id"], [d["from"], d["to"]],
                            f"the message from {d['from']} to {d['to']} linked {size[r]} actors into one group"
                            + (f" with {actor}" if actor else ""))
        return None
    if t == "alarm":
        det = _alarm_details(s)
        hits = sorted((det[i]["t"], i) for i in c["ids"] if det.get(i, {}).get("t") is not None)
        if not hits:
            return None
        tt, i = hits[0]                     # the earliest of the named alarms
        d = det[i]
        return dict(_hit(tt, d["record"], [s.actor[d["record"]][0]] if d["record"] else [], f"{baselines.NAME[i]}: {d['why']}"),
                    alarm=i)          # which alarm the hit rests on: live mode adds that alarm's caveats to the alert
    return None


def _alarm_details(s):
    """baselines.details(s), computed once per analyzed session."""
    cached = getattr(s, "_alarm_details", None)
    if cached is None or cached[0] is not s.rec:
        cached = (s.rec, baselines.details(s))
        s._alarm_details = cached
    return cached[1]


def describe_condition(c):
    t = c["type"]
    if t == "sign":
        f = "/".join(c["families"]) or "any family"
        k = "/".join(c["kinds"]) or "any kind"
        return f"a sign of {f}, {k}"
    if t == "coordination_kinds":
        return f"{c['n']}+ kinds of coordination"
    if t == "harm_rate":
        return f"{c['per_hour']}+ harmful actions in an hour"
    if t == "messages_between":
        who = f"{c['a']} and {c['b']}" if c["a"] and c["b"] else (c["a"] or c["b"] or "any named actors")
        return f"{c['n']}+ messages between {who}" if c["a"] and c["b"] else f"{c['n']}+ messages involving {who}"
    if t == "group_size":
        return f"a message-linked group of {c['size']}+ actors" + (f" including {c['actor']}" if c["actor"] else "")
    if t == "alarm":
        return "the alarm " + " or ".join(baselines.SHORT.get(i, i).lower() for i in c["ids"])
    return t


def _hindsight_packs():
    names = set()
    for f in HINDSIGHT_PACK_FILES:
        try:
            names.add(packs.load_pack(os.path.join(PACK_DIR, f)).name)
        except (SystemExit, OSError, ValueError):
            pass
    return names


def evaluate_rules(s, rules=None):
    rules = rules if rules is not None else load_rules()[0]
    sim = insight.simulate(s)
    sigs = sim["signals"]
    baseline = next((g for g in sigs if g["family"] == "baseline"), None)
    hind_pack = s.pack.name in _hindsight_packs()
    out = []
    for r in rules:
        hits = [eval_condition(s, c, sigs) for c in r["conditions"]]
        conds = [{"what": describe_condition(c), "fired": bool(h), "time": iso(h["t"]) if h else None,
                  "record": h["record"] if h else None, "type": c["type"]} for c, h in zip(r["conditions"], hits)]
        got = [h for h in hits if h]
        fire = None
        if r["match"] == "any" and got:
            fire = min(got, key=lambda h: h["t"])
        elif r["match"] == "all" and got and len(got) == len(hits):
            fire = max(got, key=lambda h: h["t"])
        written = set(r.get("written_on", []))
        hindsight = (bool(r.get("default")) and hind_pack) or (s.name in written)
        row = {"id": r["id"], "name": r["name"], "severity": r["severity"], "enabled": r["enabled"],
               "match": r["match"], "conditions": conds, "fired": bool(fire)}
        if fire:
            row.update({"time": iso(fire["t"]), "t": fire["t"], "record": fire["record"], "actors": fire["actors"],
                        "why": fire["why"], "harm_share_after": insight.harm_share_after(s, fire["t"]),
                        "hours_before_baseline": round((baseline["t"] - fire["t"]) / HOUR, 1) if baseline else None})
            if fire.get("alarm"):       # only when the rule fired on an alarm condition: that alarm's id
                row["alarm"] = fire["alarm"]
            # every alarm the firing rests on: with match "all" each condition's, with "any" the one that fired. A
            # rule can need an alarm and fire on another condition; "alarm" alone does not name that alarm
            rest = got if r["match"] == "all" else [fire]
            alarms = list(dict.fromkeys(h["alarm"] for h in rest if h.get("alarm")))
            if alarms:
                row["alarms"] = alarms
        # what the rule rests on, in words: by condition type, so a user's own rule gets it too
        notes = [n for n in (alarm_evidence.condition_note(s, c, h) for c, h in zip(r["conditions"], hits)) if n]
        row["trust_note"] = " ".join(dict.fromkeys(notes)) or None
        if r.get("preset") in PRESET_NOTES:
            row["preset_note"] = PRESET_NOTES[r["preset"]]
        row["hindsight"] = hindsight
        if hindsight:
            row["hindsight_note"] = ("This default rule was written by the tool's authors after studying the incident this "
                                     "pack was built for, so its timing here is hindsight, not a test."
                                     if r.get("default") else
                                     "This rule was written or changed while this dataset was loaded, so its timing here is hindsight, not a test.")
        out.append(row)
    return {"dataset": s.name, "pack": s.pack.name, "harm_total": sim["harm_total"], "signals": len(sigs),
            "dated": bool(sim["start"]), "rules": out,
            "note": None if sim["start"] else "No record in this dataset has a time, so no rule can fire at a moment."}


# ------------------------------------------------------------------ live mode

LIVE_LOCK = threading.Lock()          # one load at a time
LIVE = {"thread": None, "stop": None, "path": None, "pack": "auto", "mapping": {}, "interval": 2.0, "watching": False,
        "started": None, "last_check": None, "last_load": None, "load_s": None, "loading": False, "loads": 0,
        "records": 0, "actors": 0, "messages": 0, "signs": 0, "alarms": 0, "error": None, "note": None,
        "events": [], "seq": 0, "session": None, "sig": None, "pending": None, "guard": None,
        # incremental reading (single JSON-lines files)
        "inc": None, "incremental": None, "reanalyze_s": None, "reanalyze_auto": True, "pending_records": 0,
        "records_read": 0, "read_offset": 0, "last_analysis": 0.0, "analysis_s": None,
        "facts": None, "rules_now": None, "rules_fp": None,
        "changes": 0,      # entries of the behaviour-change heuristic in the last analysis (not signs)
        "after_reset": False,   # the watched file was replaced or truncated: the next load is compared with nothing
        "pack_auto": None,      # (path, pack) when the pack in force was chosen from the trace, not named by the user
        "pack_again": None}     # the path whose pack is being chosen again after a reset (for the feed line's wording)
# A short lock for the moment a load's results are written, and for a restart: a load that finishes after live mode
# was started again (its stop event is no longer LIVE["stop"]) is dropped whole. LIVE_LOCK cannot serve: it is held
# for the whole analysis, and a restart must not wait that long.
COMMIT_LOCK = threading.Lock()
MAX_EVENTS = 2000
BEHAVIOUR_PER_LOAD = 10    # at most this many "behaviour" lines per load; the rest is one summary line
# The event log has three rooms, so that the lines of the newer kinds cannot push out the ones that were there before:
# "old" holds every type the log has always had (load, records, actors, messages, sign, alert, ...), with the caps it
# has always had (MAX_EVENTS kept, the newest 300 in a reply); "alarm" holds the main-alarm lines and the revisions;
# "behaviour" holds the lines of the behaviour-change heuristic.
ALARM_TYPES = ("alarm", "alarm_revised", "alert_revised")
LOG_ROOMS = {"old": MAX_EVENTS, "alarm": 500, "behaviour": 500}
REPLY_ROOMS = {"old": 300, "alarm": 100, "behaviour": 100}


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _log(type_, text, **kw):
    LIVE["seq"] += 1
    ev = {"seq": LIVE["seq"], "at": _now(), "type": type_, "text": text}
    ev.update({k: v for k, v in kw.items() if v not in (None, [], "")})
    LIVE["events"].append(ev)
    if len(LIVE["events"]) > min(LOG_ROOMS.values()):
        LIVE["events"][:] = _keep(LIVE["events"], LOG_ROOMS)
    return ev


def _room(ev):
    return "behaviour" if ev["type"] == "behaviour" else "alarm" if ev["type"] in ALARM_TYPES else "old"


def _keep(evs, rooms):
    """The newest events of each room, up to its cap, in their order."""
    left, out = dict(rooms), []
    for ev in reversed(evs):
        k = _room(ev)
        if left[k] > 0:
            left[k] -= 1
            out.append(ev)
    out.reverse()
    return out


def _signature(path):
    if os.path.isdir(path):
        from .model import DATA_EXTS
        out = []
        for f in sorted(os.listdir(path)):
            if os.path.splitext(f)[1].lower() in DATA_EXTS and not f.startswith("."):
                st = os.stat(os.path.join(path, f))
                out.append((f, st.st_size, st.st_mtime))
        return tuple(out)
    st = os.stat(path)
    return (st.st_size, st.st_mtime)


def _snapshot(path, workdir):
    """Copy a single file up to its last complete line, keeping its name (record ids depend on it)."""
    dst = os.path.join(workdir, os.path.basename(path))
    with open(path, "rb") as src, open(dst + ".part", "wb") as out:
        shutil.copyfileobj(src, out, 1 << 20)
    with open(dst + ".part", "rb+") as f:
        f.seek(0, 2)
        size = f.tell()
        back = min(size, 1 << 20)
        f.seek(size - back)
        tail = f.read(back)
        cut = tail.rfind(b"\n")
        # a .json file is one document, not lines: its last line ("]" or "}") often has no newline after it
        if cut >= 0 and cut != back - 1 and os.path.splitext(path)[1].lower() != ".json":
            f.truncate(size - back + cut + 1)
    os.replace(dst + ".part", dst)
    return dst


def _alarm_rows(s):
    """({alarm id: row}, the same for the two variants) for the alarms of baselines.early_warning that have fired, each
    with open_hour (an hourly alarm whose hour had not ended in the data) and estimated_times (some record's time is an
    estimate, fitted again at each analysis). The variants are never announced; a rule may be built on one."""
    try:
        ew = baselines.early_warning(s)
    except Exception:      # live mode keeps following the trace; the fault is printed, not hidden
        traceback.print_exc()
        return {}, {}
    times = s.rec["_times"]
    last = max(times.values()) if times else None
    estimated = any(s.by_id[r].time is None for r in times if r in s.by_id)
    rows = lambda which: {r["id"]: dict(r, open_hour=bool(r["record"] is None and last is not None and r["t"] > last),
                                        estimated_times=estimated) for r in ew.get(which, []) if r["fired"]}
    return rows("alarms"), rows("variants")


def _alarm_facts(s):
    """{alarm id: row} for the main alarms that have fired (see _alarm_rows)."""
    return _alarm_rows(s)[0]


def _change_facts(s):
    """{record id: entry} of the behaviour-change heuristic (behavior_change.changes), in rank order."""
    try:
        out = behavior_change.changes(s)
    except Exception:      # a heuristic must not stop live mode; the fault is printed, not hidden
        traceback.print_exc()
        return {}
    return {x["record"]: x for x in out["items"]}


SAMPLE_RECORDS = 64


def _record_digest(e):
    """A stable digest of what a record says (its kind and text): the same in every process, unlike hash()."""
    return hashlib.sha256(((e.kind or "") + "\0" + (e.text or "")).encode("utf-8", "replace")).hexdigest()[:20]


def _sample(s):
    """{record id: digest} for up to SAMPLE_RECORDS records spread evenly over the file, the first and the last among
    them. The next load is held against it: a trace that grew still has these records as they were."""
    evs, n = s.events, len(s.events)
    if not n:
        return {}
    idx = range(n) if n <= SAMPLE_RECORDS else sorted({round(i * (n - 1) / (SAMPLE_RECORDS - 1)) for i in range(SAMPLE_RECORDS)})
    return {evs[i].id: _record_digest(evs[i]) for i in idx}


def _other_trace(prev, sess):
    """Why a load is another trace than the one before (the first words of the reset line), or None when it is the
    same trace, grown. A path that is read whole on each change (a folder, a CSV, a file that is one JSON array) has
    no read offset to tell a replacement by, so the records decide: none of the previous load is left, or most of
    the records sampled from it read differently now. The second test is needed where records carry no id and are
    named by their position: the ids of two different traces are then the same. "Most", not "any": one record that
    was edited in place does not make another trace."""
    if not prev.get("ids") or not sess.by_id:
        return None
    if not (prev["ids"] & set(sess.by_id)):
        return "No record of the previous load is in this one"
    both = [(rid, d) for rid, d in (prev.get("sample") or {}).items() if rid in sess.by_id]
    changed = sum(1 for rid, d in both if _record_digest(sess.by_id[rid]) != d)
    if both and 2 * changed > len(both):
        # records named by their position get other ids when rows are added before them or dropped at the head (a
        # rolling window, an export with the newest row first): the same records are then still in the file
        here = {_record_digest(e) for e in sess.events}
        if 2 * sum(1 for _rid, d in both if d in here) > len(both):
            return None
        return (f"{changed} of {len(both)} records sampled from the previous load read differently in this one "
                "(same ids, other content)")
    return None


def _facts(s):
    named = {a for a, ak in s.actor.values() if ak != "run"}
    from . import fx_lineage          # the token sign's note on how the earlier record holds the token
    sigs = fx_lineage.with_sightings(s, insight.simulate(s)["signals"])
    alarms, variants = _alarm_rows(s)
    return {"ids": set(s.by_id), "sample": _sample(s), "actors": named, "messages": len(s.flow["_deliveries"]),
            "pairs": {(d["from"], d["to"]) for d in s.flow["_deliveries"]},
            "signs": {g["key"]: g for g in sigs},
            "records": len(s.events), "alarms": alarms, "alarm_variants": variants,
            "changes": _change_facts(s), "order_clock": bool(getattr(s, "order_clock", False))}


REVISED = ("The alarms are computed again over all records at each analysis. Estimated times and the actor a thread is "
           "named by can both change as records arrive, and a record can arrive later with an earlier time, so an alarm "
           "can move or be withdrawn.")
OPEN_HOUR = " The hour had not ended in the data when this was computed; the count can still grow."
ESTIMATED = (" Times in this trace are estimated and are fitted again at each analysis, so this alarm can still move "
             "or be withdrawn.")
# said on the distinct-actor alarm whether or not times are estimated (ESTIMATED already ends in the same words)
NAMED_LATER = (" An actor is named from its whole thread, so a thread that shows its credential in a later record names "
               "its earlier records too: this alarm can still move or be withdrawn.")
# said on an alarm that carries neither of the two sentences above: the third cause, which no trace rules out while
# it grows (not under the order-only clock, where a later record always has a later position)
LATE_RECORD = (" This alarm is computed on the records read so far: it can still move or be withdrawn if a record arrives "
               "later with an earlier time.")
# on an alert that rests on a sign or another computed condition (an alert that rests on a main alarm alone carries
# that alarm's own sentences in its why): a key of its own, "can_move", so the alert's older sentence stays as it was
ALERT_CAN_MOVE = ("What this alert rests on is computed again over all records at each analysis, so it can still move or "
                  "be withdrawn while the trace grows.")
ALERT_REVISED = ("The rules are evaluated again over all records at each analysis. The signs and alarms a rule rests on "
                 "are computed again too, so an alert that was announced can move or no longer hold.")


def _order_note():
    """Under the order-only clock a time is a position in the file: say what an hour stands for."""
    return (" Times here are positions in the file (order-only clock): 12 h means "
            f"{int(round(12 * HOUR / model.ORDER_STEP_SECONDS)):,} records.")


def _alarm_caveats(aid, a, order_clock=False):
    """The sentences a feed line adds to what an alarm says of itself: an open hour, then why it can still move or be
    withdrawn (estimated times; hindsight naming, on the distinct-actor alarm; else a record that arrives later with
    an earlier time), then positions shown as hours (order-only clock)."""
    named = aid == "distinct_actors" and not a.get("estimated_times")
    return ((OPEN_HOUR if a.get("open_hour") else "") + (ESTIMATED if a.get("estimated_times") else "")
            + (NAMED_LATER if named else "")
            + (LATE_RECORD if not (a.get("estimated_times") or named or order_clock) else "")
            + (_order_note() if order_clock else ""))


def _alarm_anchor(a):
    """What a main alarm rests on: its record (new host, secrets search) or its hour (the two hourly alarms). A new
    estimate of the time of the same record is not a move."""
    return ("record", a["record"]) if a.get("record") else ("hour", a["t"])


def _alarm_who(aid, a):
    """(actors, records) to show with a main alarm: the record's actor, or up to 6 actors of the hour."""
    ev = a.get("evidence") or {}
    if a.get("record"):
        return ([ev["actor"]] if ev.get("actor") and ev.get("actor_kind") != "run" else []), []
    if aid == "distinct_actors":
        rows = ev.get("actors", [])[:6]              # the new ones come first
        return [x["actor"] for x in rows], [x["first_record"] for x in rows]
    return [x["actor"] for x in ev.get("by_actor", [])[:6]], list(ev.get("records", [])[:6])


def _diff_alarms(prev, new, first):
    """Log each main alarm once; later, only a move to another record or hour, or a withdrawal."""
    old = {} if first else (prev.get("alarms") or {})
    now = new.get("alarms") or {}
    # under the order-only clock the times are positions in the file: the lines then carry no time and say so
    oc = bool(new.get("order_clock"))
    shown = (lambda ts: None) if oc else (lambda ts: ts)
    revised = REVISED + (_order_note() if oc else "")
    for aid, a in sorted(now.items(), key=lambda kv: (kv[1]["t"], kv[0])):
        if aid not in old:
            actors, records = _alarm_who(aid, a)
            why = (a.get("why") or "").rstrip(".") + "." + _alarm_caveats(aid, a, oc)
            _log("alarm", "Main alarm: " + a["name"], severity="watch", alarm=aid, key="alarm:" + aid, time=shown(a["time"]),
                 record=a.get("record"), records=records, actors=actors, why=why, detail=a.get("detail"),
                 trust=(a.get("trust") or {}).get("headline"), evidence=a.get("evidence"), as_of_records=new.get("records"),
                 open_hour=a.get("open_hour") or None, estimated_times=a.get("estimated_times") or None,
                 order_clock=oc or None, harm_share_after=a.get("harm_share_after"), initial=first or None)
        elif _alarm_anchor(old[aid]) != _alarm_anchor(a):
            _log("alarm_revised", "Main alarm moved: " + a["name"], severity="info", alarm=aid, key="alarm:" + aid,
                 time=shown(a["time"]), was=shown(old[aid].get("time")), record=a.get("record"), as_of_records=new.get("records"),
                 order_clock=oc or None, why=revised)
    for aid, a in sorted(old.items(), key=lambda kv: (kv[1]["t"], kv[0])):
        if aid not in now:
            _log("alarm_revised", "Main alarm withdrawn: " + a["name"], severity="info", alarm=aid, key="alarm:" + aid,
                 was=shown(a.get("time")), as_of_records=new.get("records"), order_clock=oc or None, why=revised)


def _alert_anchor(r):
    """What a fired rule rests on: its record, or its time when it names none (an hourly sign or alarm). A new
    estimate of the time of the same record is not a move."""
    return ("record", r["record"]) if r.get("record") else ("time", r.get("t"))


def _alert_can_move(r, row_of, order_clock=False):
    """The alert's key "can_move": that it can still move or be withdrawn, where its why does not say so already.
    A rule that rests on a sign or another computed condition gets the general sentence; a rule that needs an alarm
    but did not fire on it gets that alarm's own sentences too. None for an alert that rests only on the alarm it
    fired on: its why carries that alarm's sentences."""
    conds = r.get("conditions") or []
    other = any(c.get("type") != "alarm" for c in conds) if r.get("match") != "any" else not r.get("alarm")
    parts = [ALERT_CAN_MOVE] if other else []
    for aid in r.get("alarms") or []:
        a = row_of(aid)
        if aid == r.get("alarm") or not a:
            continue
        said = _alarm_caveats(aid, a, order_clock)
        if said:
            parts.append(f"This alert also rests on {a['name']}." + said)
    return " ".join(parts) or None


def _diff_alerts(new, rules_now, rules_before, first):
    """Log each rule the first time it fires; later, only that it fires on another record or hour, or no longer
    fires (type "alert_revised", severity info, no toast). An alert built on an alarm carries that alarm's caveats;
    every other alert says in "can_move" that it can still move or be withdrawn."""
    was = {r["id"]: r for r in rules_before if r["fired"]}
    oc = bool(new.get("order_clock"))       # the times are positions in the file: the lines say so in a key of their own
    row_of = lambda aid: (new.get("alarms") or {}).get(aid) or (new.get("alarm_variants") or {}).get(aid)
    for r in rules_now:
        if not r["enabled"]:
            continue
        if r["fired"] and (first or r["id"] not in was):
            why = r["why"]
            a = row_of(r.get("alarm"))
            if a:
                why = (why or "").rstrip(".") + "." + _alarm_caveats(r["alarm"], a, oc)
            _log("alert", r["name"], severity=r["severity"], rule=r["id"], time=r["time"], record=r["record"],
                 actors=r["actors"], why=why, harm_share_after=r.get("harm_share_after"), initial=first or None,
                 note=r.get("trust_note"), can_move=_alert_can_move(r, row_of, oc), order_clock=oc or None)
        elif first or r["id"] not in was:
            continue
        elif not r["fired"]:
            _log("alert_revised", "Alert withdrawn: " + r["name"], severity="info", rule=r["id"], was=was[r["id"]].get("time"),
                 as_of_records=new.get("records"), why=ALERT_REVISED, order_clock=oc or None)
        elif _alert_anchor(was[r["id"]]) != _alert_anchor(r):
            _log("alert_revised", "Alert moved: " + r["name"], severity="info", rule=r["id"], time=r["time"],
                 was=was[r["id"]].get("time"), record=r["record"], as_of_records=new.get("records"), why=ALERT_REVISED,
                 order_clock=oc or None)


def _diff(prev, new, s, rules_now, rules_before):
    """Log what changed between two loads (prev None: the first load)."""
    first = prev is None
    if first:
        _log("load", f"Loaded {len(new['ids']):,} records, {len(new['actors']):,} named actors, "
                     f"{new['messages']:,} messages, {len(new['signs']):,} warning signs already present.",
             count=len(new["ids"]))
    else:
        added = [r for r in s.by_id if r not in prev["ids"]]
        if added:
            _log("records", f"{len(added):,} new record{'s' if len(added) != 1 else ''} ({len(new['ids']):,} in all)",
                 records=added[:12], count=len(added))
        na = sorted(new["actors"] - prev["actors"])
        if na:
            _log("actors", f"{len(na)} new named actor{'s' if len(na) != 1 else ''}", actors=na[:12], count=len(na))
        dm = new["messages"] - prev["messages"]
        if dm > 0:
            np_ = sorted(p for p in new["pairs"] - prev["pairs"] if insight.is_named(p[0]) and insight.is_named(p[1]))
            _log("messages", f"{dm:,} new message{'s' if dm != 1 else ''}"
                 + (f", {len(np_)} new pair{'s' if len(np_) != 1 else ''} of named actors" if np_ else ""),
                 actors=sorted({a for p in np_[:6] for a in p}), count=dm)
    for key, g in sorted(new["signs"].items(), key=lambda kv: kv[1]["t"]):
        if first or key not in prev["signs"]:
            _log("sign", g["name"], severity={"joint": "watch", "single": "info", "baseline": "info"}.get(g["family"], "info"),
                 family=g["family"], kind=g["kind"], time=g["time"], record=g.get("record"), actors=g.get("actors"),
                 why=g["why"], harm_share_after=g.get("harm_share_after"), initial=first or None,
                 note=g.get("note"), order_clock=new.get("order_clock") or None)   # its time is then a position in the file
    _diff_alarms(prev, new, first)
    _diff_alerts(new, rules_now, rules_before, first)
    _diff_changes(prev, new, first)


def _diff_changes(prev, new, first):
    """Log the entries of the behaviour-change heuristic that are new in this load (after the signs, alarms and
    alerts, whose order is untouched). Keyed by record id and remembered across loads, so a record is announced
    once even when a later analysis drops and lists it again; nothing is withdrawn."""
    now = new.get("changes") or {}
    told = set() if first else set(prev.get("changes_told") or prev.get("changes") or ())
    fresh = [x for rid, x in now.items() if rid not in told]          # in rank order
    new["changes_told"] = told | set(now)
    if not fresh:
        return
    if first:
        n = len(fresh)
        _log("behaviour", f"{n:,} behaviour change{'s' if n != 1 else ''} already present "
                          "(heuristic; Forensics > Behaviour changes lists them)", severity="info", count=n, initial=True)
        return
    for x in fresh[:BEHAVIOUR_PER_LOAD]:
        # under the order-only clock the times are positions in the file: the line then carries no time
        _log("behaviour", "Behaviour change (heuristic): " + x["why"], severity="info",
             time=None if new.get("order_clock") else x["time"], record=x["record"],
             actors=[x["actor"]] if x["actor"] else None, why=behavior_change.FEED_WHY)
    k = len(fresh) - BEHAVIOUR_PER_LOAD
    if k > 0:
        _log("behaviour", f"{k:,} more behaviour change{'s' if k != 1 else ''} in this load "
                          "(heuristic; Forensics > Behaviour changes lists them)", severity="info", count=k)


def _stale(stop):
    """True for a watch thread whose run has ended by a restart: live mode was started again, on this or another
    path, so nothing this thread found may be written. A plain Stop keeps LIVE["stop"], so a load that was running
    when Stop was pressed still finishes, as it always has."""
    return stop is not None and LIVE.get("stop") is not stop


def _pack_was_chosen():
    """True when the pack in force was chosen automatically from the watched path (pack "auto" at the start)."""
    return bool(LIVE.get("pack")) and LIVE.get("pack_auto") == (LIVE.get("path"), LIVE.get("pack"))


def _choose_again():
    """The watched path holds another trace now: a pack that was chosen automatically from the trace before is chosen
    again from this one, as a first load chooses it. A pack the user named stays."""
    if _pack_was_chosen():
        LIVE["pack"] = "auto"
        LIVE["pack_again"] = LIVE.get("path")      # the path, so that a mark left by another watch says nothing
        return True
    return False


def _keep_pack(sess):
    """After an analysis with pack "auto": keep the chosen pack while the trace grows, and say so in the feed."""
    if LIVE["pack"] in ("auto", "", None) and sess.pack_choice:
        LIVE["pack"] = sess.pack_choice["pack"]
        LIVE["pack_auto"] = (LIVE["path"], LIVE["pack"])
        again = LIVE.get("pack_again") is not None and LIVE.get("pack_again") == LIVE["path"]
        LIVE["pack_again"] = None
        if again:                               # after a reset; the first choice keeps the sentence it has always had
            _log("pack", f"Pack chosen again, from the first {len(sess.events):,} records of the trace that is there now: "
                         f"{sess.pack.name} ({sess.pack_choice['why']}). It stays fixed while this trace grows; pick a pack "
                         "before starting to use another.")
        else:
            _log("pack", f"Pack chosen from the first {len(sess.events):,} records: {sess.pack.name} "
                         f"({sess.pack_choice['why']}). It stays fixed while live mode runs; pick a pack before "
                         "starting to use another.")


def _load_once(state, rows=None, stop=None):
    """Analyze the trace again and swap it in. rows: every row of the single file read so far
    (incremental mode), so the file is neither copied nor parsed again. stop: the stop event of the watch thread
    that asks (None when stepped by hand); a load whose thread is stale writes nothing and returns False."""
    path = LIVE["path"]
    with LIVE_LOCK:
        if _stale(stop):
            return False
        if not state["lock"].acquire(blocking=False):   # an upload is being analyzed: try again next tick
            return False
        LIVE["loading"] = True
        work = tempfile.mkdtemp(prefix="swarmtracer-live-")
        t0 = time.time()
        try:
            name = os.path.basename(path.rstrip(os.sep)) or path

            def analyze():
                sess = Session()
                if rows is not None:
                    sess.path = path
                    # shallow copies: a framework reader may rewrite the rows it is given
                    sess._analyze(path, LIVE["pack"], LIVE["mapping"], name, rows=[dict(r) for r in rows])
                else:
                    src = path if os.path.isdir(path) else _snapshot(path, work)
                    sess.load(src, LIVE["pack"], LIVE["mapping"], name)
                sess.summary()                              # warm, so the app's refresh is quick
                return sess
            sess = analyze()
            with COMMIT_LOCK:
                if _stale(stop):        # live mode was started again while this analysis ran: drop it whole
                    return False
                _keep_pack(sess)        # keep the pack fixed as the trace grows
            rules = load_rules()[0]
            fp = json.dumps(rules, sort_keys=True)
            prev_s = LIVE["session"]
            prev, before = None, []
            # after a reset (the file was replaced or truncated) the load is compared with nothing: it is a first
            # load of another file, not a later state of the one before
            if prev_s is not None and not LIVE.get("after_reset"):
                # the previous analysis's facts and rule results are kept, not recomputed
                prev = LIVE["facts"] if LIVE.get("facts") is not None else _facts(prev_s)
                before = LIVE["rules_now"] if LIVE.get("rules_fp") == fp and LIVE.get("rules_now") is not None \
                    else evaluate_rules(prev_s, rules)["rules"]
            other = _other_trace(prev, sess) if prev is not None else None
            if other:
                # a path read whole on each change (a folder, a file that is no JSON-lines file) has no offset to
                # tell a replacement by: the records say that it is another trace (_other_trace)
                again = False
                with COMMIT_LOCK:
                    if _stale(stop):
                        return False
                    _log("reset", other + ": the path holds another trace now. It is compared with nothing, as a first "
                                          "load is.", severity="watch")
                    again = _choose_again()
                prev, before = None, []
                if again:               # the pack was chosen from the trace before: read this one as a first load would
                    sess = analyze()
                    with COMMIT_LOCK:
                        if _stale(stop):
                            return False
                        _keep_pack(sess)
            now = evaluate_rules(sess, rules)["rules"]
            f = _facts(sess)
            with COMMIT_LOCK:
                if _stale(stop):
                    return False
                _diff(prev, f, sess, now, before)
                # the same trace, grown: it keeps the load number the server gave its first analysis (server.load_id), so the
                # page does not take it for another dataset and drop its filters. The first analysis, and the first one
                # of a file that replaced the watched one, has none and gets the next
                sess.load_id = getattr(prev_s, "load_id", None) if prev is not None else None
                state["session"] = sess
                state["error"] = None
                LIVE["session"] = sess
                took = round(time.time() - t0, 2)
                LIVE.update({"records": sess.summary()["records"], "actors": len(f["actors"]), "messages": f["messages"],
                             "signs": len(f["signs"]), "alarms": len(f["alarms"]), "loads": LIVE["loads"] + 1, "last_load": _now(),
                             "changes": len(f["changes"]),
                             "load_s": took, "analysis_s": took, "error": None, "note": None,
                             "facts": f, "rules_now": now, "rules_fp": fp, "after_reset": False})
        except ValueError as e:
            if "no records" in str(e):
                _fail(stop, None, "waiting for the first records")
            else:
                _fail(stop, e)
        except SystemExit as e:
            _fail(stop, e)
        except Exception as e:      # keep watching; say what went wrong
            traceback.print_exc()
            _fail(stop, e)
        finally:
            LIVE["loading"] = False     # no load runs now: the next one sets it again under LIVE_LOCK
            with COMMIT_LOCK:
                if not _stale(stop):
                    LIVE["last_analysis"] = time.time()
            state["lock"].release()
            shutil.rmtree(work, ignore_errors=True)
        return True


def _fail(stop, e, note=None):
    """Say that a load failed, unless its thread is stale."""
    with COMMIT_LOCK:
        if _stale(stop):
            return
        if e is None:
            LIVE["note"] = note
        else:
            LIVE["error"] = str(e)
            _log("error", f"Could not analyze the trace: {e}", severity="alert")


# ------------------------------------------------------------------ incremental reading

INC_EXTS = (".jsonl",)
HEAD_BYTES = 4096
_LINE_SPLIT = re.compile(r"\r\n|\r|\n")


class _Fallback(Exception):
    """This file cannot be read incrementally exactly as model.load would read it."""


def _new_inc(path):
    # digest: a running SHA-256 of every byte read so far (the bytes before "offset")
    return {"path": path, "offset": 0, "file_id": None, "head": b"", "rows": [], "line_no": 0,
            "unreadable": 0, "unreadable_lines": [], "pending": 0, "disabled": None, "digest": hashlib.sha256()}


def _same_start(path, inc):
    """True when the file at path starts with every byte read so far (inc["offset"] of them, by their digest)."""
    h, left = hashlib.sha256(), inc["offset"]
    with open(path, "rb") as f:
        while left > 0:
            block = f.read(min(left, 1 << 20))
            if not block:
                return False
            h.update(block)
            left -= len(block)
    return h.digest() == inc["digest"].digest()


def _read_new(inc, path):
    """Read the complete lines added since inc["offset"] and append their rows.
    Returns (new rows, reset reason or None)."""
    st = os.stat(path)
    fid = (st.st_dev, st.st_ino)
    reset = None
    if inc["offset"]:
        if inc["file_id"] != fid:
            # another inode. A feed that grows by rename (each update written to a temporary file and moved into
            # place, as rsync without --inplace or an editor's save does) gets one at every update: it is another
            # file only when it does not start with what was read so far. Record ids cannot tell, since records
            # without ids are named by their position
            if st.st_size < inc["offset"] or not _same_start(path, inc):
                reset = "replaced by another file"
        elif st.st_size < inc["offset"]:
            reset = "truncated"
        else:
            with open(path, "rb") as f:
                if f.read(len(inc["head"])) != inc["head"]:
                    reset = "rewritten from the start"
    if reset:
        fresh = _new_inc(path)
        inc.clear()
        inc.update(fresh)
    inc["file_id"] = fid
    with open(path, "rb") as f:
        f.seek(inc["offset"])
        data = f.read(max(0, st.st_size - inc["offset"]))
        if len(inc["head"]) < HEAD_BYTES:
            f.seek(0)
            head_end = inc["offset"] + (data.rfind(b"\n") + 1)
            inc_head = f.read(min(HEAD_BYTES, head_end))
        else:
            inc_head = inc["head"]
    cut = data.rfind(b"\n")
    if cut < 0:
        return 0, reset
    chunk = data[:cut + 1]
    first = inc["offset"] == 0
    try:
        text = chunk.decode("utf-8-sig" if first else "utf-8")
    except UnicodeDecodeError:
        raise _Fallback("the file is not valid UTF-8")
    if first and text.lstrip().startswith("["):
        raise _Fallback("the file is one JSON array, not JSON lines")
    lines = _LINE_SPLIT.split(text)
    if lines and lines[-1] == "":
        lines.pop()
    added = 0
    for line in lines:
        inc["line_no"] += 1
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            obj = None
        if isinstance(obj, dict):
            inc["rows"].append(obj)
            added += 1
        else:
            inc["unreadable"] += 1
            if len(inc["unreadable_lines"]) < 20:
                inc["unreadable_lines"].append(inc["line_no"])
    inc["offset"] += len(chunk)
    inc["digest"].update(chunk)
    inc["head"] = inc_head
    inc["pending"] += added
    return added, reset


def _throttle_s():
    """Seconds between two full analyses in incremental mode."""
    if not LIVE.get("reanalyze_auto") and LIVE.get("reanalyze_s") is not None:
        return LIVE["reanalyze_s"]
    took = LIVE.get("analysis_s") or 0
    # a quick analysis runs on every change; a slow one at most every 4x its own duration (<= 5 min)
    return 0.0 if took < 0.5 else round(min(300.0, max(LIVE["interval"], 4 * took)), 2)


def _check_incremental(state, path, sig, stop=None):
    if _stale(stop):
        return False
    inc = LIVE["inc"]
    if inc is None or inc["path"] != path:
        inc = LIVE["inc"] = _new_inc(path)
    if sig != LIVE["sig"]:
        try:
            added, reset = _read_new(inc, path)
        except _Fallback as e:
            inc["disabled"] = str(e)
            LIVE["incremental"] = False
            _log("note", f"Reading the whole file on each change from now on: {e}.")
            return None          # the caller does a full reload
        except OSError:
            return False
        LIVE["sig"] = sig
        if reset:
            _log("reset", f"The file was {reset}: reading it again from the start.", severity="watch")
            inc["pending"] = max(inc["pending"], 1)      # analyze even if it is empty now
            # what was found in the file before says nothing about this one: the next load is compared with
            # nothing (a "load" line, every sign, alarm and alert of the new file announced as a first load's)
            LIVE.update({"facts": None, "rules_now": None, "after_reset": True})
            _choose_again()         # a pack chosen from the file before is chosen again from this one
        LIVE.update({"records_read": len(inc["rows"]), "read_offset": inc["offset"], "incremental": True})
    if not inc["pending"]:
        return False
    wait = _throttle_s()
    LIVE["reanalyze_s"] = wait
    LIVE["pending_records"] = inc["pending"]
    since = time.time() - (LIVE.get("last_analysis") or 0)
    if LIVE["session"] is not None and since < wait:
        LIVE["note"] = (f"{inc['pending']:,} new record{'s' if inc['pending'] != 1 else ''} read; the full re-analysis "
                        f"runs at most every {wait:g} s (the last took {LIVE.get('analysis_s') or 0:g} s), "
                        f"next in {max(0.0, wait - since):.0f} s")
        return False
    if inc["unreadable"]:
        model.READ_NOTES[path] = {"unreadable_lines": inc["unreadable"],
                                  "unreadable_line_numbers": list(inc["unreadable_lines"])}
    else:
        model.READ_NOTES.pop(path, None)
    if not inc["rows"]:
        inc["pending"] = 0
        LIVE["pending_records"] = 0
        LIVE["note"] = "waiting for the first records"
        return False
    if not _load_once(state, rows=inc["rows"], stop=stop):
        return False
    inc["pending"] = 0
    LIVE["pending_records"] = 0
    return True


def check(state, stop=None):
    """One watch step: load again when the path changed. Returns True when a load ran. stop: the stop event of the
    watch thread that asks; once live mode has been started again that thread is stale and does nothing more."""
    if _stale(stop):
        return False
    path = LIVE["path"]
    # the app loaded another dataset: after live's first load, anything but live's own session; before
    # it, anything but the session that was showing when live mode started
    mine = LIVE["session"] if LIVE["session"] is not None else LIVE.get("session_at_start")
    if state["session"] is not mine and getattr(state["session"], "loaded", False):
        _log("stopped", "Live mode stopped: another dataset was loaded in the app.")
        LIVE["stop"] and LIVE["stop"].set()
        LIVE["watching"] = False
        return False
    LIVE["last_check"] = _now()
    if not os.path.lexists(path):
        LIVE["note"] = "the path does not exist yet; waiting for it"
        return False
    if LIVE.get("guard"):
        # checked again on every tick: the file may have appeared since, or been replaced by a link or a pipe
        try:
            LIVE["guard"](path)
        except ValueError as e:
            if LIVE["error"] != str(e):
                LIVE["error"] = str(e)
                _log("error", f"Not reading the trace: {e}", severity="alert")
            return False
    try:
        sig = _signature(path)
    except OSError:
        LIVE["note"] = "the path does not exist yet; waiting for it"
        return False
    if os.path.isfile(path) and os.path.splitext(path)[1].lower() in INC_EXTS \
            and not (LIVE["inc"] and LIVE["inc"]["path"] == path and LIVE["inc"]["disabled"]):
        done = _check_incremental(state, path, sig, stop)
        if done is not None:
            return done
        LIVE["sig"] = None
    if sig == LIVE["sig"]:
        return False
    # a single file whose last line is still being written: wait one tick for it to settle
    if not os.path.isdir(path) and sig[0] > 0 and LIVE["pending"] != sig:
        with open(path, "rb") as f:
            f.seek(sig[0] - 1)
            if f.read(1) != b"\n":
                LIVE["pending"] = sig
                return False
    LIVE["pending"] = None
    if not _load_once(state, stop=stop):
        return False
    LIVE["sig"] = sig          # even after an error: try again only when the file changes
    return True


def _run(state, stop):
    while not stop.is_set():
        try:
            check(state, stop)
        except Exception:
            traceback.print_exc()
        stop.wait(LIVE["interval"])


def live_start(state, q, body):
    try:
        b = json.loads(body or b"{}")
    except ValueError:
        raise ValueError("send JSON: {\"path\": ..., \"pack\": ..., \"interval_s\": ...}")
    if not isinstance(b, dict):
        raise ValueError("send a JSON object: {\"path\": ..., \"pack\": ...}")
    if not b.get("path") or not isinstance(b.get("path"), str):
        raise ValueError("give the path of a trace file or folder on this machine")
    guard, pack_guard = state.get("path_guard"), state.get("pack_guard")
    if guard:   # the server's policy: allowed folders only, regular files, no links out (server.check_data_path)
        path = guard(b["path"], allow_missing=True)
    else:
        path = os.path.abspath(os.path.expanduser(b["path"].strip()))
        if not os.path.exists(path) and not os.path.isdir(os.path.dirname(path)):
            raise ValueError(f"no such file or folder: {path}")
    pack = pack_guard(b.get("pack")) if pack_guard else (b.get("pack") or "auto")
    try:
        interval = float(b.get("interval_s") or 2)
    except (TypeError, ValueError):
        raise ValueError("interval_s must be a number of seconds")
    if not 0.2 <= interval <= 3600:
        raise ValueError("interval_s must be between 0.2 and 3600 seconds")
    mapping = b.get("map") or {}
    if not isinstance(mapping, dict):
        raise ValueError("map must be an object: {\"role\": \"column\"}")
    reanalyze = b.get("reanalyze_s")
    if reanalyze not in (None, "", "auto"):
        try:
            reanalyze = float(reanalyze)
        except (TypeError, ValueError):
            raise ValueError("reanalyze_s must be a number of seconds (or \"auto\")")
        if not 0 <= reanalyze <= 3600:
            raise ValueError("reanalyze_s must be between 0 and 3600 seconds")
    else:
        reanalyze = None
    if state.get("busy"):   # an upload is being analyzed: live mode would replace it the moment it finished
        raise LookupError("An upload is being analyzed. Start live mode once it has finished.")
    if state.get("receiving"):   # server.RECEIVING: an upload's body is still arriving, and it is analyzed when it has
        raise LookupError("An upload is still arriving. Start live mode once it has been analyzed (an upload that "
                          "stalls is given up after its idle limit, SWARM_TRACER_UPLOAD_IDLE).")
    live_stop(state, {}, b"", quiet=True)
    stop = threading.Event()
    # under the short lock: a load of the run before either wrote all it found before this line, or finds its stop
    # event replaced and writes nothing (_stale)
    with COMMIT_LOCK:
        LIVE.update({"path": path, "pack": pack, "mapping": {str(k): str(v) for k, v in mapping.items() if v}, "guard": guard,
                     "interval": interval, "watching": True, "started": _now(), "stop": stop, "session": None,
                     "session_at_start": state.get("session"),
                     "sig": None, "pending": None, "error": None, "note": None, "loads": 0, "records": 0,
                     "actors": 0, "messages": 0, "signs": 0, "alarms": 0, "last_load": None, "load_s": None,
                     "inc": None, "incremental": None, "reanalyze_s": reanalyze, "reanalyze_auto": reanalyze is None,
                     "pending_records": 0, "records_read": 0, "read_offset": 0, "last_analysis": 0.0, "analysis_s": None,
                     "facts": None, "rules_now": None, "rules_fp": None, "changes": 0, "after_reset": False,
                     "pack_auto": None, "pack_again": None})
        _log("started", f"Watching {path} every {interval:g} s.")
    th = threading.Thread(target=_run, args=(state, stop), name="swarmtracer-live", daemon=True)
    LIVE["thread"] = th
    th.start()
    return live_status(state, {})


def live_stop(state, q, body=b"", quiet=False):
    stop = LIVE.get("stop")
    if stop is not None and not stop.is_set():
        stop.set()
        if not quiet:
            _log("stopped", "Live mode stopped.")
    LIVE["watching"] = False
    LIVE["inc"] = None          # the rows read so far: the analyzed session keeps what it needs
    return live_status(state, {})


def live_status(state, q):
    try:
        since = int(q.get("since") or 0)
    except ValueError:
        since = 0
    # the newest 300 events of the types the log has always had, and beside them (not instead of them) the newest
    # 100 main-alarm lines and the newest 100 behaviour lines
    evs = _keep([e for e in LIVE["events"] if e["seq"] > since], REPLY_ROOMS)
    s = state["session"]
    return {"watching": LIVE["watching"], "path": LIVE["path"], "pack": LIVE["pack"],
            "pack_name": LIVE["session"].pack.name if LIVE["session"] is not None else None, "interval_s": LIVE["interval"],
            "started": LIVE["started"], "last_check": LIVE["last_check"], "last_load": LIVE["last_load"],
            "load_s": LIVE["load_s"], "loading": LIVE["loading"], "loads": LIVE["loads"], "records": LIVE["records"],
            "actors": LIVE["actors"], "messages": LIVE["messages"], "signs": LIVE["signs"],
            "main_alarms": LIVE.get("alarms", 0),      # how many of the four main alarms have fired in the data read so far
            # entries of the behaviour-change heuristic in the last analysis; they are not among "signs"
            "behaviour_changes": LIVE.get("changes", 0),
            "error": LIVE["error"], "note": LIVE["note"], "seq": LIVE["seq"], "events": evs,
            "dataset_is_live": bool(LIVE["session"] is not None and s is LIVE["session"]),
            # incremental reading: whether it is on, rows read so far, and new rows waiting for the
            # (throttled) full re-analysis
            "incremental": LIVE["incremental"], "records_read": LIVE["records_read"],
            "read_offset": LIVE["read_offset"], "pending_records": LIVE["pending_records"],
            "reanalyze_s": LIVE["reanalyze_s"] if LIVE["incremental"] else None,
            "analysis_s": LIVE["analysis_s"],
            "hint": "python3 -m agenttrace.tools.replay_feed TRACE.jsonl /tmp/feed.jsonl --rate 2000"}


# ------------------------------------------------------------------ rule routes

def rules_get(state, q):
    rules, saved = load_rules()
    return {"rules": rules, "saved": saved, "path": rules_path(), "severities": list(SEVERITIES),
            # which rules these are: "saved" (the rules file), else the shipped set SWARM_TRACER_RULES_PRESET names
            # ("quiet"), else "default"
            "in_force": in_force(saved),
            "condition_types": COND_TYPES, "families": list(insight_families()), "defaults": DEFAULT_RULES,
            # the shipped rule sets: "default" is what is used when nothing is saved; any other is opt-in
            "presets": {name: {"rules": rs, "note": PRESET_NOTES.get(name)} for name, rs in RULE_PRESETS.items()}}


def insight_families():
    return ("single", "joint", "baseline")


def rules_post(state, q, body):
    try:
        b = json.loads(body or b"{}")
    except ValueError:
        raise ValueError("send JSON: {\"rules\": [...]} or {\"reset\": true}")
    if isinstance(b, dict) and b.get("preset") is not None:
        name = b["preset"]
        if not isinstance(name, str) or name not in RULE_PRESETS:
            raise ValueError("unknown rule set; the sets are " + ", ".join(RULE_PRESETS))
        if name == "default" and env_preset() == "default":
            b = {"reset": True}         # nothing saved is the default set
        else:
            # a shipped set, not one written while looking at the loaded dataset: saved without a dataset name.
            # "default" is saved too when SWARM_TRACER_RULES_PRESET names another set: with nothing saved the
            # variable would bring that set back, and the default rules could not be chosen at all
            save_rules(json.loads(json.dumps(RULE_PRESETS[name])), None)
            return rules_get(state, q)
    if isinstance(b, dict) and b.get("reset"):
        p = rules_path()
        if os.path.isfile(p):
            os.remove(p)
        return rules_get(state, q)
    rules = b if isinstance(b, list) else b.get("rules") if isinstance(b, dict) else None
    if rules is None:
        raise ValueError("send {rules: [...]}")
    s = state["session"]
    save_rules(rules, s.name if s.loaded else None)
    return rules_get(state, q)


def rules_eval(state, q):
    s = state["session"]
    if not s.loaded:
        raise LookupError("No dataset loaded. Upload a file first.")
    out = evaluate_rules(s)
    for r in out["rules"]:
        r.pop("t", None)
    out["kinds"] = sorted({g["kind"] for g in insight.simulate(s)["signals"]})
    return out


GET = {"live_status": live_status, "rules": rules_get, "rules_eval": rules_eval}
POST = {"live_start": live_start, "live_stop": live_stop, "rules": rules_post}
