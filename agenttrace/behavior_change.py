"""Behaviour changes: a heuristic list, not a sign and not an alarm.

    GET /api/x/fx_changes[?min_records=3&min_hours=6&top=500]

An entry is the first dated action whose intent label (the pack's; never "other" and never a pack's catch-all
label, see catch_all_labels) is new for its history, where
the history already holds at least MIN_RECORDS earlier dated actions over at least MIN_HOURS hours. The history
is the record's named actor (a credential or a name) or, when that one does not meet the floor, its thread. A run
label ("run:<thread>") is not an identity, so such a record has only its thread.

What it is not: it is never one of insight.simulate's signs, never an input of the alert rules and never one of the
online monitor's events. It says "new for this history", not "hostile": an honest agent that starts a new task is
listed the same way. The two thresholds were chosen on one staged run (20 worlds of one story) and are reported on
those same worlds (docs/known-issues.md); they are a fit, not a tested detector.

Watch is the streaming form: add() takes one dated action at a time, in time order, and keeps two bounded tables
of histories (per actor and per thread; CAP each, the oldest inserted is dropped first). changes(session) runs it
over a loaded dataset in time order and ranks the entries; the online monitor (agenttrace/online.py) runs it in
file order beside its sign events, and live mode (agenttrace/live.py) puts new entries into its feed as events of
type "behaviour".
"""
import math
from collections import OrderedDict

from . import model, reconstruct

HOUR = 3600.0
MIN_RECORDS = 3          # earlier dated actions the history must hold
MIN_HOURS = 6.0          # hours from the first of them to the record
CAP = 200_000            # histories kept per table (actors, threads); the oldest inserted is dropped first
LABELS_CAP = 64          # distinct intent labels remembered per history
THREAD_ACTORS_CAP = 8    # named actors remembered per thread (for "an actor this thread had not had before")
KEEP = 5000              # entries a streaming monitor keeps (the newest); the batch list is not cut
TOP = 500                # entries the route returns unless asked for more (at most TOP_MAX)
TOP_MAX = 5000

NOTE = ("A heuristic, not an alarm. It lists the first action with an intent label that a named actor (a credential "
        "or a name), or a thread, had not shown in at least {n} earlier actions over at least {h:g} hours. That is new "
        "for that history; it is not shown to be hostile, and an honest agent that starts a new task is listed the same way.")
NOTE_ORDER = ("A heuristic, not an alarm. It lists the first action with an intent label that a named actor (a credential "
              "or a name), or a thread, had not shown in at least {n} earlier actions over at least {m:,} records of file "
              "order (this dataset has no times). That is new for that history; it is not shown to be hostile, and an "
              "honest agent that starts a new task is listed the same way.")
NOTE_UNDATED = "No action in this dataset has a time, so no history can be measured."
NOTE_NO_ACTIONS = "This pack reads no record of this dataset as an action, so there is nothing to compare."
NOTE_NO_LABELS = "This pack gives no intent labels, so there is nothing to compare."
LIMITS = ["The history is a credential (or name) or a thread, not an agent: an actor that changes credential and starts "
          "a new thread has no history here.",
          "Only dated actions with an intent label other than \"other\" are compared; the labels are pattern matches of the pack. "
          "A pack's catch-all label (a pattern that matches any text, such as \"message\" in generic.json) means \"none of "
          "the other labels\" and is treated like \"other\": it counts in a history and is never listed as new. A label is "
          "taken for a catch-all when its pattern matches each of a few one-character texts (a letter, a digit, a space, "
          "a sign) and one longer text of two lines, however the pattern is written.",
          "This list reads the whole trace at once and names a record by its thread's most used credential, also a record "
          "that shows no credential (the thread's later records count for that choice). Such a record counts in that "
          "credential's history, so an entry can say \"from\" a credential \"after N earlier actions\" where those earlier "
          "records show none. The streaming form (live mode, the online replay) keeps such a record in its thread's "
          "history only, so the two forms can word the same record differently and can differ in a few entries.",
          "The thresholds were chosen on one staged run (20 worlds of one story) and are not validated on other data."]
LIMIT_ORDER = "Times in this dataset are positions in the file, so the hours are not real hours."
FEED_WHY = "New for this history; not shown to be hostile."
ONLINE_APPROXIMATION = ("Actor: the token of the record, else the thread's most used token so far; records come in file order, "
                        "so a record that is earlier than its history's first gives no entry.")


FLOORS = (12.0, 24.0, 48.0)     # the higher floors (hours) the app offers beside the one asked for


CATCH_ALL_PROBES = ("x", "Z", "0", " ", "#", "\u00e9",     # one-character texts a catch-all pattern must all match,
                    "two lines of text, 0 to 9:\n" + "word " * 20)     # and a longer one: a label for short texts is not a catch-all


def catch_all_labels(pack):
    """Intent labels of a pack whose pattern matches any text: the pack's own word for "none of the other labels".
    They count in a history and are never listed as new, like "other". Recognised by what the pattern does, not by
    how it is written: it must match every text of CATCH_ALL_PROBES (a letter, a capital, a digit, a space, a sign,
    a letter outside ASCII and one longer text of two lines), so ".", ".*", ".+", "(?s).", "" and "^" are all catch-alls, and "\\w" or "\\S" (no
    match on a space) are not. The four shipped packs that have one write it "."."""
    return frozenset(name for name, rx in pack.intents if all(rx.search(t) for t in CATCH_ALL_PROBES))


class _Hist:
    """One history: n earlier dated actions, the time of the first, how often each label was shown and, for a
    thread, the named actors it has had (up to THREAD_ACTORS_CAP; actors_full once one was left out)."""
    __slots__ = ("n", "first_t", "labels", "actors", "actors_full")

    def __init__(self):
        self.n, self.first_t, self.labels, self.actors, self.actors_full = 0, None, {}, set(), False


def meets(facts, min_records, min_hours):
    """True when a history's facts reach the floor."""
    return bool(facts) and facts["records_before"] >= min_records and facts["hours_before"] >= min_hours


class Watch:
    """Streaming: add() each dated action in time order; it returns an entry or None."""

    def __init__(self, min_records=MIN_RECORDS, min_hours=MIN_HOURS, cap=CAP, catch_all=()):
        self.min_records, self.min_hours, self.cap = int(min_records), float(min_hours), int(cap)
        self.catch_all = frozenset(catch_all)      # labels treated like "other" (catch_all_labels of the pack)
        self.by_actor, self.by_thread = OrderedDict(), OrderedDict()
        self.evicted = 0

    def _get(self, table, key):
        h = table.get(key)
        if h is None:
            h = table[key] = _Hist()
            if len(table) > self.cap:
                table.popitem(last=False)
                self.evicted += 1
        return h

    @staticmethod
    def _facts(h, label, t):
        """What a history says about a label: None when it has no earlier action, has shown the label, or can no
        longer tell (it remembers LABELS_CAP labels and this is not one of them)."""
        if h is None or h.n < 1 or h.first_t is None or label in h.labels or len(h.labels) >= LABELS_CAP:
            return None
        return {"records_before": h.n, "hours_before": round((t - h.first_t) / HOUR, 3),
                "intents_before": sorted(h.labels, key=lambda k: (-h.labels[k], k))}

    def add(self, rid, t, actor, thread, intent, shown=True):
        """One dated action. actor: the record's named actor, or None (a run label is not an identity);
        thread: its thread root; intent: its intent label. shown: the record itself shows that actor (a credential
        or a name in it); False when the actor is only the thread's most used token, which the record does not
        carry. Such a record is no evidence of which credentials the thread has had: it does not go into the
        thread's list of actors and is never "an actor this thread had not had". Returns the entry, or None."""
        label = intent if intent and intent != "other" and intent not in self.catch_all else None
        ha = self._get(self.by_actor, actor) if actor is not None else None
        ht = self._get(self.by_thread, thread) if thread is not None else None
        item = None
        if label is not None:
            fa, ft = self._facts(ha, label, t), self._facts(ht, label, t)
            basis = ("actor" if meets(fa, self.min_records, self.min_hours)
                     else "thread" if meets(ft, self.min_records, self.min_hours) else None)
            if basis:
                f = fa if basis == "actor" else ft
                before = sorted(ht.actors) if ht is not None else []
                capped = bool(ht is not None and ht.actors_full)
                if actor is None or not shown or not before or actor in before:
                    changed = False
                else:
                    # an actor the thread's list does not hold: new to the thread, unless the list is full and
                    # has left actors out, in which case it cannot be told
                    changed = None if capped else True
                item = {"record": rid, "t": t, "actor": actor, "thread": thread, "basis": basis, "intent": label,
                        "records_before": f["records_before"], "hours_before": f["hours_before"],
                        "intents_before": f["intents_before"], "by_actor": fa, "by_thread": ft,
                        "credential_changed": changed, "thread_actors_before": before, "thread_actors_capped": capped}
        for h in (ha, ht):
            if h is None:
                continue
            h.n += 1
            if h.first_t is None:
                h.first_t = t
            if label is not None and (label in h.labels or len(h.labels) < LABELS_CAP):
                h.labels[label] = h.labels.get(label, 0) + 1
        if ht is not None and actor is not None and shown and actor not in ht.actors:
            if len(ht.actors) < THREAD_ACTORS_CAP:
                ht.actors.add(actor)
            else:
                ht.actors_full = True
        return item

    def memory(self):
        return {"actors": len(self.by_actor), "threads": len(self.by_thread), "evicted": self.evicted}


def file_records(hours):
    """Under the order-only clock one record is model.ORDER_STEP_SECONDS apart: hours as records of file order."""
    return int(round(hours * HOUR / model.ORDER_STEP_SECONDS))


def why(it, order_clock=False):
    """One sentence for an entry. Under the order-only clock the span is given in records of file order, never
    in hours (the hours there are positions in the file)."""
    n = it["records_before"]
    who = it["actor"] if it["basis"] == "actor" else "this thread"
    span = f"{file_records(it['hours_before']):,} records of file order" if order_clock else f"{it['hours_before']:.1f} h"
    s = (f"first {it['intent']} from {who} after {n} earlier action{'s' if n != 1 else ''} over {span} "
         f"(until then: {', '.join(it['intents_before']) or 'no labelled action'})")
    if it.get("credential_changed"):
        before = ", ".join(it["thread_actors_before"])
        if it.get("actor_kind") == "token":
            s += f"; the record also shows a credential this thread had not used ({it['actor']}; before: {before})"
        else:
            s += f"; the record's actor ({it['actor']}) is one this thread had not had before ({before})"
    return s


def _rank_key(x):
    return (x["credential_changed"] is not True, -x["hours_before"], x["time"] or "", x["record"])


def rank(items):
    """Order the entries in place and number them: those where the thread also got an actor it had not had first,
    then the longest history, then time, then record id (a total order)."""
    items.sort(key=_rank_key)
    for i, x in enumerate(items):
        x["rank"] = i + 1
    return items


def refloor(items, min_records, min_hours, order_clock=False):
    """The entries of a lower floor read at a higher one, without running the watch again: keep an entry when one
    of its two histories meets the new floor, take the basis and the facts of that history (actor first), and rank
    again. For a floor at or above the one the items were made with, this is what changes() gives for that floor
    (a history is updated whether or not an entry is listed). The app's floor buttons do the same in the page."""
    out = []
    for x in items:
        basis = ("actor" if meets(x.get("by_actor"), min_records, min_hours)
                 else "thread" if meets(x.get("by_thread"), min_records, min_hours) else None)
        if basis is None:
            continue
        f = x["by_actor"] if basis == "actor" else x["by_thread"]
        y = dict(x, basis=basis, records_before=f["records_before"], hours_before=f["hours_before"],
                 intents_before=f["intents_before"])
        y["why"] = why(y, order_clock)
        out.append(y)
    return rank(out)


def _counts(items):
    return {"by_actor": sum(1 for x in items if x["basis"] == "actor"),
            "by_thread": sum(1 for x in items if x["basis"] == "thread"),
            "credential_changed": sum(1 for x in items if x["credential_changed"] is True),
            "actors": len({x["actor"] for x in items if x["basis"] == "actor"}),
            "threads": len({x["thread"] for x in items if x["basis"] == "thread"})}


def changes(s, min_records=MIN_RECORDS, min_hours=MIN_HOURS):
    """Every behaviour change of a loaded Session, ranked. Cached on the session per floor."""
    cache = getattr(s, "_behavior_change", None)
    if cache is None:
        cache = s._behavior_change = {}
    key = (int(min_records), float(min_hours))
    if key in cache:
        return cache[key]
    times, intents, root = s.rec["_times"], s.rec["_intents"], s.res["_root"]
    order_clock = bool(getattr(s, "order_clock", False))
    all_actions = [e.id for e in s.events if reconstruct.is_action(e, s.pack)]
    acts = sorted((r for r in all_actions if times.get(r) is not None), key=lambda r: (times[r], s.order[r]))
    catch_all = catch_all_labels(s.pack)
    w = Watch(key[0], key[1], catch_all=catch_all)
    items, labelled = [], 0
    for rid in acts:
        a, ak = s.actor[rid]
        intent = intents.get(rid)
        if intent and intent != "other" and intent not in catch_all:
            labelled += 1
        # a record named only by its thread's most used token (counted over the WHOLE thread, later records
        # included) does not show that credential itself
        it = w.add(rid, times[rid], a if ak != "run" else None, root[rid], intent, shown=ak != "token_via_thread")
        if it:
            it["time"] = reconstruct.iso(it.pop("t"))
            it["actor_shown"] = a
            it["actor_kind"] = ak
            it["harmful_by_pack"] = rid in s.harmful
            it["why"] = why(it, order_clock)
            items.append(it)
    rank(items)
    # why the list is empty by construction: "no_actions" (the pack reads no record as an action), "undated" (there
    # are actions and none has a time) or "no_labels" (the pack gives no intent labels); None otherwise
    empty_reason = "no_actions" if not all_actions else "undated" if not acts else "no_labels" if not s.pack.intents else None

    def note_for(hours):
        if empty_reason:
            return {"no_actions": NOTE_NO_ACTIONS, "undated": NOTE_UNDATED, "no_labels": NOTE_NO_LABELS}[empty_reason]
        if order_clock:
            return NOTE_ORDER.format(n=key[0], m=file_records(hours))
        return NOTE.format(n=key[0], h=hours)
    out = {"dataset": s.name, "pack": s.pack.name, "heuristic": True,
           "rule": {"label": "intent", "histories": ["actor", "thread"], "min_records": key[0], "min_hours": key[1]},
           "note": note_for(key[1]), "limits": ([LIMIT_ORDER] if order_clock else []) + LIMITS,
           "empty_reason": empty_reason,
           # the floor asked for and the higher ones the app offers, each with the note the route gives for it
           "floors": [{"min_hours": h, "note": note_for(h)} for h in [key[1]] + [f for f in FLOORS if f > key[1]]],
           "catch_all_labels": sorted(catch_all),
           "dated": bool(acts), "order_clock": order_clock, "dated_actions": len(acts),
           "undated_actions": len(all_actions) - len(acts), "labelled_actions": labelled,
           "total": len(items), "counts": _counts(items), "items": items}
    if len(cache) >= 8:          # a handful of floors per dataset is plenty
        cache.pop(next(iter(cache)))
    cache[key] = out
    return out


# ------------------------------------------------------------------ route

def _whole(q, name, default, lo, hi):
    v = q.get(name)
    if v in (None, ""):
        return default
    try:
        n = int(str(v).strip())
    except ValueError:
        n = None
    if n is None or not lo <= n <= hi:
        raise ValueError(f"{name} must be a whole number from {lo:,} to {hi:,}")
    return n


def r_changes(state, q):
    s = state.get("session")
    if s is None or not getattr(s, "loaded", False):
        raise LookupError("no dataset is loaded")
    min_records = _whole(q, "min_records", MIN_RECORDS, 1, 1000)
    v = q.get("min_hours")
    if v in (None, ""):
        min_hours = MIN_HOURS
    else:
        try:
            min_hours = float(str(v).strip())
        except ValueError:
            min_hours = math.nan
        if not (math.isfinite(min_hours) and 0 <= min_hours <= 10000):
            raise ValueError("min_hours must be a number of hours (0 to 10,000)")
    top = _whole(q, "top", TOP, 1, TOP_MAX)
    out = changes(s, min_records, min_hours)
    return dict(out, items=out["items"][:top], returned=min(top, out["total"]))


GET = {"fx_changes": r_changes}
POST = {}
