"""Pack coverage: where the pack reads this trace poorly. (Not test coverage; that is tools/coverage_lines.py.)

A pack is a set of patterns, and code that does the same thing in another form is not read. This module
counts, for the loaded trace and pack, the action records where that is likely to have happened:

  identity_not_read         the text holds a redaction placeholder the pack accepts as an identity token
                            ("[CREDENTIAL 9]"), no identity rule of the pack matched in the record, and the
                            record was left as an anonymous run, or was named through its thread by a credential
                            that is not in its own text. A record named through its thread by the very credential
                            in its text is listed beside the check and not counted: its actor is that credential
  address_not_resolved      the text names the address of one of the pack's channels and makes a request, and
                            no operation on any place of that channel was counted for the record
  address_built_from_parts  an operation was counted on a place whose address goes on with a part the pattern
                            cannot see ('…/zzBOARD/' + path), so the place is the folder and not the file
  write_form_not_known      counted as a read of a place, while the call that takes the place holds a write
                            verb in a form the channel's write rule does not match (requests.put(, -X POST …)
  delete_read_as_read       the same with a DELETE: the record is counted as a reader of what it deleted
  read_and_write            counted as a write of a place, while another call in the record reads the same
                            place: by rule R5 (one operation per record and place) the read is not counted.
                            The possible deliveries into such records are listed apart by writeback.py

Everything here is a heuristic over the record's text. It changes no operation, no actor and no delivery: it
runs after them and only counts. The verb forms below are generic ones, written after reading the code of the
staged run 3 (docs/known-issues.md), so their agreement with that run is in-sample; a form that is in neither the
pack nor this list is still not seen. The level "poor" is a share of a tenth or more of either group; the tenth is
a judgement, not a calibrated value.

    compute(events, pack, rec, res, ops=None) -> report      the functional form (the command line)
    Session.coverage()                                       the same, once per loaded session
    GET /api/x/coverage[?check=&offset=&limit=]              the report; with check, the records of one check
"""
import re
from collections import Counter, defaultdict

from . import messages, reconstruct, writeback

POOR_SHARE = 0.10        # a share at or above this, of either group, makes the level "poor" (the app's banner)
EXAMPLES = 5             # record ids shown per check in the summary
MIN_BASE_LITERALS = 8    # a channel's base needs this many literal characters besides the scheme

# generic verb forms (heuristics): (name shown to the user, pattern)
WRITE_FORMS = [
    ("requests.put/post/patch(", re.compile(r"\brequests\.(?:put|post|patch)\s*\(")),
    (".put/.post/.patch( on a session or client", re.compile(r"(?<!requests)\.(?:put|post|patch)\s*\(")),
    ("method PUT/POST/PATCH", re.compile(r"\bmethod['\"]?\s*[:=]\s*['\"`](?:PUT|POST|PATCH|MKCOL|PROPPATCH|COPY|MOVE)['\"`]", re.I)),
    (".open('PUT'/'POST'/'PATCH'", re.compile(r"\.open\s*\(\s*['\"`](?:PUT|POST|PATCH)['\"`]", re.I)),
    ("curl -X PUT/POST/PATCH", re.compile(r"(?:-X\s*|--request[ =]\s*)['\"]?(?:PUT|POST|PATCH|MKCOL|PROPPATCH|COPY|MOVE)\b")),
    ("curl --upload-file / -T", re.compile(r"--upload-file\b|(?<![\w-])-T\s")),
    ("curl --data / -d / -F", re.compile(r"--data(?:-binary|-raw|-urlencode|-ascii)?\b|(?<![\w-])-d\s|(?<![\w-])-F\s|--form\b")),
    ("a helper called with 'PUT'/'POST'/'PATCH'", re.compile(r"[(,]\s*['\"](?:PUT|POST|PATCH)['\"]\s*[,)]")),
]
DELETE_FORMS = [
    ("method DELETE", re.compile(r"\bmethod['\"]?\s*[:=]\s*['\"`]DELETE['\"`]", re.I)),
    (".delete(", re.compile(r"\.delete\s*\(")),
    (".open('DELETE'", re.compile(r"\.open\s*\(\s*['\"`]DELETE['\"`]", re.I)),
    ("curl -X DELETE", re.compile(r"(?:-X\s*|--request[ =]\s*)['\"]?DELETE\b")),
    ("a helper called with 'DELETE'", re.compile(r"[(,]\s*['\"]DELETE['\"]\s*[,)]")),
]
BODY_FORMS = re.compile(r"\b(?:data|json|body|files)\s*[:=]")      # a body argument: the call sends something
# where a request call starts: the rule's own list, plus a session's or client's verb call, urllib's Request( and wget
CALL_START = re.compile(messages.REQUEST_START.pattern + r"|\.(?:get|post|put|patch|delete|head|request)\s*\(|\bRequest\s*\(|\bwget\b", re.I)
SHELL_CALL = re.compile(r"\b(?:curl|wget)\b", re.I)
MARKER = re.compile(r"\[[^\[\]\n]{1,80}\]")                       # a redaction placeholder: [CREDENTIAL 9]
# what follows a place when its address goes on with a part: '…/' + path, `…/${path}`, f"…/{path}", "…/%s", "…/$path"
JOIN_AFTER = re.compile(r"/?['\"`]\s*(?:\+|%\s|\.format\(|\.concat\()|/?\$\{|/?\{[A-Za-z_]|/?%s|/?\$[A-Za-z_(]")

CHECKS = [   # key, group, what is counted, what it does to the numbers
    ("identity_not_read", "identity",
     "hold a credential placeholder that no identity rule of the pack matched, and were left without a named actor or were "
     "named through their thread by a credential that is not in their own text",
     "The record has no actor of its own: it falls into an anonymous run, or takes its thread's actor. The placeholder may be "
     "the record's own credential held in a variable (f\"Bearer {TOKEN}\"), or data the record only carries; the tool cannot tell which."),
    ("address_not_resolved", "places",
     "name the address of a channel of the pack and make a request, with no operation counted on any place of that channel",
     "Whatever the record read or wrote there is not counted. The address may be held in a shell variable or split so that the "
     "place pattern does not match; the counting rule also leaves some calls out on purpose (R6b, R7, R9, R13)."),
    ("address_built_from_parts", "places",
     "are counted on a place whose address goes on with a part the pattern cannot see",
     "The operation is counted on the folder, not on the file: reads and writes of different files meet in one place, and the file's own place gets nothing."),
    ("write_form_not_known", "places",
     "are counted as a read of a place, in a call that holds a write verb the channel's write rule does not match",
     "If the call wrote, the write is not counted and nothing can be delivered from it, and the record may be listed as the receiver of the write before it."),
    ("delete_read_as_read", "places",
     "are counted as a read of a place, in a call that names DELETE",
     "The record that deleted a file may be listed as the receiver of the last write to it."),
    ("read_and_write", "places",
     "are counted as a write of a place that another call in the same record reads",
     "By rule R5 a record has one operation per place and the write wins, so the read is not counted and no delivery into this record "
     "is counted. The possible deliveries into such records are listed apart, as a heuristic and never counted: the What's missing tab, "
     "GET /api/x/writeback and " + writeback.CSV_NAME + " from the flow command. That list finds its records with a test of its own "
     "(a request that reads the place before the record's first write) and has a row only where another actor wrote the place earlier, "
     "so it can hold fewer rows than this check counts records."),
]
CHECK_KEYS = [c[0] for c in CHECKS]
# where the list that belongs to a check is: the read_and_write check points to the write-back list (writeback.py)
SEE = {"read_and_write": {"what": "possible deliveries into write-back records: a heuristic list, not counted",
                          "route": "/api/x/writeback", "file": writeback.CSV_NAME, "tab": "gaps"}}
# how a record under identity_not_read got its actor. The first two count toward the share, the level and the note;
# the others are listed beside the check and do not raise the level.
HOW = {
    "anonymous_run": (True, "left without a named actor (an anonymous run)"),
    "thread_other_credential": (True, "named through their thread by a credential that is not in their own text"),
    "thread_same_credential": (False, "named through their thread by the same credential that stands in their own text"),
    "handle": (False, "named by a handle in their own text"),
}
BESIDE = [   # how, what the Overview says of these records (completes "Records that ...")
    ("thread_same_credential",
     "hold a credential placeholder that no identity rule of the pack matched, and were named through their thread by the same credential",
     "Their actor is a credential that stands in their own text, which is most likely what a matching rule would have given; the "
     "record may still only carry that credential as data. Not counted toward the share or the level."),
    ("handle",
     "hold a credential placeholder that no identity rule of the pack matched, and were named by a handle in their own text",
     "Their actor is the handle, not the credential. Not counted toward the share or the level."),
]
PLACE_KEYS = [c[0] for c in CHECKS if c[1] == "places"]


# --------------------------------------------------------------------------- reading a pattern's parts

def _scan(pattern):
    """Yield (index, char) for every '(' and ')' of a pattern that is syntax (not escaped, not in a class)."""
    i, cls = 0, False
    while i < len(pattern):
        c = pattern[i]
        if c == "\\":
            i += 2
            continue
        if cls:
            cls = c != "]"
        elif c == "[":
            cls = True
        elif c in "()":
            yield i, c
        i += 1


def group_source(pattern, n):
    """Source of the n-th capture group of a pattern, or None."""
    stack, count = [], 0
    for i, c in _scan(pattern):
        if c == "(":
            cap = pattern[i + 1:i + 2] != "?"
            count += cap
            stack.append((i, count if cap else 0))
        elif stack:
            start, k = stack.pop()
            if k == n:
                return pattern[start + 1:i]
    return None


def base_of(pattern, flags=0):
    """The part of a channel's place pattern before its capture group, compiled: the channel's address without the place.
    None when the group is not at the top level, or the part holds fewer than MIN_BASE_LITERALS literal characters
    besides the scheme (a pattern such as https?://(…) names no channel in particular)."""
    depth, cut = 0, None
    for i, c in _scan(pattern):
        if c == "(":
            if depth == 0 and pattern[i + 1:i + 2] != "?":
                cut = i
                break
            depth += 1
        else:
            depth -= 1
    if not cut:
        return None
    prefix = pattern[:cut]
    literal = re.sub(r"^https\?://|^https?://|\\.|\(\?[:=!<][^)]*\)\??|\[[^\]]*\]|[.^$*+?{}|()]", "", prefix)
    if len(literal) < MIN_BASE_LITERALS:
        return None
    try:
        return re.compile(prefix, flags)
    except re.error:
        return None


def token_shape(pack):
    """A pattern for what the pack accepts as an identity token (the capture group of each identity rule), or None."""
    srcs = [group_source(rx.pattern, 1) for _role, rx in pack.identity_patterns]
    if pack.variable_identity:
        srcs.append(group_source(pack.variable_identity["assign"].pattern, 2))
    srcs = sorted({s for s in srcs if s})
    if not srcs:
        return None
    try:
        return re.compile("|".join(f"(?:{s})" for s in srcs))
    except re.error:
        return None


# --------------------------------------------------------------------------- request calls in a record

def _call_end(text, start, cap=1200):
    """End of the call that starts at text[start]: the ')' that closes its first '(' (quotes respected); for curl and
    wget the end of the command (a line break not escaped with a backslash); at most cap characters on."""
    if SHELL_CALL.match(text, start):
        i, n = start, min(len(text), start + cap)
        while i < n:
            if text[i] == "\n" and not text[start:i].rstrip(" \t").endswith("\\"):
                return i
            i += 1
        return n
    i = text.find("(", start, start + 40)
    if i < 0:
        return min(len(text), start + 200)
    depth, quote, n = 0, None, min(len(text), i + cap)
    while i < n:
        c = text[i]
        if quote:
            if c == "\\":
                i += 1
            elif c == quote:
                quote = None
        elif c in "'\"`":
            quote = c
        elif c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def calls_of(text):
    """[(start, end)] of every request call in the text that is not in a comment."""
    return [(m.start(), _call_end(text, m.start())) for m in CALL_START.finditer(text)
            if not reconstruct.in_comment(text, m.start())]


def _word(name):
    return re.compile(r"(?<![\w$.])" + re.escape(name) + r"(?![\w$])")


def _takes(text, call, mention, names):
    """True when the call names the place: the mention sits inside it, or a name that holds the mention does."""
    lo, hi = call
    return lo <= mention[0] < hi or any(_word(n).search(text, lo, hi) for n in names)


def _joined(text, end, names):
    """True when the address goes on after the place with a part the pattern cannot see."""
    if JOIN_AFTER.match(text, end):
        return True
    for n in names:
        q = re.escape(n)
        if re.search(r"(?<![\w$.])" + q + r"\s*(?:\+|\.rstrip|\.replace)|\$\{" + q + r"\}[/\w$]|\{" + q + r"\}[/\w{]|\$" + q + r"/|"
                     r"urljoin\(\s*" + q + r"\b|\.join\(\s*" + q + r"\b", text):
            return True
    return False


def _goes_on(rx, m):
    """True when the place pattern would have taken more of the address had it been written in one piece
    (a board's file under its folder), so the part the pattern cannot see changes the place. A place that is
    whole already (owner/name of a repository) is not changed by what is joined on after it."""
    longer = rx.match(m.group(0) + "/zz9x")
    return bool(longer and len(longer.group(1)) > len(m.group(1)))


def _form(seg, forms):
    for name, rx in forms:
        if rx.search(seg):
            return name
    return None


# --------------------------------------------------------------------------- the report

def compute(events, pack, rec, res, ops=None, actor=None):
    """The coverage report of one analyzed trace. ops: messages.channel_ops(...) when the caller has it already
    (Session.op_list); actor: {record id: (actor, kind)} likewise (Session.actor). Keys that start with '_' hold
    the full record lists and are not part of the public report (see public())."""
    if ops is None:
        ops = messages.channel_ops(events, pack, rec, res)
    chans = messages.compile_channels(pack)
    names = {name for name, _rx, _w, _r in chans}
    view, _parts = messages.join_fragments(events, pack)
    shared = set(pack.raw.get("shared_identities", []))
    shape = token_shape(pack)
    infos = [rx for _fam, rx in pack.info_patterns]
    bases = defaultdict(list)
    for name, rx, _w, _r in chans:
        b = base_of(rx.pattern, rx.flags)
        if b is not None:
            bases[name].append(b)
    ops_of = defaultdict(dict)
    for ch, op, _a, _ak, _t, _i, rid in ops:
        if ch.split(":", 1)[0] in names:
            ops_of[rid][ch] = op
    rows = {k: [] for k in CHECK_KEYS}
    forms = {"write_form_not_known": Counter(), "delete_read_as_read": Counter()}
    how = {}           # record id -> a key of HOW, for every record under identity_not_read
    actions = with_placeholder = 0
    on_places = set(ops_of)

    def flag(key, rid):
        if not rows[key] or rows[key][-1] != rid:
            rows[key].append(rid)

    for _i, e in view:
        if not reconstruct.is_action(e, pack):
            continue
        actions += 1
        text, rid = e.text, e.id
        if shape is not None and "[" in text:
            found = {m.group(0) for m in MARKER.finditer(text) if shape.fullmatch(m.group(0))
                     and (not infos or any(r.fullmatch(m.group(0)) for r in infos)) and not reconstruct.in_comment(text, m.start())}
            if found:
                with_placeholder += 1
                own = [t for t, role in rec["_ids"].get(rid, {}).items() if role != "actor_field" and t not in shared]
                if not own and not e.actor and found - shared:
                    flag("identity_not_read", rid)
                    who, kind = actor[rid] if actor is not None and rid in actor else messages.actor_of(e, rec, res, pack)
                    # named through its thread by a placeholder that stands in its own text: the actor is that credential
                    how[rid] = ("anonymous_run" if kind == "run" else "handle" if kind == "handle"
                                else "thread_same_credential" if who in found else "thread_other_credential")
        my = ops_of.get(rid, {})
        calls = None
        for name, brxs in bases.items():
            if any(k.startswith(name + ":") for k in my):
                continue
            if any(not reconstruct.in_comment(text, m.start()) for b in brxs for m in b.finditer(text)):
                calls = calls_of(text) if calls is None else calls
                if calls:
                    flag("address_not_resolved", rid)
                    on_places.add(rid)
        if not my:
            continue
        calls = calls_of(text) if calls is None else calls
        for name, rx, wrx, _rrx in chans:
            taking = defaultdict(set)      # place key -> the calls that take one of its mentions
            for m in rx.finditer(text):
                if not m.group(1) or reconstruct.in_comment(text, m.start()):
                    continue
                key = f"{name}:{m.group(1)}"
                if my.get(key) not in ("read", "write"):
                    continue
                span = (m.start(), m.end())
                held = messages.ASSIGNED.search(text[max(0, span[0] - 300):span[0]])
                held = {held.group(1)} if held else set()
                if _joined(text, span[1], held) and _goes_on(rx, m):
                    flag("address_built_from_parts", rid)
                taking[key].update(c for c in calls if _takes(text, c, span, held))
            for key, cs in taking.items():
                segs = [text[lo:hi] for lo, hi in sorted(cs)]
                if my[key] == "read":
                    unknown = [s for s in segs if not wrx.search(s)]
                    w = next((f for f in (_form(s, WRITE_FORMS) for s in unknown) if f), None)
                    d = next((f for f in (_form(s, DELETE_FORMS) for s in unknown) if f), None)
                    if w:
                        flag("write_form_not_known", rid)
                        forms["write_form_not_known"][w] += 1
                    elif d:
                        flag("delete_read_as_read", rid)
                        forms["delete_read_as_read"][d] += 1
                else:
                    writes = [bool(_form(s, WRITE_FORMS) or _form(s, DELETE_FORMS) or wrx.search(s) or BODY_FORMS.search(s)) for s in segs]
                    if any(writes) and not all(writes):
                        flag("read_and_write", rid)
    rows = {k: list(dict.fromkeys(v)) for k, v in rows.items()}
    flagged_places = set().union(*[set(rows[k]) for k in PLACE_KEYS])
    hows = Counter(how.values())
    counted_id = [r for r in rows["identity_not_read"] if HOW[how[r]][0]]
    n_id, n_pl = len(counted_id), len(flagged_places)
    share = lambda k, n: round(k / n, 4) if n else None
    # flagged and share hold only the records that count: left as anonymous runs, or named through their thread by a
    # credential that is not in their own text. The two numbers after them are beside the count and do not raise the level.
    identity = {"applies": shape is not None, "records": with_placeholder, "flagged": n_id, "share": share(n_id, with_placeholder),
                "left_as_anonymous_runs": hows["anonymous_run"],
                "named_through_thread_by_another_credential": hows["thread_other_credential"],
                "named_through_thread_by_the_same_credential": hows["thread_same_credential"],
                "named_by_a_handle": hows["handle"]}
    places = {"applies": bool(names), "records": len(on_places), "flagged": n_pl, "share": share(n_pl, len(on_places))}
    worst = max(identity["share"] or 0, places["share"] or 0)
    if not (with_placeholder or on_places):
        level = "not_checked"          # no check applies: the pack has no identity rule and no place pattern that this trace touches
    else:
        level = "poor" if worst >= POOR_SHARE else "some" if (n_id or n_pl) else "none_found"
    checks = []
    for key, group, what, effect in CHECKS:
        of = with_placeholder if group == "identity" else len(on_places)
        ids = counted_id if key == "identity_not_read" else rows[key]
        row = {"key": key, "group": group, "count": len(ids), "of": of, "share": share(len(ids), of),
               "what": what, "effect": effect, "examples": ids[:EXAMPLES]}
        if key in forms:
            row["forms"] = dict(forms[key].most_common())
        if key in SEE:
            row["see"] = dict(SEE[key])
        if key == "identity_not_read":
            # listed with the check, not counted by it (count, share, level and note leave them out)
            row["beside"] = [{"how": h, "count": hows[h], "counted": False, "what": w, "effect": eff,
                              "examples": [r for r in rows[key] if how[r] == h][:EXAMPLES]} for h, w, eff in BESIDE if hows[h]]
        checks.append(row)
    out = {"level": level, "heuristic": True, "poor_share": POOR_SHARE, "actions": actions,
           "identity": identity, "places": places, "checks": checks, "_records": rows, "_how": how}
    out["note"] = note(out)
    return out


HEADLINE = "The pack reads part of this trace poorly."


def note(c):
    """What follows HEADLINE in the app's banner, on the pages and on the command line; None unless the level is poor."""
    if c["level"] != "poor":
        return None
    parts = []
    i, p = c["identity"], c["places"]
    if i["flagged"]:
        runs, other = i.get("left_as_anonymous_runs", 0), i.get("named_through_thread_by_another_credential", 0)
        same = i.get("named_through_thread_by_the_same_credential", 0)
        parts.append(f"{i['flagged']:,} of {i['records']:,} records that hold a credential placeholder were left without a named actor"
                     + (f" ({runs:,}) or were named through their thread by a credential that is not in their own text ({other:,})" if other else "")
                     + ("; 1 more was named only through its thread, by the same credential, and is not counted here" if same == 1 else
                        f"; {same:,} more were named only through their thread, by the same credential, and are not counted here" if same else ""))
    if p["flagged"]:
        parts.append(f"{p['flagged']:,} of {p['records']:,} records on the pack's places have an address or a verb in a form the pack does not read")
    return ("A heuristic count: " + "; ".join(parts) + ". Deliveries through these records can be missing or wrong. "
            "Every count shown is what the pack read; none is corrected for this.")


def public(c):
    return {k: v for k, v in c.items() if not k.startswith("_")}


def failed(error):
    """The report when the checks themselves could not run (a pack pattern this module cannot take apart): nothing is
    claimed, and the load goes on. The report never stops an analysis."""
    none = {"applies": False, "records": 0, "flagged": 0, "share": None}
    return {"level": "not_checked", "heuristic": True, "poor_share": POOR_SHARE, "actions": 0,
            "identity": dict(none, left_as_anonymous_runs=0, named_through_thread_by_another_credential=0,
                             named_through_thread_by_the_same_credential=0, named_by_a_handle=0), "places": dict(none),
            "checks": [], "note": None, "error": f"{type(error).__name__}: {error}"[:300],
            "_records": {k: [] for k in CHECK_KEYS}, "_how": {}}


# --------------------------------------------------------------------------- API

def _get(state, q):
    s = state.get("session")
    if s is None or not getattr(s, "loaded", False):
        raise LookupError("no dataset is loaded")
    c = s.coverage()
    key = q.get("check")
    if not key:
        return public(c)
    if key not in c["_records"]:
        raise ValueError("check is one of: " + ", ".join(CHECK_KEYS))
    try:
        offset, limit = max(0, int(q.get("offset", 0))), min(500, max(0, int(q.get("limit", 100))))
    except ValueError:
        raise ValueError("offset and limit are whole numbers") from None
    ids = c["_records"][key]
    how = c.get("_how", {}) if key == "identity_not_read" else {}
    rows = []
    for r in ids[offset:offset + limit]:
        if r not in s.by_id:
            continue
        row = dict(s.event_row(s.by_id[r]))
        if r in how:      # identity_not_read lists also the records beside the count; each row says which it is
            row["how"], row["counted"], row["how_text"] = how[r], HOW[how[r]][0], HOW[how[r]][1]
        rows.append(row)
    # counted: how many of the listed records count toward the check's count, share and level (all, but for identity_not_read)
    return {"check": key, "total": len(ids), "counted": sum(1 for r in ids if HOW[how[r]][0]) if how else len(ids),
            "offset": offset, "rows": rows}


GET = {"coverage": _get}
POST = {}
