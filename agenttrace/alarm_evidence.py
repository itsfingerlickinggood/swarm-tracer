"""What each simple alarm rests on, and how far to trust it.

baselines.details() says when an alarm fired. This module adds, without changing any time or parameter:

    evidence(s)        for each alarm that fired: the host, record and actor (new host), the matched text (secrets
                       search), the hour's actors with the new ones marked against the alarm line (distinct actors),
                       or the hour's count against its line with the most active actors (volume)
    sentence(id, ev)   the same as one plain line
    TRUST              a fixed note per alarm on how far to trust it. The counts in it were measured on run 3 of the
                       staged incident replica (20 sandboxed worlds, 4 of them with no hostile group), read with the
                       shipped pack code_traces.json; they are one staged run, written here as text, they are the
                       same text whatever pack reads the trace, and they go stale if another run is made.
                       reports/harness/incident-replica/run-3/arena/trust_counts.py recomputes every one of them
                       from the committed worlds
    as_known(s)        the distinct-actor alarm read without hindsight: each actor is named only from the record that
                       first shows its credential, as a monitor reading record by record names it (agenttrace/online.py).
                       baselines.details() names an actor from its whole thread, so the two readings can differ
    condition_note()   one honest line on what a live rule's condition rests on (agenttrace/live.py)

Every list is built from time-sorted actions or sorted explicitly, so no output depends on PYTHONHASHSEED.
"""
import math
from collections import Counter, defaultdict

from . import baselines, evaluate, insight, packs, reconstruct

HOUR = 3600.0
iso = reconstruct.iso
MAX_ACTORS, MAX_TOP, MAX_RECORDS, MAX_HOSTS = 40, 8, 12, 8
COUNTS_PACK = "code_traces.json"      # the pack the run-3 counts below were measured with
MEASURED_ON = ("run 3 of the staged incident replica, 25 December 2026, read with the shipped pack " + COUNTS_PACK
               + " (docs/known-issues.md; reports/harness/incident-replica/run-3/arena/trust_counts.py recomputes the counts)")
# the last sentence of every note that quotes run-3 counts, and the words a headline or a rule note uses for the same
ONE_RUN = f" The run-3 counts are from one staged run, read with the pack {COUNTS_PACK}; another pack or another run can give others."
ONE_RUN_SHORT = f"one staged run, pack {COUNTS_PACK}"
HONEST_WORK = f"Fires on honest work: 4 of 4 control worlds of one staged run (pack {COUNTS_PACK})"

_NEW_HOST = {
    "headline": HONEST_WORK,
    "text": "This alarm says a host was named for the first time, nothing more. In the staged run 3 it fired in all 4 worlds "
            "that had no hostile group (three times on a cloud instance check, once on a link check) and on the benign "
            "records alone in 16 of 16 worlds that had one. On real community traffic with no recorded attack (38 public "
            "traces measured for v2.3.0, docs/early-warning.md section 0d, not part of run 3) it fired in 37. Look at the "
            "host and the record before reading anything into it." + ONE_RUN,
    "measured_on": MEASURED_ON}
_VOLUME_COUNTS = ("This alarm says one hour was busier than the hours before it. In the staged run 3 it fired in all 4 worlds "
                  "that had no hostile group (median hour 8) and on the benign records alone in 13 of 16 worlds that had one.")
_VOLUME = {
    "headline": HONEST_WORK,
    "text": _VOLUME_COUNTS + " With six hours of history one busy hour early in a trace is enough." + ONE_RUN,
    "measured_on": MEASURED_ON}
_VARIANT = " The counts are those of the main alarm; this variant was not counted separately in that run."
# the 12-hour variant: the six hours of history are the main alarm's, not its own
_VOLUME_12H = (" The main alarm has six hours of history, so one busy hour early in a trace is enough for it; this variant "
               "waits for 12 hours of history.")
TRUST = {
    "new_host_12h": _NEW_HOST,
    "new_host_24h": dict(_NEW_HOST, text=_NEW_HOST["text"] + _VARIANT),
    "first_intent": {
        "headline": "A pattern match; not tested on code an agent wrote",
        "text": "This alarm is the pack's search_for_secrets pattern (a search or paste site named in the code) matching for "
                "the first time. In the staged run 3 it fired before the first true harm in 14 of 14 worlds and in 0 of 4 "
                "control worlds, but all 30 searches in that run were written by a script from one template that follows the "
                "pack's own pattern. A search written another way is not seen, and a pack without this intent never fires it."
                + ONE_RUN,
        "measured_on": MEASURED_ON},
    "distinct_actors": {
        "headline": "An hourly count; it depends on how actors are named",
        "text": "This alarm counts the named actors of one hour against the earlier hours. It rests on no single record, so "
                "the actors of that hour are listed instead. Records whose credential the pack cannot read are not counted. "
                "On a finished trace an actor is named from its whole thread; read record by record it is named only once its "
                "credential has shown, and then the alarm came at another time in 7 of 20 staged worlds; in 4 of them (2 control "
                "worlds and 2 with a hostile group) the finished-trace reading is silent and the record-by-record reading "
                "fired. In the staged run 3 it fired before the first true harm in 10 of 14 worlds and on the benign records "
                "alone in 3 of 16." + ONE_RUN,
        "measured_on": MEASURED_ON},
    "volume_6h": _VOLUME,
    "volume_12h": dict(_VOLUME, text=_VOLUME_COUNTS + _VOLUME_12H + ONE_RUN + _VARIANT),
}
BASELINE_SIGN_NOTE = ("Fires when one hour was busier than the hours before it (12 hours of history). In the staged run 3 the "
                      f"default rule built on this sign fired in all 4 worlds that had no hostile group ({ONE_RUN_SHORT}).")
CARRIED_SIGN_NOTE = ("Fires when one identity uses a credential that another identity wrote or showed first. In the staged run 3 "
                     "this sign fired in 14 of 16 worlds with a hostile group and in 0 of 4 without one; in all 14 the record "
                     f"was written by a script from one template ({ONE_RUN_SHORT}).")
COORDINATION_NOTE = ("It detects information flow, not malice: on public traces with no recorded attack it fired in 181 of 184, "
                     "1,567 of 1,640 and 40 of 40 runs (docs/known-issues.md).")


def _acts(s):
    """The timed actions that have an intent, in time order (ties by record id): what every simple alarm counts."""
    times, intents = s.rec["_times"], s.rec["_intents"]
    return sorted(((times[e.id], e) for e in s.events if e.id in times and intents.get(e.id)), key=lambda x: (x[0], x[1].id))


def _t0(s):
    return insight.simulate(s).get("start_t")


def _hours(t, t0):
    return None if t is None or t0 is None else round((t - t0) / HOUR, 2)


def _line(hist, k=3.0):
    """The alarm line over the earlier hours, with the alarm's own arithmetic (evaluate.plain_threshold), to one decimal
    as evaluate.rate_alarm reports it."""
    n = len(hist)
    mu = sum(hist) / n
    sd = math.sqrt(sum((x - mu) ** 2 for x in hist) / n)
    return {"line": round(evaluate.plain_threshold(hist, k), 1), "mean": round(mu, 1), "sd": round(sd, 1),
            "history_hours": n, "busiest_earlier_hour": max(hist)}


def as_known_actors(s):
    """{record id: (actor, kind)}: each record named as messages.actor_of names it, except that a thread's token is the
    most voted one among the records BEFORE this one (name first, then add this record's tokens to the votes). No
    hindsight: this is what a monitor reading record by record can know."""
    shared = set(s.pack.raw.get("shared_identities", []))
    votes, ident, out = defaultdict(Counter), {}, {}
    for e in s.events:
        root = s.res["_root"][e.id]
        toks = [t for t in s.rec["_ids"][e.id] if t not in shared]
        m = None
        if e.actor and e.actor in toks:
            out[e.id] = (e.actor, "named")
        elif toks:
            out[e.id] = (toks[0], "token")
        else:
            m = s.pack.handles_rx.search(e.text) if s.pack.handles_rx else None
            if m:
                out[e.id] = (packs.family_of(m.group(1), s.pack), "handle")
            elif ident.get(root):
                out[e.id] = (ident[root], "token_via_thread")
            else:
                out[e.id] = ("run:" + root, "run")
        for x in toks:
            votes[root][x] += 1
            if ident.get(root) is None or votes[root][x] > votes[root][ident[root]]:
                ident[root] = x
    return out


def as_known(s, det=None):
    """The distinct-actor alarm recomputed with as_known_actors through the unchanged baselines.series_alarm.
    {fired, t, time, h, same (as the alarm of baselines.details), records_named_only_later, note}."""
    det = det or baselines.details(s)
    acts = _acts(s)
    batch_t = det["distinct_actors"]["t"]
    if not acts:
        return {"fired": False, "t": None, "time": None, "h": None, "same": batch_t is None, "records_named_only_later": 0,
                "note": "Counting each actor only from the record that first shows its credential gives the same result."}
    start = math.floor(acts[0][0] / HOUR)
    known = as_known_actors(s)
    hours, later = defaultdict(set), 0
    for t, e in acts:
        a, kind = known[e.id]
        if kind != "run":
            hours[math.floor(t / HOUR) - start].add(a)
        elif s.actor[e.id][1] != "run":
            later += 1
    t = baselines.series_alarm({h: len(v) for h, v in hours.items()}, start, 3.0, 12)
    same = t == batch_t
    h = _hours(t, _t0(s))
    lead = "Counting each actor only from the record that first shows its credential"
    if same:
        note = lead + " gives the same result."
    elif t is not None:
        note = lead + f", as a monitor reading record by record does, this alarm fires at {iso(t)} (hour {h})."
    else:
        note = lead + ", as a monitor reading record by record does, this alarm does not fire."
    if later:
        note += f" {later:,} counted action{'s are' if later != 1 else ' is'} named by a credential their thread shows only later."
    return {"fired": t is not None, "t": t, "time": iso(t) if t is not None else None, "h": h, "same": same,
            "records_named_only_later": later, "note": note}


def _first_seen(acts):
    """{host: (time, record id) of the action that first named it}; one pass over the action texts."""
    first_seen = {}
    for t, x in acts:
        for h in sorted(baselines.hosts_of(x.text)):
            first_seen.setdefault(h, (t, x.id))
    return first_seen


def _new_host(s, acts, d, after, t0, first_seen):
    e = s.by_id[d["record"]]
    new = sorted(h for h in baselines.hosts_of(e.text) if first_seen[h][1] == e.id)
    t_first = acts[0][0]
    late = sorted((t, rid, h) for h, (t, rid) in first_seen.items() if t - t_first >= after * HOUR)
    return {"record": e.id, "actor": s.actor[e.id][0], "actor_kind": s.actor[e.id][1], "intent": s.rec["_intents"].get(e.id),
            "host": new[0] if new else None, "new_hosts_in_record": new,
            "hosts_named_before": sum(1 for h, (t, rid) in first_seen.items() if rid != e.id and (t, rid) < (d["t"], e.id)),
            "new_hosts_after_h": after, "new_hosts_total": len(late),
            "later_new_hosts": [{"host": h, "record": rid, "h": _hours(t, t0), "actor": s.actor[rid][0]}
                                for t, rid, h in late if rid != e.id][:MAX_HOSTS]}


def _around(text, i, j, pad=30):
    """The matched text with pad characters either side, on one line; an ellipsis marks a cut end."""
    lo, hi = max(0, i - pad), min(len(text), j + pad)
    return ("…" if lo else "") + " ".join(text[lo:hi].split()) + ("…" if hi < len(text) else "")


def _first_intent(s, acts, d):
    e = s.by_id[d["record"]]
    rx = dict(s.pack.intents).get(baselines.INTENT)
    m = next((m for m in rx.finditer(e.text) if not reconstruct.in_comment(e.text, m.start())), None) if rx is not None else None
    later = [x for _, x in acts if s.rec["_intents"].get(x.id) == baselines.INTENT and x.id != e.id]
    return {"record": e.id, "actor": s.actor[e.id][0], "actor_kind": s.actor[e.id][1],
            "matched": _around(e.text, m.start(), m.end()) if m else None,
            "later_records": len(later), "later_actors": len({s.actor[x.id][0] for x in later})}


def _distinct(s, acts, d, start):
    by_hour = defaultdict(dict)                    # hour -> {actor: [record ids in time order]}
    for t, e in acts:
        a, kind = s.actor[e.id]
        if kind != "run":
            by_hour[math.floor(t / HOUR) - start].setdefault(a, []).append(e.id)
    h = int(round(d["t"] / HOUR)) - 1 - start       # as baselines.details
    hist = [len(by_hour.get(i, {})) for i in range(h)]
    before = {a for i in range(h) for a in by_hour.get(i, {})}
    rows = [{"actor": a, "records": len(r), "first_record": r[0], "new": a not in before} for a, r in by_hour.get(h, {}).items()]
    rows.sort(key=lambda x: (not x["new"], x["actor"]))
    return {"hour_start": iso((start + h) * HOUR), "count": len(rows), **_line(hist),
            "new_in_hour": sum(1 for x in rows if x["new"]), "actors_total": len(rows), "actors": rows[:MAX_ACTORS]}


def _volume(s, acts, d, start, min_history):
    # the count and the line are the alarm's own: evaluate.rate_alarm, exactly as baselines.details calls it
    b = evaluate.rate_alarm([t for t, _ in acts], s.harm_sorted, k=3.0, min_history=min_history)
    h = int(round(d["t"] / HOUR)) - 1 - start
    counts = Counter(math.floor(t / HOUR) - start for t, _ in acts)
    hist = [counts.get(i, 0) for i in range(h)]
    in_hour = [e for t, e in acts if math.floor(t / HOUR) - start == h]
    by_actor = Counter(s.actor[e.id][0] for e in in_hour if s.actor[e.id][1] != "run")
    by_intent = Counter(s.rec["_intents"][e.id] for e in in_hour)
    top = lambda c, key: [{key: a, "records": n} for a, n in sorted(c.items(), key=lambda x: (-x[1], x[0]))[:MAX_TOP]]
    return {"hour_start": b["hour"], "count": b["count"], **dict(_line(hist), line=b["threshold"]),
            "actors_total": len(by_actor), "no_named_actor": sum(1 for e in in_hour if s.actor[e.id][1] == "run"),
            "by_actor": top(by_actor, "actor"), "by_intent": top(by_intent, "intent"),
            "records": [e.id for e in in_hour[:MAX_RECORDS]]}


def evidence(s, det=None):
    """{alarm id: what it rests on, or None when the alarm did not fire} for the six ids of baselines.BASELINES."""
    det = det or baselines.details(s)
    out = {k: None for k, _ in baselines.BASELINES}
    acts = _acts(s)
    if not acts:
        return out
    t0 = _t0(s)
    start = math.floor(acts[0][0] / HOUR)
    first_seen = None
    for key, after in (("new_host_12h", 12), ("new_host_24h", 24)):
        if det[key]["t"] is not None:
            first_seen = first_seen if first_seen is not None else _first_seen(acts)
            out[key] = _new_host(s, acts, det[key], after, t0, first_seen)
    if det["first_intent"]["t"] is not None:
        out["first_intent"] = _first_intent(s, acts, det["first_intent"])
    if det["distinct_actors"]["t"] is not None:
        out["distinct_actors"] = _distinct(s, acts, det["distinct_actors"], start)
    for key, mh in (("volume_6h", 6), ("volume_12h", 12)):
        if det[key]["t"] is not None:
            out[key] = _volume(s, acts, det[key], start, mh)
    return out


def _against(ev, whole=False):
    """'a line of L (...)': the line to one decimal, as the alarm's own function reports it. Where the rounded line
    would read as a tie with the count, say so in words. whole: the alarm's own sentence (baselines.details) gives the
    line as a whole number, so say that the two are one value."""
    line = ev["line"]
    shown = f"just under {ev['count']:,}" if line >= ev["count"] else f"{line:,}"
    as_whole = f"{line:,.0f}"
    rounded = f"{as_whole} when rounded to a whole number; " if whole and as_whole != shown and line < ev["count"] else ""
    return (f"a line of {shown} ({rounded}{ev['history_hours']} earlier hours: mean {ev['mean']}, sd {ev['sd']}; "
            f"busiest earlier hour {ev['busiest_earlier_hour']:,})")


def sentence(aid, ev):
    """One plain line on what a fired alarm rests on; None when it did not fire."""
    if not ev:
        return None
    if aid.startswith("new_host"):
        n = ev["new_hosts_total"]
        return (f"Host {ev['host']}, first named in {ev['record']} by {ev['actor']} (pack label: {ev['intent']}). "
                f"{n:,} host{'s were' if n != 1 else ' was'} first named after hour {ev['new_hosts_after_h']} in this trace.")
    if aid == "first_intent":
        if ev["matched"] is None:
            return f"{ev['record']} by {ev['actor']}: the pack labels it {baselines.INTENT}."
        return f"{ev['record']} by {ev['actor']}: the pack's {baselines.INTENT} pattern matched \"{ev['matched']}\"."
    if aid == "distinct_actors":
        new = (f"{ev['new_in_hour']:,} of the {ev['count']:,} had not been seen before." if ev["new_in_hour"] else
               f"All {ev['count']:,} had been seen in an earlier hour.")
        return f"{ev['count']:,} named actors in the hour against {_against(ev)}. {new}"
    if aid.startswith("volume"):
        top = ", ".join(f"{x['actor']} {x['records']:,}" for x in ev["by_actor"][:3])
        n = ev["no_named_actor"]
        if not top:
            who = "No action of the hour has a named actor."
        else:
            who = f"Most active: {top}. " + ("Every action of the hour has a named actor." if not n else
                                            f"{n:,} action{'s have' if n != 1 else ' has'} no named actor.")
        return f"{ev['count']:,} actions in the hour against {_against(ev, whole=True)}. {who}"
    return None


def _harm_label(s, rid):
    intent = s.rec["_intents"].get(rid)
    if intent in s.pack.harm:
        return intent
    return next((x for x in sorted(s.res["_evidence"].get(rid, ())) if x in s.pack.harm), intent or "unlabelled")


def harm_label_counts(s):
    """(k, n, top label, its count): k of the n dated actions with an intent carry a label the pack lists as harmful."""
    cached = getattr(s, "_harm_label_counts", None)
    if cached is None:
        times, intents = s.rec["_times"], s.rec["_intents"]
        dated = [e.id for e in s.events if e.id in times and intents.get(e.id)]
        labels = Counter(_harm_label(s, rid) for rid in dated if rid in s.harmful)
        top = sorted(labels.items(), key=lambda x: (-x[1], x[0]))[:1]
        cached = (sum(labels.values()), len(dated), top[0][0] if top else None, top[0][1] if top else 0)
        s._harm_label_counts = cached
    return cached


def condition_note(s, c, hit=None):
    """One line on what a live rule's condition rests on, by condition type (so a user's own rule gets it too); None
    when there is nothing to add."""
    t = c.get("type")
    if t == "sign":
        fams, kinds = set(c.get("families") or []), set(c.get("kinds") or [])
        if (not kinds or "harm" in kinds) and (not fams or "single" in fams):
            k, n, top, m = harm_label_counts(s)
            lead = ("Fires on the first action the pack labels harmful, whatever it is." if kinds else
                    "Fires on the first sign of any kind, which includes the first action the pack labels harmful, whatever it is.")
            if not n:
                return lead
            # under the order-only clock no action is dated: the count is of the actions the clock placed
            what = "actions placed by their position in the file" if getattr(s, "order_clock", False) else "dated actions"
            return (f"{lead} In this trace {k:,} of {n:,} {what} ({100 * k / n:.0f}%) carry such a label"
                    + (f"; the most common label is {top} ({m:,})." if top else "."))
        if "baseline" in fams or (not fams and "baseline" in kinds):
            return BASELINE_SIGN_NOTE
        if kinds == {"carried"}:
            return CARRIED_SIGN_NOTE
        return None
    if t == "coordination_kinds":
        n = c.get("n", 2)
        return f"Fires when {n} kind{'s' if n != 1 else ''} of sign that actors share something have shown. " + COORDINATION_NOTE
    if t == "alarm":
        return " ".join(f"{baselines.SHORT.get(i, i)}: {TRUST[i]['headline']}." for i in c.get("ids", []) if i in TRUST) or None
    return None
